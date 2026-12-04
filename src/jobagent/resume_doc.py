"""Read and edit the base resume .docx without breaking its formatting.

Paragraphs are classified once from the base resume (headline, bullet, skill_line, ...). Edits refer
to base-resume paragraph indexes and are applied to a fresh copy, so the original is never touched.
Text is swapped inside existing runs, and new bullets/jobs are deep copies of existing ones,
so fonts, numbering and tab stops carry over.
"""

from __future__ import annotations

import copy
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from docx import Document
from pydantic import BaseModel, Field

from .config import USE_WORD

Kind = Literal["name", "headline", "contact", "section_header", "job_header", "project_header",
               "bullet", "skill_line", "education", "blank", "other"]

EDITABLE_BY_REPLACE = {"headline", "bullet", "skill_line"}


@dataclass
class Para:
    index: int
    kind: Kind
    section: str
    text: str


# ---------- edit schema (produced by the planner LLM) ----------

class BulletDraft(BaseModel):
    text: str
    cited_ids: list[str] = Field(default_factory=list, description="Achievement ids that support this bullet.")


class ResumeEdit(BaseModel):
    op: Literal["replace_text", "insert_bullet_after", "delete", "add_experience"] = Field(
        description="replace_text: rewrite a headline/bullet/skill_line. insert_bullet_after: new bullet after a "
        "bullet or job/project header. delete: remove a bullet. add_experience: insert a new job block "
        "(header + bullets) after the target paragraph."
    )
    target: int = Field(description="Paragraph index in the base resume.")
    text: str = Field("", description="New text. For skill_line give only the comma-separated values, no label.")
    cited_ids: list[str] = Field(default_factory=list, description="Achievement ids that support the new text.")
    reason: str = Field(description="Which JD requirement this serves, in a few words.")
    title: str | None = Field(None, description="add_experience only: job title.")
    company_location: str | None = Field(None, description="add_experience only: e.g. 'Acme Ltd, Pune'.")
    dates: str | None = Field(None, description="add_experience only: e.g. 'May 2024 - June 2024'.")
    bullets: list[BulletDraft] = Field(default_factory=list, description="add_experience only.")


class EditPlan(BaseModel):
    headline_note: str | None = Field(None, description="Optional one-line note on the overall tailoring strategy.")
    edits: list[ResumeEdit]


# ---------- reading ----------

def _is_bullet(p) -> bool:
    ppr = p._p.pPr
    return ppr is not None and ppr.numPr is not None


def classify(path: Path) -> list[Para]:
    doc = Document(str(path))
    out: list[Para] = []
    section = ""
    seen_name = seen_headline = False
    for i, p in enumerate(doc.paragraphs):
        text = p.text.strip()
        bold_start = bool(p.runs) and bool(p.runs[0].bold)
        if not text:
            kind = "blank"
        elif not seen_name:
            kind, seen_name = "name", True
        elif _is_bullet(p):
            kind = "bullet"
        elif "@" in text or p._p.xpath(".//w:hyperlink"):
            kind = "contact"
        elif bold_start and text.isupper() and len(text) < 40:
            kind, section = "section_header", text
        elif not seen_headline and not section:
            kind, seen_headline = "headline", True
        elif "SKILL" in section and ":" in text:
            kind = "skill_line"
        elif "EXPERIENCE" in section and bold_start:
            kind = "job_header"
        elif "PROJECT" in section and bold_start:
            kind = "project_header"
        elif "EDUCATION" in section:
            kind = "education"
        else:
            kind = "other"
        out.append(Para(i, kind, section, p.text))
    return out


def full_text(path: Path) -> str:
    return "\n".join(p.text for p in Document(str(path)).paragraphs)


def outline_for_llm(paras: list[Para]) -> str:
    lines = []
    for p in paras:
        if p.kind == "blank":
            continue
        lock = "" if p.kind in EDITABLE_BY_REPLACE else " LOCKED"
        lines.append(f"[{p.index}] ({p.kind}{lock}, {p.section or 'TOP'}) {p.text.strip()}")
    return "\n".join(lines)


# ---------- writing ----------

def _set_runs_text(p, text: str) -> None:
    runs = [r for r in p.runs]
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def _set_skill_value(p, values: str) -> None:
    runs = list(p.runs)
    label_end = 0
    while label_end < len(runs) and runs[label_end].bold:
        label_end += 1
    label = "".join(r.text for r in runs[:label_end])
    value = values.strip()
    if not label.endswith(" "):
        value = " " + value
    if label_end < len(runs):
        runs[label_end].text = value
        for r in runs[label_end + 1:]:
            r.text = ""
    else:
        p.add_run(value)


