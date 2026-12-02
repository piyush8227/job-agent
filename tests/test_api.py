"""End-to-end API tests: real graphs, real fact checker, real .docx editing; fake Gemini; throwaway data."""

import csv
import threading
import time

import fakes
import pytest
import yaml
from fastapi.testclient import TestClient

from jobagent import config
from jobagent.server import app

client = TestClient(app)


def wait(job_id, statuses=("waiting", "done", "error"), timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        snap = client.get(f"/api/jobs/{job_id}").json()
        if snap["status"] in statuses:
            return snap
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} stuck: {snap['status']}")


# ---------- read endpoints ----------

def test_health_and_index():
    assert client.get("/api/health").json()["ok"] is True
    page = client.get("/")
    assert page.status_code == 200 and "Job Agent" in page.text
    for asset in ("/static/app.js", "/static/app.css"):
        assert client.get(asset).status_code == 200


def test_overview_kb_questions():
    ov = client.get("/api/overview").json()
    assert ov["counts"]["achievements"] > 10
    assert {"open", "skipped", "answered"} <= set(ov["questions"])
    kb = client.get("/api/kb").json()
    statuses = {s["status"] for s in kb["skills"]}
    assert statuses <= {"backed", "note", "unbacked", "not_used"} and "backed" in statuses
    yolo = next(s for s in kb["skills"] if s["name"] == "YOLO")
    assert yolo["status"] == "backed" and yolo["evidence"] and yolo["on_resume"]
    qs = client.get("/api/questions").json()
    assert qs and all({"id", "status", "question"} <= set(q) for q in qs)


# ---------- interview ----------

def test_intake_save_flow():
    qid = client.get("/api/questions").json()[0]["id"]
    snap = client.post("/api/intake/start", json={"answer": "I did a 1 month contract as data analyst in 2023",
                                                   "question_id": qid}).json()
    snap = wait(snap["id"])
    assert snap["status"] == "waiting"
    intr = snap["interrupt"]
    assert intr["kind"] == "review" and intr["patch"]["new_experiences"][0]["company"] == "Test Contract Co"
    stages = [e.get("stage") for e in snap["events"] if e["type"] == "progress"]
    assert "extract" in stages and "extract_done" in stages

    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "y"})
    snap = wait(snap["id"], ("done", "error"))
    assert snap["status"] == "done" and snap["result"]["outcome"] == "saved"
    assert any("Test Contract Co" in line for line in snap["result"]["saved_log"])
    q = next(q for q in client.get("/api/questions").json() if q["id"] == qid)
    assert q["status"] == "answered"
    kb = client.get("/api/kb").json()
    assert any(e["company"] == "Test Contract Co" for e in kb["experience"])
    milvus = next(s for s in kb["skills"] if s["name"] == "Milvus")
    assert milvus["status"] == "not_used"


def test_intake_correction_then_discard_keeps_question_open():
    qid = next(q["id"] for q in client.get("/api/questions").json() if q["status"] != "answered")
    before = next(q["status"] for q in client.get("/api/questions").json() if q["id"] == qid)
    snap = wait(client.post("/api/intake/start", json={"answer": "short contract job", "question_id": qid}).json()["id"])
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "it was 2 months"})
    snap = wait(snap["id"])
    assert snap["status"] == "waiting" and snap["interrupt"]["patch"]["new_experiences"][0]["end"] == "2023-05"
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "n"})
    snap = wait(snap["id"], ("done", "error"))
    assert snap["result"]["outcome"] == "discarded"
    after = next(q["status"] for q in client.get("/api/questions").json() if q["id"] == qid)
    assert after == before  # discarding in the web UI never marks it skipped


def test_intake_free_fact():
    snap = wait(client.post("/api/intake/start", json={"answer": "I enjoy mentoring juniors"}).json()["id"])
    assert snap["interrupt"]["patch"]["notes"]


def test_intake_llm_error_is_reported():
    snap = wait(client.post("/api/intake/start", json={"answer": "FAIL please"}).json()["id"])
    assert snap["status"] == "error" and "simulated" in snap["error"]


