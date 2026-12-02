"""Job description parsing and keyword coverage scoring.

The score is an honest approximation of ATS keyword matching: the weighted share of the JD's skills
and keywords that appear in the resume text. Real ATS systems differ; use it to compare versions.
"""

from __future__ import annotations

import re
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .config import get_llm
from .kb import KnowledgeBase, norm

WEIGHTS = {"required": 3, "preferred": 2, "keyword": 1}
KBStatus = Literal["evidence", "note", "not_used", "none"]


class JDSkill(BaseModel):
    name: str = Field(description="Skill/tool as written in the JD.")
    importance: Literal["required", "preferred"]
    kb_skill: str | None = Field(None, description="EXACT name from the candidate's known skill list if it is the "
                                 "same skill (e.g. JD 'Large Language Models' -> 'LLM' only if listed), else null.")


class JDInfo(BaseModel):
    company: str
    role: str
    location: str | None = None
    work_mode: str | None = Field(None, description="onsite / hybrid / remote")
    years_required: str | None = None
    education: str | None = None
    skills: list[JDSkill] = Field(description="Every concrete skill, tool, framework, language or technique.")
    keywords: list[str] = Field(default_factory=list, description="Other ATS-relevant phrases: domains, "
                                "responsibilities, methodologies (e.g. 'computer vision', 'MLOps', 'production').")
    responsibilities: list[str] = Field(default_factory=list, description="Main duties, short phrases.")
    red_flags: list[str] = Field(default_factory=list, description="Anything vague, suspicious or misleading.")


class TermStatus(BaseModel):
    term: str
    kind: Literal["required", "preferred", "keyword"]
    kb_skill: str | None
    in_resume: bool
    kb_status: KBStatus
    evidence_ids: list[str] = Field(default_factory=list)


class MatchReport(BaseModel):
    score: float
    terms: list[TermStatus]

    def table(self) -> str:
        rows = []
        for t in self.terms:
            mark = "in resume" if t.in_resume else "MISSING"
            ev = f" [{', '.join(t.evidence_ids[:4])}]" if t.evidence_ids else ""
            rows.append(f"- {t.term} ({t.kind}) | {mark} | KB: {t.kb_status}{ev}")
        return "\n".join(rows)


JD_PROMPT = """Extract structured information from this job description. Be complete on skills: list every concrete
skill, tool, framework, language and technique. Mark as 'required' what the JD says is required/must-have or lists
under requirements; 'preferred' for nice-to-have/bonus. For kb_skill, map to the candidate's known skill list only
when it is genuinely the same skill.

Candidate's known skills: {skills}"""


def parse_jd(jd_text: str, kb: KnowledgeBase) -> JDInfo:
    llm = get_llm(fast=True, timeout=60).with_structured_output(JDInfo).with_fallbacks(
        [get_llm(timeout=180).with_structured_output(JDInfo)]
    )
    skills = ", ".join(s.name for s in kb.skills)
    return llm.invoke([SystemMessage(JD_PROMPT.format(skills=skills)), HumanMessage(jd_text)])


# ---------- scoring ----------

def _pattern(term: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])")


def term_variants(term: str, kb_skill: str | None, kb: KnowledgeBase) -> set[str]:
    variants = {term}
    for name in filter(None, [kb_skill, term]):
        for s in kb.skills:
            if norm(name) in {norm(s.name), *(norm(a) for a in s.aliases)}:
                variants |= {s.name, *s.aliases}
    return {v for v in variants if v.strip()}


def in_text(variants: set[str], text: str) -> bool:
    low = text.lower()
    return any(_pattern(v).search(low) for v in variants)


def kb_status(term: str, kb_skill: str | None, kb: KnowledgeBase) -> tuple[KBStatus, list[str]]:
    for name in filter(None, [kb_skill, term]):
        skill = next((s for s in kb.skills if norm(name) in {norm(s.name), *(norm(a) for a in s.aliases)}), None)
        if skill and skill.note and "NOT USED" in skill.note.upper():
            return "not_used", []
        hits = kb.evidence_for(name)
        if hits:
            return "evidence", [a.id for _, a in hits]
        if skill and skill.note:
            return "note", []
    return "none", []


def analyze(jd: JDInfo, kb: KnowledgeBase, resume_text: str) -> MatchReport:
    terms: list[TermStatus] = []
    seen: set[str] = set()
    items = [(s.name, s.importance, s.kb_skill) for s in jd.skills] + [(k, "keyword", None) for k in jd.keywords]
    for term, kind, kb_skill in items:
        if norm(term) in seen:
            continue
        seen.add(norm(term))
        status, ids = kb_status(term, kb_skill, kb)
        terms.append(TermStatus(term=term, kind=kind, kb_skill=kb_skill, kb_status=status, evidence_ids=ids,
                                in_resume=in_text(term_variants(term, kb_skill, kb), resume_text)))
    return MatchReport(score=score(terms), terms=terms)


def score(terms: list[TermStatus]) -> float:
    total = sum(WEIGHTS[t.kind] for t in terms)
    found = sum(WEIGHTS[t.kind] for t in terms if t.in_resume)
    return round(100 * found / total, 1) if total else 0.0


def rescore(report: MatchReport, kb: KnowledgeBase, resume_text: str) -> MatchReport:
    terms = [t.model_copy(update={"in_resume": in_text(term_variants(t.term, t.kb_skill, kb), resume_text)})
             for t in report.terms]
    return MatchReport(score=score(terms), terms=terms)
