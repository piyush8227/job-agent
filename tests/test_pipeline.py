"""Autopilot tests: the full scout -> pick -> tailor review -> outreach -> summary run, with fakes."""

import json
import time

from fastapi.testclient import TestClient

from jobagent import browser, pipeline
from jobagent.server import app

client = TestClient(app)


def connect():
    a = browser.get_agent()
    a.__init__()
    a.fail_id = None
    for path in ("launch", "check", "check"):
        client.post(f"/api/linkedin/{path}")
    return a


def wait(job_id, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get(f"/api/jobs/{job_id}").json()
        if s["status"] in ("waiting", "done", "error"):
            return s
        time.sleep(0.05)
    raise AssertionError("pipeline stuck")


def answer(job_id, **kw):
    r = client.post(f"/api/jobs/{job_id}/resume", json={"value": json.dumps(kw)})
    assert r.status_code == 200, r.text
    return wait(job_id)


START = {"keywords": ["ML Engineer"], "locations": ["Bengaluru"], "days": 7, "max_jobs": 4, "include_seen": True}


def test_full_run_with_checkpoints(data_dir):
    connect()
    s = wait(client.post("/api/pipeline/start", json=START).json()["id"])
    jid = s["id"]
    assert s["status"] == "waiting" and s["interrupt"]["kind"] == "pick", s.get("error")
    jobs = s["interrupt"]["jobs"]
    assert len(jobs) == 4 and {"verdict", "score", "reasons", "url"} <= set(jobs[0])
    assert s["interrupt"]["pages_left"] > 0

    by_co = {j["company"]: j["id"] for j in jobs}
    s = answer(jid, action="pick", ids=[by_co["VisionCo"], by_co["LLM Labs"], "not-a-real-id"])
    assert s["interrupt"]["kind"] == "review_resume" and s["interrupt"]["n"] == 1 and s["interrupt"]["total"] == 2
    assert s["interrupt"]["data"]["edits"] and s["interrupt"]["data"]["score_after"] >= s["interrupt"]["data"]["score_before"]

    s = answer(jid, action="feedback", text="keep the headline shorter")  # re-plan, ask again
    assert s["interrupt"]["kind"] == "review_resume" and s["interrupt"]["n"] == 1
    assert any(e.get("stage") == "feedback" for e in s["events"])

    s = answer(jid, action="approve")  # save resume -> outreach -> next job's review
    assert s["interrupt"]["kind"] == "review_resume" and s["interrupt"]["n"] == 2
    stages = [e.get("stage") for e in s["events"] if e["type"] == "progress"]
    assert "saved" in stages and "extract_done" in stages  # tailor saved, outreach ran

    s = answer(jid, action="skip")
    assert s["status"] == "done", s.get("error")
    run = client.get(f"/api/runs/{s['result']['run_id']}").json()
    assert run["jobs_judged"] == 4 and not run["stopped"]
    rows = {r["company"]: r for r in run["jobs"]}
    assert rows["VisionCo"]["resume"] and rows["VisionCo"]["contacts"] == 3 and rows["VisionCo"]["outreach"]
    assert rows["LLM Labs"].get("skipped") and not rows["LLM Labs"].get("outreach")
    assert (data_dir / "applications" / rows["VisionCo"]["resume"]).is_dir()
    assert client.get("/api/runs").json()[0]["resumes"] == 1


def test_stop_at_pick():
    connect()
    s = wait(client.post("/api/pipeline/start", json=START).json()["id"])
    s = answer(s["id"], action="stop")
    assert s["status"] == "done"
    run = client.get(f"/api/runs/{s['result']['run_id']}").json()
    assert run["stopped"] and run["jobs"] == []


def test_stop_during_review_saves_nothing_more():
    connect()
    s = wait(client.post("/api/pipeline/start", json={**START, "outreach": False}).json()["id"])
    ids = [j["id"] for j in s["interrupt"]["jobs"]][:2]
    s = answer(s["id"], action="pick", ids=ids)
    s = answer(s["id"], action="stop")
    assert s["status"] == "done"
    run = client.get(f"/api/runs/{s['result']['run_id']}").json()
    assert run["stopped"] and all(not r.get("resume") for r in run["jobs"])


def test_scout_only_and_bad_answers():
    connect()
    s = wait(client.post("/api/pipeline/start", json={**START, "tailor": False, "outreach": False}).json()["id"])
    s = answer(s["id"], action="pick", ids=[s["interrupt"]["jobs"][0]["id"]])
    assert s["status"] == "done"  # nothing to do per job
    s2 = wait(client.post("/api/pipeline/start", json=START).json()["id"])
    r = client.post(f"/api/jobs/{s2['id']}/resume", json={"value": "not json"})  # garbage = stop, never a crash
    assert r.status_code == 200
    assert wait(s2["id"])["status"] == "done"


def test_page_budget_and_validation():
    agent = connect()
    agent.pages = 115
    r = client.post("/api/pipeline/start", json={**START, "max_jobs": 10})
    assert r.status_code == 400 and "pages" in r.json()["detail"]
    agent.pages = 0
    assert pipeline.estimate_pages(10, 2, 3) == 21
    assert client.post("/api/pipeline/start", json={**START, "keywords": []}).status_code == 422
    assert client.get("/api/runs/nope").status_code == 404
    agent.state = "signed_out"
    assert client.post("/api/pipeline/start", json=START).status_code == 400


def test_cancel_during_scout():
    import fakes
    connect()
    fakes.Calls.delay = 0.4
    try:
        snap = client.post("/api/pipeline/start", json=START).json()
        time.sleep(1.0)
        assert client.post(f"/api/jobs/{snap['id']}/cancel").json()["ok"]
        s = wait(snap["id"])
        # scout stops early; the run still reaches its pick checkpoint (or ends) cleanly
        assert s["status"] in ("waiting", "done")
        if s["status"] == "waiting":
            assert len(s["interrupt"]["jobs"]) < 4
    finally:
        fakes.Calls.delay = 0.0
