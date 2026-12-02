"""Section-by-section resume editor for the base resume and every saved application.

A resume is shown as:   top lines (name, headline, contact)
                        sections -> blocks -> lines
where a block is an entry (job/project header + its bullets) or a single line (skill line, education
line, loose bullet). The web page edits that structure and sends it back in the order it wants.

Saving rebuilds the document body from the ORIGINAL paragraph elements, moved into the new order, so
fonts, bullet numbering, tab stops and hyperlinks stay exactly as they were. Text is changed only in
paragraphs whose fields actually changed, and new lines are deep copies of an existing line of the same
kind. Every save first keeps the previous file in a hidden .versions folder, so any save can be undone.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from docx import Document
from docx.text.paragraph import Paragraph

from . import config
from .kb import KnowledgeBase
from .match import JDInfo, analyze
from .resume_doc import Para, _set_runs_text, _set_skill_value, classify, word_pages_and_pdf

TEXT_KINDS = {"name", "headline", "section_header", "bullet", "other"}
HEADER_KINDS = {"job_header", "project_header", "education"}
LOCKED_KINDS = {"contact"}
KNOWN_SECTIONS = ("EXPERIENCE", "PROJECT", "SKILL", "EDUCATION")
MAX_BULLET = 260
MAX_FIELD = 600
KEEP_VERSIONS = 30
SEP_RE = re.compile(r"^[\s|·\-–—:,]*")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")

_LOCK = threading.RLock()
PREVIEWS: dict[str, Path] = {}


class EditorError(Exception):
    """Bad input from the page (400)."""


class Conflict(Exception):
    """The file changed on disk or is locked by Word (409)."""


# ---------- which resumes can be edited ----------

def resolve(key: str) -> Path:
    """'base' -> the base resume; otherwise an applications/<folder> name -> that folder's resume .docx."""
    if key == "base":
        if not config.BASE_RESUME.exists():
            raise FileNotFoundError("The base resume was not found.")
        return config.BASE_RESUME
    if not re.fullmatch(r"[\w.\-]+", key) or key.startswith("."):
        raise FileNotFoundError("Unknown resume.")
    folder = (config.APPLICATIONS_DIR / key).resolve()
    if config.APPLICATIONS_DIR.resolve() not in folder.parents or not folder.is_dir():
        raise FileNotFoundError("Unknown application folder.")
    docs = sorted(p for p in folder.glob("*.docx") if not p.name.startswith((".", "~$")))
    if not docs:
        raise FileNotFoundError("This application has no resume .docx.")
    return docs[0]


def token(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:20]


# ---------- reading: paragraph -> editable fields ----------

def _split_runs(p) -> tuple[list, list]:
    """Leading bold runs (title / label) and the rest (dates, tagline, skill values)."""
    runs = list(p.runs)
    n = 0
    while n < len(runs) and (runs[n].bold or not runs[n].text):
        n += 1
    while n > 0 and not runs[n - 1].text:  # trailing empty runs belong to the rest
        n -= 1
    return runs[:n], runs[n:]


def _header_fields(p) -> dict:
    lead, rest = _split_runs(p)
    main_raw = "".join(r.text for r in lead)
    rest_raw = "".join(r.text for r in rest)
    if not lead:  # no bold part: treat the whole line as the main text
        main_raw, rest_raw = rest_raw, ""
    sep = SEP_RE.match(rest_raw).group()
    return {"main": main_raw.strip(), "detail": rest_raw[len(sep):].strip()}


def _skill_fields(p) -> dict:
    lead, rest = _split_runs(p)
    label_raw = "".join(r.text for r in lead)
    return {"label": label_raw.strip().rstrip(":").strip(), "value": "".join(r.text for r in rest).strip()}


def fields_of(p, kind: str) -> dict:
    if kind in TEXT_KINDS:
        return {"text": p.text.strip()}
    if kind == "skill_line":
        return _skill_fields(p)
    if kind in HEADER_KINDS:
        return _header_fields(p)
    return {}


