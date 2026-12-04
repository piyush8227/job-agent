"""Message a person: paste LinkedIn profile links, get outreach drafts built on real common ground.

Graph (one run handles 1-5 profiles):
    read    the agent opens each profile + its full Experience and Education pages (read-only, guarded clicks)
    parse   Gemini turns each person's pages into a structured profile (facts as shown, nothing inferred)
    common  code: shared schools, companies, skills, field and city between them and your knowledge base
    draft   Gemini writes a connection note + follow-up per person, citing the profile facts it used
    check   code: length, cliches, your claims vs the KB, their facts vs their profile, no invented relationship
            -> one rewrite round
    save    outreach/<id>/outreach.json (same record as job outreach, so status tracking and rewrite work)

The agent never clicks Connect, Message or Follow. You copy, adjust and send.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import browser
from . import config as settings
from .audit import LIEducation, LIExperience, check_claims, same_company, skill_mentions, skill_state
from .config import get_llm
from .kb import KnowledgeBase, norm
from .outreach import CLICHES, FIELD, MESSAGE_LIMIT, NOTE_LIMIT, candidate_facts, check_draft, classify_person, \
    outreach_dir, save_record
from .progress import emit

MAX_PEOPLE = 5
DETAIL_PAGES = ["experience", "education"]
PURPOSES = {"referral": "Ask for a referral", "job_inquiry": "Ask about a role or team", "alumni": "Connect as alumni",
            "networking": "Grow my network in my field", "advice": "Ask for career advice"}


def profile_slug(url: str) -> str | None:
    m = re.match(r"^\s*(?:https?://)?(?:[a-z]{2,3}\.|www\.)?linkedin\.com/in/([A-Za-z0-9\-_%.]{2,100})/?(?:[?#].*)?\s*$",
                 url or "", re.I)
    return m.group(1) if m else None


def profile_url(slug: str) -> str:
    return f"https://www.linkedin.com/in/{slug}/"


# ---------- what Gemini reads off the pages ----------

class PersonProfile(BaseModel):
    name: str
    headline: str | None = None
    location: str | None = None
    about: str | None = Field(None, description="verbatim")
    degree: str | None = Field(None, description="connection degree as shown next to the name: '1st', '2nd' or '3rd+'")
    mutual: str | None = Field(None, description="mutual-connection line if shown, e.g. 'Ravi and 3 other mutual connections'")
    experiences: list[LIExperience] = Field(default_factory=list, description="every role, newest first")
    education: list[LIEducation] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


PARSE_PROMPT = """You turn the text of ONE person's LinkedIn profile pages (main page plus the full Experience and
Education pages) into structured data. Copy facts exactly as written: name, headline, location, About, connection
degree and mutual-connection line (if shown), every role (title, company, dates as YYYY-MM or 'present', location,
description), every education entry and the listed skills.
Ignore posts and activity, ads, 'People also viewed', 'People you may know' and anything about other people.
Never add, infer or improve anything. If a field isn't shown, leave it empty."""


class PersonDraft(BaseModel):
    angle: str = Field(description="the shared ground or reason used, in a few words")
    ask: Literal["referral", "chat", "heads_up", "advice", "connect"]
    connection_note: str = Field(description=f"under {NOTE_LIMIT} characters; empty if already a 1st-degree connection")
    message: str = Field(description=f"follow-up after they accept, under {MESSAGE_LIMIT} characters")
    profile_facts: list[str] = Field(default_factory=list,
                                     description="short exact quotes from THEIR profile that the drafts mention")