def test_intake_validation():
    assert client.post("/api/intake/start", json={"answer": ""}).status_code == 422
    assert client.post("/api/intake/start", json={"answer": "hello there", "question_id": "nope"}).status_code == 404


# ---------- tailoring ----------

def start_tailor(**extra):
    r = client.post("/api/tailor/start", json={"jd_text": fakes.SAMPLE_JD, "url": "https://example.com/j", **extra})
    assert r.status_code == 200, r.text
    return wait(r.json()["id"])


def test_tailor_full_flow_saves_files_without_changes_md(data_dir):
    snap = start_tailor()
    assert snap["status"] == "waiting", snap.get("error")
    d = snap["interrupt"]["data"]
    progress = [e for e in snap["events"] if e["type"] == "progress"]
    assert any(e["stage"] == "check_reject" and "Kubernetes" in e["message"] for e in progress)  # fact checker fired
    assert any(e["stage"] == "retry" for e in progress)
    assert d["dropped"] == []  # the retry fixed it
    assert d["score_after"] > d["score_before"]
    ops = {e["op"] for e in d["edits"]}
    assert ops == {"replace_text", "insert_bullet_after", "add_experience"}
    assert "Kubernetes" in d["gaps"] and "AWS" in d["gaps"]
    assert d["red_flags"] == ["Salary not disclosed"]
    newly = {t["term"] for t in d["terms"] if t["after"] and not t["before"]}
    assert {"Power BI", "PII detection"} <= newly  # Prompt Engineering was already on the base resume
    assert any(t["term"] == "Prompt Engineering" and t["before"] for t in d["terms"])
    job = next(e for e in d["edits"] if e["op"] == "add_experience")
    assert job["bullets"][0]["cited"][0]["source"] == "Brightpath Analytics"

    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "y"})
    snap = wait(snap["id"], ("done", "error"))
    assert snap["status"] == "done", snap.get("error")
    folder = config.APPLICATIONS_DIR / snap["result"]["out_dir"].split("\\")[-1].split("/")[-1]
    files = sorted(p.name for p in folder.iterdir())
    assert "Alex_Rivera_Resume.docx" in files and "jd.md" in files
    assert "changes.md" not in files

    from docx import Document
    text = "\n".join(p.text for p in Document(str(folder / "Alex_Rivera_Resume.docx")).paragraphs)
    assert "Brightpath Analytics" in text and "Kubernetes" not in text

    rows = client.get("/api/applications").json()["rows"]
    assert rows[0]["company"] == "Northwind Vision Labs" and rows[0]["status"] == "resume_ready"
    assert "Alex_Rivera_Resume.docx" in rows[0]["files"]


def test_tailor_feedback_then_discard():
    snap = start_tailor(company="Feedback Co")
    assert snap["interrupt"]["data"]["company"] == "Feedback Co"  # override wins over parsed name
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "please keep the headline shorter"})
    snap = wait(snap["id"])
    assert snap["status"] == "waiting"
    assert any(e.get("stage") == "feedback" for e in snap["events"])
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "n"})
    snap = wait(snap["id"], ("done", "error"))
    assert snap["result"]["outcome"] == "discarded"
    assert not any(r["company"] == "Feedback Co" for r in client.get("/api/applications").json()["rows"])


def test_tailor_planner_error_reported():
    snap = start_tailor(role="PLANFAIL role")
    assert snap["status"] == "error" and "simulated planner failure" in snap["error"]


def test_tailor_validation_and_job_errors():
    assert client.post("/api/tailor/start", json={"jd_text": "too short"}).status_code == 422
    assert client.get("/api/jobs/doesnotexist").status_code == 404
    assert "expired" in client.get("/api/jobs/doesnotexist").json()["detail"]
    snap = start_tailor()
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "n"})
    wait(snap["id"], ("done",))
    again = client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "y"})
    assert again.status_code == 409  # can't answer a finished job twice


