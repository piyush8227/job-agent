"""Step 3 tests: URL rules, usage cap, API behaviour (fake browser) and a real headless Chrome run."""

import os
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from jobagent import browser
from jobagent.browser import BrowserAgent, BrowserError, NotSignedIn, classify_url, clean_text, is_allowed
from jobagent.server import app

client = TestClient(app)


# ---------- pure rules ----------

@pytest.mark.parametrize("url,ok", [
    ("https://www.linkedin.com/feed/", True), ("https://linkedin.com/in/x", True), ("https://in.linkedin.com/jobs/", True),
    ("http://www.linkedin.com/feed/", False), ("https://evil-linkedin.com/feed", False),
    ("https://www.linkedin.com.evil.io/feed", False), ("https://example.com", False), ("javascript:alert(1)", False),
    ("file:///C:/Windows", False), ("not a url", False),
])
def test_is_allowed(url, ok):
    assert is_allowed(url) is ok


@pytest.mark.parametrize("url,kind", [
    ("https://www.linkedin.com/feed/", "linkedin"), ("https://www.linkedin.com/in/me/", "linkedin"),
    ("https://www.linkedin.com/login?session_redirect=x", "login"), ("https://www.linkedin.com/uas/login", "login"),
    ("https://www.linkedin.com/authwall?trk=x", "login"), ("https://www.linkedin.com/", "login"),
    ("https://www.linkedin.com/checkpoint/challenge/abc", "checkpoint"), ("https://example.com/feed", "other"),
])
def test_classify_url(url, kind):
    assert classify_url(url) == kind


def test_clean_text():
    assert clean_text("a  \u00a0 b\n\n\n\n c \n\t\n") == "a b\n\nc"


def test_usage_counts_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "usage_file", lambda: tmp_path / "u.json")
    assert browser.usage()["pages"] == 0
    browser._count_page()
    browser._count_page()
    assert browser.usage()["pages"] == 2
    (tmp_path / "u.json").write_text('{"date": "2000-01-01", "pages": 99}')
    assert browser.usage()["pages"] == 0  # a new day resets the count
    (tmp_path / "u.json").write_text("corrupt{")
    assert browser.usage()["pages"] == 0  # a broken file never crashes reading


# ---------- API with the fake browser ----------

def test_linkedin_api_flow():
    fake = browser.get_agent()
    fake.__init__()  # fresh state
    assert client.get("/api/linkedin/status").json()["state"] == "closed"
    r = client.post("/api/linkedin/read", json={"url": "https://www.linkedin.com/in/me/"})
    assert r.status_code == 400 and "Not signed in" in r.json()["detail"]
    assert client.post("/api/linkedin/launch").json()["state"] == "signed_out"
    assert client.post("/api/linkedin/check").json()["state"] == "signed_out"
    assert client.post("/api/linkedin/check").json()["state"] == "signed_in"
    r = client.post("/api/linkedin/read", json={"url": "https://www.linkedin.com/in/me/"}).json()
    assert r["title"].startswith("Alex Rivera") and r["chars"] > 50
    for bad in ("https://example.com/xxxxxxxx", "http://www.linkedin.com/feed/", "https://www.linkedin.com.evil.io/x"):
        resp = client.post("/api/linkedin/read", json={"url": bad})
        assert resp.status_code == 400 and "linkedin.com" in resp.json()["detail"]
    assert client.post("/api/linkedin/read", json={"url": "x"}).status_code == 422


def test_browser_agent_never_types():
    """The agent never types or fills anything; clicks are covered by test_scout.test_every_click_goes_through_the_guard."""
    import inspect
    src = inspect.getsource(browser)
    for forbidden in (".fill(", ".type(", ".press(", "keyboard.", ".select_option(", ".set_input_files(", ".tap("):
        assert forbidden not in src, forbidden


# ---------- real Chrome (headless, throwaway profile, separate port) ----------

CHROME = browser.find_chrome()


@pytest.mark.skipif(CHROME is None, reason="Chrome not installed")
def test_real_chrome_lifecycle(tmp_path, monkeypatch):
    port = 9333
    monkeypatch.setenv("JOBAGENT_BROWSER_PROFILE", str(tmp_path / "profile"))
    monkeypatch.setattr(browser, "HEADLESS", True)
    monkeypatch.setattr(browser, "PACE", (0.2, 0.4))
    monkeypatch.setattr(browser, "usage_file", lambda: tmp_path / "usage.json")
    agent = BrowserAgent(port=port)
    try:
        assert agent.status()["state"] == "closed"

        t = time.time()
        s = agent.launch()
        assert browser.cdp_version(port), "remote debugging port should be open"
        assert s["state"] == "signed_out", s  # fresh profile: no LinkedIn session
        assert time.time() - t < 30

        s = agent.check_login()
        assert s["state"] in ("signed_out", "verification"), s
        assert classify_url(s["url"]) in ("login", "checkpoint", "other") or "linkedin.com" in s["url"]

        with pytest.raises(BrowserError, match="linkedin.com"):
            agent.read("https://example.com/")
        with pytest.raises(NotSignedIn):
            agent.read("https://www.linkedin.com/feed/")

        # a fake session cookie: LinkedIn rejects it and redirects to sign-in, which must be detected
        def add_cookie():
            agent._connect().contexts[0].add_cookies([{"name": "li_at", "value": "invalid-test-cookie",
                                                       "domain": ".linkedin.com", "path": "/", "secure": True}])
        agent._call(add_cookie)
        with pytest.raises(NotSignedIn):
            agent.read("https://www.linkedin.com/feed/")
        assert not agent._call(agent._signed_in_cookie)  # the broken session cookie was cleared
        assert agent.status()["state"] == "signed_out"

        # launching again just reuses the open window
        assert agent.launch()["state"] in ("signed_out", "signed_in", "verification")

        agent.close()
        for _ in range(40):
            if not browser.cdp_version(port):
                break
            time.sleep(0.25)
        assert agent.status()["state"] == "closed"

        # and it comes back cleanly after being closed (reconnect path)
        assert agent.launch()["state"] in ("signed_out", "verification")

        # the user kills Chrome themselves: nothing hangs, the state just becomes "closed"
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
                        "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }"], capture_output=True)
        time.sleep(1)
        t = time.time()
        assert agent.status()["state"] == "closed"
        with pytest.raises(BrowserError, match="not open"):
            agent.read("https://www.linkedin.com/feed/")
        assert time.time() - t < 10
    finally:
        try:
            agent.close()
        except Exception:
            pass
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
                        "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }"], capture_output=True)
