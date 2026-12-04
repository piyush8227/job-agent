"""Job Scout tests: click guard, scoring rules, and the full agent loop with fake browser + fake Gemini."""

import time

import fakes
import pytest
from fastapi.testclient import TestClient

from jobagent import browser, scout
from jobagent.browser import click_allowed, job_description, parse_card, search_url, trim_footer
from jobagent.kb import KnowledgeBase
from jobagent.match import JDSkill
from jobagent.server import app

client = TestClient(app)


# ---------- click guard: what may be clicked ----------

@pytest.mark.parametrize("kind,label,tag,key,role,aria,ok", [
    # LinkedIn's card is a <div role=button>; its text includes the "Easy Apply" badge: allowed (judged by aria)
    ("job_card", "ML Engineer\nAcme\nBengaluru\nEasy Apply", "DIV", "job-card-component-ref-1", "button", "", True),
    ("job_card", "ML Engineer", "SPAN", "job-card-component-ref-1", "", None, True),
    # a real button inside a card is never clicked, whatever it says
    ("job_card", "Dismiss ML Engineer job", "BUTTON", "job-card-component-ref-1", "", "Dismiss ML Engineer job", False),
    ("job_card", "Save", "BUTTON", "job-card-component-ref-1", "", "Save", False),
    # not inside a job card at all
    ("job_card", "ML Engineer", "DIV", "", "", None, False),
    ("job_card", "Easy Apply", "DIV", "job-card-component-ref-1", "button", "Easy Apply to ML Engineer", False),
    ("expand", "… more", "BUTTON", "", "", None, True),
    ("expand", "See more", "BUTTON", "", "", None, True),
    ("expand", "Show more", "BUTTON", "", "", None, True),
    ("expand", "...more", "BUTTON", "", "", None, True),
    ("expand", "Easy Apply", "BUTTON", "", "", None, False),
    ("expand", "Show more jobs like this", "BUTTON", "", "", None, False),
    ("expand", "More about Company focus areas ...more", "BUTTON", "", "", None, False),
    ("expand", "Message", "BUTTON", "", "", None, False),
    # a "…see more" LINK navigates (e.g. opens a feed post): never an expander
    ("expand", "…see more", "A", "", "", None, False),
    ("expand", "… more", "DIV", "", "", None, False),
    ("expand", "… more", "SPAN", "", "button", None, True),
    ("next_page", "Next", "BUTTON", "", "", None, True),
    ("next_page", "View next page", "BUTTON", "", "", None, True),
    ("next_page", "Apply", "BUTTON", "", "", None, False),
    ("anything_else", "Next", "BUTTON", "", "", None, False),
])
def test_click_guard(kind, label, tag, key, role, aria, ok):
    assert click_allowed(kind, label, tag, key, role, aria) is ok


@pytest.mark.parametrize("label", ["Easy Apply", "Apply", "Save", "Message", "Connect", "Follow", "Send",
                                   "I'm interested", "Is this information helpful? Yes", "Mark suggestion as good",
                                   "Help me update my profile", "Submit application", "Withdraw application"])
def test_forbidden_labels_never_clickable_as_expanders(label):
    assert not click_allowed("expand", label, "BUTTON")
    assert not click_allowed("next_page", label, "BUTTON")


def test_every_click_goes_through_the_guard():
    import inspect
    src = inspect.getsource(browser)
    assert src.count("mouse.click(") == 1  # the single click, inside _safe_click
    assert "_safe_click" in src.split("mouse.click(")[0].rsplit("def ", 1)[1][:20]
    for forbidden in (".fill(", ".type(", ".press(", "keyboard.", ".select_option(", ".set_input_files(", ".dblclick("):
        assert forbidden not in src, forbidden


# ---------- parsing helpers ----------

def test_parse_card():
    c = parse_card(["ML Engineer (Verified job)", "ML Engineer", "", "Example AI Labs", "Bengaluru (On-site)",
                    "You'd be a top applicant", "Posted 1 day ago", "1 day ago"])
    assert c["title"] == "ML Engineer" and c["company"] == "Example AI Labs" and c["location"] == "Bengaluru (On-site)"
    assert c["posted"] == "Posted 1 day ago" and not c["applied"]
    assert parse_card(["X", "Y", "Z", "Applied"])["applied"]


def test_job_description_and_footer():
    text = "Acme\nML Engineer\nAbout the job\nBuild models.\nPython, YOLO.\nAbout the company\nAcme is big.\nSelect language\nEnglish"
    assert job_description(text) == "Build models.\nPython, YOLO."
    assert trim_footer(text).endswith("Acme is big.")
    assert job_description("no marker here") == "no marker here"


