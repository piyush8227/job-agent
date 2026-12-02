"""LinkedIn profile audit: read your profile, compare it with your knowledge base and the job market, advise.

Graph:
    read     the agent opens your profile + its full detail pages (experience, skills, certifications, projects)
    parse    Gemini turns the pages into a structured snapshot (facts as written)
    compare  code: LinkedIn vs knowledge base vs what your scanned jobs ask for -> findings + section scores
    advise   Gemini drafts headline options, an About rewrite and experience bullets from the KB only;
             code flags any claim your KB can't back
    save     profile_review/<id>/audit.json

The agent never edits your profile. Facts that exist only on LinkedIn are offered as knowledge-base imports
(you approve them in the Interview review), never silently used.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import browser
from . import config as settings
from .config import get_llm
from .kb import KnowledgeBase, norm
from .match import _pattern, kb_status
from .progress import emit

SECTIONS = ["experience", "skills", "certifications", "projects"]
SECTION_WEIGHTS = {"headline": .20, "about": .15, "experience": .25, "skills": .20, "consistency": .10, "completeness": .10}


# ---------- snapshot (what Gemini reads off the pages) ----------

class LIExperience(BaseModel):
    title: str
    company: str
    employment_type: str | None = None
    start: str | None = Field(None, description="YYYY-MM")
    end: str | None = Field(None, description="YYYY-MM or 'present'")
    location: str | None = None
    description: str | None = Field(None, description="verbatim")
    skills: list[str] = Field(default_factory=list)


class LIProject(BaseModel):
    name: str
    dates: str | None = None
    description: str | None = Field(None, description="verbatim")
    skills: list[str] = Field(default_factory=list)


class LICert(BaseModel):
    name: str
    issuer: str | None = None
    issued: str | None = None


class LIEducation(BaseModel):
    school: str
    degree: str | None = None
    dates: str | None = None
    grade: str | None = None


class ProfileSnapshot(BaseModel):
    name: str
    headline: str | None = None
    location: str | None = None
    about: str | None = Field(None, description="verbatim, complete")
    followers: str | None = None
    open_to_work: bool | None = None
    experiences: list[LIExperience] = Field(default_factory=list, description="every role; one entry per title")
    skills: list[str] = Field(default_factory=list, description="every skill in the Skills section, deduplicated")
    certifications: list[LICert] = Field(default_factory=list)
    projects: list[LIProject] = Field(default_factory=list)
    education: list[LIEducation] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


PARSE_PROMPT = """You turn the text of a person's own LinkedIn profile pages into structured data.
Copy facts exactly as written: headline, About (complete, verbatim), every experience (one entry per title,
even at the same company), every skill in the Skills section, every certification, project and education entry.
Dates as YYYY-MM ('present' for current). Ignore posts/activity, ads, suggestions and anything about other people.
On the Skills page each skill is followed by lines saying where it was used (role, project, certificate or school
names, 'N experiences at ...', 'Show all N details'): those lines are NOT skills.
Never add, infer or improve anything."""


# ---------- advice (what Gemini suggests) ----------

class Action(BaseModel):
    title: str
    why: str
    how: str
    impact: Literal["high", "medium", "low"]
    section: Literal["headline", "about", "experience", "skills", "projects", "certifications", "consistency", "other"]


class ExperienceSuggestion(BaseModel):
    company: str
    title: str
    bullets: list[str] = Field(description="2-5 concise bullets, each backed by the cited achievements")
    cited_ids: list[str] = Field(default_factory=list, description="KB achievement ids backing these bullets")


class Advice(BaseModel):
    headline_options: list[str] = Field(description="3 options, each under 220 characters")
    about_rewrite: str = Field(description="First person, 3 short paragraphs, under 2000 characters")
    experience_suggestions: list[ExperienceSuggestion] = Field(default_factory=list)
    actions: list[Action] = Field(description="The 6-10 most valuable fixes, most impactful first")


ADVISE_PROMPT = """You are a sharp, honest career coach improving a LinkedIn profile for recruiters and search.
The knowledge base (KB) is the ONLY source of truth. Rules:
- Use only facts and numbers from the KB. Never invent tools, metrics, scope or titles.
- Never claim skills the KB marks 'NOT USED', and don't feature skills without KB evidence.
- Facts that appear only on LinkedIn (listed under 'LinkedIn-only facts') must NOT be used in rewrites; instead add an
  action telling the user to confirm them into the KB (they may be true, but they are unverified).
