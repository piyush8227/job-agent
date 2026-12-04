"""Job Scout: an agent that browses LinkedIn jobs like you would, and judges each one against your knowledge base.

Graph:
    search (open searches, scroll results, collect cards)
      -> read_next (click a card with the cursor, expand "… more", read the full post, screenshot)
           -> Gemini reads the post (skills, years, company signals, role fit, legitimacy)
           -> code scores it against your knowledge base and preferences
      -> read_next ... (one job per step, so progress streams live and Stop works between jobs)
      -> rank (sort, save results, remember seen jobs)

Scores are deterministic (code), Gemini only extracts facts and gives two judgements (role fit, legitimacy).
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import browser
from . import config as settings  # 'config' is LangGraph's run-config parameter in nodes
from .config import get_llm
from .kb import KnowledgeBase, norm
from .match import JDSkill, kb_status
from .progress import emit

MAX_JOBS = 30
CANCELLED: set[str] = set()
_SEEN_LOCK = threading.Lock()

WEIGHTS = {"skills": 0.45, "experience": 0.20, "role": 0.15, "location": 0.10, "legitimacy": 0.10}
LOCATION_ALIASES = {"bengaluru": ["bengaluru", "bangalore"], "mumbai": ["mumbai", "navi mumbai", "thane"],
                    "pune": ["pune"], "hyderabad": ["hyderabad"], "gurugram": ["gurugram", "gurgaon"]}


# ---------- what Gemini extracts from a job post ----------

class JobReading(BaseModel):
    company: str
    title: str
    location: str | None = None
    work_mode: str | None = Field(None, description="on-site / hybrid / remote")
    employment_type: str | None = Field(None, description="full-time / contract / internship ...")
    posted: str | None = Field(None, description="e.g. '2 days ago'")
    applicants: str | None = Field(None, description="e.g. 'Over 100 applicants'")
    easy_apply: bool = False
    company_industry: str | None = None
    company_size: str | None = Field(None, description="employee count as shown, e.g. '1,001-5,000 employees'")
    years_required: str | None = Field(None, description="as written, e.g. '3+ years'")
    min_years: float | None = Field(None, description="minimum years of experience required as a number, if stated")
    skills: list[JDSkill] = Field(default_factory=list, description="Every concrete skill/tool/technique asked for.")
    keywords: list[str] = Field(default_factory=list)
    role_fit: float = Field(0.5, description="0..1: how well the ROLE (not skills) fits the candidate's target roles "
                                             "and seniority")
    role_fit_reason: str = ""
    legitimacy: Literal["ok", "caution", "suspicious"] = "ok"
    legitimacy_reasons: list[str] = Field(default_factory=list, description="Signals behind the legitimacy call")
    red_flags: list[str] = Field(default_factory=list)
    summary: str = Field("", description="One line: what this job actually is")


READ_PROMPT = """You read a LinkedIn job post (raw page text, including company info) for a job seeker.
Extract facts exactly as written. Then give two judgements:
- role_fit (0..1): does the ROLE and seniority match the candidate's target roles? (Ignore skills here.)
- legitimacy: 'ok' for a real company with a concrete job; 'caution' for vague posts, staffing agencies hiding the
  client, unrealistic requirements, very old reposts, missing company info; 'suspicious' for scam signals
  (pay-to-apply, personal email/WhatsApp contacts, too-good-to-be-true pay, no real company). Give the signals.
Skills: list concrete, nameable skills only (tools, frameworks, languages, techniques), as short canonical names
(e.g. 'PyTorch', 'RAG', 'Fine-tuning', 'LLM agents', 'Computer Vision'). Put domain phrases and responsibilities
(e.g. 'document understanding', 'context synthesis', 'search') in keywords, NOT in skills. At most ~15 skills.
For each skill set kb_skill to the EXACT name from the candidate's known skills when it is the same skill or a clear
equivalent (e.g. 'LLM agents' -> 'Multi-Agent Systems' or 'LangGraph'; 'speech recognition' -> 'Speech-to-Text';
'deep learning frameworks' is NOT a skill), else null. Never map to a different skill just to make a match.

Candidate: target roles {roles}; {years} of experience; locations {locations}.
Candidate's known skills: {skills}"""


# ---------- scoring (deterministic, unit-tested) ----------

def years_of(text: str | None) -> float | None:
    if not text:
        return None
    y = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", text, re.I)
    m = re.search(r"(\d+)\s*months?", text, re.I)
    if not y and not m:
        return None
    return round((float(y.group(1)) if y else 0) + (int(m.group(1)) / 12 if m else 0), 2)


