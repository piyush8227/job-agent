"""Outreach: find the right people for a job and draft human, truthful messages. You send them yourself.

Graph:
    gather   read the job page (hiring team, alumni hint) + 1-2 people searches (company + your field / your school)
    extract  Gemini lists the people on those pages who work at the company (facts as shown)
    rank     code: hiring team > alumni > people in your field > recruiters; 2nd-degree / mutuals help
    draft    Gemini writes a connection note + follow-up per person from KB facts only
    check    code: length limits, cliches, unbacked skills, invented numbers -> one rewrite round
    save     outreach/<id>.json

The agent never clicks Connect or Message (the click guard refuses them). You copy, personalise and send.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict
from urllib.parse import urlencode

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import browser
from . import config as settings
from .audit import check_claims
from .config import get_llm
from .kb import KnowledgeBase, norm
from .progress import emit

NOTE_LIMIT = 200   # LinkedIn connection-note limit for free accounts (premium allows more)
MESSAGE_LIMIT = 700
MAX_CONTACTS = 6
STATUSES = ["to_send", "sent", "accepted", "replied", "no_reply", "skip"]
CLICHES = ["i hope this finds you well", "i hope this message finds you", "dear sir", "dear madam", "to whom it may concern",
           "i came across your profile", "i am writing to", "kindly", "do the needful", "esteemed", "passionate about",
           "i would be grateful if", "please find attached", "rockstar", "ninja", "guru"]


# ---------- what Gemini reads off the pages ----------

class Person(BaseModel):
    name: str
    headline: str | None = None
    location: str | None = None
    degree: str | None = Field(None, description="'1st', '2nd' or '3rd+' as shown")
    current: str | None = Field(None, description="'Current: ...' line if shown")
    mutual: str | None = Field(None, description="mutual-connection line if shown")
    source: Literal["hiring_team", "search"] = "search"
    works_at_company: bool = Field(description="True only if they currently work at the target company")


class PeopleList(BaseModel):
    people: list[Person]


EXTRACT_PROMPT = """From these LinkedIn pages, list the people shown (search results and any 'Meet the hiring team' /
'Job poster' entries). Copy facts exactly as shown. works_at_company = true only if their headline or 'Current:' line
says they work at {company} now. Mark people under 'Meet the hiring team' or 'Job poster' as source='hiring_team'.
Skip the candidate themself ({me}), ads and 'People also viewed'. Never invent anyone."""


class Draft(BaseModel):
    contact_index: int
    angle: str = Field(description="the shared ground or reason used, in a few words")
    ask: Literal["referral", "chat", "heads_up", "advice"]
    connection_note: str = Field(description=f"under {NOTE_LIMIT} characters")
    message: str = Field(description=f"follow-up after they accept, under {MESSAGE_LIMIT} characters")


class Drafts(BaseModel):
    drafts: list[Draft]


DRAFT_PROMPT = """You write LinkedIn outreach for a job seeker. It must sound like a thoughtful real person, not a template.
Rules:
- Only facts from the candidate's facts below. Never invent achievements, numbers, tools, or a relationship.
- Each fact line stands alone: never merge details (numbers, features, tools) from different lines into one claim.
- Connection note: under {note_limit} characters. Greet by first name, one specific reason you're reaching out
  (shared school, same field, their team's work, the role), no ask for a referral yet, no links.
- Message (sent after they accept): under {msg_limit} characters, 3-5 short sentences: why them, one concrete proof
  point from the facts (with a real number if there is one), one small clear ask, an easy out ("no worries if not").
  Include the job link once if given.
- Ask by role: hiring team / hiring manager -> ask to be considered or for a 10-minute chat about the role;
  recruiter -> share fit for the role and ask about next steps; engineer at the company -> ask about the team and
  whether they'd be comfortable referring you; alumni -> open with the shared school, then the same.
- No cliches ('I hope this finds you well', 'I came across your profile', 'passionate', 'kindly', 'Dear Sir').
  No flattery. Don't pretend to know their work beyond their headline. Plain, warm, specific. Indian English is fine.
- Never claim skills the facts don't support.
Candidate: {name}. Target role: {role} at {company}."""


# ---------- ranking (deterministic, unit-tested) ----------

DECISION = re.compile(r"\b(head|lead|leading|manager|director|vp|founder|co-founder|cto|ceo|principal|staff)\b", re.I)
RECRUITER = re.compile(r"\b(recruit\w*|talent|hr\b|human resources|hiring|people partner|ta\b)", re.I)
FIELD = re.compile(r"\b(ml|machine learning|ai|artificial intelligence|data|nlp|computer vision|cv|deep learning|"
                   r"llm|genai|research|r&d|scientist|engineer\w*|developer)(?!\w)", re.I)


def classify_person(p: dict, schools: list[str]) -> dict:
    head = f"{p.get('headline') or ''} {p.get('current') or ''}"
    # only when their own headline / current line names your school: a keyword search can match anyone
    alumni = any(s and s.lower() in head.lower() for s in schools)
    if p.get("source") == "hiring_team":
        kind = "hiring_team"
    elif RECRUITER.search(head):
        kind = "recruiter"
    elif DECISION.search(head) and FIELD.search(head):
        kind = "hiring_manager"
    elif FIELD.search(head):
        kind = "peer"
    else:
        kind = "other"
    score = {"hiring_team": 60, "hiring_manager": 35, "recruiter": 30, "peer": 25, "other": 0}[kind]
    score += 25 if alumni else 0
    deg = (p.get("degree") or "").lower()
    score += 15 if deg.startswith("1") else 8 if deg.startswith("2") else 0
    score += 5 if p.get("mutual") else 0
    why = {"hiring_team": "Listed on the job post's hiring team", "hiring_manager": "Leads a relevant team",
           "recruiter": "Recruits for the company", "peer": "Works in your field there", "other": "Works there"}[kind]
    if alumni:
        why += "; went to your school"
    if p.get("mutual"):
        why += "; you have mutual connections"
    return {**p, "kind": kind, "alumni": alumni, "rank": score, "why": why}


def pick_contacts(people: list[dict], schools: list[str], limit: int = MAX_CONTACTS) -> list[dict]:
    seen, out = set(), []
    for p in sorted((classify_person(p, schools) for p in people), key=lambda x: -x["rank"]):
        key = norm(p["name"])
        if key in seen or p["kind"] == "other" and len(out) >= 3:
            continue
        seen.add(key)
        out.append(p)
    return out[:limit]


def check_draft(d: dict, kb: KnowledgeBase, facts_text: str, name: str = "") -> list[str]:
    errs = []
    facts_text = facts_text.replace(",", "")  # "20,000" in the facts == "20000" in a message
    note, msg = d.get("connection_note", ""), d.get("message", "")
    if len(note) > NOTE_LIMIT:
        errs.append(f"connection note is {len(note)} characters (limit {NOTE_LIMIT})")
    if len(msg) > MESSAGE_LIMIT:
        errs.append(f"message is {len(msg)} characters (limit {MESSAGE_LIMIT})")
    for text, label in ((note, "note"), (msg, "message")):
        low = text.lower()
        for part in (name or "").lower().split():  # a name like 'Guruprasad' must not trip the 'guru' cliche
            low = low.replace(part, " ")
        errs += [f"{label} uses the cliche '{c}'" for c in CLICHES if re.search(r"\b" + re.escape(c) + r"\b", low)]
        errs += [f"{label} {w}" for w in check_claims(text, kb)]
        nums = set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"https?://\S+", "", text).replace(",", "")))
        bad = [n for n in nums if n not in facts_text and n not in ("10", "15", "20", "30")]  # minutes in an ask
        if bad:
            errs.append(f"{label} has numbers not in your facts: {', '.join(sorted(bad))}")
    return errs


# ---------- persistence ----------

def outreach_dir() -> Path:
    return settings.DATA / "outreach"


def load(oid: str) -> dict | None:
    if not re.fullmatch(r"[\w-]+", oid):
        return None
    try:
        return json.loads((outreach_dir() / oid / "outreach.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def save_record(rec: dict) -> None:
    d = outreach_dir() / rec["id"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "outreach.tmp"
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "outreach.json")


def list_all() -> list[dict]:
    out = []
    if outreach_dir().exists():
        for d in sorted((p for p in outreach_dir().iterdir() if p.is_dir()), reverse=True):
            r = load(d.name)
            if r:
                out.append({"id": r["id"], "company": r["job"]["company"], "role": r["job"]["role"], "mode": r.get("mode", "job"),
                            "people": [c["name"] for c in r["contacts"]],
                            "contacts": len(r["contacts"]), "sent": sum(c["status"] != "to_send" for c in r["contacts"])})
    return out


# ---------- candidate facts for drafting ----------

def candidate_facts(kb: KnowledgeBase, job: dict) -> str:
    """A compact, true summary: current role, strongest achievements (with metrics), schools."""
    lines = [f"Name: {kb.profile.name}", f"Experience: {kb.profile.preferences.years_of_experience or ''}"]
    for e in kb.experience:
        hist = " -> ".join(f"{s.title} ({s.start} to {s.end})" for s in e.title_history) or f"{e.title} ({e.start} to {e.end})"
        lines.append(f"Role: {hist} at {e.company}")
    want = " ".join([job.get("role", ""), job.get("description", "")[:3000]]).lower()
    achs = []
    for parent, a in kb.all_achievements():
        if not a.ok_for_resume or not parent.ok_for_resume:
            continue
        rel = sum(1 for s in a.skills if s.lower() in want) + (2 if a.metrics else 0)
        src = f"at {parent.company}" if hasattr(parent, "company") else             f"project '{parent.name.split(' - ')[0]}'" + (f", {parent.status}" if parent.status else "")
        achs.append((rel, f"- ({src}) {a.text}" + (f" [{a.metrics}]" if a.metrics else "")))
    lines += [t for _, t in sorted(achs, key=lambda x: -x[0])[:8]]
    lines += [f"Education: {e.degree}, {e.institution}" for e in kb.education]
    return "\n".join(lines)


def school_names(kb: KnowledgeBase) -> list[str]:
    out = []
    for e in kb.education:
        out.append(e.institution)
        short = re.sub(r"\b(college|university|institute|of|engineering|and|technology)\b", "", e.institution, flags=re.I)
        if len(short.split()) >= 1 and short.strip() != e.institution:
            out.append(" ".join(short.split()))
    return [s for s in dict.fromkeys(out) if len(s) >= 3]


def field_keyword(role: str) -> str:
    r = role.lower()
    for k in ("machine learning", "computer vision", "nlp", "data science", "genai", "ai"):
        if k in r or (k == "machine learning" and re.search(r"\bml\b", r)):
            return k
    return " ".join(role.split()[:3])


# ---------- graph ----------

class OutreachState(TypedDict, total=False):
    oid: str
    job: dict
    pages: list[dict]
    people: list[dict]
    contacts: list[dict]
    errors: list[str]
    attempts: int


def gather(state: OutreachState) -> Command:
    agent = browser.get_agent()
    kb = KnowledgeBase.load(settings.KB_DIR)
    job = state["job"]
    shots = outreach_dir() / state["oid"] / "shots"
    pages = []
    if job.get("job_id"):
        emit("read", f"Opening the {job['role']} job post at {job['company']}...")
        r = agent.read(f"https://www.linkedin.com/jobs/view/{job['job_id']}/", shots / "job.jpg")
        pages.append({"kind": "job", "text": r["text"][:15000], "links": r["links"]})
        emit("read_page", "Read the job post (hiring team, alumni)", shot=f"/api/outreach/{state['oid']}/shots/job.jpg")
    searches = [("field", f"{job['company']} {field_keyword(job['role'])}")]
    schools = [e.institution for e in kb.education][:1]
    searches += [("school", f"{job['company']} {s}") for s in schools]
    for i, (kind, q) in enumerate(searches):
        emit("search", f"Searching people: \"{q}\"")
        url = "https://www.linkedin.com/search/results/people/?" + urlencode({"keywords": q, "origin": "GLOBAL_SEARCH_HEADER"})
        try:
            r = agent.read(url, shots / f"search{i}.jpg")
        except browser.NotSignedIn:
            raise
        except browser.BrowserError as exc:
            emit("search_failed", f"Search failed: {exc}", level="warn")
            continue
        pages.append({"kind": kind, "text": r["text"][:15000], "links": r["links"]})
        emit("read_page", f"Read {len(r['links'])} profile links", shot=f"/api/outreach/{state['oid']}/shots/search{i}.jpg")
    return Command(goto="extract", update={"pages": pages})


def extract(state: OutreachState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    job = state["job"]
    emit("extract", "Gemini is listing the people on those pages...")
    llm = get_llm(fast=True, timeout=60).with_structured_output(PeopleList).with_fallbacks(
        [get_llm(timeout=150).with_structured_output(PeopleList)])
    people: list[dict] = []
    for page in state["pages"]:
        res = llm.invoke([SystemMessage(EXTRACT_PROMPT.format(company=job["company"], me=kb.profile.name)),
                          HumanMessage(page["text"])])
        for p in (res.people if res else []):
            if not p.works_at_company and p.source != "hiring_team":
                continue
            if norm(p.name) == norm(kb.profile.name):
                continue
            url = next((l["href"] for l in page["links"] if l["text"].strip().lower().startswith(p.name.strip().lower())), None)
            people.append({**p.model_dump(), "profile_url": url, "_alumni_search": page["kind"] == "school"})
    contacts = pick_contacts(people, school_names(kb))
    for c in contacts:
        c.pop("_alumni_search", None)
    emit("extract_done", f"Found {len(people)} people at {job['company']}; picked {len(contacts)} to contact",
         level="ok" if contacts else "warn")
    if not contacts:
        return Command(goto="save", update={"contacts": []})
    return Command(goto="draft", update={"contacts": contacts, "attempts": 0, "errors": []})


def _draft(kb: KnowledgeBase, job: dict, contacts: list[dict], errors: list[str] | None = None,
           only: int | None = None, instruction: str | None = None) -> list[dict]:
    facts = candidate_facts(kb, job)
    people = [{"index": i, "name": c["name"], "headline": c.get("headline"), "kind": c["kind"], "alumni": c["alumni"],
               "degree": c.get("degree"), "mutual": bool(c.get("mutual"))} for i, c in enumerate(contacts)
              if only is None or i == only]
    prompt = (f"CANDIDATE FACTS (the only truth):\n{facts}\n\nJOB: {job['role']} at {job['company']}\n"
              f"Job link: {job.get('url') or 'none'}\nJob summary: {job.get('description', '')[:1500]}\n\n"
              f"PEOPLE:\n{json.dumps(people, ensure_ascii=False, indent=1)}")
    if errors:
        prompt += "\n\nYour previous drafts broke these rules, fix them:\n- " + "\n- ".join(errors)
    if instruction:
        prompt += f"\n\nThe candidate asks: {instruction}"
    llm = get_llm(timeout=180).with_structured_output(Drafts).with_fallbacks(
        [get_llm(fast=True, timeout=90).with_structured_output(Drafts)])
    res = llm.invoke([SystemMessage(DRAFT_PROMPT.format(note_limit=NOTE_LIMIT, msg_limit=MESSAGE_LIMIT,
                                                       name=kb.profile.name, role=job["role"], company=job["company"])),
                      HumanMessage(prompt)])
    return [d.model_dump() for d in (res.drafts if res else [])]


def draft(state: OutreachState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    attempt = state.get("attempts", 0) + 1
    emit("draft", f"Gemini is drafting messages for {len(state['contacts'])} people (attempt {attempt})...")
    drafts = _draft(kb, state["job"], state["contacts"], state.get("errors"))
    contacts = [dict(c) for c in state["contacts"]]
    for d in drafts:
        i = d.pop("contact_index")
        if 0 <= i < len(contacts):
            contacts[i]["draft"] = d
    for i, c in enumerate(contacts):  # Gemini sometimes skips people in a batch: ask for each missing one alone
        if not c.get("draft"):
            one = _draft(kb, state["job"], contacts, state.get("errors"), only=i)
            if one:
                one[0].pop("contact_index", None)
                c["draft"] = one[0]
    return Command(goto="check", update={"contacts": contacts, "attempts": attempt})


def check(state: OutreachState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    facts = kb.full_context() + json.dumps(state["job"])
    errors, contacts = [], []
    for i, c in enumerate(state["contacts"]):
        d = c.get("draft")
        problems = ["no draft"] if not d else check_draft(d, kb, facts, c["name"])
        errors += [f"{c['name']} (#{i}): {p}" for p in problems]
        contacts.append({**c, "problems": problems, "status": c.get("status", "to_send")})
    if errors and state["attempts"] < 2:
        for e in errors:
            emit("check_reject", e, level="warn")
        return Command(goto="draft", update={"errors": errors})
    emit("check_done", "Messages checked: length, cliches and facts." + (f" {len(errors)} issues left to review." if errors else ""),
         level="ok" if not errors else "warn")
    return Command(goto="save", update={"contacts": contacts})


def save(state: OutreachState) -> Command:
    rec = {"id": state["oid"], "created": datetime.now().isoformat(timespec="seconds"), "job": state["job"],
           "contacts": [{**c, "status": c.get("status", "to_send")} for c in state.get("contacts", [])]}
    save_record(rec)
    emit("saved", f"Saved {len(rec['contacts'])} contacts with drafts.", level="ok")
    return Command(goto=END, update={})


def build_graph():
    g = StateGraph(OutreachState)
    for name, fn in [("gather", gather), ("extract", extract), ("draft", draft), ("check", check), ("save", save)]:
        g.add_node(name, fn)
    g.add_edge(START, "gather")
    return g.compile(checkpointer=InMemorySaver())


def rewrite_one(oid: str, idx: int, instruction: str) -> dict:
    rec = load(oid)
    if rec is None or not 0 <= idx < len(rec["contacts"]):
        raise KeyError("not found")
    if rec.get("mode") == "person":
        from .person import rewrite
        return rewrite(rec, idx, instruction)
    kb = KnowledgeBase.load(settings.KB_DIR)
    drafts = _draft(kb, rec["job"], rec["contacts"], only=idx, instruction=instruction)
    d = next((x for x in drafts if x.get("contact_index") == idx), drafts[0] if drafts else None)
    if not d:
        raise RuntimeError("Gemini returned no draft. Try again.")
    d.pop("contact_index", None)
    c = rec["contacts"][idx]
    c["draft"] = d
    c["problems"] = check_draft(d, kb, kb.full_context() + json.dumps(rec["job"]), c["name"])
    save_record(rec)
    return c


def new_id(company: str) -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + (re.sub(r"[^\w]+", "-", company).strip("-").lower()[:30] or "job")