def test_two_tailor_jobs_in_parallel():
    fakes.Calls.delay = 0.2
    try:
        ids = [client.post("/api/tailor/start", json={"jd_text": fakes.SAMPLE_JD, "company": f"Par{i}"}).json()["id"]
               for i in range(2)]
        snaps = [wait(i) for i in ids]
        assert all(s["status"] == "waiting" for s in snaps)
        assert {s["interrupt"]["data"]["company"] for s in snaps} == {"Par0", "Par1"}
        for i in ids:
            client.post(f"/api/jobs/{i}/resume", json={"value": "n"})
    finally:
        fakes.Calls.delay = 0.0


def test_events_since_returns_only_new():
    snap = start_tailor()
    full = client.get(f"/api/jobs/{snap['id']}").json()["events"]
    last = full[-1]["seq"]
    assert client.get(f"/api/jobs/{snap['id']}?since={last}").json()["events"] == []
    assert [e["seq"] for e in full] == list(range(1, len(full) + 1))
    client.post(f"/api/jobs/{snap['id']}/resume", json={"value": "n"})


# ---------- applications + files ----------

def test_application_status_and_file_safety():
    rows = client.get("/api/applications").json()["rows"]
    if not rows:
        test_tailor_full_flow_saves_files_without_changes_md(None)
        rows = client.get("/api/applications").json()["rows"]
    folder = rows[0]["folder"]
    assert client.post(f"/api/applications/{folder}/status", json={"status": "applied"}).json()["ok"]
    assert client.get("/api/applications").json()["rows"][0]["status"] == "applied"
    with config.TRACKER_CSV.open(encoding="utf-8") as f:
        assert next(r for r in csv.DictReader(f) if r["folder"] == folder)["status"] == "applied"
    assert client.post(f"/api/applications/{folder}/status", json={"status": "bogus"}).status_code == 400
    assert client.post("/api/applications/nope/status", json={"status": "applied"}).status_code == 404
    ok = client.get(f"/api/files/{folder}/jd.md")
    assert ok.status_code == 200 and "Northwind" in ok.text
    for bad in ("..%2F..%2Fknowledge_base/profile.yaml", "../knowledge_base/profile.yaml"):
        assert client.get(f"/api/files/{bad}").status_code == 404
    assert client.get(f"/api/files/{folder}/..%5C..%5Cknowledge_base%5Cprofile.yaml").status_code == 404


# ---------- knowledge base edits ----------

def test_kb_toggle_and_note_delete(data_dir):
    assert client.post("/api/kb/toggle", json={"id": "proj-ner-cnn-bilstm", "ok_for_resume": False}).json()["ok"]
    projects = yaml.safe_load((data_dir / "knowledge_base" / "projects.yaml").read_text(encoding="utf-8"))
    assert next(p for p in projects if p["id"] == "proj-ner-cnn-bilstm")["ok_for_resume"] is False
    client.post("/api/kb/toggle", json={"id": "proj-ner-cnn-bilstm", "ok_for_resume": True})
    assert client.post("/api/kb/toggle", json={"id": "exp-acme-2024-a3", "ok_for_resume": False}).json()["ok"]
    client.post("/api/kb/toggle", json={"id": "exp-acme-2024-a3", "ok_for_resume": True})
    assert client.post("/api/kb/toggle", json={"id": "nope", "ok_for_resume": True}).status_code == 404

    n = len(client.get("/api/kb").json()["notes"])
    assert client.delete(f"/api/kb/notes/{n - 1}").json()["ok"]
    assert len(client.get("/api/kb").json()["notes"]) == n - 1
    assert client.delete("/api/kb/notes/999").status_code == 404


def test_concurrent_kb_writes_do_not_corrupt(data_dir):
    errors = []

    def flip(i):
        try:
            client.post("/api/kb/toggle", json={"id": "exp-acme-2024-a1", "ok_for_resume": i % 2 == 0})
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=flip, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert client.get("/api/kb").status_code == 200  # YAML still parses
    client.post("/api/kb/toggle", json={"id": "exp-acme-2024-a1", "ok_for_resume": True})
