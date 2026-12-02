"""Tailor the base resume to one job description, truthfully, with your approval.

Graph:
    parse_jd -> plan (Gemini) -> check (code: truthfulness + page count + score) --errors--> plan  (max 3 tries)
                                      |
                                      v
                                 review (interrupt) --feedback--> plan
                                      | y
                                      v
                                    save -> applications/<Company>__<Role>/  (resume .docx + .pdf, jd.md)

Usage:
    uv run python -m jobagent.server            # web app (recommended)
    uv run python -m jobagent.tailor --jd path\\to\\jd.txt [--company X] [--role Y] [--url URL]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import uuid
from datetime import date
from pathlib import Path
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import config
from .config import get_llm
from .kb import Experience, KnowledgeBase
from .match import JDInfo, MatchReport, analyze, in_text, parse_jd, rescore
from .progress import emit, run_cli
from .resume_doc import (EditPlan, ResumeEdit, apply_edits, classify, full_text, outline_for_llm,
                         scratch_copy, word_pages_and_pdf)
from .verify import Verifier

MAX_ATTEMPTS = 3
TRACKER_FIELDS = ["date_found", "company", "role", "location", "job_url", "match_before", "match_after",
                  "status", "folder", "notes"]

PLAN_PROMPT = """You tailor an existing resume to one job description to raise its ATS keyword coverage,
WITHOUT inventing anything. The knowledge base (KB) is the only source of truth.

Allowed edits (paragraph indexes refer to the RESUME list; LOCKED paragraphs cannot be replaced):
- replace_text on a headline, bullet or skill_line (for skill_line give only the comma-separated values)
- insert_bullet_after a bullet or a job/project header
- delete a bullet (to make room - the resume must stay within {max_pages} pages)
- add_experience: insert a job from the KB that is missing from the resume (target = last bullet of the block
  it should follow; keep reverse-chronological order). Title must match the KB exactly.

Hard rules:
1. Every bullet you write or rewrite must cite the KB achievement ids it is based on, and say only what those
   achievements say. No new numbers, no new tools, no bigger scope ("led", "architected", "scaled") than the KB.
2. Terms with KB status 'none' must NOT be added anywhere. Terms with 'not_used' must be removed where present.
3. Skills whose KB status is 'note' (no achievement) may appear in skill lines only, never as a claim in a bullet.
4. Prefer the JD's exact wording when it is truthful (e.g. write 'computer vision' if the JD says so and the work
   was object detection). Put the most JD-relevant skills first in each skill line.
5. Hidden experience (on_resume: false in the KB) that matches the JD is the most valuable thing to surface.
6. Leave bullets that are irrelevant to the JD unchanged unless deleting them to make room. Never touch name,
   contact, education, section headers, job/project headers.
