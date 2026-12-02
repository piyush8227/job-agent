"""Autopilot: the full pipeline in one run, with you at the checkpoints.

    scout ──> ✋ pick jobs ──> for each picked job:
                                 tailor ──> ✋ approve resume (or feedback -> re-plan, or skip)
                                 outreach (people + drafts)
          ──> summary (what to apply to, who to message)

The run orchestrates the existing agents (scout, tailor, outreach graphs) and pauses with interrupt() at the
checkpoints. Interrupts are kept in their own nodes (nothing with side effects runs before them), because
LangGraph re-runs a node from the top when it resumes.

Checkpoint answers are JSON strings:
    {"action": "pick", "ids": [...]} | {"action": "approve"} | {"action": "feedback", "text": "..."} |
    {"action": "skip"} | {"action": "stop"}
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import browser
from . import config as settings
from . import outreach, scout, tailor
from .progress import emit

# own compiled copies (each has its own checkpointer, so their threads can pause and resume independently)
SCOUT = scout.build_graph()
TAILOR = tailor.build_graph()
OUTREACH = outreach.build_graph()
PAGES_PER_OUTREACH = 3


class PipelineState(TypedDict, total=False):
    run_id: str
    settings: dict
    scan_id: str
    candidates: list[dict]
    queue: list[str]
    current: str | None
    position: int
    total: int
    tailor_thread: str | None
    review: dict | None
    results: dict
    stop: bool


def estimate_pages(max_jobs: int, n_queries: int, outreach_jobs: int) -> int:
    return n_queries + max_jobs + outreach_jobs * PAGES_PER_OUTREACH


def _forward(graph, inp, cfg, job_id: str | None = None):
    """Run a sub-agent, re-emitting its progress; return its pending interrupt payload (or None)."""
    pending = None
    for mode, chunk in graph.stream(inp, cfg, stream_mode=["custom", "updates"]):
        if mode == "custom":
            extra = {k: v for k, v in chunk.items() if k not in ("stage", "message", "ts")}
            emit(chunk.get("stage", "step"), chunk.get("message", ""), **extra, **({"job_id": job_id} if job_id else {}))
        elif mode == "updates" and "__interrupt__" in chunk:
            pending = chunk["__interrupt__"][0].value
    return pending


def _cancelled(cfg: RunnableConfig) -> bool:
    return cfg.get("configurable", {}).get("thread_id") in scout.CANCELLED


def _job(state: PipelineState, job_id: str) -> dict:
    scan = scout.load_scan(state["scan_id"]) or {}
    return next(j for j in scan.get("jobs", []) if j["id"] == job_id)


def _answer(raw) -> dict:
    try:
        d = json.loads(raw) if isinstance(raw, str) else dict(raw)
        return d if isinstance(d, dict) else {"action": "stop"}
    except Exception:
        return {"action": "stop"}


# ---------- nodes ----------

def scout_step(state: PipelineState, config: RunnableConfig) -> Command:
    s = state["settings"]
    emit("phase", "Step 1 of 4 · Scouting LinkedIn jobs", phase="scout")
    scan_id = scout.new_scan_id()
    cfg = {"configurable": {"thread_id": config["configurable"]["thread_id"]}, "recursion_limit": 200}  # same id: Stop works
    _forward(SCOUT, {"scan_id": scan_id, "queries": s["queries"], "days": s["days"], "max_jobs": s["max_jobs"],
                     "include_seen": s.get("include_seen", False)}, cfg)
    scan = scout.load_scan(scan_id) or {"jobs": []}
    cands = [{"id": j["id"], "title": j["reading"]["title"], "company": j["reading"]["company"],
              "location": j["reading"].get("location"), "verdict": j["assessment"]["verdict"],
              "score": j["assessment"]["score"], "url": j["url"], "reasons": j["assessment"]["reasons"][:3],
              "concerns": j["assessment"]["concerns"][:3], "shot": j.get("shot")} for j in scan["jobs"]]
    return Command(goto="pick", update={"scan_id": scan_id, "candidates": cands, "results": {}})


def pick(state: PipelineState) -> Command:
    if not state["candidates"]:
        emit("phase", "No new jobs to work on this time.", phase="done", level="warn")
        return Command(goto="finish")
    s = state["settings"]
    used = browser.usage()
    a = _answer(interrupt({"kind": "pick", "jobs": state["candidates"], "scan_id": state["scan_id"],
                           "pages_left": used["cap"] - used["pages"], "pages_per_job": PAGES_PER_OUTREACH if s["outreach"] else 0}))
    if a.get("action") != "pick":
        return Command(goto="finish", update={"stop": True})
    valid = {c["id"] for c in state["candidates"]}
    ids = [i for i in a.get("ids", []) if i in valid]
    emit("picked", f"You picked {len(ids)} job(s).", phase="pick", level="ok")
    return Command(goto="next_job", update={"queue": ids, "position": 0, "total": len(ids)})


def next_job(state: PipelineState, config: RunnableConfig) -> Command:
    if state.get("stop") or _cancelled(config) or not state.get("queue"):
        return Command(goto="finish")
    current, rest = state["queue"][0], state["queue"][1:]
    j = _job(state, current)
    pos = state.get("position", 0) + 1
    emit("job", f"Job {pos} of {state['total']}: {j['reading']['title']} at {j['reading']['company']}", job_id=current,
         n=pos, total=state["total"])
    goto = "tailor_prepare" if state["settings"]["tailor"] else ("outreach_step" if state["settings"]["outreach"] else "next_job")
    return Command(goto=goto, update={"current": current, "queue": rest, "position": pos})


def tailor_prepare(state: PipelineState) -> Command:
    j = _job(state, state["current"])
    emit("phase", f"Step 3 of 4 · Tailoring your resume for {j['reading']['company']}", phase="tailor")
    thread = f"{state['run_id']}-{j['id']}-tailor"
    cfg = {"configurable": {"thread_id": thread}, "recursion_limit": 100}
    try:
        pending = _forward(TAILOR, {"jd_text": j["description"] or j["reading"]["summary"], "company": j["reading"]["company"],
                                    "role": j["reading"]["title"], "url": j["url"]}, cfg, j["id"])
    except Exception as exc:
        return _record(state, "tailor_error", str(exc)[:300], goto="outreach_step" if state["settings"]["outreach"] else "next_job")
    if not pending:
        return _record(state, "tailor_error", "tailoring stopped without a review", goto="next_job")
    return Command(goto="tailor_review", update={"tailor_thread": thread, "review": pending["data"]})


def tailor_review(state: PipelineState) -> Command:
    j = _job(state, state["current"])
    a = _answer(interrupt({"kind": "review_resume", "job_id": j["id"], "n": state["position"], "total": state["total"],
                           "data": state["review"]}))
    act = a.get("action")
    value = {"approve": "y", "feedback": a.get("text") or "", "skip": "n", "stop": "n"}.get(act, "n")
    if act == "feedback" and not value.strip():
        value = "n"
    cfg = {"configurable": {"thread_id": state["tailor_thread"]}, "recursion_limit": 100}
    try:
        pending = _forward(TAILOR, Command(resume=value), cfg, j["id"])
    except Exception as exc:
        return _record(state, "tailor_error", str(exc)[:300], goto="next_job")
    if pending:  # feedback -> re-planned -> asks again
        return Command(goto="tailor_review", update={"review": pending["data"]})
    out = TAILOR.get_state(cfg).values
    stop = act == "stop"
    if out.get("outcome") == "saved":
        upd = _merge(state, {"resume": Path(out["out_dir"]).name, "files": out.get("saved_files", []),
                             "score": [state["review"]["score_before"], state["review"]["score_after"]]})
        goto = "outreach_step" if state["settings"]["outreach"] and not stop else "next_job"
        return Command(goto=goto, update={**upd, "stop": stop, "review": None})
    upd = _merge(state, {"resume": None, "skipped": True})
    return Command(goto="next_job", update={**upd, "stop": stop, "review": None})


def outreach_step(state: PipelineState, config: RunnableConfig) -> Command:
    if _cancelled(config):
        return Command(goto="finish")
    j = _job(state, state["current"])
    emit("phase", f"Step 4 of 4 · Finding people at {j['reading']['company']}", phase="outreach")
    oid = outreach.new_id(j["reading"]["company"])
    cfg = {"configurable": {"thread_id": f"{state['run_id']}-{j['id']}-outreach"}, "recursion_limit": 60}
    try:
        _forward(OUTREACH, {"oid": oid, "job": {"company": j["reading"]["company"], "role": j["reading"]["title"],
                                                "job_id": j["id"], "url": j["url"], "description": (j["description"] or "")[:6000]}},
                 cfg, j["id"])
    except browser.NotSignedIn as exc:
        return _record(state, "outreach_error", str(exc), goto="finish")
    except Exception as exc:
        return _record(state, "outreach_error", str(exc)[:300], goto="next_job")
    rec = outreach.load(oid)
    return Command(goto="next_job", update=_merge(state, {"outreach": oid, "contacts": len(rec["contacts"]) if rec else 0}))


def finish(state: PipelineState) -> Command:
    cands = {c["id"]: c for c in state.get("candidates", [])}
    rows = []
    for jid, r in state.get("results", {}).items():
        c = cands.get(jid, {})
        rows.append({"id": jid, "title": c.get("title"), "company": c.get("company"), "url": c.get("url"),
                     "verdict": c.get("verdict"), **r})
    summary = {"id": state["run_id"], "created": datetime.now().isoformat(timespec="seconds"), "scan_id": state.get("scan_id"),
               "settings": state["settings"], "jobs_judged": len(cands), "jobs": rows,
               "stopped": bool(state.get("stop"))}
    d = runs_dir() / state["run_id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    resumes = sum(1 for r in rows if r.get("resume"))
    people = sum(r.get("contacts", 0) for r in rows)
    emit("finished", f"Done: {len(cands)} jobs judged, {resumes} resume(s) saved, {people} people with drafted messages.",
         phase="done", level="ok")
    return Command(goto=END, update={})


def _merge(state: PipelineState, data: dict) -> dict:
    results = dict(state.get("results", {}))
    results[state["current"]] = {**results.get(state["current"], {}), **data}
    return {"results": results}


def _record(state: PipelineState, key: str, msg: str, goto: str) -> Command:
    emit(key, msg, level="warn", job_id=state.get("current"))
    return Command(goto=goto, update=_merge(state, {key: msg}))


def build_graph():
    g = StateGraph(PipelineState)
    for name, fn in [("scout_step", scout_step), ("pick", pick), ("next_job", next_job), ("tailor_prepare", tailor_prepare),
                     ("tailor_review", tailor_review), ("outreach_step", outreach_step), ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "scout_step")
    return g.compile(checkpointer=InMemorySaver())


def draft_pdf(state: dict) -> str | None:
    """The PDF preview of the resume currently waiting for review."""
    thread = state.get("tailor_thread")
    if not thread:
        return None
    return TAILOR.get_state({"configurable": {"thread_id": thread}}).values.get("draft_pdf")


# ---------- persistence ----------

def runs_dir() -> Path:
    return settings.DATA / "runs"


def load_run(run_id: str) -> dict | None:
    import re
    if not re.fullmatch(r"[\w-]+", run_id):
        return None
    try:
        return json.loads((runs_dir() / run_id / "run.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def list_runs() -> list[dict]:
    out = []
    if runs_dir().exists():
        for d in sorted((p for p in runs_dir().iterdir() if p.is_dir()), reverse=True):
            r = load_run(d.name)
            if r:
                out.append({"id": r["id"], "created": r["created"], "judged": r["jobs_judged"],
                            "resumes": sum(1 for j in r["jobs"] if j.get("resume")),
                            "people": sum(j.get("contacts", 0) for j in r["jobs"])})
    return out


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