DRAFT_PROMPT = """You write LinkedIn outreach from a job seeker to one specific person, using their profile.
It must read like a thoughtful real person wrote it for THIS person, not a template.
Rules:
- About the candidate: only facts from CANDIDATE FACTS. Never invent achievements, numbers, tools or titles.
  Each fact line stands alone (its source is in brackets): never merge details from different lines into one claim.
- About the person: only facts from THEIR PROFILE. Pick 1-2 specific, relevant details (a role, a career move, their
  team's domain, a shared school or company from COMMON GROUND) and mention them naturally. List each detail you
  mention, quoted exactly as on their profile, in profile_facts.
- Never invent a relationship: no 'we met', 'as we discussed', 'fellow alum' unless COMMON GROUND lists that school,
  no 'former colleague' unless it lists that company. No flattery ('impressive profile', 'inspiring journey').
- Connection note: under {note_limit} characters, greet by first name, one specific reason, no ask for a referral yet,
  no links. If they are already a 1st-degree connection, leave the connection note empty.
- Message (after they accept): under {msg_limit} characters, 3-5 short sentences: why them (specific), one concrete
  proof point about the candidate (with a real number if there is one), one small clear ask that fits the purpose,
  an easy out ("no worries if not"). Include the job link once if one is given.
- Purpose: {purpose}. Referral -> ask about the team and whether they'd be comfortable referring, never demand.
  Advice / networking -> ask one specific question their background can answer.
- No cliches ('I hope this finds you well', 'I came across your profile', 'passionate', 'kindly', 'Dear Sir').
  Plain, warm, specific. Indian English is fine.
Candidate: {name}."""


# ---------- common ground (deterministic, unit-tested) ----------

STOP = {"of", "and", "the", "&", "for", "in", "at"}


def _acronym(name: str) -> str:
    out = ""
    for w in re.findall(r"[A-Za-z][A-Za-z'’]*", name or ""):
        w = re.sub(r"['’]s$", "", w)
        if w.lower() in STOP:
            continue
        out += w.lower() if w.isupper() and len(w) > 1 else w[0].lower()
    return out


def same_school(a: str, b: str) -> bool:
    """'LCET' == "Lakeview's College of Engineering and Technology"; 'Northfield World Peace University' == 'N-WPU'."""
    na, nb = norm(a or ""), norm(b or "")
    if not na or not nb:
        return False
    if na == nb or (min(len(na), len(nb)) >= 6 and (na in nb or nb in na)):
        return True
    aa, ab = _acronym(a), _acronym(b)
    return (len(aa) >= 4 and aa == nb) or (len(ab) >= 4 and ab == na) or (len(aa) >= 4 and aa == ab)