def test_search_url():
    u = search_url("ML Engineer", "Bengaluru", 1)
    assert u.startswith("https://www.linkedin.com/jobs/search/?") and "f_TPR=r86400" in u and "Bengaluru" in u
    assert browser.is_allowed(u)
    assert "f_TPR=r604800" in search_url("x", "", 7) and "f_TPR=r2592000" in search_url("x", "", 30)
    assert "f_TPR=r86400" in search_url("x") and "sortBy=DD" in search_url("x")  # default: past 24 h, newest first


def test_keep_filters_restores_what_a_redirect_dropped():
    want = search_url("ML Engineer", "Pune", 1)
    lost = browser.keep_filters(want, "https://www.linkedin.com/jobs/search-results/?keywords=ML%20Engineer&origin=X")
    assert lost.startswith("https://www.linkedin.com/jobs/search-results/?")
    assert "f_TPR=r86400" in lost and "sortBy=DD" in lost and "location=Pune" in lost and "origin=X" in lost
    assert browser.keep_filters(want, want) is None  # nothing lost: no second page load
    assert browser.keep_filters(want, "https://www.linkedin.com/feed/") is None


@pytest.mark.parametrize("text,days", [
    ("Posted 3 hours ago", 3 / 24), ("45 minutes ago", 45 / 1440), ("Reposted 1 day ago", 1), ("2 days ago", 2),
    ("Posted 1 week ago", 7), ("3 weeks ago", 21), ("1 month ago", 30), ("30+ days ago", 30), ("Just now", 0),
    ("5h", 5 / 24), ("2d ago", 2), (None, None), ("Actively reviewing applicants", None)])
def test_posted_days(text, days):
    got = browser.posted_days(text)
    assert (got is None) if days is None else got == pytest.approx(days)


def test_is_recent():
    assert browser.is_recent("Posted 5 hours ago", 1) and browser.is_recent("1 day ago", 1)
    assert not browser.is_recent("2 days ago", 1) and not browser.is_recent("1 month ago", 7)
    assert browser.is_recent("2 weeks ago", 30) and browser.is_recent(None, 1)  # unknown age: keep


# ---------- scoring ----------

def test_years_and_experience_fit():
    assert scout.years_of("2 years and 7 months") == 2.58
    assert scout.years_of("3+ years") == 3.0 and scout.years_of(None) is None and scout.years_of("lots") is None
    assert scout.experience_fit(2, 2.58)[0] == 1.0
    assert scout.experience_fit(2.75, 2.58)[0] == 1.0  # within a quarter year
    assert scout.experience_fit(3, 2.58)[0] == 0.6  # 3+ asked, 2.6 held: slight stretch
    assert scout.experience_fit(3.5, 2.58)[0] == 0.6
    assert scout.experience_fit(8, 2.58)[0] == 0.15
    assert scout.experience_fit(None, 2.58)[0] == 0.8


def test_location_fit():
    assert scout.location_fit("Bangalore Urban, Karnataka", "on-site", ["Bengaluru", "Pune"])[0] == 1.0
    assert scout.location_fit("Pune, Maharashtra", None, ["Bengaluru", "Pune"])[0] == 1.0
    assert scout.location_fit("Chennai", "on-site", ["Bengaluru"])[0] == 0.3
    assert scout.location_fit("India", "Remote", ["Remote (India)"])[0] == 1.0


def reading(**kw):
    base = dict(company="Acme", title="ML Engineer", location="Bengaluru", work_mode="on-site", min_years=2,
                skills=[JDSkill(name="Python", importance="required", kb_skill="Python"),
                        JDSkill(name="YOLO", importance="required", kb_skill="YOLO")],
                role_fit=0.9, legitimacy="ok")
    return scout.JobReading(**{**base, **kw})


