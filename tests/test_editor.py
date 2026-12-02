"""Resume editor: section structure, saving edits without breaking formatting, checks, versions, conflicts."""

import copy
import csv
import json
import os
import shutil

import pytest
from docx import Document
from fastapi.testclient import TestClient

from jobagent import config, resume_editor
from jobagent.resume_doc import classify, full_text
from jobagent.server import app

client = TestClient(app)
FOLDER = "EditCo__ML_Engineer"
JD = {"company": "EditCo", "role": "ML Engineer", "location": "Pune", "work_mode": "hybrid", "years_required": "2+",
      "education": None, "skills": [{"name": "Python", "importance": "required", "kb_skill": "Python"},
                                    {"name": "Power BI", "importance": "required", "kb_skill": None},
                                    {"name": "Kubernetes", "importance": "preferred", "kb_skill": None}],
      "keywords": ["computer vision"], "responsibilities": [], "red_flags": []}


@pytest.fixture
def app_folder(data_dir):
    """A saved application (as the tailor step leaves it): resume .docx, jd.md and a tracker row."""
    folder = config.APPLICATIONS_DIR / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copy(config.BASE_RESUME, folder / "Alex_Rivera_Resume.docx")
    (folder / "jd.md").write_text(f"# ML Engineer @ EditCo\n\n## Parsed\n```json\n{json.dumps(JD)}\n```\n\n## Original text\n\nx\n",
                                  encoding="utf-8")
    tracker_backup = config.TRACKER_CSV.read_bytes() if config.TRACKER_CSV.exists() else None
    new = not config.TRACKER_CSV.exists() or config.TRACKER_CSV.stat().st_size == 0
    with config.TRACKER_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date_found", "company", "role", "location", "job_url", "match_before",
                                          "match_after", "status", "folder", "notes"])
        if new:
            w.writeheader()
        w.writerow({"date_found": "2026-11-28", "company": "EditCo", "role": "ML Engineer", "match_before": "30.0",
                    "match_after": "40.0", "status": "resume_ready", "folder": FOLDER})
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
    if tracker_backup is None:
        config.TRACKER_CSV.unlink(missing_ok=True)
    else:
        config.TRACKER_CSV.write_bytes(tracker_backup)


def get(key=FOLDER):
    r = client.get(f"/api/resumes/{key}")
    assert r.status_code == 200, r.text
    return r.json()


def save(st, key=FOLDER, token=None):
    return client.post(f"/api/resumes/{key}/save", json={"structure": st, "token": token or st["token"]})


def runs(path):
    return [[(r.text, bool(r.bold), bool(r.italic)) for r in p.runs] for p in Document(str(path)).paragraphs]


def section(st, word):
    return next(s for s in st["sections"] if word in s["header"]["fields"]["text"])


def test_structure_splits_resume_into_sections(app_folder):
    d = get()
    st = d["structure"]
    kinds = [ln["kind"] for ln in st["top"]]
    assert kinds[:3] == ["name", "headline", "contact"] and st["top"][2]["locked"]
    titles = [s["header"]["fields"]["text"] for s in st["sections"]]
    assert any("EXPERIENCE" in t for t in titles) and any("SKILL" in t for t in titles)
    job = section(st, "EXPERIENCE")["blocks"][0]
    assert job["type"] == "entry" and job["head"]["kind"] == "job_header" and job["bullets"]
    assert job["head"]["fields"]["main"] and job["head"]["fields"]["detail"]  # title and dates split apart
    skill = section(st, "SKILL")["blocks"][0]["head"]
    assert skill["kind"] == "skill_line" and skill["fields"]["label"] and "," in skill["fields"]["value"]
    assert d["checks"]["score"] is not None and d["title"] == "EditCo"
    assert {t["term"] for t in d["checks"]["terms"]} >= {"Python", "Power BI"}


def test_unchanged_save_keeps_every_run(app_folder):
    path = app_folder / "Alex_Rivera_Resume.docx"
    before = runs(path)
    r = save(get()["structure"])
    assert r.status_code == 200, r.text
    assert runs(path) == before
    assert len(r.json()["versions"]) == 1
    rows = client.get("/api/applications").json()["rows"]
    assert all(not f.startswith(".") for row in rows for f in row["files"])  # .versions stays hidden


