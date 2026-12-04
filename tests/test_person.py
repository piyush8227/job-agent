"""'Message a person': profile links -> their profile -> common ground -> drafts checked against both sides."""

import fakes
import pytest
from fastapi.testclient import TestClient

from jobagent import person
from jobagent.kb import KnowledgeBase
from jobagent.server import app
from test_outreach import connect, wait

client = TestClient(app)


def kb():
    return KnowledgeBase.load(person.settings.KB_DIR)


@pytest.mark.parametrize("url,slug", [
    ("https://www.linkedin.com/in/jane-doe-311b9424b/", "jane-doe-311b9424b"),
    ("linkedin.com/in/sam-lee-cs20s057", "sam-lee-cs20s057"),
    ("https://in.linkedin.com/in/alex-kim-606140237?utm_source=share", "alex-kim-606140237"),
    ("https://www.linkedin.com/company/acme/", None), ("https://evil.com/in/x/", None), ("", None)])
def test_profile_slug(url, slug):
    assert person.profile_slug(url) == slug


@pytest.mark.parametrize("a,b,same", [
    ("LCET", "Lakeview's College of Engineering and Technology", True),
    ("Northfield World Peace University", "N-WPU", True),
    ("Northfield World Peace University", "Northfield World Peace University, Pune", True),
    ("Riverside College of Engineering", "Riverside College of Engineering", True),
    ("Northfield World Peace University", "National Institute of Technology", False),
    ("LCET", "Lakeview University", False), ("", "x", False)])
def test_same_school(a, b, same):
    assert person.same_school(a, b) is same


def test_common_ground():
    p = {"name": "Priya", "headline": "Senior ML Engineer at VisionCo", "location": "Bengaluru, Karnataka",
         "mutual": "Ravi is a mutual connection", "skills": ["Python", "YOLO", "Kubernetes"],
         "experiences": [{"title": "ML Engineer", "company": "Northstar AI Private Limited"}],
         "education": [{"school": "Riverside College of Engineering", "dates": "2017 - 2021"}]}
    got = {c["type"]: c for c in person.common_ground(p, kb())}
    assert "overlapping years" in got["school"]["text"]
    assert got["company"]["value"] == "Northstar AI Pvt Ltd"
    assert "Python" in got["skills"]["value"] and "Kubernetes" not in got["skills"]["value"]  # only skills you can back
    assert {"field", "city", "mutual"} <= set(got)
    assert person.common_ground({"name": "X", "headline": "Chef"}, kb()) == []


def test_person_draft_checks():
    k = kb()
    p = {"name": "Priya Shah", "headline": "Senior ML Engineer at VisionCo", "skills": ["PyTorch"], "experiences": [], "education": []}
    ok = {"connection_note": "Hi Priya, I work on on-device vision and would love to connect.",
          "message": "Hi Priya, your team at VisionCo builds with PyTorch. Could I ask how you got there? No worries if not.",
          "profile_facts": ["Senior ML Engineer at VisionCo"]}
    assert person.check_person_draft(dict(ok), k, k.full_context(), p, []) == []  # their skill, not a claim about you
    errs = lambda **kw: person.check_person_draft({**ok, **kw}, k, k.full_context(), p, [])  # noqa: E731
    assert any("relationship" in e for e in errs(message="As we discussed, I'd love a referral."))
    assert any("share a school" in e for e in errs(connection_note="Hi Priya, fellow alum here!"))
    assert any("colleagues" in e for e in errs(message="Great to reach out to a former colleague."))
    assert any("not on their profile" in e for e in errs(profile_facts=["Won the Kaggle grand prize"]))
    assert any("PyTorch" in e for e in errs(message="I deployed PyTorch models daily."))  # a claim about you
    assert any("flattery" in e for e in errs(message="What an impressive profile. Could we chat?"))
    first = {**ok}
    assert person.check_person_draft(first, k, k.full_context(), {**p, "degree": "1st"}, []) == [] and first["connection_note"] == ""


def test_person_requires_valid_links_and_linkedin():
    connect()
    assert client.post("/api/outreach/person/start", json={"urls": ["https://example.com/x"]}).status_code == 400
    assert client.post("/api/outreach/person/start", json={"urls": []}).status_code == 422
    assert client.post("/api/outreach/person/start", json={"urls": ["https://www.linkedin.com/in/a/"] * 2,
                                                           "purpose": "bogus"}).status_code == 400
    from jobagent import browser
    browser.get_agent().__init__()
    assert client.post("/api/outreach/person/start", json={"urls": ["https://www.linkedin.com/in/a/"]}).status_code == 400


def test_message_a_person_full_flow(data_dir):
    connect()
    fakes.PersonCalls.n = 0
    s = wait(client.post("/api/outreach/person/start", json={
        "urls": ["https://www.linkedin.com/in/priya-shah-demo/", "linkedin.com/in/dev-kumar-demo"], "purpose": "referral",
        "company": "VisionCo", "role": "Machine Learning Engineer", "url": "https://www.linkedin.com/jobs/view/9000001/"}).json()["id"])
    assert s["status"] == "done", s.get("error")
    msgs = [e["message"] for e in s["events"] if e["type"] == "progress"]
    assert any("as we discussed" in m for m in msgs) and any("share a school" in m for m in msgs)  # caught, redrafted
    oid = s["result"]["oid"]
    rec = client.get(f"/api/outreach/{oid}").json()
    assert rec["mode"] == "person" and [c["name"] for c in rec["contacts"]] == ["Priya Shah", "Dev Kumar"]
    priya, dev = rec["contacts"]
    assert priya["alumni"] and {"school", "company", "mutual"} <= {c["type"] for c in priya["common"]}
    assert priya["problems"] == [] and "as we discussed" not in priya["draft"]["message"]
    assert priya["profile_url"] == "https://www.linkedin.com/in/priya-shah-demo/"
    assert dev["degree"] == "1st" and dev["draft"]["connection_note"] == ""  # already connected: message only
    assert any(c["type"] == "company" for c in dev["common"])  # both at Brightpath
    assert fakes.PersonCalls.n == 4  # 2 drafts + 2 fixes
    lst = next(x for x in client.get("/api/outreach").json() if x["id"] == oid)
    assert lst["mode"] == "person" and lst["people"] == ["Priya Shah", "Dev Kumar"]
    r = client.post(f"/api/outreach/{oid}/contacts/0/rewrite", json={"instruction": "more casual"}).json()
    assert "(casual)" in r["draft"]["message"]
    assert client.post(f"/api/outreach/{oid}/contacts/1/status", json={"status": "sent"}).json()["ok"]
