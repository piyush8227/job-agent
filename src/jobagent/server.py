"""Local web app for the job agent.

    uv run python -m jobagent.server            # opens http://127.0.0.1:8765 in your browser

Listens on 127.0.0.1 only: nothing is reachable from other machines.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import socket
import threading
import webbrowser
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import audit, browser, config, intake, outreach, person, pipeline, resume_editor, scout, tailor
from .jobs import Job, JobStore
from .kb import KB_LOCK, Experience, KnowledgeBase, Project
from .resume_doc import full_text

WEB_DIR = Path(__file__).parent / "web"
STATUSES = ["resume_ready", "applied", "interviewing", "offer", "rejected", "skipped"]

app = FastAPI(title="Job Agent", docs_url=None, redoc_url=None)
jobs = JobStore()
GRAPHS = {"intake": intake.build_graph(), "tailor": tailor.build_graph(), "scout": scout.build_graph(), "audit": audit.build_graph(), "outreach": outreach.build_graph(), "person": person.build_graph(), "pipeline": pipeline.build_graph()}


@app.middleware("http")
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": f"Server error: {exc}"})


def _kb() -> KnowledgeBase:
    try:
        return KnowledgeBase.load(config.KB_DIR)
    except Exception as exc:
        raise HTTPException(500, f"Could not read the knowledge base YAML: {exc}")


# ---------- overview + knowledge base ----------

def skill_rows(kb: KnowledgeBase, resume_text: str) -> list[dict]:
    from .match import in_text
    rows = []
    for s in kb.skills:
        hits = kb.evidence_for(s.name)
        if s.note and "NOT USED" in s.note.upper():
            status = "not_used"
        elif hits:
            status = "backed"
        elif s.note:
            status = "note"
        else:
            status = "unbacked"
        rows.append({"name": s.name, "category": s.category or "Other", "aliases": s.aliases, "note": s.note,
                     "status": status, "on_resume": in_text({s.name, *s.aliases}, resume_text),
                     "evidence": [{"id": a.id, "text": a.text,
                                   "source": p.company if isinstance(p, Experience) else p.name} for p, a in hits]})
    return rows


@app.get("/api/health")
def health():
    return {"ok": True, "word": config.USE_WORD, "has_key": bool(os.getenv("GOOGLE_API_KEY")),
            "model": config.GEMINI_MODEL, "fast_model": config.GEMINI_FAST_MODEL}


@app.get("/api/overview")
def overview():
    kb = _kb()
    resume_text = full_text(config.BASE_RESUME)
    skills = skill_rows(kb, resume_text)
    qs = intake.load_questions()
    apps = read_tracker()
    hidden = [a for _, a in kb.all_achievements() if not a.on_resume and a.ok_for_resume]
    return {
        "name": kb.profile.name, "headline": kb.profile.headline,
        "counts": {"experiences": len(kb.experience), "projects": len(kb.projects),
                   "achievements": sum(1 for _ in kb.all_achievements()), "skills": len(skills),
                   "backed": sum(s["status"] == "backed" for s in skills),
                   "hidden": len(hidden), "applications": len(apps)},
        "questions": {s: sum(q.get("status") == s for q in qs) for s in ("open", "skipped", "answered")},
        "risky": [s for s in skills if s["on_resume"] and s["status"] in ("unbacked", "not_used")],
        "recent": apps[-5:][::-1],
        "issues": kb.check(),
    }


@app.get("/api/kb")
def kb_view():
    kb = _kb()
    data = kb.model_dump(mode="json")
    data["skills"] = skill_rows(kb, full_text(config.BASE_RESUME))
    data["notes"] = [{"index": i, **n} for i, n in enumerate(data["notes"])]
    return data


class ToggleIn(BaseModel):
    id: str
    ok_for_resume: bool


@app.post("/api/kb/toggle")
def kb_toggle(body: ToggleIn):
    with KB_LOCK:
        kb = _kb()
        for parent in kb.parents():
            if parent.id == body.id:
                parent.ok_for_resume = body.ok_for_resume
                break
            ach = next((a for a in parent.achievements if a.id == body.id), None)
            if ach:
                ach.ok_for_resume = body.ok_for_resume
                break
        else:
            raise HTTPException(404, f"No experience, project or achievement with id {body.id}")
        kb.save(config.KB_DIR)
    return {"ok": True}


@app.delete("/api/kb/notes/{index}")
def kb_delete_note(index: int):
    with KB_LOCK:
        kb = _kb()
        if not 0 <= index < len(kb.notes):
            raise HTTPException(404, "That note no longer exists. Refresh the page.")
        removed = kb.notes.pop(index)
        kb.save(config.KB_DIR)
    return {"ok": True, "removed": removed.text}


# ---------- interview ----------

@app.get("/api/questions")
def questions():
    return [{"id": q["id"], "status": q.get("status", "open"), "question": " ".join(q["question"].split())}
            for q in intake.load_questions()]


class QStatusIn(BaseModel):
    status: str = Field(pattern="^(open|skipped|answered)$")


@app.post("/api/questions/{qid}/status")
def question_status(qid: str, body: QStatusIn):
    if not any(q["id"] == qid for q in intake.load_questions()):
        raise HTTPException(404, "Unknown question")
    intake.mark_question(qid, body.status)
    return {"ok": True}


class IntakeIn(BaseModel):
    answer: str = Field(min_length=3, max_length=8000)
    question_id: str | None = None


@app.post("/api/intake/start")
def intake_start(body: IntakeIn):
    if body.question_id and not any(q["id"] == body.question_id for q in intake.load_questions()):
        raise HTTPException(404, "Unknown question")
    job = jobs.add(Job("intake", GRAPHS["intake"], {"question_id": body.question_id}))
    job.start({"mode": "single", "question_id": body.question_id, "prefill": body.answer})
    return job.snapshot()


# ---------- tailoring ----------

class TailorIn(BaseModel):
    jd_text: str = Field(min_length=200, max_length=30000)
    company: str | None = Field(None, max_length=120)
    role: str | None = Field(None, max_length=160)
    url: str | None = Field(None, max_length=600)


@app.post("/api/tailor/start")
def tailor_start(body: TailorIn):
    if not config.BASE_RESUME.exists():
        raise HTTPException(400, f"Base resume not found at {config.BASE_RESUME}")
    job = jobs.add(Job("tailor", GRAPHS["tailor"], {"company": body.company, "role": body.role}))
    job.start({k: (v.strip() if isinstance(v, str) and v.strip() else None) for k, v in body.model_dump().items()}
              | {"jd_text": body.jd_text.strip()})
    return job.snapshot()


# ---------- jobs ----------

def _job(job_id: str) -> Job:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "This session has expired (the app was restarted). Please start again.")
    return job


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, since: int = 0):
    return _job(job_id).snapshot(since)


class ResumeIn(BaseModel):
    value: str = Field(min_length=1, max_length=4000)


@app.post("/api/jobs/{job_id}/resume")
def job_resume(job_id: str, body: ResumeIn):
    job = _job(job_id)
    try:
        job.resume(body.value)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return job.snapshot()


@app.get("/api/jobs/{job_id}/draft.pdf")
def job_draft_pdf(job_id: str):
    job = _job(job_id)
    pdf = job.graph.get_state(job.config).values.get("draft_pdf")
    if not pdf or not Path(pdf).exists():
        raise HTTPException(404, "No PDF preview (MS Word is needed to render one).")
    return FileResponse(pdf, media_type="application/pdf", content_disposition_type="inline")


# ---------- applications ----------

def read_tracker() -> list[dict]:
    path = config.TRACKER_CSV
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        folder = config.APPLICATIONS_DIR / (r.get("folder") or "")
        r["files"] = sorted(p.name for p in folder.iterdir() if p.is_file() and not p.name.startswith((".", "~$")))             if r.get("folder") and folder.is_dir() else []
    return rows


@app.get("/api/applications")
def applications():
    return {"rows": read_tracker()[::-1], "statuses": STATUSES}


class AppStatusIn(BaseModel):
    status: str


@app.post("/api/applications/{folder}/status")
def application_status(folder: str, body: AppStatusIn):
    if body.status not in STATUSES:
        raise HTTPException(400, "Unknown status")
    rows = read_tracker()
    if not any(r["folder"] == folder for r in rows):
        raise HTTPException(404, "Unknown application")
    update_tracker(folder, status=body.status)
    return {"ok": True}


def update_tracker(folder: str, **values) -> None:
    with KB_LOCK:
        rows = read_tracker()
        for r in rows:
            if r["folder"] == folder:
                r.update({k: str(v) for k, v in values.items()})
        tmp = config.TRACKER_CSV.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=tailor.TRACKER_FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, config.TRACKER_CSV)  # atomic: never leaves a half-written tracker


def _app_file(folder: str, name: str) -> Path:
    base = config.APPLICATIONS_DIR.resolve()
    path = (base / folder / name).resolve()
    if base not in path.parents or not path.is_file():
        raise HTTPException(404, "File not found")
    return path


@app.get("/api/files/{folder}/{name}")
def app_file(folder: str, name: str):
    path = _app_file(folder, name)
    inline = path.suffix.lower() in (".pdf", ".md")
    return FileResponse(path, filename=None if inline else path.name,
                        content_disposition_type="inline" if inline else "attachment")


class OpenIn(BaseModel):
    folder: str
    name: str | None = None


@app.post("/api/open")
def open_path(body: OpenIn):
    base = config.APPLICATIONS_DIR.resolve()
    target = _app_file(body.folder, body.name) if body.name else (base / body.folder).resolve()
    if base not in target.parents or not target.exists():
        raise HTTPException(404, "Not found")
    if not hasattr(os, "startfile"):
        raise HTTPException(400, "Opening files is only supported on Windows")
    os.startfile(target)  # type: ignore[attr-defined]
    return {"ok": True}


# ---------- resume editor ----------

def _editor(fn):
    try:
        return fn()
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc) or "Not found")
    except resume_editor.EditorError as exc:
        raise HTTPException(400, str(exc))
    except resume_editor.Conflict as exc:
        raise HTTPException(409, str(exc))
    except PermissionError:
        raise HTTPException(409, "The file is open in another program (probably Word). Close it and try again.")


@app.get("/api/resumes")
def resumes():
    out = []
    if config.BASE_RESUME.exists():
        out.append({"key": "base", "title": "Base resume", "sub": "The starting point for every new tailored resume",
                    "file": config.BASE_RESUME.name, "modified": config.BASE_RESUME.stat().st_mtime, "base": True})
    for r in read_tracker()[::-1]:
        try:
            path = resume_editor.resolve(r.get("folder") or "")
        except FileNotFoundError:
            continue
        out.append({"key": r["folder"], "title": r["company"], "sub": r["role"], "status": r.get("status"),
                    "match": r.get("match_after"), "file": path.name, "modified": path.stat().st_mtime,
                    "versions": len(resume_editor.versions(r["folder"]))})
    return out


def _meta(key: str) -> dict:
    if key == "base":
        return {"title": "Base resume", "sub": "Changes here apply to every resume tailored from now on. "
                "Resumes you already saved are not changed.", "base": True}
    row = next((r for r in read_tracker() if r["folder"] == key), {})
    return {"title": row.get("company") or key, "sub": row.get("role") or "", "base": False,
            "match_before": row.get("match_before"), "match_after": row.get("match_after"),
            "job_url": row.get("job_url"), "status": row.get("status")}


@app.get("/api/resumes/{key}")
def resume_get(key: str):
    def go():
        path = resume_editor.resolve(key)
        st = resume_editor.structure(path)
        pdf = path.with_suffix(".pdf")
        return {"key": key, **_meta(key), "structure": st, "checks": resume_editor.checks(key, st, path),
                "versions": resume_editor.versions(key), "word": config.USE_WORD,
                "pdf": f"/api/files/{key}/{pdf.name}" if key != "base" and pdf.exists() else None}
    return _editor(go)


class StructIn(BaseModel):
    structure: dict
    token: str | None = Field(None, max_length=64)


@app.post("/api/resumes/{key}/check")
def resume_check(key: str, body: StructIn):
    return _editor(lambda: resume_editor.checks(key, body.structure, resume_editor.resolve(key)))


@app.post("/api/resumes/{key}/preview")
def resume_preview(key: str, body: StructIn):
    def go():
        res = resume_editor.preview(key, body.structure)
        if not res["has_pdf"] and not config.USE_WORD:
            res["note"] = "MS Word is needed to render a preview."
        return res
    return _editor(go)


@app.get("/api/resumes/{key}/preview.pdf")
def resume_preview_pdf(key: str):
    pdf = resume_editor.PREVIEWS.get(key)
    if not pdf or not pdf.exists():
        raise HTTPException(404, "No preview yet. Click Preview first.")
    return FileResponse(pdf, media_type="application/pdf", content_disposition_type="inline")


def _after_save(key: str, res: dict) -> dict:
    st = res["structure"]
    path = resume_editor.resolve(key)
    res["checks"] = resume_editor.checks(key, st, path)
    if key != "base" and res["checks"]["score"] is not None:
        update_tracker(key, match_after=res["checks"]["score"])
    res["versions"] = resume_editor.versions(key)
    return res


@app.post("/api/resumes/{key}/save")
def resume_save(key: str, body: StructIn):
    if not body.token:
        raise HTTPException(400, "Missing version token; reload the editor.")
    return _editor(lambda: _after_save(key, resume_editor.save(key, body.structure, body.token)))


@app.get("/api/resumes/{key}/versions")
def resume_versions(key: str):
    return _editor(lambda: resume_editor.versions(key))


class RestoreIn(BaseModel):
    id: str = Field(min_length=1, max_length=80)


@app.post("/api/resumes/{key}/restore")
def resume_restore(key: str, body: RestoreIn):
    return _editor(lambda: _after_save(key, resume_editor.restore(key, body.id)))


# ---------- LinkedIn browser (read-only) ----------

def _browser_call(fn):
    from .browser import BrowserError
    try:
        return fn()
    except BrowserError as exc:
        raise HTTPException(400, str(exc))
    except TimeoutError:
        raise HTTPException(504, "Chrome took too long to respond. Try again.")
    except Exception as exc:
        raise HTTPException(500, f"Browser error: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")


@app.get("/api/linkedin/status")
def linkedin_status():
    return _browser_call(lambda: browser.get_agent().status())


@app.post("/api/linkedin/launch")
def linkedin_launch():
    return _browser_call(lambda: browser.get_agent().launch())


@app.post("/api/linkedin/check")
def linkedin_check():
    return _browser_call(lambda: browser.get_agent().check_login())


class ReadIn(BaseModel):
    url: str = Field(min_length=10, max_length=1000)


@app.post("/api/linkedin/read")
def linkedin_read(body: ReadIn):
    if not browser.is_allowed(body.url.strip()):
        raise HTTPException(400, "Only https://www.linkedin.com pages can be read.")
    return _browser_call(lambda: browser.get_agent().read(body.url.strip()))


# ---------- job scout ----------

@app.get("/api/scout/defaults")
def scout_defaults():
    prefs = _kb().profile.preferences
    locs = [l for l in prefs.locations if not l.lower().startswith("remote")][:2]
    return {"keywords": prefs.target_roles[:3] or ["Machine Learning Engineer"], "locations": locs or [""],
            "days": 1, "max_jobs": 10, "max_allowed": scout.MAX_JOBS, "pace": list(browser.PACE)}


class ScoutIn(BaseModel):
    keywords: list[str] = Field(min_length=1, max_length=6)
    locations: list[str] = Field(default_factory=lambda: [""], max_length=4)
    days: int = Field(1, ge=1, le=30)
    max_jobs: int = Field(10, ge=1, le=scout.MAX_JOBS)
    include_seen: bool = False


@app.post("/api/scout/start")
def scout_start(body: ScoutIn):
    keywords = [k.strip()[:80] for k in body.keywords if k.strip()]
    if not keywords:
        raise HTTPException(422, "Add at least one search term.")
    locations = [l.strip()[:60] for l in body.locations] or [""]
    queries = [{"keywords": k, "location": l} for k in keywords for l in locations][:6]
    st = _browser_call(lambda: browser.get_agent().status())
    if st["state"] != "signed_in":
        raise HTTPException(400, "Connect LinkedIn first (LinkedIn screen: Open Chrome and sign in).")
    scan_id = scout.new_scan_id()
    job = jobs.add(Job("scout", GRAPHS["scout"], {"scan_id": scan_id, "queries": queries}))
    job.start({"scan_id": scan_id, "queries": queries, "days": body.days if body.days in (1, 7, 30) else 1,
               "max_jobs": body.max_jobs, "include_seen": body.include_seen})
    return job.snapshot()


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str):
    job = _job(job_id)
    if job.status != "running":
        raise HTTPException(409, f"job is {job.status}")
    job.cancel()
    return {"ok": True}


@app.get("/api/scans")
def scans():
    return scout.list_scans()


@app.get("/api/scans/{scan_id}")
def scan(scan_id: str):
    data = scout.load_scan(scan_id)
    if data is None:
        raise HTTPException(404, "Scan not found")
    seen = scout.load_seen()
    for j in data["jobs"]:
        j["dismissed"] = bool(seen.get(j["id"], {}).get("dismissed"))
    return data


@app.get("/api/scans/{scan_id}/shots/{name}")
def scan_shot(scan_id: str, name: str):
    if not re.fullmatch(r"[\w-]+", scan_id) or not re.fullmatch(r"\d+\.jpg", name):
        raise HTTPException(404, "Not found")
    path = scout.scans_dir() / scan_id / "shots" / name
    if not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="image/jpeg")


class DismissIn(BaseModel):
    dismissed: bool = True


@app.post("/api/seen/{job_id}/dismiss")
def dismiss(job_id: str, body: DismissIn):
    if not job_id.isdigit():
        raise HTTPException(400, "Bad job id")
    entry = scout.load_seen().get(job_id, {})
    scout.mark_seen({job_id: {**entry, "dismissed": body.dismissed}})
    return {"ok": True}


# ---------- profile audit ----------

@app.post("/api/audit/start")
def audit_start():
    st = _browser_call(lambda: browser.get_agent().status())
    if st["state"] != "signed_in":
        raise HTTPException(400, "Connect LinkedIn first (LinkedIn screen: Open Chrome and sign in).")
    audit_id = audit.new_audit_id()
    job = jobs.add(Job("audit", GRAPHS["audit"], {"audit_id": audit_id}))
    job.start({"audit_id": audit_id})
    return job.snapshot()


@app.post("/api/audits/{audit_id}/rescore")
def audit_rescore(audit_id: str):
    """Re-compare the saved profile snapshot with the current knowledge base: no LinkedIn pages used."""
    old = audit.load_audit(audit_id)
    if old is None:
        raise HTTPException(404, "Audit not found")
    new_id = audit.new_audit_id()
    job = jobs.add(Job("audit", GRAPHS["audit"], {"audit_id": new_id}))
    job.start({"audit_id": new_id, "snapshot": old["snapshot"], "rescored_from": audit_id})
    return job.snapshot()


@app.get("/api/audits")
def audits():
    return audit.list_audits()


@app.get("/api/audits/{audit_id}")
def audit_get(audit_id: str):
    data = audit.load_audit(audit_id)
    if data is None:
        raise HTTPException(404, "Audit not found")
    return data


@app.get("/api/audits/{audit_id}/shots/{name}")
def audit_shot(audit_id: str, name: str):
    if not re.fullmatch(r"[\w-]+", audit_id) or not re.fullmatch(r"[a-z]+\.jpg", name):
        raise HTTPException(404, "Not found")
    path = audit.audits_dir() / audit_id / "shots" / name
    if not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="image/jpeg")


# ---------- outreach ----------

@app.get("/api/outreach/targets")
def outreach_targets():
    """Jobs worth reaching out for: strong/good/stretch scout results and tracked applications."""
    out, seen = [], set()
    for s in scout.list_scans():
        for j in (scout.load_scan(s["id"]) or {}).get("jobs", []):
            v = j["assessment"]["verdict"]
            if v == "skip" or j["id"] in seen:
                continue
            seen.add(j["id"])
            out.append({"source": "scout", "verdict": v, "score": j["assessment"]["score"], "company": j["reading"]["company"],
                        "role": j["reading"]["title"], "job_id": j["id"], "url": j["url"], "description": j.get("description", "")[:6000]})
    for r in read_tracker():
        m = re.search(r"/jobs/view/(\d+)", r.get("job_url") or "")
        if m and m.group(1) in seen:
            continue
        out.append({"source": "application", "verdict": r.get("status"), "score": float(r.get("match_after") or 0),
                    "company": r["company"], "role": r["role"], "job_id": m.group(1) if m else None, "url": r.get("job_url") or None,
                    "description": ""})
    order = {"strong": 0, "good": 1, "stretch": 2}
    out.sort(key=lambda x: (order.get(x["verdict"], 3), -x["score"]))
    return out[:40]


class OutreachIn(BaseModel):
    company: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=2, max_length=160)
    job_id: str | None = Field(None, pattern=r"^\d{5,15}$")
    url: str | None = Field(None, max_length=600)
    description: str = Field("", max_length=20000)


@app.post("/api/outreach/start")
def outreach_start(body: OutreachIn):
    st = _browser_call(lambda: browser.get_agent().status())
    if st["state"] != "signed_in":
        raise HTTPException(400, "Connect LinkedIn first (LinkedIn screen: Open Chrome and sign in).")
    oid = outreach.new_id(body.company)
    job = jobs.add(Job("outreach", GRAPHS["outreach"], {"oid": oid, "company": body.company}))
    job.start({"oid": oid, "job": body.model_dump()})
    return job.snapshot()


class PersonIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=person.MAX_PEOPLE)
    purpose: str = "networking"
    company: str | None = Field(None, max_length=120)
    role: str | None = Field(None, max_length=160)
    job_id: str | None = Field(None, pattern=r"^\d{5,15}$")
    url: str | None = Field(None, max_length=600)
    description: str = Field("", max_length=20000)
    note: str = Field("", max_length=500)


@app.post("/api/outreach/person/start")
def outreach_person_start(body: PersonIn):
    urls = list(dict.fromkeys(u.strip() for u in body.urls if u.strip()))
    bad = [u for u in urls if not person.profile_slug(u)]
    if not urls or bad:
        raise HTTPException(400, f"Not a LinkedIn profile link: {bad[0] if bad else '(empty)'}. "
                                 "Use links like https://www.linkedin.com/in/name/")
    if body.purpose not in person.PURPOSES:
        raise HTTPException(400, "Unknown purpose")
    st = _browser_call(lambda: browser.get_agent().status())
    if st["state"] != "signed_in":
        raise HTTPException(400, "Connect LinkedIn first (LinkedIn screen: Open Chrome and sign in).")
    oid = person.new_id(urls)
    job = {k: getattr(body, k) for k in ("company", "role", "job_id", "url", "description")} if body.role else {}
    j = jobs.add(Job("outreach", GRAPHS["person"], {"oid": oid, "company": "person"}))
    j.start({"oid": oid, "urls": urls, "purpose": body.purpose, "job": job, "note": body.note.strip()})
    return j.snapshot()


@app.get("/api/outreach")
def outreach_list():
    return outreach.list_all()


@app.get("/api/outreach/{oid}")
def outreach_get(oid: str):
    rec = outreach.load(oid)
    if rec is None:
        raise HTTPException(404, "Not found")
    return rec


class ContactStatusIn(BaseModel):
    status: str


@app.post("/api/outreach/{oid}/contacts/{idx}/status")
def outreach_status(oid: str, idx: int, body: ContactStatusIn):
    if body.status not in outreach.STATUSES:
        raise HTTPException(400, "Unknown status")
    rec = outreach.load(oid)
    if rec is None or not 0 <= idx < len(rec["contacts"]):
        raise HTTPException(404, "Not found")
    rec["contacts"][idx]["status"] = body.status
    outreach.save_record(rec)
    return {"ok": True}


class RewriteIn(BaseModel):
    instruction: str = Field(min_length=3, max_length=500)


@app.post("/api/outreach/{oid}/contacts/{idx}/rewrite")
def outreach_rewrite(oid: str, idx: int, body: RewriteIn):
    try:
        return outreach.rewrite_one(oid, idx, body.instruction)
    except KeyError:
        raise HTTPException(404, "Not found")
    except Exception as exc:
        from .jobs import _friendly
        raise HTTPException(502, _friendly(exc))


@app.get("/api/outreach/{oid}/shots/{name}")
def outreach_shot(oid: str, name: str):
    if not re.fullmatch(r"[\w-]+", oid) or not re.fullmatch(r"[a-z0-9]+\.jpg", name):
        raise HTTPException(404, "Not found")
    path = outreach.outreach_dir() / oid / "shots" / name
    if not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="image/jpeg")


# ---------- autopilot (full pipeline) ----------

class PipelineIn(ScoutIn):
    tailor: bool = True
    outreach: bool = True
    expected_picks: int = Field(3, ge=0, le=10)


@app.post("/api/pipeline/start")
def pipeline_start(body: PipelineIn):
    keywords = [k.strip()[:80] for k in body.keywords if k.strip()]
    if not keywords:
        raise HTTPException(422, "Add at least one search term.")
    locations = [l.strip()[:60] for l in body.locations] or [""]
    queries = [{"keywords": k, "location": l} for k in keywords for l in locations][:6]
    st = _browser_call(lambda: browser.get_agent().status())
    if st["state"] != "signed_in":
        raise HTTPException(400, "Connect LinkedIn first (LinkedIn screen: Open Chrome and sign in).")
    need = pipeline.estimate_pages(body.max_jobs, len(queries), body.expected_picks if body.outreach else 0)
    left = st["usage"]["cap"] - st["usage"]["pages"]
    if need > left:
        raise HTTPException(400, f"This run needs about {need} LinkedIn pages but only {left} are left today. "
                                 "Read fewer jobs, turn off outreach, or run it tomorrow.")
    run_id = pipeline.new_run_id()
    job = jobs.add(Job("pipeline", GRAPHS["pipeline"], {"run_id": run_id, "estimate": need}))
    job.start({"run_id": run_id, "settings": {"queries": queries, "days": body.days if body.days in (1, 7, 30) else 1,
                                               "max_jobs": body.max_jobs, "include_seen": body.include_seen,
                                               "tailor": body.tailor, "outreach": body.outreach}})
    return job.snapshot()


@app.get("/api/pipeline/{job_id}/draft.pdf")
def pipeline_draft_pdf(job_id: str):
    job = _job(job_id)
    pdf = pipeline.draft_pdf(job.graph.get_state(job.config).values)
    if not pdf or not Path(pdf).exists():
        raise HTTPException(404, "No PDF preview (MS Word is needed to render one).")
    return FileResponse(pdf, media_type="application/pdf", content_disposition_type="inline")


@app.get("/api/runs")
def runs():
    return pipeline.list_runs()


@app.get("/api/runs/{run_id}")
def run_get(run_id: str):
    r = pipeline.load_run(run_id)
    if r is None:
        raise HTTPException(404, "Run not found")
    return r


# ---------- static UI ----------

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


def _free_port(start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit("No free port found")


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="Job Agent web app")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    port = _free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    print(f"Job Agent running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
