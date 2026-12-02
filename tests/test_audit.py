"""Profile audit tests: comparison rules (deterministic), privacy trimming, claim checks, and the full flow."""

import time

from fastapi.testclient import TestClient

from jobagent import audit, browser
from jobagent.audit import LIExperience, LIProject, ProfileSnapshot
from jobagent.browser import trim_sidebar
from jobagent.kb import KnowledgeBase
from jobagent.server import app

client = TestClient(app)


def kb():
    return KnowledgeBase.load(audit.settings.KB_DIR)


def test_name_variants_and_matching():
    assert audit.name_variants("Natural Language Processing (NLP)") == ["Natural Language Processing (NLP)",
                                                                       "Natural Language Processing", "NLP"]
    assert audit.skill_state("Python (Programming Language)", kb()) == "evidence"
    assert audit.skill_state("Natural Language Processing (NLP)", kb()) == "evidence"
    assert audit.same_company("Acme Vision Labs Pvt Ltd", "Acme Vision Labs Private Limited")
    assert not audit.same_company("Acme Vision Labs", "Brightpath Analytics")
    assert audit.same_item("SnP Image Labeler", "SnP Image Labeler")
    assert not audit.same_item("Prompt Engineering", "Prompt Engineering for Developers Certificate Program")


def test_sidebar_and_other_people_removed():
    page = "Alex Rivera\nAbout\nI build ML.\nWho your viewers also viewed\nPrivate to you\nSomeone Else · 1st\nSenior ML Engineer"
    out = trim_sidebar(page)
    assert "Someone Else" not in out and out.endswith("I build ML.")
    assert "Jane" not in trim_sidebar("Skills\nPython\nPeople you may know\nJane Doe")


def snap(**kw):
    base = dict(name="P", headline="Machine Learning Engineer | Python", about="x" * 500 + " 93%",
                experiences=[LIExperience(title="Machine Learning Engineer", company="Acme Vision Labs Pvt Ltd",
                                          start="2024-06", end="present", description="ML")],
                skills=["Python (Programming Language)", "YOLO"])
    return ProfileSnapshot(**{**base, **kw})


def kb_without_history():
    k = kb()
    for e in k.experience:
        e.title_history = []
    return k


def test_title_change_detected_without_history():
    s = snap(experiences=[
        LIExperience(title="Machine Learning Engineer", company="Acme Vision Labs Pvt Ltd", start="2025-06", end="present", description="a"),
        LIExperience(title="Jr. ML Engineer", company="Acme Vision Labs Pvt Ltd", start="2024-06", end="2025-05", description="b")])
    f = audit.compare(s, kb_without_history(), [])
    m = f["experience"]["mismatches"]
    assert len(m) == 1 and "2025-06" in m[0]["issue"] and "2024-06" in m[0]["issue"]
    assert f["scores"]["consistency"] < 100


def test_title_history_matches_promotion():
    from jobagent.kb import TitleSpell
    k = kb()
    acme = next(e for e in k.experience if e.id == "exp-acme-2024")
    acme.title_history = [TitleSpell(title="Jr. ML Engineer", start="2024-06", end="2025-05"),
                         TitleSpell(title="Machine Learning Engineer", start="2025-06", end="present")]
    promoted = snap(experiences=[
        LIExperience(title="ML Engineer", company="Acme Vision Labs Pvt Ltd", start="2025-06", end="present", description="a"),
        LIExperience(title="Junior ML Engineer", company="Acme Vision Labs", start="2024-06", end="2025-05", description="b")])
    assert audit.compare(promoted, k, [])["experience"]["mismatches"] == []  # ML == Machine Learning, Jr == Junior
    m = audit.compare(snap(), k, [])["experience"]["mismatches"]  # LinkedIn claims the senior title from day one
    assert len(m) == 1 and "Jr. ML Engineer" in m[0]["issue"]


def test_same_title():
    assert audit.same_title("Machine Learning Engineer", "ML Engineer")
    assert audit.same_title("Jr. ML Engineer", "Junior Machine Learning Engineer")
    assert not audit.same_title("ML Engineer", "Senior ML Engineer")


def test_missing_on_linkedin():
    f = audit.compare(snap(), kb_without_history(), [])
    assert any(x["company"] == "Brightpath Analytics" for x in f["experience"]["missing_on_linkedin"])