def line_text(kind: str, f: dict, original: str = "") -> str:
    """Plain text of a line, as it reads on the page (used for scoring and checks)."""
    if kind in TEXT_KINDS:
        return f.get("text", "")
    if kind == "skill_line":
        return f"{f.get('label', '')}: {f.get('value', '')}"
    if kind in HEADER_KINDS:
        return " | ".join(x for x in (f.get("main", ""), f.get("detail", "")) if x)
    return original


# ---------- writing: editable fields -> runs ----------

def _set_header(p, old: dict, new: dict) -> None:
    lead, rest = _split_runs(p)
    if not lead:
        _set_runs_text(p, " | ".join(x for x in (new["main"], new["detail"]) if x))
        return
    if new["main"] != old["main"]:
        raw = "".join(r.text for r in lead)
        pad = raw[len(raw.rstrip()):]  # keeps the tab / spaces that push the dates to the right
        lead[0].text = new["main"] + pad
        for r in lead[1:]:
            r.text = ""
    if new["detail"] != old["detail"]:
        rest_raw = "".join(r.text for r in rest)
        sep = SEP_RE.match(rest_raw).group()
        tail = rest_raw[len(rest_raw.rstrip()):] if old["detail"] else ""
        pos = 0
        for i, r in enumerate(rest):
            if pos + len(r.text) > len(sep) or i == len(rest) - 1:
                keep = r.text[:max(0, len(sep) - pos)]
                r.text = keep + new["detail"] + tail
                for later in rest[i + 1:]:
                    later.text = ""
                break
            pos += len(r.text)
        else:  # no detail runs at all: add one after the title
            if new["detail"]:
                p.add_run("  |  " + new["detail"])


def _set_skill(p, old: dict, new: dict) -> None:
    lead, _ = _split_runs(p)
    if new["label"] != old["label"] and lead:
        raw = "".join(r.text for r in lead)
        suffix = raw[len(raw.strip().rstrip(":").strip()):] or ": "  # ": " or ":" exactly as the original
        lead[0].text = new["label"] + suffix
        for r in lead[1:]:
            r.text = ""
    if new["value"] != old["value"]:
        _set_skill_value(p, new["value"])


def _apply(p, kind: str, old: dict, new: dict) -> None:
    if kind in TEXT_KINDS:
        if new["text"] != old.get("text"):
            _set_runs_text(p, new["text"])
    elif kind == "skill_line":
        _set_skill(p, old, new)
    elif kind in HEADER_KINDS:
        _set_header(p, old, new)


# ---------- structure (what the page edits) ----------

def _line(p: Para, doc_p) -> dict:
    return {"src": p.index, "kind": p.kind, "fields": fields_of(doc_p, p.kind),
            "locked": p.kind in LOCKED_KINDS, "text": p.text.strip()}


def structure(path: Path) -> dict:
    doc = Document(str(path))
    paras = classify(path)
    dps = doc.paragraphs
    top, sections = [], []
    sec = block = None
    for p in paras:
        line = _line(p, dps[p.index])
        if p.kind == "section_header":
            sec = {"header": line, "tail": [], "blocks": []}
            sections.append(sec)
            block = None
        elif sec is None:
            top.append(line)
        elif p.kind == "blank":
            (block["tail"] if block else sec["tail"]).append(line)
        elif p.kind in ("job_header", "project_header"):
            block = {"type": "entry", "head": line, "bullets": [], "tail": []}
            sec["blocks"].append(block)
        elif p.kind == "bullet" and block and block["type"] == "entry" and not block["tail"]:
            block["bullets"].append(line)
        else:
            block = {"type": "line", "head": line, "bullets": [], "tail": []}
            sec["blocks"].append(block)
    for sec in sections:  # spacing after a section's last block stays at the end of the section
        sec["end"] = sec["blocks"][-1].pop("tail") if sec["blocks"] else []
        for b in sec["blocks"]:
            b.setdefault("tail", [])
    # one template per kind, so the page can add a new line that looks exactly like the others
    templates = {}
    for p in paras:
        templates.setdefault(p.kind, p.index)
    return {"top": top, "sections": sections, "templates": templates, "token": token(path),
            "file": path.name, "has_tables": bool(doc.tables)}