def _set_job_header(p, title: str, company_location: str, dates: str) -> None:
    runs = list(p.runs)
    bold = [r for r in runs if r.bold]
    italic = [r for r in runs if r.italic and not r.bold]
    tab_run = next((r for r in bold if "\t" in r.text), None)
    if len(bold) >= 3 and tab_run is not None and bold.index(tab_run) >= 2:
        # pattern of the base resume: "Title " | "-" | " Company, City\t" | "   \t" | dates(italic)
        t = bold.index(tab_run)
        bold[0].text = f"{title} "
        bold[1].text = "-"
        for r in bold[2:t]:
            r.text = ""
        tab_run.text = f" {company_location}\t"
    else:
        bold[0].text = f"{title} - {company_location}\t"
        for r in bold[1:]:
            r.text = ""
    if italic:
        italic[0].text = dates
        for r in italic[1:]:
            r.text = ""


def apply_edits(base: Path, out: Path, edits: list[ResumeEdit], paras: list[Para]) -> None:
    doc = Document(str(base))
    elems = list(doc.paragraphs)  # index -> paragraph of the fresh copy (stable while we edit)
    kinds = {p.index: p.kind for p in paras}
    first_bullet = next(elems[p.index] for p in paras if p.kind == "bullet")
    first_job_header = next((elems[p.index] for p in paras if p.kind == "job_header"), None)
    anchors: dict[int, object] = {}  # target index -> last element inserted after it (keeps insertion order)

    def insert_after(target: int, new_el) -> None:
        anchor = anchors.get(target, elems[target]._p)
        anchor.addnext(new_el)
        anchors[target] = new_el

    def new_bullet(template_p, text: str):
        el = copy.deepcopy(template_p._p)
        from docx.text.paragraph import Paragraph
        _set_runs_text(Paragraph(el, template_p._parent), text)
        return el

    deletes = []
    # bullets inserted after a target go first, so a new job block added after the same target lands below them
    for e in sorted(edits, key=lambda x: x.op == "add_experience"):
        p = elems[e.target]
        if e.op == "replace_text":
            if kinds[e.target] == "skill_line":
                _set_skill_value(p, e.text)
            else:
                _set_runs_text(p, e.text)
        elif e.op == "insert_bullet_after":
            template = p if kinds[e.target] == "bullet" else first_bullet
            insert_after(e.target, new_bullet(template, e.text))
        elif e.op == "delete":
            deletes.append(p)
        elif e.op == "add_experience" and first_job_header is not None:
            from docx.text.paragraph import Paragraph
            header_el = copy.deepcopy(first_job_header._p)
            _set_job_header(Paragraph(header_el, first_job_header._parent), e.title or "", e.company_location or "", e.dates or "")
            insert_after(e.target, header_el)
            for b in e.bullets:
                insert_after(e.target, new_bullet(first_bullet, b.text))
    for p in deletes:
        p._p.getparent().remove(p._p)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))


# ---------- Word automation (page count + PDF); optional, Windows + MS Word only ----------

def _ps_quote(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


_WORD_LOCK = threading.Lock()


def word_pages_and_pdf(docx: Path, pdf: Path | None = None) -> int | None:
    """Return page count as Word renders it; also export a PDF if `pdf` is given. None if Word is unavailable."""
    if not USE_WORD:
        return None
    with _WORD_LOCK:  # one Word automation at a time
        return _word(docx, pdf)


def _word(docx: Path, pdf: Path | None) -> int | None:
    export = f"$d.ExportAsFixedFormat({_ps_quote(pdf)}, 17);" if pdf else ""
    script = (
        "$ErrorActionPreference='Stop'; $w=New-Object -ComObject Word.Application; $w.Visible=$false;"
        f"try {{ $d=$w.Documents.Open({_ps_quote(docx)}, $false, $true); $n=$d.ComputeStatistics(2); {export}"
        "$d.Close($false); Write-Output $n } finally { $w.Quit() }"
    )
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=120)
        return int(res.stdout.strip().splitlines()[-1])
    except Exception:
        return None


SCRATCH_MAX_AGE = 24 * 3600  # drafts and previews older than a day are deleted


def scratch_dir(prefix: str = "draft_") -> Path:
    """A new folder under <temp>/jobagent for draft resumes and previews. Old ones are cleaned up on each call,
    so nothing piles up in the temp folder."""
    import time
    root = Path(tempfile.gettempdir()) / "jobagent"
    root.mkdir(exist_ok=True)
    cutoff = time.time() - SCRATCH_MAX_AGE
    for old in root.iterdir():
        try:
            if old.stat().st_mtime < cutoff:
                shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink()
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix=prefix, dir=root))


def scratch_copy(path: Path) -> Path:
    return Path(shutil.copy(path, scratch_dir() / path.name))
