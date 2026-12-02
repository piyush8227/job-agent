"""Outreach tests: who to contact, message rules, and the full find -> draft -> check -> rewrite flow."""

import time

from fastapi.testclient import TestClient

from jobagent import browser, outreach
from jobagent.kb import KnowledgeBase
from jobagent.server import app

client = TestClient(app)


def kb():
    return KnowledgeBase.load(outreach.settings.KB_DIR)


def test_classify_and_rank():
    schools = ["Lakeside Institute of Technology"]
    people = [
        {"name": "A", "headline": "Talent Acquisition at X", "degree": "2nd"},
        {"name": "B", "headline": "Machine Learning Engineer at X | Lakeside Institute of Technology", "degree": "3rd+"},
        {"name": "C", "headline": "Head of AI at X", "degree": "2nd", "mutual": "D is a mutual connection"},
        {"name": "E", "headline": "Job poster", "source": "hiring_team"},
        {"name": "F", "headline": "Sales at X"},
        {"name": "C", "headline": "duplicate"},
        {"name": "G", "headline": "Leading Product and R&D @ X"},
    ]
    picked = outreach.pick_contacts(people, schools)
    kinds = {p["name"]: p["kind"] for p in picked}
    assert [p["name"] for p in picked][0] == "E"  # hiring team first
    assert kinds["A"] == "recruiter" and kinds["C"] == "hiring_manager" and kinds["B"] == "peer"
    assert kinds["G"] == "hiring_manager"  # 'Leading ... R&D' is a team lead
    assert next(p for p in picked if p["name"] == "B")["alumni"]
    assert [p["name"] for p in picked].count("C") == 1
    assert len(outreach.pick_contacts(people * 3, schools, limit=6)) <= 6


def test_check_draft_rules():
    k = kb()
    facts = k.full_context()  # messages are checked against the whole knowledge base
    ok = {"connection_note": "Hi Asha, I build on-device ML at Acme and would love to connect about your ML team.",
          "message": "Hi Asha, my currency detection pipeline reached 93% accuracy across four countries. Open to a 10-minute chat?"}
    assert outreach.check_draft(ok, k, facts) == []
    assert any("characters" in e for e in outreach.check_draft({**ok, "connection_note": "x" * 250}, k, facts))
    assert any("cliche" in e for e in outreach.check_draft({**ok, "message": "I hope this finds you well. " + ok["message"]}, k, facts))
    assert any("numbers not in your facts" in e for e in outreach.check_draft({**ok, "message": "I improved accuracy by 47%."}, k, facts))
    assert any("Kubernetes" in e or "PyTorch" in e for e in
               outreach.check_draft({**ok, "message": "I deployed PyTorch models daily."}, k, facts))
    # numbers with thousands separators in the facts still count
    assert outreach.check_draft({**ok, "message": "I ran a 20000-image load benchmark."}, k, facts) == []


def test_candidate_facts_are_true_and_ordered():
    k = kb()
    facts = outreach.candidate_facts(k, {"role": "Computer Vision Engineer", "description": "YOLO object detection"})
    assert "Jr. ML Engineer" in facts  # title history included
    lines = [l for l in facts.splitlines() if l.startswith("- ")]
    assert 0 < len(lines) <= 8 and any("YOLO" in l for l in lines[:3])


def test_field_keyword():
    assert outreach.field_keyword("ML Engineer") == "machine learning"
    assert outreach.field_keyword("Computer Vision Engineer") == "computer vision"
    assert outreach.field_keyword("Backend Developer II") == "Backend Developer II"


# ---------- full flow ----------

def connect():
    a = browser.get_agent()
    a.__init__()
    for path in ("launch", "check", "check"):
        client.post(f"/api/linkedin/{path}")


def wait(job_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get(f"/api/jobs/{job_id}").json()
        if s["status"] in ("done", "error"):
            return s
        time.sleep(0.05)
    raise AssertionError("outreach stuck")


def test_outreach_requires_linkedin():
    browser.get_agent().__init__()
    assert client.post("/api/outreach/start", json={"company": "VisionCo", "role": "ML Engineer"}).status_code == 400


def test_outreach_full_flow(data_dir):
    connect()
    s = wait(client.post("/api/outreach/start", json={"company": "VisionCo", "role": "Machine Learning Engineer",
                                                      "job_id": "9000001", "url": "https://www.linkedin.com/jobs/view/9000001/",
                                                      "description": "YOLO, Python"}).json()["id"])
    assert s["status"] == "done", s.get("error")
    stages = [e.get("stage") for e in s["events"] if e["type"] == "progress"]
    assert stages[0] == "read" and "extract_done" in stages and "check_reject" in stages  # cliche caught, redrafted
    rec = client.get(f"/api/outreach/{s['result']['oid']}").json()
    names = [c["name"] for c in rec["contacts"]]
    assert "Tom Smith" not in names  # doesn't work at the company
    assert set(names[:2]) == {"Asha Rao", "Meera Nair"}  # team lead with mutuals and a real alum lead the list
    by = {c["name"]: c for c in rec["contacts"]}
    assert by["Kiran Patil"]["kind"] == "recruiter" and by["Meera Nair"]["alumni"]
    assert not by["Asha Rao"]["alumni"] and not by["Kiran Patil"]["alumni"]  # found via the school search != alumni
    assert by["Asha Rao"]["profile_url"] == "https://www.linkedin.com/in/asha-rao"
    for c in rec["contacts"]:
        assert c["problems"] == [] and len(c["draft"]["connection_note"]) <= outreach.NOTE_LIMIT
        assert "hope this finds you" not in c["draft"]["connection_note"].lower() and c["status"] == "to_send"

    oid = rec["id"]
    assert client.post(f"/api/outreach/{oid}/contacts/0/status", json={"status": "sent"}).json()["ok"]
    assert client.get(f"/api/outreach/{oid}").json()["contacts"][0]["status"] == "sent"
    assert client.post(f"/api/outreach/{oid}/contacts/0/status", json={"status": "bogus"}).status_code == 400
    r = client.post(f"/api/outreach/{oid}/contacts/1/rewrite", json={"instruction": "more casual"}).json()
    assert "(more casual)" in r["draft"]["message"]
    assert client.get("/api/outreach").json()[0]["sent"] == 1


def test_outreach_targets_and_validation():
    t = client.get("/api/outreach/targets").json()
    assert isinstance(t, list)
    assert client.post("/api/outreach/start", json={"company": "X", "role": "ML"}).status_code == 422
    assert client.post("/api/outreach/start", json={"company": "VisionCo", "role": "ML", "job_id": "abc"}).status_code == 422
    assert client.get("/api/outreach/nope").status_code == 404
    assert client.post("/api/outreach/nope/contacts/0/rewrite", json={"instruction": "shorter"}).status_code == 404
    assert client.get("/api/outreach/x/shots/..%2Foutreach.json").status_code == 404


def test_cliches_whole_words_and_not_names():
    k = kb()
    facts = k.full_context()
    d = {"connection_note": "Hi Guruprasad, I build on-device ML at Acme and would love to connect.",
         "message": "Hi Guruprasad, would you be open to a 10-minute chat about the team?"}
    assert outreach.check_draft(d, k, facts, "Guruprasad rao") == []
    assert any("guru" in e for e in outreach.check_draft({**d, "message": "You are a real ML guru."}, k, facts, "Asha Rao"))