def experience_fit(min_years: float | None, mine: float | None) -> tuple[float, str]:
    if min_years is None or mine is None:
        return 0.8, "Experience requirement not stated"
    if min_years <= mine + 0.25:
        return 1.0, f"Asks {min_years:g}+ years, you have {mine:g}"
    if min_years <= mine + 1.25:
        return 0.6, f"Asks {min_years:g}+ years, you have {mine:g} (slight stretch)"
    return 0.15, f"Asks {min_years:g}+ years, you have {mine:g} (big gap)"


def location_fit(location: str | None, work_mode: str | None, wanted: list[str]) -> tuple[float, str]:
    loc = (location or "").lower()
    mode = (work_mode or "").lower()
    if "remote" in mode or "remote" in loc:
        return (1.0, "Remote") if any("remote" in w.lower() for w in wanted) else (0.8, "Remote (not in your list)")
    for w in wanted:
        key = w.lower().split("(")[0].strip()
        if any(a in loc for a in LOCATION_ALIASES.get(key, [key])) and key:
            return 1.0, f"In {w}"
    return (0.3, f"{location} isn't in your locations") if location else (0.6, "Location not stated")


def skill_coverage(skills: list[JDSkill], kb: KnowledgeBase) -> dict:
    w = {"required": 3, "preferred": 2}
    total = got = 0.0
    matched, noted, missing = [], [], []
    for s in skills:
        status, _ = kb_status(s.name, s.kb_skill, kb)
        total += w[s.importance]
        if status == "evidence":
            got += w[s.importance]
            matched.append(s.name)
        elif status == "note":
            got += 0.6 * w[s.importance]
            noted.append(s.name)
        else:
            missing.append({"name": s.name, "importance": s.importance})
    missing.sort(key=lambda m: m["importance"] != "required")
    return {"score": round(got / total, 3) if total else 0.5, "matched": matched, "noted": noted, "missing": missing}


def assess(r: JobReading, kb: KnowledgeBase) -> dict:
    prefs = kb.profile.preferences
    mine = years_of(prefs.years_of_experience)
    cov = skill_coverage(r.skills, kb)
    exp, exp_why = experience_fit(r.min_years if r.min_years is not None else years_of(r.years_required), mine)
    loc, loc_why = location_fit(r.location, r.work_mode, prefs.locations)
    role = min(1.0, max(0.0, float(r.role_fit)))
    legit = {"ok": 1.0, "caution": 0.5, "suspicious": 0.0}[r.legitimacy]
    parts = {"skills": cov["score"], "experience": exp, "role": role, "location": loc, "legitimacy": legit}
    score = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()), 1)

    blob = " ".join(filter(None, [r.company_industry, r.summary, r.company])).lower()
    avoid = [a for a in prefs.industries_avoid if a and re.search(r"\b" + re.escape(a.lower()) + r"\b", blob)]
    hard = []
    if avoid:
        hard.append(f"Industry you avoid: {', '.join(avoid)}")
    if r.legitimacy == "suspicious":
        hard.append("Looks suspicious")
    if exp <= 0.15:
        hard.append(exp_why)
    skills = cov["score"]
    if hard:
        verdict = "skip"
        score = min(score, 40.0)  # a hard no should never look like a high score
    elif score >= 75 and skills >= 0.7:
        verdict = "strong"
    elif score >= 60 and skills >= 0.5:
        verdict = "good"
    elif score >= 45:
        verdict = "stretch"
    else:
        verdict = "skip"

    reasons = []
    if cov["matched"]:
        reasons.append(f"Your knowledge base backs {len(cov['matched'])} of {len(r.skills)} skills asked")
    reasons += [exp_why, loc_why]
    if r.role_fit_reason:
        reasons.append(r.role_fit_reason)
    concerns = hard + [f"Missing required: {m['name']}" for m in cov["missing"] if m["importance"] == "required"][:5]
    concerns += [f"Legitimacy: {x}" for x in r.legitimacy_reasons] if r.legitimacy != "ok" else []
    concerns += r.red_flags
    return {"score": score, "verdict": verdict, "parts": parts, "coverage": cov, "reasons": reasons,
            "concerns": list(dict.fromkeys(concerns))}


# ---------- persistence ----------

def scans_dir() -> Path:
    return settings.DATA / "scans"


def seen_file() -> Path:
    return settings.DATA / "jobs_seen.json"


def load_seen() -> dict:
    with _SEEN_LOCK:
        try:
            return json.loads(seen_file().read_text(encoding="utf-8"))
        except Exception:
            return {}