def test_edits_reorder_add_delete_keep_formatting(app_folder):
    path = app_folder / "Alex_Rivera_Resume.docx"
    st = get()["structure"]
    exp, skills = section(st, "EXPERIENCE"), section(st, "SKILL")
    job = exp["blocks"][0]
    job["head"]["fields"]["detail"] = "Jun 2024 - Present"
    job["bullets"][0]["fields"]["text"] = "Rewritten first bullet about Python pipelines."
    removed = job["bullets"].pop()["fields"]["text"]
    job["bullets"].insert(1, {"src": None, "template": job["bullets"][0]["src"], "kind": "bullet",
                              "fields": {"text": "Added a brand new bullet."}})
    skills["blocks"].append({"type": "line", "head": {"src": None, "template": st["templates"]["skill_line"],
                             "kind": "skill_line", "fields": {"label": "BI Tools", "value": "Power BI ,  Excel"}},
                             "bullets": [], "tail": []})
    st["sections"].remove(skills)
    st["sections"].insert(0, skills)  # skills first now
    r = save(st)
    assert r.status_code == 200, r.text

    text = full_text(path)
    assert "Rewritten first bullet" in text and "Added a brand new bullet." in text and removed not in text
    assert text.index("SKILLS") < text.index("EXPERIENCE")
    doc = Document(str(path))
    new_b = next(p for p in doc.paragraphs if p.text == "Added a brand new bullet.")
    assert new_b._p.pPr.numPr is not None  # still a real bullet with the same numbering
    bi = next(p for p in doc.paragraphs if p.text.startswith("BI Tools"))
    assert bi.runs[0].bold and bi.text == "BI Tools: Power BI, Excel"  # bold label, cleaned value
    header = next(p for p in doc.paragraphs if "Jun 2024 - Present" in p.text)
    assert "\t" in header.text and any(r.italic and r.text == "Jun 2024 - Present" for r in header.runs)
    kinds = {p.kind for p in classify(path)}
    assert {"job_header", "bullet", "skill_line", "section_header"} <= kinds  # tailoring can still read it

    # the reloaded structure reflects the edit, and the match score went up (Power BI now present)
    d = r.json()
    assert d["checks"]["score"] > 0 and any(t["term"] == "Power BI" and t["found"] for t in d["checks"]["terms"])
    row = next(x for x in client.get("/api/applications").json()["rows"] if x["folder"] == FOLDER)
    assert float(row["match_after"]) == d["checks"]["score"]


def test_section_title_upper_and_new_entry(app_folder):
    st = get()["structure"]
    proj = section(st, "PROJECT")
    tpl = proj["blocks"][0]["head"]["src"]
    proj["header"]["fields"]["text"] = "Selected projects"
    proj["blocks"].append({"type": "entry", "head": {"src": None, "template": tpl, "kind": "project_header",
                                                     "fields": {"main": "Job Agent", "detail": "LangGraph, Gemini"}},
                           "bullets": [{"src": None, "template": st["templates"]["bullet"], "kind": "bullet",
                                        "fields": {"text": "Built a local job-search assistant."}}], "tail": []})
    assert save(st).status_code == 200
    text = full_text(app_folder / "Alex_Rivera_Resume.docx")
    assert "SELECTED PROJECTS" in text and "Job Agent" in text and "LangGraph, Gemini" in text


def test_checks_flag_problems(app_folder):
    st = get()["structure"]
    job = section(st, "EXPERIENCE")["blocks"][0]
    uid_empty, uid_num, uid_long = "a1", "a2", "a3"
    job["bullets"][0].update(uid=uid_empty, fields={"text": "   "})
    job["bullets"][1].update(uid=uid_num, fields={"text": "Cut latency by 87% for 4000 users"})
    job["bullets"][2].update(uid=uid_long, fields={"text": "Built " + "very " * 60 + "long."})
    res = client.post(f"/api/resumes/{FOLDER}/check", json={"structure": st}).json()
    by_ref = {}
    for i in res["issues"]:
        by_ref.setdefault(i["ref"], []).append(i)
    assert by_ref[uid_empty][0]["level"] == "bad"
    assert any("87" in i["msg"] and "4000" in i["msg"] for i in by_ref[uid_num])
    assert any("characters" in i["msg"] for i in by_ref[uid_long])
    assert any(i["fix"] == "periods" for i in res["issues"])  # one bullet without a full stop now
    r = save(st)  # the page refuses to save an empty line, and so does the server
    assert r.status_code == 400 and "empty" in r.json()["detail"]