def _years(text: str | None) -> set[int]:
    return {int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", text or "")}


def profile_text(p: dict) -> str:
    parts = [p.get("headline"), p.get("about"), " ".join(p.get("skills") or [])]
    for e in p.get("experiences") or []:
        parts += [e.get("title"), e.get("company"), e.get("description")]
    for e in p.get("education") or []:
        parts += [e.get("school"), e.get("degree")]
    return "\n".join(x for x in parts if x)


def common_ground(p: dict, kb: KnowledgeBase) -> list[dict]:
    out = []
    for edu in p.get("education") or []:
        for mine in kb.education:
            if same_school(edu.get("school", ""), mine.institution):
                theirs = _years(edu.get("dates"))
                ours = {int(mine.start)} | {int(mine.end)} if str(mine.start).isdigit() and str(mine.end).isdigit() else set()
                overlap = theirs and ours and min(theirs) <= max(ours) and min(ours) <= max(theirs)
                out.append({"type": "school", "text": f"Both studied at {edu['school']}" +
                            (" (overlapping years)" if overlap else ""), "value": edu["school"]})
                break
    seen = set()
    for e in p.get("experiences") or []:
        for mine in kb.experience:
            if mine.ok_for_resume and same_company(e.get("company", ""), mine.company) and mine.company not in seen:
                seen.add(mine.company)
                out.append({"type": "company", "text": f"Both worked at {mine.company}", "value": mine.company})
    shared = sorted(s for s in skill_mentions(profile_text(p), kb) if skill_state(s, kb) == "evidence")
    if shared:
        out.append({"type": "skills", "text": "Shared skills: " + ", ".join(shared[:6]), "value": shared[:6]})
    if FIELD.search(p.get("headline") or ""):
        out.append({"type": "field", "text": "Works in your field", "value": p.get("headline")})
    city = (kb.profile.location or "").split(",")[0].strip()
    if city and city.lower() in (p.get("location") or "").lower():
        out.append({"type": "city", "text": f"Also based in {city}", "value": city})
    if p.get("mutual"):
        out.append({"type": "mutual", "text": p["mutual"], "value": p["mutual"]})
    return out


# ---------- checks on a draft (deterministic, unit-tested) ----------

RELATION_RE = re.compile(r"\b(we met|met you|we spoke|spoke earlier|as we discussed|as discussed|our (last |earlier )?"
                         r"(chat|call|conversation)|we worked|worked together|you (helped|referred|mentored) me|"
                         r"my (friend|colleague|batchmate|classmate))\b", re.I)
ALUMNI_RE = re.compile(r"\b(fellow (alum\w*|student)|alumn\w*|alma mater|same (college|university|school|institute|batch)|"
                       r"batch-?mates?|classmates?)\b", re.I)
COLLEAGUE_RE = re.compile(r"\b(former colleague|ex-colleague|colleagues? (at|from))\b", re.I)
FLATTERY = ["impressive profile", "inspiring journey", "amazing profile", "your impressive", "truly inspiring"]
FIRST_PERSON = re.compile(r"\b(i|i've|i'm|i'd|my|me|we've)\b", re.I)


def _found(quote: str, haystack: str) -> bool:
    q = set(re.findall(r"[a-z0-9]+", quote.lower())) - STOP
    h = set(re.findall(r"[a-z0-9]+", haystack.lower()))
    return not q or len(q & h) / len(q) >= 0.8


def check_person_draft(d: dict, kb: KnowledgeBase, facts: str, person: dict, common: list[dict]) -> list[str]:
    """Rules for a one-person draft: the job-outreach checks, plus nothing about them that isn't on their profile."""
    theirs = profile_text(person) + "\n" + (person.get("location") or "")
    errs = [e for e in check_draft(d, kb, facts + "\n" + theirs, person.get("name", ""))
            if " mentions " not in e]  # skill mentions are re-checked below, split by who they are about
    kinds = {c["type"] for c in common}
    if (person.get("degree") or "").startswith("1") and d.get("connection_note"):
        d["connection_note"] = ""  # already connected: there is no connection note to send
    for text, label in ((d.get("connection_note", ""), "note"), (d.get("message", ""), "message")):
        low = text.lower()
        if RELATION_RE.search(text):
            errs.append(f"{label} claims a relationship that doesn't exist ('{RELATION_RE.search(text).group(0)}')")
        if ALUMNI_RE.search(text) and "school" not in kinds:
            errs.append(f"{label} says you share a school, but your education doesn't match theirs")
        if COLLEAGUE_RE.search(text) and "company" not in kinds:
            errs.append(f"{label} says you were colleagues, but you never worked at the same company")
        errs += [f"{label} uses flattery ('{f}')" for f in FLATTERY if f in low]
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            about_me = bool(FIRST_PERSON.search(sentence))
            for w in check_claims(sentence, kb):
                skill = w.split("mentions ", 1)[1].split(",")[0]
                if about_me or not _found(skill, theirs):
                    errs.append(f"{label} {w}")
    for q in d.get("profile_facts") or []:
        if not _found(q, theirs):
            errs.append(f"'{q}' is not on their profile")
    return list(dict.fromkeys(errs))


# ---------- graph ----------

class PersonState(TypedDict, total=False):
    oid: str
    urls: list[str]
    purpose: str
    job: dict
    note: str
    pages: dict          # slug -> {"profile": text, "experience": text, ...}
    contacts: list[dict]
    errors: dict         # index -> problems
    attempts: int


def read(state: PersonState) -> Command:
    agent = browser.get_agent()
    shots = outreach_dir() / state["oid"] / "shots"
    pages: dict[str, dict] = {}
    total = len(state["urls"])
    for i, url in enumerate(state["urls"]):
        slug = profile_slug(url)
        emit("read", f"Opening profile {i + 1}/{total}...", n=i + 1, total=total)
        r = agent.read(profile_url(slug), shots / f"p{i}.jpg")
        got = profile_slug(r.get("final_url") or "") or slug
        if "/in/" not in (r.get("final_url") or "/in/"):
            emit("read_failed", f"Couldn't open {url}: LinkedIn showed another page", level="warn")
            continue
        texts = {"profile": r["text"][:25000]}
        emit("read_page", f"Read the profile ({r['chars']:,} characters)", shot=f"/api/outreach/{state['oid']}/shots/p{i}.jpg",
             n=i + 1, total=total)
        for sec in DETAIL_PAGES:
            try:
                d = agent.read(f"https://www.linkedin.com/in/{got}/details/{sec}/")
                texts[sec] = d["text"][:20000]
                emit("read_page", f"Read their full {sec} ({d['chars']:,} characters)")
            except browser.NotSignedIn:
                raise
            except browser.BrowserError as exc:
                emit("read_failed", f"Couldn't read {sec}: {exc}", level="warn")
        pages[str(i)] = {"url": profile_url(got), "texts": texts}
    return Command(goto="parse", update={"pages": pages})


def parse(state: PersonState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    llm = get_llm(fast=True, timeout=120).with_structured_output(PersonProfile).with_fallbacks(
        [get_llm(timeout=240).with_structured_output(PersonProfile)])
    contacts = []
    for key, page in state["pages"].items():
        text = "\n\n".join(f"===== PAGE: {k} =====\n{v}" for k, v in page["texts"].items())
        emit("parse", "Gemini is reading the profile into structured facts...")
        p = llm.invoke([SystemMessage(PARSE_PROMPT), HumanMessage(text)])
        if p is None or not p.name:
            emit("parse_failed", f"Couldn't read the profile at {page['url']}", level="warn")
            continue
        prof = p.model_dump()
        common = common_ground(prof, kb)
        current = next((e for e in prof["experiences"] if (e.get("end") or "").lower() in ("present", "")), None)
        base = classify_person({"name": p.name, "headline": p.headline, "degree": p.degree, "mutual": p.mutual,
                                "current": f"{current['title']} at {current['company']}" if current else None},
                               [e.institution for e in kb.education])
        contacts.append({**base, "alumni": any(c["type"] == "school" for c in common), "location": p.location,
                         "profile_url": page["url"], "profile": prof, "common": common,
                         "company": current["company"] if current else None,
                         "why": "; ".join(c["text"] for c in common if c["type"] != "skills") or "No direct overlap found",
                         "status": "to_send"})
        emit("parse_done", f"{p.name}: {len(prof['experiences'])} roles, {len(prof['education'])} schools; "
             f"common ground: {', '.join(c['type'] for c in common) or 'none'}", level="ok")
    if not contacts:
        emit("empty", "No profiles could be read.", level="warn")
        return Command(goto="save", update={"contacts": []})
    return Command(goto="draft", update={"contacts": contacts, "attempts": 0, "errors": {}})


def _compact(p: dict) -> dict:
    return {"name": p["name"], "headline": p.get("headline"), "location": p.get("location"), "about": (p.get("about") or "")[:1200],
            "degree": p.get("degree"), "experiences": [{k: e.get(k) for k in ("title", "company", "start", "end")} |
                                                       {"description": (e.get("description") or "")[:400]}
                                                       for e in (p.get("experiences") or [])[:8]],
            "education": p.get("education") or [], "skills": (p.get("skills") or [])[:25]}


def draft_one(kb: KnowledgeBase, c: dict, purpose: str, job: dict, note: str = "", errors: list[str] | None = None,
              instruction: str | None = None) -> dict:
    facts = candidate_facts(kb, job or {"role": " ".join(c["profile"].get("skills") or []), "description": c.get("headline") or ""})
    prompt = (f"CANDIDATE FACTS (the only truth about the candidate):\n{facts}\n\n"
              f"THEIR PROFILE (the only truth about them):\n{json.dumps(_compact(c['profile']), ensure_ascii=False, indent=1)}\n\n"
              f"COMMON GROUND (checked by code):\n" + ("\n".join(f"- {x['text']}" for x in c.get("common", [])) or "- none") +
              f"\n\nTheir role type: {c.get('kind')}. Connection: {c.get('degree') or 'unknown'}.")
    if job and job.get("role"):
        prompt += f"\n\nJOB: {job['role']} at {job.get('company', '')}\nJob link: {job.get('url') or 'none'}\n" \
                  f"Job summary: {(job.get('description') or '')[:1500]}"
    if note:
        prompt += f"\n\nThe candidate adds: {note}"
    if errors:
        prompt += "\n\nYour previous draft broke these rules, fix them:\n- " + "\n- ".join(errors)
    if instruction:
        prompt += f"\n\nThe candidate asks for this change: {instruction}"
    llm = get_llm(timeout=180).with_structured_output(PersonDraft).with_fallbacks(
        [get_llm(fast=True, timeout=90).with_structured_output(PersonDraft)])
    res = llm.invoke([SystemMessage(DRAFT_PROMPT.format(note_limit=NOTE_LIMIT, msg_limit=MESSAGE_LIMIT, name=kb.profile.name,
                                                       purpose=PURPOSES.get(purpose, purpose))), HumanMessage(prompt)])
    if res is None:
        raise RuntimeError("Gemini returned no draft. Try again.")
    return res.model_dump()


def check_one(kb: KnowledgeBase, c: dict, job: dict) -> list[str]:
    facts = kb.full_context() + json.dumps(job or {})
    return check_person_draft(c["draft"], kb, facts, c["profile"], c.get("common", []))


def draft(state: PersonState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    attempt = state.get("attempts", 0) + 1
    contacts = [dict(c) for c in state["contacts"]]
    errors = state.get("errors") or {}
    for i, c in enumerate(contacts):
        if attempt > 1 and not errors.get(str(i)):
            continue  # this one already passed
        emit("draft", f"Gemini is drafting for {c['name']}" + (" (fixing issues)" if attempt > 1 else "") + "...")
        c["draft"] = draft_one(kb, c, state["purpose"], state.get("job") or {}, state.get("note", ""), errors.get(str(i)))
    return Command(goto="check", update={"contacts": contacts, "attempts": attempt})


def check(state: PersonState) -> Command:
    kb = KnowledgeBase.load(settings.KB_DIR)
    contacts, errors = [], {}
    for i, c in enumerate(state["contacts"]):
        problems = check_one(kb, c, state.get("job") or {})
        if problems:
            errors[str(i)] = problems
            for p in problems:
                emit("check_reject", f"{c['name']}: {p}", level="warn")
        contacts.append({**c, "problems": problems})
    if errors and state["attempts"] < 2:
        return Command(goto="draft", update={"errors": errors, "contacts": contacts})
    n = sum(len(v) for v in errors.values())
    emit("check_done", "Drafts checked: length, cliches, your facts and theirs." + (f" {n} issues left to review." if n else ""),
         level="warn" if n else "ok")
    return Command(goto="save", update={"contacts": contacts})


def save(state: PersonState) -> Command:
    job = state.get("job") or {}
    contacts = state.get("contacts", [])
    names = ", ".join(c["name"] for c in contacts) or "No one"
    rec = {"id": state["oid"], "created": datetime.now().isoformat(timespec="seconds"), "mode": "person",
           "purpose": state["purpose"], "note": state.get("note", ""),
           "job": {"company": job.get("company") or names, "role": job.get("role") or PURPOSES.get(state["purpose"], ""),
                   "url": job.get("url"), "job_id": job.get("job_id"), "description": job.get("description", "")},
           "contacts": contacts}
    save_record(rec)
    emit("saved", f"Saved drafts for {len(contacts)} {'person' if len(contacts) == 1 else 'people'}.", level="ok")
    return Command(goto=END, update={})


def build_graph():
    g = StateGraph(PersonState)
    for name, fn in [("read", read), ("parse", parse), ("draft", draft), ("check", check), ("save", save)]:
        g.add_node(name, fn)
    g.add_edge(START, "read")
    return g.compile(checkpointer=InMemorySaver())


def rewrite(rec: dict, idx: int, instruction: str) -> dict:
    kb = KnowledgeBase.load(settings.KB_DIR)
    c = rec["contacts"][idx]
    job = rec["job"] if rec["job"].get("url") or rec["job"].get("description") else {}
    c["draft"] = draft_one(kb, c, rec.get("purpose", "networking"), job, rec.get("note", ""), instruction=instruction)
    c["problems"] = check_one(kb, c, job)
    save_record(rec)
    return c


def new_id(urls: list[str]) -> str:
    slug = profile_slug(urls[0]) or "person"
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-p-" + re.sub(r"[^\w]+", "-", slug).strip("-").lower()[:30]
