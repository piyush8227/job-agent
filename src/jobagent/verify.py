"""Deterministic truthfulness checks for proposed resume edits. No LLM here, on purpose.

An edit is rejected if it:
- targets a locked or wrong kind of paragraph, or the same paragraph twice
- makes a work claim (bullet / new job) without citing real, resume-allowed achievement ids
- introduces a skill that the cited achievements don't support (bullets), or that has no evidence/note at all
  (skill lines, headline)
- introduces any JD skill the knowledge base has no record of, or a skill you marked NOT USED
- introduces a number that isn't in the cited facts
- adds a job that doesn't exist in the knowledge base
- writes a bullet longer than ~2 lines
"""

from __future__ import annotations

import re

from .kb import Achievement, Experience, KnowledgeBase, Project, norm
from .match import MatchReport, _pattern
from .resume_doc import EDITABLE_BY_REPLACE, Para, ResumeEdit

MAX_BULLET_CHARS = 260
PROMOTION_RE = re.compile(r"\bpromot(ed|ion)\b", re.I)  # the candidate asked never to list promotions
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    return set(NUM_RE.findall(text.replace(",", "")))


class Verifier:
    def __init__(self, kb: KnowledgeBase, paras: list[Para], report: MatchReport):
        self.kb, self.paras, self.report = kb, {p.index: p for p in paras}, report
        self.ach: dict[str, tuple[Experience | Project, Achievement]] = {a.id: (p, a) for p, a in kb.all_achievements()}
        # catalog: canonical label -> name variants to look for in text
        self.catalog: dict[str, set[str]] = {s.name: {s.name, *s.aliases} for s in kb.skills}
        for t in report.terms:
            if t.kb_status == "none" and t.kind != "keyword":
                self.catalog[f"GAP:{t.term}"] = {t.term}
        self.skill_by_name = {s.name: s for s in kb.skills}

    def mentions(self, text: str) -> set[str]:
        low = text.lower()
        return {label for label, vs in self.catalog.items() if any(_pattern(v).search(low) for v in vs if len(v) > 1)}

    def _supported_by(self, ids: list[str]) -> tuple[set[str], str]:
        skills: set[str] = set()
        facts = []
        for i in ids:
            parent, ach = self.ach[i]
            skills |= {*ach.skills, *(parent.skills if isinstance(parent, Project) else [])}
            facts.append(f"{ach.text} {ach.metrics or ''}")
        facts_text = " ".join(facts)
        skills |= self.mentions(facts_text)
        return {norm(s) for s in skills}, facts_text

    def _check_claim(self, label: str, text: str, old: str, ids: list[str]) -> list[str]:
        errs = []
        if not ids:
            return [f"{label}: work claim cites no achievement ids"]
        bad = [i for i in ids if i not in self.ach]
        if bad:
            return [f"{label}: unknown achievement ids {bad}"]
        for i in ids:
            parent, ach = self.ach[i]
            if not (ach.ok_for_resume and parent.ok_for_resume):
                errs.append(f"{label}: {i} is marked not ok for resume")
        if PROMOTION_RE.search(text) and not PROMOTION_RE.search(old):
            errs.append(f"{label}: the candidate does not want promotions mentioned on the resume")
        if len(text) > MAX_BULLET_CHARS:
            errs.append(f"{label}: bullet is {len(text)} chars, keep it under {MAX_BULLET_CHARS}")
        supported, facts = self._supported_by(ids)
        for m in self.mentions(text) - self.mentions(old):
            errs += self._skill_problem(label, m, supported)
        new_nums = _numbers(text) - _numbers(old) - _numbers(facts)
        if new_nums:
            errs.append(f"{label}: numbers {sorted(new_nums)} are not in the cited facts")
        return errs

    def _skill_problem(self, label: str, m: str, supported: set[str] | None) -> list[str]:
        if m.startswith("GAP:"):
            return [f"{label}: '{m[4:]}' has no record in the knowledge base - cannot be added"]
        skill = self.skill_by_name[m]
        if skill.note and "NOT USED" in skill.note.upper():
            return [f"{label}: '{m}' is marked NOT USED"]
        if supported is None:  # skill line / headline: any evidence or note is enough
            if not self.kb.evidence_for(m) and not skill.note:
                return [f"{label}: '{m}' has no evidence or note in the knowledge base"]
            return []
        names = {norm(n) for n in [skill.name, *skill.aliases]}
        if not names & supported:
            return [f"{label}: '{m}' is not supported by the cited achievements"]
        return []

    def check(self, edits: list[ResumeEdit]) -> tuple[list[ResumeEdit], list[str]]:
        valid, errors, touched = [], [], set()
        for n, e in enumerate(edits, 1):
            label = f"edit {n} ({e.op} [{e.target}])"
            para = self.paras.get(e.target)
            errs: list[str] = []
            if para is None:
                errs.append(f"{label}: paragraph {e.target} does not exist")
            elif e.op == "replace_text" and para.kind not in EDITABLE_BY_REPLACE:
                errs.append(f"{label}: paragraph is {para.kind}, which is locked")
            elif e.op == "delete" and para.kind != "bullet":
                errs.append(f"{label}: only bullets can be deleted")
            elif e.op in ("insert_bullet_after", "add_experience") and para.kind not in ("bullet", "job_header", "project_header"):
                errs.append(f"{label}: insert only after a bullet or a job/project header")
            elif e.op in ("replace_text", "delete") and e.target in touched:
                errs.append(f"{label}: paragraph already edited by another edit")
            if not errs:
                old = para.text
                if e.op == "replace_text" and para.kind == "bullet":
                    errs += self._check_claim(label, e.text, old, e.cited_ids)
                elif e.op == "replace_text":  # headline / skill line
                    for m in self.mentions(e.text) - self.mentions(old):
                        errs += self._skill_problem(label, m, None)
                elif e.op == "insert_bullet_after":
                    errs += self._check_claim(label, e.text, "", e.cited_ids)
                elif e.op == "add_experience":
                    errs += self._check_new_job(label, e)
            if e.op in ("replace_text", "delete"):
                touched.add(e.target)
            (errors.extend(errs) if errs else valid.append(e))
        return valid, errors

    def _check_new_job(self, label: str, e: ResumeEdit) -> list[str]:
        errs = []
        company = norm(e.company_location or "")
        job = next((x for x in self.kb.experience if norm(x.company) and norm(x.company) in company), None)
        if job is None:
            return [f"{label}: company '{e.company_location}' is not an experience in the knowledge base"]
        if not job.ok_for_resume:
            return [f"{label}: {job.id} is marked not ok for resume"]
        if norm(e.title or "") != norm(job.title):
            errs.append(f"{label}: title must be exactly '{job.title}' as in the knowledge base")
        if not e.bullets:
            errs.append(f"{label}: new job has no bullets")
        for k, b in enumerate(e.bullets, 1):
            ids = b.cited_ids or e.cited_ids
            if any(i in self.ach and self.ach[i][0].id != job.id for i in ids):
                errs.append(f"{label} bullet {k}: cites achievements from a different job")
            errs += self._check_claim(f"{label} bullet {k}", b.text, "", ids)
        return errs