def test_stale_token_and_bad_input(app_folder):
    st = get()["structure"]
    r = save(st, token="0" * 20)
    assert r.status_code == 409 and "changed outside" in r.json()["detail"]
    bad = copy.deepcopy(st)
    bad["top"] = [ln for ln in bad["top"] if ln["kind"] != "name"]
    assert save(bad).status_code == 400
    bad = copy.deepcopy(st)
    section(bad, "EXPERIENCE")["blocks"][0]["bullets"].append({"src": None, "template": 99999, "kind": "bullet", "fields": {"text": "x"}})
    assert save(bad).status_code == 400
    bad = copy.deepcopy(st)
    bad["top"][0]["kind"] = "bullet"  # a line can't change type
    assert save(bad).status_code == 400
    assert client.get("/api/resumes/Nope__Folder").status_code == 404
    assert client.get("/api/resumes/..%2F..%2Fknowledge_base").status_code == 404
    assert client.post(f"/api/resumes/{FOLDER}/save", json={"structure": st}).status_code == 400  # no token


def test_versions_and_restore(app_folder):
    path = app_folder / "Alex_Rivera_Resume.docx"
    original = full_text(path)
    st = get()["structure"]
    section(st, "EXPERIENCE")["blocks"][0]["bullets"][0]["fields"]["text"] = "Version two bullet."
    assert save(st).status_code == 200
    vs = client.get(f"/api/resumes/{FOLDER}/versions").json()
    assert len(vs) == 1
    r = client.post(f"/api/resumes/{FOLDER}/restore", json={"id": vs[0]["id"]})
    assert r.status_code == 200, r.text
    assert full_text(path) == original
    assert len(r.json()["versions"]) == 2  # the edited file was kept before restoring
    assert client.post(f"/api/resumes/{FOLDER}/restore", json={"id": "../../x"}).status_code == 404


def test_file_locked_by_word_is_reported_and_nothing_breaks(app_folder, monkeypatch):
    path = app_folder / "Alex_Rivera_Resume.docx"
    before = path.read_bytes()
    st = get()["structure"]
    section(st, "EXPERIENCE")["blocks"][0]["bullets"][0]["fields"]["text"] = "Should not land."

    def locked(*a, **k):
        raise PermissionError("in use")
    monkeypatch.setattr(resume_editor.os, "replace", locked)
    r = save(st)
    assert r.status_code == 409 and "Word" in r.json()["detail"]
    assert path.read_bytes() == before
    assert not list(app_folder.glob(".*.saving.docx"))
    assert client.get(f"/api/resumes/{FOLDER}/versions").json() == []


def test_base_resume_editable_and_listed(data_dir):
    backup = config.BASE_RESUME.read_bytes()
    try:
        listing = client.get("/api/resumes").json()
        assert listing[0]["key"] == "base"
        d = get("base")
        assert d["base"] and d["checks"]["score"] is None
        st = d["structure"]
        st["top"][1]["fields"]["text"] = "ML Engineer | Python | NLP"
        r = save(st, key="base")
        assert r.status_code == 200, r.text
        assert "ML Engineer | Python | NLP" in full_text(config.BASE_RESUME)
        assert r.json()["pdf_updated"] is False  # the base resume has no PDF next to it
    finally:
        config.BASE_RESUME.write_bytes(backup)
        shutil.rmtree(config.BASE_RESUME.parent / ".versions", ignore_errors=True)


def test_preview_without_word(app_folder):
    st = get()["structure"]
    r = client.post(f"/api/resumes/{FOLDER}/preview", json={"structure": st})
    assert r.status_code == 200 and r.json()["has_pdf"] is False and "Word" in r.json()["note"]
    assert client.get(f"/api/resumes/{FOLDER}/preview.pdf").status_code == 404
    assert os.environ.get("JOBAGENT_NO_WORD") == "1"