7. Natural resume style: action verb first, concise, max ~2 lines (under 240 characters), no keyword stuffing.
8. Typically 4-12 edits. Quality over quantity.
9. Never mention promotions or title changes anywhere on the resume (the candidate's explicit preference).
"""


class TailorState(TypedDict, total=False):
    jd_text: str
    company: str | None
    role: str | None
    url: str | None
    jd: dict
    report_before: dict
    report_after: dict
    base_pages: int | None
    pages: int | None
    plan_note: str | None
    edits: list[dict]
    errors: list[str]
    feedback: str | None
    attempts: int
    draft: str
    draft_pdf: str | None
    out_dir: str
    saved_files: list[str]
    outcome: str


def _kb() -> KnowledgeBase:
    return KnowledgeBase.load(config.KB_DIR)


# ---------- nodes ----------

def parse(state: TailorState) -> Command:
    kb = _kb()
    emit("parse", "Reading the job description...")
    jd = parse_jd(state["jd_text"], kb)
    if state.get("company"):
        jd.company = state["company"]
    if state.get("role"):
        jd.role = state["role"]
    report = analyze(jd, kb, full_text(config.BASE_RESUME))
    emit("parse_done", f"{jd.role} @ {jd.company}: {len(report.terms)} skills/keywords found, current match "
         f"{report.score}%", company=jd.company, role=jd.role, score=report.score)
    base_pages = word_pages_and_pdf(config.BASE_RESUME)
    return Command(goto="plan", update={"jd": jd.model_dump(), "report_before": report.model_dump(),
                                        "base_pages": base_pages, "attempts": 0, "feedback": None, "errors": []})


def plan(state: TailorState) -> Command:
    kb = _kb()
    paras = classify(config.BASE_RESUME)
    report = MatchReport.model_validate(state["report_before"])
    jd = JDInfo.model_validate(state["jd"])
    prompt = [
        f"JOB: {jd.role} @ {jd.company}\n{json.dumps(jd.model_dump(exclude={'red_flags'}), indent=1)}",
        f"JD TERMS vs RESUME and KB (status: evidence = backed by achievements; note = only a note; "
        f"not_used = user never used it; none = no record):\n{report.table()}",
        f"RESUME (index, kind, section, text):\n{outline_for_llm(paras)}",
        f"KNOWLEDGE BASE:\n{kb.full_context()}",
    ]
    if state.get("errors"):
        prompt.append("Your previous plan was rejected by the fact checker. Fix these problems:\n- "
                      + "\n- ".join(state["errors"]))
    if state.get("feedback"):
        prompt.append(f"The candidate reviewed your previous plan and says: {state['feedback']}")
    if state.get("edits") and (state.get("errors") or state.get("feedback")):
        prompt.append(f"Previous plan:\n{json.dumps(state['edits'], indent=1)}")
    llm = get_llm(timeout=240).with_structured_output(EditPlan).with_fallbacks(
        [get_llm(fast=True, timeout=90).with_structured_output(EditPlan)]
    )
    attempt = state.get("attempts", 0) + 1
    emit("plan", f"Gemini is planning edits (attempt {attempt} of {MAX_ATTEMPTS}). This can take 1-2 minutes...",
         attempt=attempt)
    result: EditPlan = llm.invoke([SystemMessage(PLAN_PROMPT.format(max_pages=state.get("base_pages") or 2)),
                                   HumanMessage("\n\n".join(prompt))])
    if result is None:
        raise RuntimeError("Gemini returned no edit plan. Try again.")
    emit("plan_done", f"Gemini proposed {len(result.edits)} edits.", count=len(result.edits))
    return Command(goto="check", update={"edits": [e.model_dump() for e in result.edits],
                                         "plan_note": result.headline_note, "attempts": attempt})


def check(state: TailorState) -> Command:
    kb = _kb()
    paras = classify(config.BASE_RESUME)
    report = MatchReport.model_validate(state["report_before"])
    edits = [ResumeEdit.model_validate(e) for e in state["edits"]]
    emit("check", "Fact-checking every edit against your knowledge base...")
    valid, errors = Verifier(kb, paras, report).check(edits)
    for err in errors:
        emit("check_reject", err, level="warn")

    emit("render", "Building the draft resume and counting pages in Word...")
    draft = scratch_copy(config.BASE_RESUME)
    apply_edits(config.BASE_RESUME, draft, valid, paras)
    pdf = draft.with_suffix(".pdf")
    pages = word_pages_and_pdf(draft, pdf)
    if pages and state.get("base_pages") and pages > state["base_pages"]:
        errors.append(f"resume grew to {pages} pages (limit {state['base_pages']}): shorten or delete less "
                      "relevant bullets")
        emit("check_reject", errors[-1], level="warn")
    after = rescore(report, kb, full_text(draft))
    emit("check_done", f"{len(valid)} of {len(edits)} edits passed. Match {report.score}% -> {after.score}%"
         + (f", {pages} pages" if pages else ""), passed=len(valid), total=len(edits), score=after.score)

    if errors and state["attempts"] < MAX_ATTEMPTS:
        emit("retry", "Sending the rejected edits back to Gemini to fix.", level="warn")
        return Command(goto="plan", update={"errors": errors})
    return Command(goto="review", update={"edits": [e.model_dump() for e in valid], "errors": errors,
                                          "pages": pages, "draft": str(draft),
                                          "draft_pdf": str(pdf) if pdf.exists() else None,
                                          "report_after": after.model_dump()})


def review(state: TailorState) -> Command:
    emit("review", "Ready for your review.")
    decision = str(interrupt({"kind": "review", "data": review_data(state)})).strip()
    if decision.lower() in {"y", "yes"}:
        return Command(goto="save")
    if decision.lower() in {"n", "no", "quit", "q"}:
        emit("discarded", "Discarded. Nothing was saved.")
        return Command(goto=END, update={"outcome": "discarded"})
    emit("feedback", f"Re-planning with your feedback: {decision}")
    return Command(goto="plan", update={"feedback": decision, "errors": [], "attempts": 0})


def save(state: TailorState) -> Command:
    kb = _kb()
    jd = JDInfo.model_validate(state["jd"])
    emit("save", "Saving the resume...")
    out = _unique_dir(config.APPLICATIONS_DIR / _safe(f"{jd.company}__{jd.role}"))
    out.mkdir(parents=True)
    name = kb.profile.name.replace(" ", "_")
    docx_path = out / f"{name}_Resume.docx"
    apply_edits(config.BASE_RESUME, docx_path, [ResumeEdit.model_validate(e) for e in state["edits"]],
                classify(config.BASE_RESUME))
    pdf_path = out / f"{name}_Resume.pdf"
    word_pages_and_pdf(docx_path, pdf_path)
    (out / "jd.md").write_text(render_jd(state), encoding="utf-8")
    _append_tracker(jd, state, out)
    files = sorted(p.name for p in out.iterdir())
    emit("saved", f"Saved to applications/{out.name}", folder=out.name, files=files)
    return Command(goto=END, update={"out_dir": str(out), "saved_files": files, "outcome": "saved"})


def build_graph():
    g = StateGraph(TailorState)
    for name, fn in [("parse", parse), ("plan", plan), ("check", check), ("review", review), ("save", save)]:
        g.add_node(name, fn)
    g.add_edge(START, "parse")
    return g.compile(checkpointer=InMemorySaver())


# ---------- review data (shared by web UI and CLI) ----------

def review_data(state: TailorState) -> dict:
    kb = _kb()
    paras = {p.index: p for p in classify(config.BASE_RESUME)}
    facts = {}
    for parent, ach in kb.all_achievements():
        label = parent.company if isinstance(parent, Experience) else parent.name
        facts[ach.id] = {"id": ach.id, "text": ach.text, "metrics": ach.metrics, "source": label}
    jd = JDInfo.model_validate(state["jd"])
    before = MatchReport.model_validate(state["report_before"])
    after = MatchReport.model_validate(state["report_after"])

    def cites(ids):
        return [facts.get(i, {"id": i, "text": "(unknown id)", "source": ""}) for i in ids]

    edits = []
    for raw in state["edits"]:
        e = ResumeEdit.model_validate(raw)
        p = paras.get(e.target)
        edits.append({
            "op": e.op, "target": e.target, "kind": p.kind if p else "", "section": p.section if p else "",
            "reason": e.reason, "old": p.text.strip() if p and e.op in ("replace_text", "delete") else "",
            "new": e.text if e.op != "delete" else "", "cited": cites(e.cited_ids),
            "title": e.title, "company_location": e.company_location, "dates": e.dates,
            "bullets": [{"text": b.text, "cited": cites(b.cited_ids or e.cited_ids)} for b in e.bullets],
        })
    terms = [{"term": a.term, "kind": a.kind, "kb_status": a.kb_status, "before": b.in_resume, "after": a.in_resume}
             for b, a in zip(before.terms, after.terms)]
    return {
        "company": jd.company, "role": jd.role, "location": jd.location, "work_mode": jd.work_mode,
        "years_required": jd.years_required, "years_mine": kb.profile.preferences.years_of_experience,
        "url": state.get("url"), "score_before": before.score, "score_after": after.score,
        "pages": state.get("pages"), "base_pages": state.get("base_pages"), "plan_note": state.get("plan_note"),
        "edits": edits, "terms": terms,
        "gaps": [t["term"] for t in terms if not t["after"] and t["kind"] != "keyword"
                 and t["kb_status"] in ("none", "not_used")],
        "unbacked": _unbacked_claims(state), "red_flags": jd.red_flags, "dropped": state.get("errors") or [],
        "has_pdf": bool(state.get("draft_pdf")),
    }


def render_text(d: dict) -> str:
    lines = [f"# {d['role']} @ {d['company']}", f"Keyword match: {d['score_before']}% -> {d['score_after']}%"
             + (f" | pages: {d['pages']}" if d["pages"] else ""), ""]
    for n, e in enumerate(d["edits"], 1):
        lines.append(f"{n}. {e['op']} [{e['target']}] - {e['reason']}")
        if e["op"] == "add_experience":
            lines.append(f"   + {e['title']} - {e['company_location']} ({e['dates']})")
            lines += [f"     + {b['text']}" for b in e["bullets"]]
            continue
        if e["old"]:
            lines.append(f"   - {e['old']}")
        if e["new"]:
            lines.append(f"   + {e['new']}")
    for title, items in [("Gaps (not added)", d["gaps"]), ("No evidence in KB", d["unbacked"]),
                         ("Red flags", d["red_flags"]), ("Dropped by fact checker", d["dropped"])]:
        if items:
            lines += ["", title + ":"] + [f"- {i}" for i in items]
    return "\n".join(lines)


def _unbacked_claims(state: TailorState) -> list[str]:
    text = full_text(Path(state["draft"])) if state.get("draft") else full_text(config.BASE_RESUME)
    return unbacked_in_text(_kb(), text)


def unbacked_in_text(kb: KnowledgeBase, text: str) -> list[str]:
    """Skills that appear in `text` but are marked NOT USED, or have neither an achievement nor a note."""
    out = []
    for s in kb.skills:
        if not in_text({s.name, *s.aliases}, text):
            continue
        if s.note and "NOT USED" in s.note.upper():
            out.append(f"{s.name} (you marked it NOT USED)")
        elif not s.note and not kb.evidence_for(s.name):
            out.append(s.name)
    return out


def render_jd(state: TailorState) -> str:
    jd = JDInfo.model_validate(state["jd"])
    return (f"# {jd.role} @ {jd.company}\n\nURL: {state.get('url') or '-'}\nSaved: {date.today()}\n"
            f"Location: {jd.location or '-'} | Mode: {jd.work_mode or '-'} | Experience: {jd.years_required or '-'}\n\n"
            f"## Parsed\n```json\n{json.dumps(jd.model_dump(), indent=2)}\n```\n\n## Original text\n\n{state['jd_text']}\n")


def _safe(s: str) -> str:
    out = "__".join(re.sub(r"[^\w]+", "_", part).strip("_") for part in s.split("__"))[:80]
    return out.strip("_") or "Job"


def _unique_dir(path: Path) -> Path:
    candidate, n = path, 2
    while candidate.exists():
        candidate, n = path.with_name(f"{path.name}_{n}"), n + 1
    return candidate


def _append_tracker(jd: JDInfo, state: TailorState, out: Path) -> None:
    path = config.TRACKER_CSV
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(TRACKER_FIELDS)
        w.writerow([date.today(), jd.company, jd.role, jd.location or "", state.get("url") or "",
                    state["report_before"]["score"], state["report_after"]["score"], "resume_ready",
                    out.name, "; ".join(jd.red_flags)])


# ---------- CLI ----------

def read_pasted_jd() -> str:
    print("Paste the job description, then type END on its own line and press Enter:")
    lines = []
    for line in sys.stdin:
        if line.strip() == "END":
            break
        lines.append(line.rstrip("\n"))
    return "\n".join(lines).strip()


def main() -> None:
    ap = argparse.ArgumentParser(description="Tailor the resume to a job description")
    ap.add_argument("--jd", type=Path, help="text file with the job description")
    ap.add_argument("--company")
    ap.add_argument("--role")
    ap.add_argument("--url")
    args = ap.parse_args()
    jd_text = args.jd.read_text(encoding="utf-8") if args.jd else read_pasted_jd()
    if len(jd_text) < 200:
        raise SystemExit("That job description looks too short. Paste the full text.")

    def ask(payload):
        print("\n" + render_text(payload["data"]) + "\n")
        return input("Save this resume? [y = save / n = discard / or type what to change]: ")

    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 100}
    final = run_cli(build_graph(), {"jd_text": jd_text, "company": args.company, "role": args.role,
                                    "url": args.url}, cfg, ask)
    if final.get("out_dir"):
        print(f"Saved to {final['out_dir']}")


if __name__ == "__main__":
    main()