- Conflicts (a skill the KB marks NOT USED but LinkedIn claims) are high-impact actions to RESOLVE, not to delete
  blindly: name the LinkedIn projects/roles that mention it and ask the user to either confirm the work into the KB
  (then keep it) or remove it from LinkedIn. Same for skills that only LinkedIn projects back.
- Title/date mismatches between LinkedIn and the KB/resume are high-impact: say exactly what differs and which way to
  fix it. NEVER suggest a more senior title or earlier start date than LinkedIn shows: LinkedIn's title history is
  usually the official one, so recommend updating the resume/KB to match it (and correcting the KB), unless the user
  can show the KB is right.
- Target roles: {roles}. Put the most relevant target role and the most in-demand skills the KB can back into the
  headline (recruiters search on headline words). Headline options under 220 characters.
- About: first person, plain and specific, 3 short paragraphs, real metrics from the KB, under 2000 characters.
- Experience bullets: per LinkedIn role, action verb first, cite KB achievement ids.
- Actions: concrete ('Add Power BI to Skills', not 'improve skills'), most impactful first."""


# ---------- comparison (deterministic, unit-tested) ----------

def company_key(name: str) -> str:
    s = norm(name)
    for suffix in ("privatelimited", "pvtltd", "limited", "ltd", "inc", "llp", "llc", "technologies", "technology",
                   "solutions", "services", "india"):
        s = s.replace(suffix, "")
    return s


def same_company(a: str, b: str) -> bool:
    ka, kb_ = company_key(a), company_key(b)
    return bool(ka) and bool(kb_) and len(min(ka, kb_, key=len)) >= 3 and (ka in kb_ or kb_ in ka)


ENTITY_RE = re.compile(r"(?<![&\w])(amp|nbsp|quot|apos|lt|gt|#\d{2,5});")


def text_glitches(text: str) -> list[str]:
    """Visible copy-paste artifacts, e.g. 'ML amp; Edge AI' (a broken '&')."""
    out = []
    for m in ENTITY_RE.finditer(text or ""):
        fix = {"amp": "&", "nbsp": "a space", "quot": '"', "apos": "'", "lt": "<", "gt": ">"}.get(m.group(1), "the character")
        out.append(f"'{text[max(0, m.start() - 12):m.end() + 6].strip()}' shows a broken '{m.group(0)}': replace it with {fix}")
    if re.search(r"\s{3,}|\|\s*\|", text or ""):
        out.append("extra spaces or an empty '| |' separator")
    return out


def same_title(a: str, b: str) -> bool:
    """'Machine Learning Engineer' == 'ML Engineer'; 'Jr.' == 'Junior'."""
    def k(s: str) -> str:
        s = s.lower().replace("machine learning", "ml").replace("junior", "jr").replace("senior", "sr")
        return re.sub(r"[^a-z0-9]", "", s)
    return k(a) == k(b)


def similar_name(a: str, b: str) -> bool:
    ta = set(re.findall(r"[a-z0-9]+", a.lower())) - {"a", "an", "the", "using", "and", "for", "of", "with", "ai"}
    tb = set(re.findall(r"[a-z0-9]+", b.lower())) - {"a", "an", "the", "using", "and", "for", "of", "with", "ai"}
    return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def same_item(a: str, b: str) -> bool:
    """Near-identical names (the skills page repeats project/cert names under each skill)."""
    ta, tb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.8


def skill_mentions(text: str, kb: KnowledgeBase) -> set[str]:
    low = (text or "").lower()
    return {s.name for s in kb.skills if any(len(v) > 1 and _pattern(v).search(low) for v in [s.name, *s.aliases])}


def name_variants(name: str) -> list[str]:
    """'Natural Language Processing (NLP)' -> ['Natural Language Processing (NLP)', 'Natural Language Processing', 'NLP']"""
    out = [name]
    m = re.match(r"^(.*?)\s*\((.*?)\)\s*$", name)
    if m:
        out += [m.group(1).strip(), m.group(2).strip()]
    return [v for v in out if v]


def skill_state(name: str, kb: KnowledgeBase) -> str:
    """evidence | note | not_used | none (best state over the name's variants)"""
    rank = {"evidence": 3, "not_used": 2, "note": 1, "none": 0}
    states = [kb_status(v, None, kb)[0] for v in name_variants(name)]
    return max(states, key=lambda s: rank[s])


def market_demand(limit: int = 20) -> list[dict]:
    """How often each skill was asked for across your Job Scout scans."""
    from .scout import list_scans, load_scan
    counts: Counter = Counter()
    required: Counter = Counter()
    jobs = 0
    for s in list_scans():
        for j in (load_scan(s["id"]) or {}).get("jobs", []):
            jobs += 1
            names = {}
            for sk in j["reading"].get("skills", []):
                key = sk.get("kb_skill") or sk["name"]
                names[norm(key)] = (key, sk.get("importance") == "required" or names.get(norm(key), ("", False))[1])
            for key, is_req in names.values():
                counts[key] += 1
                required[key] += int(is_req)
    return [{"skill": k, "jobs": n, "required": required[k], "share": round(n / jobs, 2) if jobs else 0}
            for k, n in counts.most_common(limit)] if jobs else []


def compare(snap: ProfileSnapshot, kb: KnowledgeBase, demand: list[dict]) -> dict:
    prefs = kb.profile.preferences
    roles = [r.lower() for r in prefs.target_roles]
    li_text = " ".join([snap.headline or "", snap.about or ""] + [e.description or "" for e in snap.experiences]
                       + [p.description or "" for p in snap.projects])
    not_skills = [p.name for p in snap.projects] + [c.name for c in snap.certifications]
    snap = snap.model_copy(update={"skills": [s for s in snap.skills if not any(same_item(s, n) for n in not_skills)
                                              and " at " not in s and not re.match(r"^\d+ experiences?", s)]})
    li_skill_keys = {norm(s) for s in snap.skills}

    def on_linkedin(skill: str) -> bool:
        sk = next((s for s in kb.skills if norm(s.name) == norm(skill)), None)
        names = {norm(skill), *(norm(a) for a in (sk.aliases if sk else []))}
        return bool(names & li_skill_keys) or any(n in k or k in n for n in names for k in li_skill_keys if len(n) > 3)

    f: dict = {}
    # headline
    head = snap.headline or ""
    head_not_used = [s for s in skill_mentions(head, kb) if skill_state(s, kb) == "not_used"]
    f["headline"] = {"text": head, "chars": len(head), "glitches": text_glitches(head), "has_target_role": any(r.split("/")[0].strip() in head.lower()
                                                                             for r in roles if r),
                     "not_used_claims": head_not_used}
    # about
    about = snap.about or ""
    f["about"] = {"text": about, "chars": len(about), "has_numbers": bool(re.search(r"\d", about)),
                  "glitches": text_glitches(about),
                  "not_used_claims": [s for s in skill_mentions(about, kb) if skill_state(s, kb) == "not_used"]}

    # experience: KB <-> LinkedIn
    mismatches, missing_on_li, li_only_exp = [], [], []
    for e in kb.experience:
        li = [x for x in snap.experiences if same_company(x.company, e.company)]
        if not li:
            if e.ok_for_resume:
                missing_on_li.append({"id": e.id, "title": e.title, "company": e.company, "start": e.start, "end": e.end})
            continue
        if e.title_history:  # promotions: every title spell must match a LinkedIn role with the same start
            bad = [s for s in e.title_history if not any(same_title(x.title, s.title) and (x.start or "") == s.start for x in li)]
            if bad:
                mismatches.append({"company": e.company, "kb": "; ".join(f"{s.title} ({s.start} to {s.end})" for s in e.title_history),
                                   "linkedin": "; ".join(f"{x.title} ({x.start} to {x.end})" for x in li),
                                   "issue": "Title history differs: " + ", ".join(f"'{s.title}' from {s.start}" for s in bad)
                                            + " isn't on LinkedIn that way"})
            continue
        same_title_roles = [x for x in li if same_title(x.title, e.title)]
        held_from = sorted(x.start for x in same_title_roles if x.start)
        same_title_ = same_title_roles
        if not same_title_ or (held_from and held_from[0] != e.start):
            mismatches.append({"company": e.company, "kb": f"{e.title} ({e.start} to {e.end})",
                               "linkedin": "; ".join(f"{x.title} ({x.start} to {x.end})" for x in li),
                               "issue": (f"LinkedIn shows '{e.title}' only from {held_from[0]}, your resume/KB from {e.start}"
                                         if same_title_ else f"LinkedIn has no '{e.title}' role at {e.company}")})
    for x in snap.experiences:
        if not any(same_company(x.company, e.company) for e in kb.experience):
            li_only_exp.append(x.model_dump())
    f["experience"] = {"mismatches": mismatches, "missing_on_linkedin": missing_on_li, "linkedin_only": li_only_exp,
                       "no_description": [f"{x.title} at {x.company}" for x in snap.experiences if not (x.description or "").strip()]}

    # projects & certifications that only LinkedIn knows
    f["projects"] = {"linkedin_only": [p.model_dump() for p in snap.projects
                                       if not any(similar_name(p.name, k.name) for k in kb.projects)]}
    f["certifications"] = {"linkedin_only": [c.model_dump() for c in snap.certifications
                                             if not any(similar_name(c.name, k.name) for k in kb.certifications)]}

    # skills
    backed = [s.name for s in kb.skills if skill_state(s.name, kb) == "evidence" and s.category != "AI-Assisted Development"]
    add = [s for s in backed if not on_linkedin(s)]
    demand_rank = {norm(d["skill"]): d["jobs"] for d in demand}
    add.sort(key=lambda s: -demand_rank.get(norm(s), 0))
    # where on LinkedIn a skill shows up (project/role text), so "unbacked" can say "only LinkedIn backs this"
    li_sources = [(f"project: {p.name}", f"{p.name} {p.description or ''} {' '.join(p.skills)}") for p in snap.projects]
    li_sources += [(f"role: {x.title} at {x.company}", f"{x.description or ''} {' '.join(x.skills)}") for x in snap.experiences]

    def linkedin_evidence(skill: str) -> list[str]:
        pats = [_pattern(v) for v in name_variants(skill) if len(v) > 1]
        return [label for label, text in li_sources if any(p.search(text.lower()) for p in pats)][:4]

    claims = []
    for s in snap.skills:
        state = skill_state(s, kb)
        if state in ("none", "not_used"):
            claims.append({"skill": s, "state": state, "linkedin_evidence": linkedin_evidence(s)})
    f["skills"] = {"count": len(snap.skills), "add_backed": add[:25], "unbacked_on_linkedin": claims,
                   "conflicts": [c for c in claims if c["state"] == "not_used"]}
    # demand vs you
    f["demand"] = [{**d, "kb": skill_state(d["skill"], kb), "on_linkedin": on_linkedin(d["skill"])} for d in demand]
    f["completeness"] = {"headline": bool(head), "about": len(about) >= 300, "experience": bool(snap.experiences),
                         "education": bool(snap.education), "skills_15": len(snap.skills) >= 15,
                         "certifications": bool(snap.certifications), "projects": bool(snap.projects)}
    f["scores"] = section_scores(f, kb)
    f["overall"] = round(sum(SECTION_WEIGHTS[k] * v for k, v in f["scores"].items()))
    return f


def section_scores(f: dict, kb: KnowledgeBase) -> dict:
    h = f["headline"]
    head = 100 - (0 if h["has_target_role"] else 30) - 25 * bool(h["not_used_claims"]) - 15 * bool(h.get("glitches")) \
        - (10 if not 40 <= h["chars"] <= 220 else 0) - (100 if not h["text"] else 0)
    a = f["about"]
    about = 0 if not a["text"] else (40 if a["chars"] < 400 else 80) + 10 * a["has_numbers"] \
        + (10 if 400 <= a["chars"] <= 2600 else 0) - 20 * bool(a["not_used_claims"]) - 10 * bool(a.get("glitches"))
    e = f["experience"]
    exp = 100 - 20 * len(e["missing_on_linkedin"]) - 10 * len(e["no_description"]) - 10 * len(e["mismatches"])
    sk = f["skills"]
    # a skill no source backs costs more than one only a LinkedIn project backs (import it to fix)
    nowhere = sum(1 for c in sk["unbacked_on_linkedin"] if not c["linkedin_evidence"])
    li_only = len(sk["unbacked_on_linkedin"]) - nowhere
    skills = 100 - min(25, 1.5 * len(sk["add_backed"])) - min(30, 3 * nowhere + li_only) - 15 * bool(sk["conflicts"])
    consistency = 100 - 20 * len(e["mismatches"]) - 15 * len(sk["conflicts"]) - 10 * bool(h["not_used_claims"])
    comp = f["completeness"]
    completeness = round(100 * sum(comp.values()) / len(comp))
    clamp = lambda v: max(0, min(100, round(v)))  # noqa: E731
    return {"headline": clamp(head), "about": clamp(about), "experience": clamp(exp), "skills": clamp(skills),
            "consistency": clamp(consistency), "completeness": clamp(completeness)}


def check_claims(text: str, kb: KnowledgeBase) -> list[str]:
    """Warnings for a suggested text: skills it mentions that the KB can't back."""
    warns = []
    for s in sorted(skill_mentions(text, kb)):
        state = skill_state(s, kb)
        if state == "not_used":
            warns.append(f"mentions {s}, which your KB marks NOT USED")
        elif state == "none":
            warns.append(f"mentions {s}, which has no evidence in your KB")
    return warns


# ---------- persistence ----------

def audits_dir() -> Path:
    return settings.PROFILE_REVIEW_DIR


def load_audit(audit_id: str) -> dict | None:
    if not re.fullmatch(r"[\w-]+", audit_id):
        return None
    try:
        return json.loads((audits_dir() / audit_id / "audit.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def list_audits() -> list[dict]:
    out = []
    if audits_dir().exists():
        for d in sorted((p for p in audits_dir().iterdir() if p.is_dir()), reverse=True):
            a = load_audit(d.name)
            if a:
                out.append({"id": d.name, "overall": a["findings"]["overall"], "created": a["created"]})
    return out


# ---------- graph ----------

class AuditState(TypedDict, total=False):
    audit_id: str
    rescored_from: str | None
    pages: dict
    snapshot: dict
    findings: dict
    advice: dict
    stop_reason: str | None


def read(state: AuditState, config: RunnableConfig) -> Command:
    agent = browser.get_agent()
    out = audits_dir() / state["audit_id"]
    emit("read", "Opening your profile...", n=1, total=1 + len(SECTIONS))
    main = agent.read("https://www.linkedin.com/in/me/", out / "shots" / "profile.jpg")
    m = re.search(r"linkedin\.com/in/([^/?#]+)", main["final_url"])
    if not m:
        raise browser.BrowserError("Couldn't find your profile URL. Is the agent's Chrome signed in?")
    slug = m.group(1)
    pages = {"profile": main["text"]}
    emit("read_page", f"Read your profile ({main['chars']:,} characters)",
         shot=f"/api/audits/{state['audit_id']}/shots/profile.jpg", n=1, total=1 + len(SECTIONS))
    for i, sec in enumerate(SECTIONS, 2):
        emit("read", f"Opening the full {sec} list...", n=i, total=1 + len(SECTIONS))
        try:
            r = agent.read(f"https://www.linkedin.com/in/{slug}/details/{sec}/", out / "shots" / f"{sec}.jpg")
            pages[sec] = r["text"]
            emit("read_page", f"Read {sec} ({r['chars']:,} characters)", shot=f"/api/audits/{state['audit_id']}/shots/{sec}.jpg",
                 n=i, total=1 + len(SECTIONS))
        except browser.NotSignedIn:
            raise
        except browser.BrowserError as exc:
            emit("read_failed", f"Couldn't read {sec}: {exc}", level="warn")
    (out / "raw").mkdir(parents=True, exist_ok=True)
    for name, text in pages.items():
        (out / "raw" / f"{name}.txt").write_text(text, encoding="utf-8")
    return Command(goto="parse", update={"pages": pages})


def parse(state: AuditState) -> Command:
    emit("parse", "Gemini is reading your profile into a structured snapshot...")
    text = "\n\n".join(f"===== PAGE: {k} =====\n{v[:30000]}" for k, v in state["pages"].items())
    llm = get_llm(fast=True, timeout=120).with_structured_output(ProfileSnapshot).with_fallbacks(
        [get_llm(timeout=240).with_structured_output(ProfileSnapshot)])
    snap = llm.invoke([SystemMessage(PARSE_PROMPT), HumanMessage(text)])
    if snap is None:
        raise RuntimeError("Gemini returned no profile snapshot. Try again.")
    emit("parse_done", f"Found {len(snap.experiences)} roles, {len(snap.skills)} skills, {len(snap.projects)} projects, "
         f"{len(snap.certifications)} certifications")
    return Command(goto="compare", update={"snapshot": snap.model_dump()})


def compare_node(state: AuditState) -> Command:
    emit("compare", "Comparing LinkedIn with your knowledge base and the jobs you scanned...")
    kb = KnowledgeBase.load(settings.KB_DIR)
    findings = compare(ProfileSnapshot.model_validate(state["snapshot"]), kb, market_demand())
    e, sk = findings["experience"], findings["skills"]
    emit("compare_done", f"Score {findings['overall']}/100 · {len(e['mismatches'])} title/date mismatches · "
         f"{len(sk['add_backed'])} backed skills missing on LinkedIn · {len(sk['unbacked_on_linkedin'])} LinkedIn skills "
         "your KB can't back", level="ok")
    return Command(goto="advise", update={"findings": findings})


def advise(state: AuditState) -> Command:
    emit("advise", "Gemini is drafting improvements from your knowledge base (can take a minute)...")
    kb = KnowledgeBase.load(settings.KB_DIR)
    f = state["findings"]
    li_only = {"experiences": f["experience"]["linkedin_only"], "projects": f["projects"]["linkedin_only"],
               "certifications": [c["name"] for c in f["certifications"]["linkedin_only"]]}
    payload = {
        "linkedin_profile": state["snapshot"],
        "findings": {k: v for k, v in f.items() if k not in ("demand",)},
        "linkedin_only_facts": li_only,
        "in_demand_skills_from_scanned_jobs": f["demand"][:15],
    }
    llm = get_llm(timeout=240).with_structured_output(Advice).with_fallbacks(
        [get_llm(fast=True, timeout=120).with_structured_output(Advice)])
    advice = llm.invoke([SystemMessage(ADVISE_PROMPT.format(roles=", ".join(kb.profile.preferences.target_roles))),
                         HumanMessage(f"{json.dumps(payload, ensure_ascii=False)[:60000]}\n\nKNOWLEDGE BASE:\n{kb.full_context()}")])
    if advice is None:
        raise RuntimeError("Gemini returned no advice. Try again.")
    data = advice.model_dump()
    # Conflicts are decided by the user, not the model: replace whatever Gemini said about them with a fixed
    # "resolve" action that names the evidence (Gemini tends to say "remove", which may delete real work).
    for c in reversed(f["skills"]["conflicts"]):
        pats = [_pattern(v) for v in name_variants(c["skill"]) if len(v) > 1]
        data["actions"] = [x for x in data["actions"]
                           if not any(p.search(f"{x['title']} {x['how']}".lower()) for p in pats)]
        where = "; ".join(c["linkedin_evidence"]) or "your LinkedIn skills"
        data["actions"].insert(0, {
            "title": f"Resolve {c['skill']}: your KB says 'not used', LinkedIn says you did it",
            "why": f"LinkedIn shows it in {where}. Recruiters will ask about it, and your resume currently drops it.",
            "how": "If you really did this work, add it in the Interview (it will back your resume and headline). "
                   "If you didn't, remove it from your LinkedIn headline, skills and that project.",
            "impact": "high", "section": "consistency"})
    if f["headline"].get("glitches") or f["about"].get("glitches"):  # the fixed typo actions replace Gemini's versions
        data["actions"] = [x for x in data["actions"]
                           if not re.search(r"amp;|html entit|typo|glitch|encod|broken (?:char|symbol)", f"{x['title']} {x['how']}", re.I)]
    for where in ("headline", "about"):
        for g in f[where].get("glitches", []):
            data["actions"].insert(0, {"title": f"Fix a visible typo in your {where}", "why": "Recruiters see it in search "
                                       "results and on your profile; it looks careless.", "how": g, "impact": "high",
                                       "section": where})
    data["warnings"] = {
        "headline": [check_claims(h, kb) for h in advice.headline_options],
        "about": check_claims(advice.about_rewrite, kb),
        "experience": [check_claims(" ".join(x.bullets), kb) for x in advice.experience_suggestions],
    }
    emit("advise_done", f"{len(advice.actions)} recommended actions ready", level="ok")
    return Command(goto="save", update={"advice": data})


def save(state: AuditState) -> Command:
    d = audits_dir() / state["audit_id"]
    d.mkdir(parents=True, exist_ok=True)
    record = {"id": state["audit_id"], "created": datetime.now().isoformat(timespec="seconds"),
              "rescored_from": state.get("rescored_from"),
              "snapshot": state["snapshot"], "findings": state["findings"], "advice": state["advice"]}
    tmp = d / "audit.tmp"
    tmp.write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "audit.json")
    emit("saved", "Audit saved.", level="ok")
    return Command(goto=END, update={})


def build_graph():
    g = StateGraph(AuditState)
    g.add_node("read", read)
    g.add_node("parse", parse)
    g.add_node("compare", compare_node)
    g.add_node("advise", advise)
    g.add_node("save", save)
    # re-score: an existing snapshot skips the LinkedIn reading (no pages used)
    g.add_conditional_edges(START, lambda s: "compare" if s.get("snapshot") else "read", ["read", "compare"])
    return g.compile(checkpointer=InMemorySaver())


def new_audit_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