def flatten(struct: dict) -> list[dict]:
    out = list(struct.get("top") or [])
    for s in struct.get("sections") or []:
        out.append(s["header"])
        out += s.get("tail") or []
        for b in s.get("blocks") or []:
            out.append(b["head"])
            out += (b.get("bullets") or []) + (b.get("tail") or [])
        out += s.get("end") or []
    return out


def _clean(kind: str, fields: dict) -> dict:
    keys = {"text"} if kind in TEXT_KINDS else {"label", "value"} if kind == "skill_line" else \
        {"main", "detail"} if kind in HEADER_KINDS else set()
    out = {}
    for k in keys:
        v = fields.get(k, "")
        if not isinstance(v, str):
            raise EditorError("Every field must be text.")
        v = " ".join(v.replace("\t", " ").split()) if k != "value" else ", ".join(
            x.strip() for x in v.replace("\n", ",").split(",") if x.strip())
        if len(v) > MAX_FIELD:
            raise EditorError(f"A line is too long ({len(v)} characters, max {MAX_FIELD}).")
        out[k] = v
    if kind == "section_header":
        out["text"] = out["text"].upper()  # the resume (and the tailoring step) use upper-case headers
    return out


def _plan(paras: list[Para], struct: dict) -> list[tuple[int, int | None, str, dict]]:
    """Validate the page's structure -> [(source index or template index, is_new, kind, fields)]."""
    by_index = {p.index: p for p in paras}
    lines = flatten(struct)
    if not lines:
        raise EditorError("The resume can't be empty.")
    used: set[int] = set()
    plan = []
    for ln in lines:
        kind = ln.get("kind")
        src, tpl = ln.get("src"), ln.get("template")
        if isinstance(src, int) and src in by_index and src not in used:
            if by_index[src].kind != kind:
                raise EditorError(f"Line {src} changed type; reload the editor.")
            used.add(src)
            plan.append((src, False, kind, ln.get("fields") or {}))
            continue
        base = tpl if isinstance(tpl, int) else src
        if not isinstance(base, int) or base not in by_index:
            raise EditorError("A new line has no valid template; reload the editor.")
        if by_index[base].kind != kind or kind in LOCKED_KINDS:
            raise EditorError(f"Can't create a new {kind} line from a {by_index[base].kind} line.")
        plan.append((base, True, kind, ln.get("fields") or {}))
    if not any(k == "name" for _, _, k, _ in plan):
        raise EditorError("Your name line can't be removed.")
    out = []
    for i, new, k, f in plan:
        f = _clean(k, f) if k not in LOCKED_KINDS and k != "blank" else {}
        if any(not v for key, v in f.items() if key != "detail"):
            raise EditorError(f"An empty {k.replace('_', ' ')} can't be saved. Type something or delete it.")
        out.append((i, new, k, f))
    return out


def build(src_path: Path, struct: dict, out_path: Path) -> None:
    doc = Document(str(src_path))
    if doc.tables:
        raise EditorError("This resume uses tables; edit it in Word instead.")
    paras = classify(src_path)
    plan = _plan(paras, struct)
    originals = list(doc.paragraphs)
    body = doc.element.body
    new_elems = []
    for idx, is_new, kind, fields in plan:
        p = originals[idx]
        old = fields_of(p, kind)
        if is_new:
            el = copy.deepcopy(p._p)
            p = Paragraph(el, p._parent)
            old = {k: "\0" for k in fields}  # force every field to be written
        _apply(p, kind, old, fields)
        new_elems.append(p._p)
    for p in originals:
        body.remove(p._p)
    anchor = body.sectPr
    for el in new_elems:
        if anchor is not None:
            anchor.addprevious(el)
        else:
            body.append(el)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