def test_conflicts_unbacked_and_linkedin_only():
    k = kb()
    next(s for s in k.skills if s.name == "Milvus").note = "NOT USED - remove from resume"
    s = snap(skills=["Milvus", "LangChain", "Amazon Web Services (AWS)", "Python", "Weather Bot"],
             projects=[LIProject(name="Weather Bot", description="Assistant built with LangChain and Milvus")],
             experiences=[LIExperience(title="Machine Learning Engineer", company="Acme Vision Labs Pvt Ltd", start="2024-06",
                                       end="present", description="ML"),
                          LIExperience(title="ML Intern", company="Orbit Robotics Pvt Ltd", start="2021-11", end="2021-12")])
    f = audit.compare(s, k, [])
    sk = f["skills"]
    assert sk["conflicts"][0]["skill"] == "Milvus" and sk["conflicts"][0]["linkedin_evidence"] == ["project: Weather Bot"]
    names = {c["skill"]: c for c in sk["unbacked_on_linkedin"]}
    assert "Weather Bot" not in names  # a project name listed under skills is not a skill
    assert names["Amazon Web Services (AWS)"]["linkedin_evidence"] == []  # backed nowhere
    assert "Python" not in names
    assert [x["company"] for x in f["experience"]["linkedin_only"]] == ["Orbit Robotics Pvt Ltd"]
    assert [p["name"] for p in f["projects"]["linkedin_only"]] == ["Weather Bot"]


def test_add_backed_skills_prioritised_by_demand():
    demand = [{"skill": "TensorFlow Lite", "jobs": 5, "required": 3, "share": 1.0}]
    f = audit.compare(snap(), kb(), demand)
    assert f["skills"]["add_backed"][0] == "TensorFlow Lite"
    assert "YOLO" not in f["skills"]["add_backed"] and "Python" not in f["skills"]["add_backed"]
    assert f["demand"][0]["kb"] == "evidence" and f["demand"][0]["on_linkedin"] is False


def test_headline_scoring():
    good = audit.compare(snap(), kb(), [])["scores"]["headline"]
    bad = audit.compare(snap(headline="Passionate learner | Dreamer"), kb(), [])["scores"]["headline"]
    empty = audit.compare(snap(headline=""), kb(), [])["scores"]["headline"]
    assert good > bad > empty == 0


def test_check_claims():
    k = kb()
    assert audit.check_claims("Machine Learning Engineer | Python, YOLO", k) == []
    warns = audit.check_claims("ML Engineer | Kubernetes, PyTorch", k)
    assert any("PyTorch" in w for w in warns)


def test_market_demand_from_scans():
    d = audit.market_demand()
    assert isinstance(d, list)
    if d:
        assert {"skill", "jobs", "required", "share"} <= set(d[0])


# ---------- full flow (fake browser + fake Gemini) ----------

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
    raise AssertionError("audit stuck")


def test_audit_requires_linkedin():
    browser.get_agent().__init__()
    assert client.post("/api/audit/start").status_code == 400


def test_audit_full_flow(data_dir):
    connect()
    s = wait(client.post("/api/audit/start").json()["id"])
    assert s["status"] == "done", s.get("error")
    stages = [e.get("stage") for e in s["events"] if e["type"] == "progress"]
    assert stages.count("read_page") == 1 + len(audit.SECTIONS)
    for st in ("parse_done", "compare_done", "advise_done", "saved"):
        assert st in stages
    aid = s["result"]["audit_id"]
    a = client.get(f"/api/audits/{aid}").json()
    # the fake profile shows Jr. ML Engineer -> ML Engineer, matching the KB's title history: consistent
    assert a["findings"]["experience"]["mismatches"] == []
    assert a["findings"]["experience"]["linkedin_only"][0]["company"] == "Orbit Robotics Pvt Ltd"
    assert 0 <= a["findings"]["overall"] <= 100
    w = a["advice"]["warnings"]["headline"]
    assert w[0] == [] and any("Kubernetes" in x or "PyTorch" in x for x in w[1])  # unbacked claims flagged
    assert client.get(f"/api/audits/{aid}/shots/profile.jpg").status_code == 200
    if a["findings"]["skills"]["conflicts"]:  # conflicts become a fixed "Resolve" action, never "remove"
        first = a["advice"]["actions"][0]
        assert first["title"].startswith("Resolve") and "Guardian Chatbot" in first["why"]
        assert not any(x["title"] == "Resolve RAG conflict" for x in a["advice"]["actions"])
    assert client.get("/api/audits").json()[0]["id"] == aid
    raw = (data_dir / "profile_review" / aid / "raw" / "profile.txt").read_text(encoding="utf-8")
    assert "Alex Rivera" in raw


def test_audit_endpoints_validate():
    assert client.get("/api/audits/nope").status_code == 404
    assert client.get("/api/audits/..%2F..%2Fknowledge_base").status_code == 404
    assert client.get("/api/audits/x/shots/..%2Faudit.json").status_code == 404


def test_text_glitches():
    g = audit.text_glitches("AI Engineer | Production ML amp; Edge AI")
    assert len(g) == 1 and "replace it with &" in g[0]
    assert audit.text_glitches("Production ML & Edge AI | R&D") == []
    f = audit.compare(snap(headline="Machine Learning Engineer | Production ML amp; Edge AI"), kb(), [])
    assert f["headline"]["glitches"] and f["scores"]["headline"] <= 85