def test_assess_verdicts():
    kb = KnowledgeBase.load(scout._kb_dir())
    strong = scout.assess(reading(), kb)
    assert strong["verdict"] == "strong" and strong["coverage"]["matched"] == ["Python", "YOLO"]
    gaps = scout.assess(reading(skills=[JDSkill(name="Kubernetes", importance="required"),
                                        JDSkill(name="AWS", importance="required")]), kb)
    assert gaps["parts"]["skills"] == 0 and gaps["verdict"] in ("stretch", "skip")
    assert any("Kubernetes" in c for c in gaps["concerns"])
    sus = scout.assess(reading(legitimacy="suspicious"), kb)
    assert sus["verdict"] == "skip" and sus["score"] <= 40  # hard skips never show a high score
    half = scout.assess(reading(skills=[JDSkill(name="Python", importance="required", kb_skill="Python"),
                                        JDSkill(name="Kubernetes", importance="required")]), kb)
    assert half["parts"]["skills"] == 0.5 and half["verdict"] != "strong"  # strong needs >= 70% skill coverage
    assert scout.assess(reading(min_years=9), kb)["verdict"] == "skip"
    avoid = kb.profile.preferences.industries_avoid
    if avoid:
        assert scout.assess(reading(company_industry=avoid[0]), kb)["verdict"] == "skip"
    noted = scout.assess(reading(skills=[JDSkill(name="Docker", importance="required", kb_skill="Docker")]), kb)
    assert noted["coverage"]["noted"] == ["Docker"] and 0 < noted["parts"]["skills"] < 1


# ---------- the full agent loop (fake browser + fake Gemini) ----------

def connect():
    agent = browser.get_agent()
    agent.__init__()
    agent.fail_id = None
    client.post("/api/linkedin/launch")
    client.post("/api/linkedin/check")
    client.post("/api/linkedin/check")
    assert client.get("/api/linkedin/status").json()["state"] == "signed_in"
    return agent