# ---------- checks shown next to the editor (warnings, never blocking except empty lines) ----------

def page_text(struct: dict) -> str:
    return "\n".join(line_text(ln["kind"], ln.get("fields") or {}, ln.get("text", "")) for ln in flatten(struct))


def jd_for(key: str) -> JDInfo | None:
    if key == "base":
        return None
    try:
        md = (resolve(key).parent / "jd.md").read_text(encoding="utf-8")
        m = re.search(r"## Parsed\s*```json\s*(.*?)\s*```", md, re.S)
        return JDInfo.model_validate(json.loads(m.group(1))) if m else None
    except Exception:
        return None


def checks(key: str, struct: dict, path: Path) -> dict:
    from .tailor import unbacked_in_text
    kb = KnowledgeBase.load(config.KB_DIR)
    original = {p.index: p for p in classify(path)}
    issues: list[dict] = []

    def add(level, msg, ref=None, fix=None):
        issues.append({"level": level, "msg": msg, "ref": ref, "fix": fix})

    facts = kb.full_context().replace(",", "")
    bullets, seen = [], {}
    for ln in flatten(struct):
        kind, f, ref = ln["kind"], ln.get("fields") or {}, ln.get("uid")
        if kind in LOCKED_KINDS or kind == "blank":
            continue
        for k, v in f.items():
            if not str(v).strip() and not (kind in HEADER_KINDS and k == "detail"):
                add("bad", f"An empty {kind.replace('_', ' ')} - type something or delete it.", ref)
                break
        text = line_text(kind, f)
        if kind == "bullet":
            bullets.append((ref, f.get("text", "")))
            if len(text) > MAX_BULLET:
                add("warn", f"Bullet is {len(text)} characters; keep it under {MAX_BULLET} (about 2 lines).", ref)
            if text and text[0].islower():
                add("info", "Bullet starts with a lower-case letter.", ref, "capitalize")
            low = text.lower().strip(" .")
            if low and low in seen:
                add("warn", "This bullet repeats another one.", ref)
            seen.setdefault(low, ref)
        if any("  " in str(v) or str(v) != str(v).strip() for v in f.values()):
            add("info", "Extra spaces.", ref, "tidy")
        src = ln.get("src")
        before = original[src].text if isinstance(src, int) and src in original and not ln.get("template") else ""
        new_nums = set(NUM_RE.findall(text.replace(",", ""))) - set(NUM_RE.findall(before.replace(",", "")))
        made_up = sorted(n for n in new_nums if n not in facts)
        if made_up:
            add("warn", f"{', '.join(made_up)} is not in your knowledge base. Make sure it's true.", ref)
    ended = [b for b in bullets if b[1].strip()]
    with_dot = [r for r, t in ended if t.rstrip().endswith(".")]
    if ended and 0 < len(with_dot) < len(ended):
        add("info", f"{len(with_dot)} of {len(ended)} bullets end with a full stop. Make them consistent.",
            None, "periods")
    for s in struct.get("sections") or []:
        title = (s["header"].get("fields") or {}).get("text", "")
        if not s.get("blocks"):
            add("warn", f"Section {title or '(untitled)'} is empty.", s["header"].get("uid"))
        if key == "base" and not any(w in title.upper() for w in KNOWN_SECTIONS):
            add("info", f"'{title}' isn't a section the tailoring step recognises "
                "(Experience, Projects, Skills, Education); it will leave that section as it is.",
                s["header"].get("uid"))
    text = page_text(struct)
    for claim in unbacked_in_text(kb, text):
        add("warn", f"{claim} is on the resume but your knowledge base has no work that backs it.")
    out = {"issues": issues, "score": None, "terms": []}
    jd = jd_for(key)
    if jd:
        rep = analyze(jd, kb, text)
        out["score"] = rep.score
        out["terms"] = [{"term": t.term, "kind": t.kind, "found": t.in_resume, "kb_status": t.kb_status}
                        for t in rep.terms]
    return out