def mark_seen(entries: dict) -> None:
    with _SEEN_LOCK:
        try:
            data = json.loads(seen_file().read_text(encoding="utf-8"))
        except Exception:
            data = {}
        data.update(entries)
        tmp = seen_file().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(seen_file())


def tracked_job_ids() -> set[str]:
    import csv
    try:
        with settings.TRACKER_CSV.open(encoding="utf-8", newline="") as f:
            return {m.group(1) for r in csv.DictReader(f) if (m := re.search(r"/jobs/view/(\d+)", r.get("job_url") or ""))}
    except FileNotFoundError:
        return set()


def save_scan(scan_id: str, data: dict) -> None:
    d = scans_dir() / scan_id
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "results.tmp"
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "results.json")


def load_scan(scan_id: str) -> dict | None:
    if not re.fullmatch(r"[\w-]+", scan_id):
        return None
    try:
        return json.loads((scans_dir() / scan_id / "results.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def list_scans() -> list[dict]:
    out = []
    if scans_dir().exists():
        for d in sorted(scans_dir().iterdir(), reverse=True):
            s = load_scan(d.name)
            if s:
                verdicts = [j["assessment"]["verdict"] for j in s.get("jobs", [])]
                out.append({"id": d.name, "started": s.get("started"), "status": s.get("status"),
                            "queries": s.get("queries"), "count": len(verdicts),
                            "strong": verdicts.count("strong"), "good": verdicts.count("good")})
    return out


# ---------- graph ----------

class ScoutState(TypedDict, total=False):
    scan_id: str
    queries: list[dict]
    days: int
    max_jobs: int
    include_seen: bool
    cards: list[dict]
    idx: int
    jobs: list[dict]
    failed: list[dict]
    skipped_seen: int
    stop_reason: str | None


def _cancelled(cfg: RunnableConfig) -> bool:
    return cfg.get("configurable", {}).get("thread_id") in CANCELLED


def _snapshot(state: ScoutState, status: str) -> dict:
    return {"id": state["scan_id"], "started": state["scan_id"][:15], "status": status, "queries": state["queries"],
            "days": state["days"], "jobs": sorted(state.get("jobs", []), key=lambda j: -j["assessment"]["score"]),
            "failed": state.get("failed", []), "skipped_seen": state.get("skipped_seen", 0),
            "stop_reason": state.get("stop_reason")}


WINDOW = {1: "24 hours", 7: "a week", 30: "a month"}


def search(state: ScoutState, config: RunnableConfig) -> Command:
    agent = browser.get_agent()
    seen = set() if state.get("include_seen") else set(load_seen()) | tracked_job_ids()
    want = state["max_jobs"]
    cards: dict[str, dict] = {}
    skipped = 0
    for q in state["queries"]:
        if _cancelled(config) or len(cards) >= want:
            break
        url = browser.search_url(q["keywords"], q.get("location", ""), state["days"])
        emit("search", f"Searching LinkedIn: \"{q['keywords']}\"" + (f" in {q['location']}" if q.get("location") else ""),
             url=url)
        try:
            found = agent.search_jobs(url, want=want + 10)
        except browser.BrowserError as exc:  # Chrome closed, signed out, daily cap: stop cleanly with a clear reason
            emit("error", str(exc), level="warn")
            return Command(goto="rank", update={"cards": [], "idx": 0, "jobs": [], "failed": [], "skipped_seen": skipped,
                                                "stop_reason": str(exc)})
        fresh = old = 0
        for c in found:
            if c["id"] in cards:
                continue
            if not browser.is_recent(c.get("posted"), state["days"]):
                old += 1  # LinkedIn ignored the date filter for this card
                continue
            if c["id"] in seen or c.get("applied"):
                skipped += 1
                continue
            cards[c["id"]] = {**c, "query": q}
            fresh += 1
        emit("search_done", f"Found {len(found)} jobs, {fresh} new" + (f" ({skipped} already seen)" if skipped else "")
             + (f", {old} dropped as older than {WINDOW.get(state['days'], 'the date range')}" if old else ""),
             found=len(found), too_old=old)
    picked = list(cards.values())[:want]
    if not picked:
        emit("empty", "No new jobs found for these searches. Try other keywords or a longer date range.", level="warn")
    return Command(goto="read_next", update={"cards": picked, "idx": 0, "jobs": [], "failed": [], "skipped_seen": skipped})


def read_next(state: ScoutState, config: RunnableConfig) -> Command:
    i, cards = state["idx"], state["cards"]
    if i >= len(cards) or _cancelled(config):
        if _cancelled(config):
            emit("stopped", "Stopped. Ranking what was read so far.", level="warn")
        return Command(goto="rank")
    card = cards[i]
    scan_dir = scans_dir() / state["scan_id"]
    emit("open_job", f"Opening {i + 1}/{len(cards)}: {card['title']} at {card['company']}", job_id=card["id"],
         n=i + 1, total=len(cards))
    try:
        page = browser.get_agent().read_job(card["id"], scan_dir / "shots" / f"{card['id']}.jpg")
    except browser.NotSignedIn as exc:
        emit("error", str(exc), level="warn")
        return Command(goto="rank", update={"stop_reason": str(exc)})
    except browser.BrowserError as exc:
        if "Daily limit" in str(exc) or "not open" in str(exc):
            emit("error", str(exc), level="warn")
            return Command(goto="rank", update={"stop_reason": str(exc)})
        emit("job_failed", f"Couldn't read {card['title']}: {exc}", level="warn")
        return Command(goto="read_next", update={"idx": i + 1, "failed": state["failed"] + [{**card, "error": str(exc)}]})
    shot = f"/api/scans/{state['scan_id']}/shots/{card['id']}.jpg" if (scan_dir / "shots" / f"{card['id']}.jpg").exists() else None
    emit("read_job", f"Read {page['chars']:,} characters ({'clicked the card' if page['via'] == 'click' else 'opened the job page'})",
         job_id=card["id"], shot=shot)

    try:
        reading = read_post(page["text"])
    except Exception as exc:
        emit("job_failed", f"Gemini couldn't read {card['title']}: {str(exc)[:160]}", level="warn")
        return Command(goto="read_next", update={"idx": i + 1, "failed": state["failed"] + [{**card, "error": str(exc)}]})
    kb = KnowledgeBase.load(_kb_dir())
    result = {"id": card["id"], "url": page["url"], "card": card, "reading": reading.model_dump(),
              "assessment": assess(reading, kb), "description": browser.job_description(page["text"])[:20000],
              "shot": shot, "via": page["via"]}
    a = result["assessment"]
    emit("assessed", f"{reading.title} at {reading.company}: {a['verdict'].upper()} ({a['score']:.0f})",
         job_id=card["id"], verdict=a["verdict"], score=a["score"], title=reading.title, company=reading.company,
         level="ok" if a["verdict"] in ("strong", "good") else None)
    new_state = {**state, "jobs": state["jobs"] + [result]}
    save_scan(state["scan_id"], _snapshot(new_state, "running"))  # partial results survive a crash
    return Command(goto="read_next", update={"idx": i + 1, "jobs": new_state["jobs"]})


def _kb_dir() -> Path:
    return settings.KB_DIR


def read_post(text: str) -> JobReading:
    kb = KnowledgeBase.load(_kb_dir())
    prefs = kb.profile.preferences
    system = READ_PROMPT.format(roles=", ".join(prefs.target_roles) or "not set", years=prefs.years_of_experience or "?",
                                locations=", ".join(prefs.locations) or "any",
                                skills=", ".join(s.name for s in kb.skills))
    llm = get_llm(fast=True, timeout=45).with_structured_output(JobReading).with_fallbacks(
        [get_llm(timeout=150).with_structured_output(JobReading)])
    result = llm.invoke([SystemMessage(system), HumanMessage(text[:14000])])
    if result is None:
        raise RuntimeError("empty response")
    return result


def rank(state: ScoutState) -> Command:
    snap = _snapshot(state, "done")
    save_scan(state["scan_id"], snap)
    today = str(date.today())
    mark_seen({j["id"]: {"date": today, "verdict": j["assessment"]["verdict"], "score": j["assessment"]["score"],
                         "title": j["reading"]["title"], "company": j["reading"]["company"]} for j in snap["jobs"]})
    counts = {v: sum(j["assessment"]["verdict"] == v for j in snap["jobs"]) for v in ("strong", "good", "stretch", "skip")}
    emit("ranked", f"Done: {len(snap['jobs'])} jobs judged. {counts['strong']} strong, {counts['good']} good, "
         f"{counts['stretch']} stretch, {counts['skip']} skip.", counts=counts, level="ok")
    return Command(goto=END, update={"stop_reason": state.get("stop_reason")})


def build_graph():
    g = StateGraph(ScoutState)
    g.add_node("search", search)
    g.add_node("read_next", read_next)
    g.add_node("rank", rank)
    g.add_edge(START, "search")
    return g.compile(checkpointer=InMemorySaver())


def new_scan_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
