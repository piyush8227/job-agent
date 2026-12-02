"""Knowledge base: the single source of truth about your career.

Every resume edit must cite an achievement id from here. Skill evidence is not
stored by hand: it is derived from the `skills` lists on achievements, so a skill
is "backed" only if some real piece of work used it (or it has an explicit note).

Usage:
    uv run python -m jobagent.kb check          # find gaps and problems
    uv run python -m jobagent.kb evidence "SQL"  # show what backs a skill
"""

from __future__ import annotations

import re
import sys
import threading
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from .config import KB_DIR

KB_LOCK = threading.RLock()  # guards load-modify-save of the YAML files

Source = Literal["resume", "interview", "linkedin"]
EmploymentType = Literal["full_time", "contract", "internship", "freelance", "part_time"]


# ---------- schema ----------

class Achievement(BaseModel):
    id: str = Field("", description="Leave empty; assigned automatically.")
    text: str = Field(description="What was done, in the user's own facts. No embellishment.")
    skills: list[str] = Field(default_factory=list, description="Canonical skill/tool names used in this work.")
    metrics: str | None = Field(None, description="Only numbers the user actually stated.")
    source: Source = "interview"
    on_resume: bool = False
    ok_for_resume: bool = True


class TitleSpell(BaseModel):
    title: str
    start: str = Field(description="YYYY-MM")
    end: str = Field(description="YYYY-MM or 'present'")


class Experience(BaseModel):
    id: str = Field("", description="Leave empty; assigned automatically.")
    title: str = Field(description="Current / most recent title at this company")
    title_history: list[TitleSpell] = Field(default_factory=list, description="Promotions: every title held, oldest "
                                            "first. Leave empty if the title never changed.")
    company: str
    employment_type: EmploymentType = "full_time"
    location: str | None = None
    start: str = Field(description="YYYY-MM")
    end: str = Field(description="YYYY-MM or 'present'")
    on_resume: bool = False
    on_linkedin: bool | None = None
    ok_for_resume: bool = True
    summary: str | None = None
    achievements: list[Achievement] = Field(default_factory=list)


class Project(BaseModel):
    id: str = Field("", description="Leave empty; assigned automatically.")
    name: str
    tagline: str | None = None
    status: str | None = Field(None, description="e.g. 'in production use', 'personal project', 'coursework'")
    skills: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    on_resume: bool = False
    ok_for_resume: bool = True
    achievements: list[Achievement] = Field(default_factory=list)


class Education(BaseModel):
    id: str = ""
    degree: str
    institution: str
    location: str | None = None
    start: str | None = None
    end: str | None = None
    grade: str | None = None


class Certification(BaseModel):
    id: str = Field("", description="Leave empty; assigned automatically.")
    name: str
    issuer: str | None = None
    date: str | None = Field(None, description="YYYY-MM")
    url: str | None = None


class Skill(BaseModel):
    name: str
    category: str | None = None
    aliases: list[str] = Field(default_factory=list)
    note: str | None = Field(None, description="Context for a skill not tied to a specific achievement, e.g. 'college coursework only'.")


class Preferences(BaseModel):
    target_roles: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    years_of_experience: str | None = None
    notice_period: str | None = None
    industries_preferred: list[str] = Field(default_factory=list)
    industries_avoid: list[str] = Field(default_factory=list)
    company_types: list[str] = Field(default_factory=list)
    salary_expectation: str | None = None
    other: list[str] = Field(default_factory=list)


class Profile(BaseModel):
    name: str
    headline: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: dict[str, str] = Field(default_factory=dict)
    preferences: Preferences = Field(default_factory=Preferences)


class Note(BaseModel):
    date: str
    text: str


# ---------- patch (what the intake agent proposes) ----------

class AchievementForParent(BaseModel):
    parent_id: str = Field(description="id of an EXISTING experience or project this achievement belongs to.")
    achievement: Achievement


class SkillUpdate(BaseModel):
    name: str = Field(description="Canonical skill name. Reuse an existing name if it is the same skill.")
    category: str | None = None
    aliases: list[str] = Field(default_factory=list)
    note: str | None = None


PreferenceField = Literal[
    "target_roles", "locations", "years_of_experience", "notice_period", "industries_preferred",
    "industries_avoid", "company_types", "salary_expectation", "other",
]


class PreferenceUpdate(BaseModel):
    field: PreferenceField
    value: str = Field(description="For list fields, one item per update.")