def wait(job_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get(f"/api/jobs/{job_id}").json()
        if s["status"] in ("done", "error"):
            return s
        time.sleep(0.05)
    raise AssertionError("scout job stuck")


def test_scout_requires_linkedin():
    browser.get_agent().__init__()
    r = client.post("/api/scout/start", json={"keywords": ["ML Engineer"]})
    assert r.status_code == 400 and "Connect LinkedIn" in r.json()["detail"]


def test_scout_full_run_ranks_and_remembers(data_dir, tmp_path):
    connect()
    (data_dir / "jobs_seen.json").unlink(missing_ok=True)
    tracker = data_dir / "tracker.csv"  # other tests may have saved applications for these jobs: set it aside
    if tracker.exists():
        tracker.replace(tmp_path / "tracker.csv")
    try:
        _scout_full_run(data_dir)
    finally:
        if (tmp_path / "tracker.csv").exists():
            (tmp_path / "tracker.csv").replace(tracker)


def _scout_full_run(data_dir):
    d = client.get("/api/scout/defaults").json()
    assert d["keywords"] and d["max_allowed"] == scout.MAX_JOBS
    snap = client.post("/api/scout/start", json={"keywords": ["ML Engineer"], "locations": ["Bengaluru"],
                                                 "days": 7, "max_jobs": 4}).json()
    s = wait(snap["id"])
    assert s["status"] == "done", s.get("error")
    stages = [e.get("stage") for e in s["events"] if e["type"] == "progress"]
    assert stages[0] == "search" and stages.count("open_job") == 4 and stages.count("assessed") == 4 and stages[-1] == "ranked"
    assert any(e.get("shot") for e in s["events"])
    scan = client.get(f"/api/scans/{s['result']['scan_id']}").json()
    scores = [j["assessment"]["score"] for j in scan["jobs"]]
    assert scores == sorted(scores, reverse=True)
    by_company = {j["reading"]["company"]: j["assessment"] for j in scan["jobs"]}
    assert by_company["VisionCo"]["verdict"] == "strong"
    assert by_company["BigCorp"]["verdict"] == "skip"  # 8+ years
    assert by_company["QuickHire Agency"]["verdict"] == "skip"  # suspicious
    assert "Kubernetes" in [m["name"] for m in by_company["LLM Labs"]["coverage"]["missing"]]
    assert by_company["LLM Labs"]["verdict"] == "good"  # missing a required skill: not "strong"
    assert by_company["QuickHire Agency"]["score"] <= 40
    top = scan["jobs"][0]
    assert top["description"].startswith("FAKEJOB") and top["url"].endswith(f"/jobs/view/{top['id']}/")
    assert client.get(top["shot"]).status_code == 200
    assert client.get("/api/scans").json()[0]["id"] == scan["id"]

    # a second scan skips everything already seen
    s2 = wait(client.post("/api/scout/start", json={"keywords": ["ML Engineer"], "max_jobs": 4}).json()["id"])
    scan2 = client.get(f"/api/scans/{s2['result']['scan_id']}").json()
    assert scan2["jobs"] == [] and scan2["skipped_seen"] == 4
    assert any(e.get("stage") == "empty" for e in s2["events"])
    # ...unless asked to include them
    s3 = wait(client.post("/api/scout/start", json={"keywords": ["ML Engineer"], "max_jobs": 2, "include_seen": True}).json()["id"])
    assert len(client.get(f"/api/scans/{s3['result']['scan_id']}").json()["jobs"]) == 2

    # dismiss is remembered
    assert client.post(f"/api/seen/{top['id']}/dismiss", json={"dismissed": True}).json()["ok"]
    assert next(j for j in client.get(f"/api/scans/{scan['id']}").json()["jobs"] if j["id"] == top["id"])["dismissed"]


def test_scout_survives_a_failed_job(data_dir):
    agent = connect()
    agent.fail_id = "9000002"
    s = wait(client.post("/api/scout/start", json={"keywords": ["x y"], "max_jobs": 4, "include_seen": True}).json()["id"])
    scan = client.get(f"/api/scans/{s['result']['scan_id']}").json()
    assert len(scan["jobs"]) == 3 and scan["failed"][0]["id"] == "9000002"
    agent.fail_id = None


def test_scout_stop(data_dir):
    connect()
    fakes.Calls.delay = 0.4
    try:
        snap = client.post("/api/scout/start", json={"keywords": ["ML"], "max_jobs": 4, "include_seen": True}).json()
        time.sleep(1.2)
        assert client.post(f"/api/jobs/{snap['id']}/cancel").json()["ok"]
        s = wait(snap["id"])
        scan = client.get(f"/api/scans/{s['result']['scan_id']}").json()
        assert s["status"] == "done" and 0 < len(scan["jobs"]) < 4
        assert any(e.get("stage") == "stopped" for e in s["events"])
        assert client.post(f"/api/jobs/{snap['id']}/cancel").status_code == 409
    finally:
        fakes.Calls.delay = 0.0


def test_scout_stops_cleanly_when_signed_out(data_dir):
    agent = connect()
    agent.state = "signed_out"
    r = client.post("/api/scout/start", json={"keywords": ["ML"]})
    assert r.status_code == 400


def test_scan_endpoints_validate():
    assert client.get("/api/scans/..%2F..%2Fknowledge_base").status_code == 404
    assert client.get("/api/scans/nope").status_code == 404
    assert client.get("/api/scans/x/shots/..%2Fresults.json").status_code == 404
    assert client.post("/api/seen/abc/dismiss", json={}).status_code == 400
    assert client.post("/api/scout/start", json={"keywords": []}).status_code == 422
    assert client.post("/api/scout/start", json={"keywords": ["a"], "max_jobs": 999}).status_code == 422


def test_scout_ends_cleanly_if_chrome_closes(data_dir):
    agent = connect()
    from jobagent.browser import BrowserError

    def closed(*a, **k):
        raise BrowserError("The agent's Chrome window is not open. Click 'Open Chrome' first.")
    agent.search_jobs = closed
    try:
        s = wait(client.post("/api/scout/start", json={"keywords": ["ML"], "max_jobs": 2}).json()["id"])
        assert s["status"] == "done" and "not open" in s["result"]["stop_reason"]
    finally:
        del agent.search_jobs


def test_scout_drops_jobs_older_than_the_window(data_dir):
    """LinkedIn sometimes ignores the date filter: cards older than the chosen window are dropped."""
    agent = connect()
    real = type(agent).search_jobs
    ages = ["Posted 2 hours ago", "3 weeks ago", None, "1 month ago", "1 day ago"]

    def mixed(self, url, want=15, max_pages=3):
        assert "f_TPR=r86400" in url
        return [{**c, "posted": ages[i % len(ages)]} for i, c in enumerate(real(self, url, want, max_pages))]
    agent.search_jobs = mixed.__get__(agent)
    try:
        s = wait(client.post("/api/scout/start", json={"keywords": ["ML"], "max_jobs": 10, "include_seen": True}).json()["id"])
        assert s["status"] == "done", s.get("error")
        done = [e for e in s["events"] if e.get("stage") == "search_done"]
        n = len(fakes.FAKE_JOBS)
        old = sum(1 for i in range(n) if ages[i % len(ages)] in ("3 weeks ago", "1 month ago"))
        assert old and done[0]["too_old"] == old and "older than 24 hours" in done[0]["message"]
        assert sum(e.get("stage") == "open_job" for e in s["events"]) == n - old
    finally:
        del agent.search_jobs


def test_scout_defaults_to_past_24_hours():
    assert client.get("/api/scout/defaults").json()["days"] == 1