# ---------- preview / save / versions ----------

def _versions_dir(path: Path) -> Path:
    return path.parent / ".versions"


def _pdf_for(path: Path) -> Path | None:
    return path.with_suffix(".pdf") if path.parent != config.BASE_RESUME.parent else None


def preview(key: str, struct: dict) -> dict:
    path = resolve(key)
    d = Path(tempfile.mkdtemp(prefix="jobagent_edit_"))
    out = d / path.name
    build(path, struct, out)
    pdf = d / (path.stem + ".pdf")
    pages = word_pages_and_pdf(out, pdf)
    if pdf.exists():
        old = PREVIEWS.get(key)
        PREVIEWS[key] = pdf
        if old and old.parent != d:
            shutil.rmtree(old.parent, ignore_errors=True)
    return {"pages": pages, "has_pdf": pdf.exists()}


def save(key: str, struct: dict, expected_token: str) -> dict:
    path = resolve(key)
    with _LOCK:
        if token(path) != expected_token:
            raise Conflict("The resume changed outside the editor (maybe in Word). Reload to see the "
                           "latest version; your edits are kept as a draft.")
        tmp = path.with_name(f".{path.stem}.saving.docx")
        build(path, struct, tmp)
        Document(str(tmp))  # make sure the new file opens before it replaces anything
        vdir = _versions_dir(path)
        vdir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = vdir / f"{stamp}.docx"
        n = 2
        while backup.exists():
            backup, n = vdir / f"{stamp}_{n}.docx", n + 1
        shutil.copy2(path, backup)
        try:
            os.replace(tmp, path)
        except PermissionError:
            tmp.unlink(missing_ok=True)
            backup.unlink(missing_ok=True)
            raise Conflict(f"{path.name} is open in another program (probably Word). Close it and save again.")
        for old in sorted(vdir.glob("*.docx"))[:-KEEP_VERSIONS]:
            old.unlink(missing_ok=True)
    return _after_write(key, path)


def _after_write(key: str, path: Path) -> dict:
    pdf = _pdf_for(path)
    pages = word_pages_and_pdf(path, pdf) if pdf else word_pages_and_pdf(path)
    pdf_ok = bool(pdf and pdf.exists() and pdf.stat().st_mtime >= path.stat().st_mtime - 1)
    return {"pages": pages, "pdf_updated": pdf_ok, "word": config.USE_WORD, "structure": structure(path)}


def versions(key: str) -> list[dict]:
    path = resolve(key)
    vdir = _versions_dir(path)
    if not vdir.is_dir():
        return []
    out = []
    for v in sorted(vdir.glob("*.docx"), reverse=True):
        out.append({"id": v.stem, "saved": time.strftime("%d %b %Y, %H:%M", time.localtime(v.stat().st_mtime)),
                    "size": v.stat().st_size})
    return out


def restore(key: str, version_id: str) -> dict:
    path = resolve(key)
    if not re.fullmatch(r"[\w\-]+", version_id):
        raise FileNotFoundError("Unknown version.")
    v = _versions_dir(path) / f"{version_id}.docx"
    if not v.is_file():
        raise FileNotFoundError("That version no longer exists.")
    with _LOCK:
        Document(str(v))
        current = _versions_dir(path) / f"{time.strftime('%Y%m%d-%H%M%S')}_before_restore.docx"
        shutil.copy2(path, current)
        try:
            shutil.copy(v, path)
        except PermissionError:
            current.unlink(missing_ok=True)
            raise Conflict(f"{path.name} is open in another program (probably Word). Close it and try again.")
    return _after_write(key, path)