class KBPatch(BaseModel):
    """Changes to the knowledge base derived ONLY from what the user said."""

    new_experiences: list[Experience] = Field(default_factory=list)
    new_projects: list[Project] = Field(default_factory=list)
    new_achievements: list[AchievementForParent] = Field(default_factory=list)
    skill_updates: list[SkillUpdate] = Field(default_factory=list)
    new_certifications: list[Certification] = Field(default_factory=list)
    preference_updates: list[PreferenceUpdate] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list, description="Facts that fit nowhere else, or vague answers.")

    def is_empty(self) -> bool:
        return not any(getattr(self, f) for f in type(self).model_fields)


# ---------- helpers ----------

def slug(text: str, max_len: int = 24) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].strip("-") or "item"


def norm(skill: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", skill.lower())


DATE_RE = re.compile(r"^\d{4}-\d{2}$")

FILES = {
    "profile": "profile.yaml",
    "experience": "experience.yaml",
    "projects": "projects.yaml",
    "education": "education.yaml",
    "skills": "skills.yaml",
    "certifications": "certifications.yaml",
    "notes": "notes.yaml",
}


def _read(path: Path):
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _write(path: Path, data) -> None:
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True, width=110)


# ---------- knowledge base ----------

class KnowledgeBase(BaseModel):
    profile: Profile
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    notes: list[Note] = Field(default_factory=list)

    @classmethod
    def load(cls, kb_dir: Path = KB_DIR) -> "KnowledgeBase":
        data = {key: _read(kb_dir / fname) for key, fname in FILES.items()}
        data = {k: v for k, v in data.items() if v is not None}
        return cls.model_validate(data)

    def save(self, kb_dir: Path = KB_DIR) -> None:
        dumped = self.model_dump(mode="json", exclude_none=True)
        for key, fname in FILES.items():
            _write(kb_dir / fname, dumped[key])

    # --- lookups ---

    def parents(self) -> list[Experience | Project]:
        return [*self.experience, *self.projects]

    def find_parent(self, parent_id: str) -> Experience | Project | None:
        return next((p for p in self.parents() if p.id == parent_id), None)

    def all_achievements(self):
        for parent in self.parents():
            for ach in parent.achievements:
                yield parent, ach

    def _skill_keys(self, skill_name: str) -> set[str]:
        keys = {norm(skill_name)}
        for s in self.skills:
            names = {norm(s.name), *(norm(a) for a in s.aliases)}
            if keys & names:
                keys |= names
        return keys

    def evidence_for(self, skill_name: str) -> list[tuple[Experience | Project, Achievement]]:
        keys = self._skill_keys(skill_name)
        hits = []
        for parent, ach in self.all_achievements():
            parent_skills = parent.skills if isinstance(parent, Project) else []
            if keys & {norm(s) for s in [*ach.skills, *parent_skills]}:
                hits.append((parent, ach))
        return hits

    # --- quality checks ---

    def check(self) -> list[str]:
        issues: list[str] = []
        ids = [p.id for p in self.parents()] + [a.id for _, a in self.all_achievements()]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            issues.append(f"Duplicate ids: {sorted(dupes)}")
        for e in self.experience:
            for field in ("start", "end"):
                v = getattr(e, field)
                if not (DATE_RE.match(v) or (field == "end" and v == "present")):
                    issues.append(f"{e.id}: {field}='{v}' should be YYYY-MM")
        known = {norm(n) for s in self.skills for n in [s.name, *s.aliases]}
        used = {sk for _, a in self.all_achievements() for sk in a.skills} | {sk for p in self.projects for sk in p.skills}
        for sk in sorted(used):
            if norm(sk) not in known:
                issues.append(f"Skill '{sk}' is used in an achievement but missing from skills.yaml")
        for s in self.skills:
            if not self.evidence_for(s.name) and not s.note:
                issues.append(f"UNBACKED skill '{s.name}': no achievement uses it and no note explains it")
        return issues

    # --- applying intake patches ---

    def _next_ach_id(self, parent: Experience | Project) -> str:
        n = len(parent.achievements) + 1
        existing = {a.id for a in parent.achievements}
        while f"{parent.id}-a{n}" in existing:
            n += 1
        return f"{parent.id}-a{n}"

    def _add_achievement(self, parent: Experience | Project, ach: Achievement) -> str:
        ach = ach.model_copy()
        ach.id = self._next_ach_id(parent)
        parent.achievements.append(ach)
        return ach.id

    def _ensure_skill(self, name: str, category: str | None = None) -> bool:
        if norm(name) in {norm(n) for s in self.skills for n in [s.name, *s.aliases]}:
            return False
        self.skills.append(Skill(name=name, category=category))
        return True

    def _unique(self, base: str) -> str:
        taken = {p.id for p in self.parents()} | {c.id for c in self.certifications}
        candidate, n = base, 2
        while candidate in taken:
            candidate, n = f"{base}-{n}", n + 1
        return candidate

    def apply(self, patch: KBPatch) -> list[str]:
        log: list[str] = []
        for exp in patch.new_experiences:
            exp = exp.model_copy(deep=True)
            exp.id = self._unique(f"exp-{slug(exp.company, 16)}-{exp.start[:4]}")
            achs, exp.achievements = exp.achievements, []
            self.experience.append(exp)
            for a in achs:
                self._add_achievement(exp, a)
            log.append(f"+ experience {exp.id} ({exp.title} @ {exp.company}, {len(achs)} achievements)")
        for proj in patch.new_projects:
            proj = proj.model_copy(deep=True)
            proj.id = self._unique(f"proj-{slug(proj.name)}")
            achs, proj.achievements = proj.achievements, []
            self.projects.append(proj)
            for a in achs:
                self._add_achievement(proj, a)
            log.append(f"+ project {proj.id} ({proj.name}, {len(achs)} achievements)")
        for item in patch.new_achievements:
            parent = self.find_parent(item.parent_id)
            if parent is None:
                self.notes.append(Note(date=str(date.today()), text=f"[unplaced, parent '{item.parent_id}' not found] {item.achievement.text}"))
                log.append(f"! parent '{item.parent_id}' not found, saved as note")
                continue
            log.append(f"+ achievement {self._add_achievement(parent, item.achievement)}")
        for su in patch.skill_updates:
            existing = next((s for s in self.skills if norm(s.name) == norm(su.name)), None)
            if existing:
                existing.aliases = sorted(set(existing.aliases) | set(su.aliases))
                existing.note = su.note or existing.note
                existing.category = existing.category or su.category
                log.append(f"~ skill {existing.name}")
            else:
                self.skills.append(Skill(**su.model_dump()))
                log.append(f"+ skill {su.name}")
        for cert in patch.new_certifications:
            cert = cert.model_copy()
            cert.id = self._unique(f"cert-{slug(cert.name)}")
            self.certifications.append(cert)
            log.append(f"+ certification {cert.id}")
        prefs = self.profile.preferences
        for pu in patch.preference_updates:
            current = getattr(prefs, pu.field)
            if isinstance(current, list):
                if pu.value not in current:
                    current.append(pu.value)
            else:
                setattr(prefs, pu.field, pu.value)
            log.append(f"~ preference {pu.field} = {pu.value}")
        for text in patch.notes:
            self.notes.append(Note(date=str(date.today()), text=text))
            log.append("+ note")
        # every skill named on an achievement must exist in skills.yaml
        for _, ach in self.all_achievements():
            for sk in ach.skills:
                if self._ensure_skill(sk):
                    log.append(f"+ skill {sk} (from achievement {ach.id})")
        return log

    # --- context for LLM prompts ---

    def outline(self) -> str:
        """Compact view: ids, titles, skills. Enough for the intake agent to place new facts."""
        lines = [f"Name: {self.profile.name}"]
        lines.append("Experiences:")
        for e in self.experience:
            lines.append(f"  - {e.id}: {e.title} @ {e.company} ({e.start} to {e.end}, {e.employment_type})")
        lines.append("Projects:")
        for p in self.projects:
            lines.append(f"  - {p.id}: {p.name}")
        lines.append("Known skills: " + ", ".join(s.name for s in self.skills))
        return "\n".join(lines)

    def full_context(self) -> str:
        """Everything, as YAML. Used later for profile audit and resume tailoring."""
        return yaml.safe_dump(self.model_dump(mode="json", exclude_none=True), sort_keys=False, allow_unicode=True)


# ---------- CLI ----------

def _main(argv: list[str]) -> None:
    kb = KnowledgeBase.load()
    cmd = argv[0] if argv else "check"
    if cmd == "check":
        n_ach = sum(1 for _ in kb.all_achievements())
        print(f"{len(kb.experience)} experiences, {len(kb.projects)} projects, {n_ach} achievements, {len(kb.skills)} skills")
        issues = kb.check()
        print("No issues." if not issues else "\n".join(f"- {i}" for i in issues))
    elif cmd == "evidence" and len(argv) > 1:
        hits = kb.evidence_for(argv[1])
        if not hits:
            skill = next((s for s in kb.skills if norm(s.name) == norm(argv[1])), None)
            print(f"No achievement backs '{argv[1]}'." + (f" Note: {skill.note}" if skill and skill.note else ""))
        for parent, ach in hits:
            label = parent.company if isinstance(parent, Experience) else parent.name
            print(f"[{ach.id}] ({label}) {ach.text}")
    else:
        print(__doc__)


if __name__ == "__main__":
    _main(sys.argv[1:])
