"""Browser tests: drive the real UI in Chromium against a server with a fake Gemini.

Screenshots go to $E2E_SHOTS (default: a temp folder). Skipped if Playwright's Chromium isn't installed.
"""

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

import fakes

pw = pytest.importorskip("playwright.sync_api")

PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = Path(os.getenv("E2E_SHOTS", tempfile.mkdtemp(prefix="jobagent_shots_")))
SHOTS.mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="module")
def server():
    from testdata import make_data_dir
    env = {**os.environ, "FAKE_DELAY": "0.6", "E2E_DATA": str(make_data_dir())}  # inside the test run's temp: cleaned up
    env.pop("JOBAGENT_DATA", None)
    proc = subprocess.Popen([sys.executable, str(Path(__file__).parent / "serve_fake.py"), str(PORT)], env=env)
    for _ in range(100):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield BASE
    proc.kill()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


def new_page(browser, w=1440, hgt=900, dark=False):
    ctx = browser.new_context(viewport={"width": w, "height": hgt}, color_scheme="dark" if dark else "light")
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: page.errors.append(f"console: {m.text}") if m.type == "error" else None)
    page.set_default_timeout(15000)
    return page


def shot(page, name, full=True):
    page.wait_for_timeout(700)  # let entrance animations settle
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=full)


def no_overflow(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_desktop_full_journey(server, browser):
    page = new_page(browser)
    page.goto(server)

    # ---- overview
    page.wait_for_selector("text=let's land your next role")
    assert page.locator(".stat").count() == 4
    page.wait_for_function("document.querySelector('.model-pill').classList.contains('ok')")
    shot(page, "01_overview_desktop")

    # ---- interview: answer -> review -> correction -> save
    page.click("a[data-route=interview]")
    page.wait_for_selector(".qcard")
    assert page.locator(".seg button[aria-pressed=true]").inner_text().startswith("Skipped")  # no open ones left
    page.locator(".qcard.skipped").first.click()
    page.fill("#answer", "In March 2023 I did a 1 month contract as data analyst, Power BI dashboards with SQL.")
    page.reload()  # draft must survive a refresh
    page.wait_for_selector("#answer")
    assert "1 month contract" in page.input_value("#answer")
    shot(page, "02_interview_compose")
    page.click("text=Structure with Gemini")
    page.wait_for_selector(".orb")
    shot(page, "03_interview_thinking", full=False)
    page.wait_for_selector("text=Here's what Gemini understood")
    assert page.locator(".fact").first.is_visible()
    assert page.locator("text=Test Contract Co").first.is_visible()
    shot(page, "04_interview_review")
    page.fill("input[placeholder^='Something wrong']", "it was 2 months")
    page.click("text=Fix it")
    page.wait_for_selector("text=2023-03 → 2023-05")
    page.click("text=Save to knowledge base")
    page.wait_for_selector("text=Saved to your knowledge base")
    shot(page, "05_interview_saved", full=False)
    page.click("text=Next question")
    page.wait_for_selector("#answer")

    # switching questions is blocked while a review is pending? (no job now, so switching works)
    page.locator(".qcard.free").click()
    assert "Tell me anything" in page.inner_text(".question-big")

    # ---- knowledge
    page.click("a[data-route=knowledge]")
    page.wait_for_selector(".timeline")
    assert page.locator("text=Test Contract Co").first.is_visible()
    shot(page, "06_knowledge_experience")
    page.click(".seg button:has-text('Skills')")
    page.click(".chip:has-text('YOLO')")
    page.wait_for_selector(".drawer")
    import re
    n = int(re.search(r"Evidence \((\d+)\)", page.inner_text(".drawer")).group(1))
    assert n >= 2  # YOLO is backed by several achievements
    shot(page, "07_knowledge_skill_drawer", full=False)
    page.keyboard.press("Escape")
    assert page.locator(".drawer").count() == 0
    page.click(".seg button:has-text('Projects')")
    page.locator(".switch").first.click()
    page.wait_for_selector("text=Excluded from all resumes.")
    page.locator(".switch").first.click()
    page.wait_for_selector("text=Will be used in resumes.")

    # ---- tailor: run -> live progress -> review -> approve
    page.click("a[data-route=tailor]")
    page.fill("#jd", "too short")
    page.click("text=Tailor my resume")
    page.wait_for_selector("text=at least 200 characters")
    page.fill("#jd", fakes.SAMPLE_JD)
    page.fill("#url", "https://example.com/job/1")
    page.click("text=Tailor my resume")
    page.wait_for_selector(".steps")
    page.wait_for_selector(".feed .ev")
    shot(page, "08_tailor_running", full=False)
    page.reload()  # refresh mid-run: must reattach to the same job
    page.wait_for_selector("text=Ready for review", timeout=30000)
    feed_text = page.evaluate("JSON.stringify(window.__dummy||null)")  # noqa: F841 (page still alive)
    assert page.locator(".diff").count() >= 3
    page.wait_for_timeout(2600)  # gauge count-up finishes
    score = float(page.inner_text(".gauge .num b"))
    assert score > 60
    page.locator(".cite").first.click()
    assert page.locator(".cite-box").first.is_visible()
    assert page.locator("text=Newly covered").is_visible()
    assert page.locator("text=No record in your KB").is_visible()
    shot(page, "09_tailor_review")
    page.click("text=Request changes")
    page.fill(".actionbar ~ div textarea", "shorter headline please")
    page.click("text=Re-plan with this feedback")
    page.wait_for_selector(".steps")
    page.wait_for_selector("text=Ready for review", timeout=30000)
    page.click("text=Approve & save")
    page.wait_for_selector("text=Resume saved", timeout=30000)
    shot(page, "10_tailor_saved", full=False)

    # ---- applications
    page.click("a[data-route=applications]")
    page.wait_for_selector(".app-row")
    page.select_option(".status-select", "applied")
    page.wait_for_selector("text=Northwind Vision Labs: Applied")
    page.reload()
    page.wait_for_selector(".app-row")
    assert page.locator(".status-select").first.input_value() == "applied"
    shot(page, "11_applications")

    # ---- offline resilience
    page.route("**/api/**", lambda r: r.abort())
    page.click("a[data-route=overview]")
    page.wait_for_selector("text=Something went wrong", timeout=20000)
    assert page.locator("#conn-banner").is_visible()
    shot(page, "12_offline", full=False)
    page.unroute("**/api/**")
    page.click("text=Try again")
    page.wait_for_selector("text=let's land your next role")
    page.wait_for_selector("#conn-banner", state="hidden")

    # ---- theme toggle (the app is dark-first)
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.click("#theme-btn")
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    shot(page, "13_overview_light")
    page.click("#theme-btn")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.click("a[data-route=tailor]")
    page.wait_for_selector("#jd")
    shot(page, "14_tailor_form_dark", full=False)

    real_errors = [e for e in page.errors if "Failed to load resource" not in e and "ERR_FAILED" not in e]
    assert not real_errors, real_errors
    page.context.close()


def test_mobile_layout(server, browser):
    page = new_page(browser, 390, 844)
    page.goto(server)
    page.wait_for_selector("text=let's land your next role")
    assert page.locator("#tabbar").is_visible() and not page.locator(".sidebar").is_visible()
    assert no_overflow(page)
    shot(page, "20_mobile_overview")
    for route in ("autopilot", "scout", "outreach", "profile", "interview", "knowledge", "tailor", "applications", "editor", "linkedin"):
        page.click(f"#tabbar a[data-route={route}]")
        page.wait_for_timeout(900)
        assert no_overflow(page), f"horizontal overflow on {route}"
        shot(page, f"21_mobile_{route}")
    page.click("#tabbar a[data-route=tailor]")
    page.fill("#jd", fakes.SAMPLE_JD)
    page.click("text=Tailor my resume")
    page.wait_for_selector("text=Ready for review", timeout=30000)
    page.wait_for_timeout(1500)
    assert no_overflow(page)
    shot(page, "22_mobile_review")
    page.click("text=Discard")  # confirm() dialog
    assert not page.errors, page.errors
    page.context.close()


def test_tablet_and_dark(server, browser):
    page = new_page(browser, 900, 1100, dark=True)
    page.goto(server + "/#/knowledge")
    page.wait_for_selector(".timeline")
    width = page.evaluate("document.querySelector('.sidebar').getBoundingClientRect().width")
    assert width < 100  # collapsed icon rail
    assert no_overflow(page)
    shot(page, "30_tablet_knowledge_dark")
    page.goto(server + "/#/interview")
    page.wait_for_selector(".qcard")
    shot(page, "31_tablet_interview_dark")
    assert not page.errors, page.errors
    page.context.close()


def test_reduced_motion_still_renders(server, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
    page = ctx.new_page()
    page.goto(server)
    page.wait_for_selector(".stat .v")
    page.wait_for_timeout(300)
    values = page.locator(".stat .v").all_inner_texts()
    assert all(v.strip().isdigit() for v in values)
    ctx.close()


def test_linkedin_screen(server, browser):
    page = new_page(browser)
    page.goto(server + "/#/linkedin")
    page.wait_for_selector("text=Chrome is closed")
    assert page.locator("#li-url").is_visible()
    assert page.locator("text=Read page").locator("..").is_disabled() or page.locator("button:has-text('Read page')").is_disabled()
    shot(page, "40_linkedin_closed", full=False)
    page.click("button:has-text('Open Chrome')")
    page.wait_for_selector("h2:has-text('Sign in to LinkedIn')")
    shot(page, "41_linkedin_signin", full=False)
    page.click("button:has-text('Check sign-in')")  # fake: 1st check still signed out
    page.wait_for_timeout(600)
    page.click("button:has-text('Check sign-in')")  # 2nd check: signed in
    page.wait_for_selector("text=Connected to LinkedIn")
    assert page.locator("button:has-text('Read page')").is_enabled()
    page.click(".chip:has-text('My profile')")
    page.click("button:has-text('Read page')")
    page.wait_for_selector("text=Reading at human pace")
    page.wait_for_selector("pre.page-text")
    assert "Acme Vision Labs" in page.inner_text("pre.page-text")
    assert page.locator("text=1 / 120").is_visible()
    shot(page, "42_linkedin_read")
    page.fill("#li-url", "https://example.com/page")
    page.click("button:has-text('Read page')")
    page.wait_for_selector("text=Enter an https://www.linkedin.com/")
    page.reload()  # state survives a refresh (it lives in the server / Chrome, not the page)
    page.wait_for_selector("text=Connected to LinkedIn")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(500)
    assert no_overflow(page)
    shot(page, "43_linkedin_mobile")
    assert not page.errors, page.errors
    page.context.close()


def test_no_literal_null_or_undefined_text(server, browser):
    """Empty UI slots must never render as the words null/undefined."""
    page = new_page(browser)
    for route in ("overview", "autopilot", "scout", "outreach", "profile", "interview", "knowledge", "tailor", "applications", "editor", "linkedin"):
        page.goto(f"{server}/#/{route}")
        page.wait_for_timeout(1200)
        text = page.inner_text("#view")
        assert "null" not in text.split() and "undefined" not in text.split(), (route, text[:400])
    page.context.close()


def test_job_scout_screen(server, browser):
    page = new_page(browser)
    for path in ("launch", "check", "check"):
        page.request.post(f"{server}/api/linkedin/{path}")
    page.goto(server + "/#/scout")
    page.wait_for_selector("text=Start scouting")
    assert page.locator(".chip-input .chip").count() >= 1  # defaults from your target roles
    page.fill(".chip-input input >> nth=0", "Computer Vision Engineer")
    page.keyboard.press("Enter")
    page.locator(".range").fill("4")
    shot(page, "50_scout_form", full=False)
    page.click("button:has-text('Start scouting')")
    page.wait_for_selector("text=Agent view")
    page.wait_for_selector("img.agent-shot:not([hidden])", timeout=20000)
    page.wait_for_selector(".mini-result")
    shot(page, "51_scout_live", full=False)
    page.wait_for_selector(".verdict-tile", timeout=40000)
    assert page.locator(".job-card").count() >= 4
    first = page.locator(".job-card").first
    assert "VisionCo" in first.inner_text() and "strong match" in first.inner_text().lower()
    page.wait_for_timeout(1200)
    shot(page, "52_scout_results")
    page.click(".seg button:has-text('Skip')")
    assert page.locator(".job-card").count() == 2
    page.click(".seg button:has-text('All')")
    first = page.locator(".job-card").first
    first.locator("summary").click()
    assert first.locator("pre.page-text").is_visible()
    first.locator("button:has-text('Tailor resume')").click()
    page.wait_for_selector("#jd")
    assert "FAKEJOB" in page.input_value("#jd") and page.input_value("#company") == "VisionCo"
    page.goto(server + "/#/scout")  # results are still shown when coming back
    page.wait_for_selector(".verdict-tile")
    page.locator(".job-card").first.locator("button:has-text('Not interested')").click()
    page.wait_for_selector(".job-card.dismissed")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(600)
    assert no_overflow(page)
    shot(page, "53_scout_mobile")
    page.click("button:has-text('New scan')")
    page.wait_for_selector("text=Previous scans")
    assert not page.errors, page.errors
    page.context.close()


def test_profile_audit_screen(server, browser):
    page = new_page(browser)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    for path in ("launch", "check", "check"):
        page.request.post(f"{server}/api/linkedin/{path}")
    page.goto(server + "/#/profile")
    page.wait_for_selector("button:has-text('Audit my profile')")
    shot(page, "60_audit_start", full=False)
    page.click("button:has-text('Audit my profile')")
    page.wait_for_selector("text=Agent view")
    page.wait_for_selector(".steps")
    shot(page, "61_audit_running", full=False)
    page.wait_for_selector("text=Top actions", timeout=40000)
    assert page.locator(".action-row").count() == 2
    assert page.locator("text=Not on LinkedIn: Data Analyst at Brightpath Analytics").is_visible()
    assert page.locator(".option-box.flagged").count() >= 1  # unbacked headline flagged
    page.wait_for_timeout(1500)
    shot(page, "62_audit_result")
    page.locator(".action-row").first.click()
    page.wait_for_selector(".action-row.done")
    page.reload()
    page.wait_for_selector(".action-row.done")  # ticks survive a refresh
    page.locator(".option-box button:has-text('Copy')").first.click()
    page.wait_for_selector("text=Copied to clipboard")
    page.locator("button:has-text('Add to knowledge base')").first.click()
    page.wait_for_selector("text=Here's what Gemini understood", timeout=20000)  # Interview review opened
    assert "interview" in page.url
    page.click("button:has-text('Discard')")
    page.goto(server + "/#/profile")
    page.wait_for_selector("text=Top actions")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(600)
    assert no_overflow(page)
    shot(page, "63_audit_mobile")
    assert not page.errors, page.errors
    page.context.close()


def test_outreach_screen(server, browser):
    page = new_page(browser)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    for path in ("launch", "check", "check"):
        page.request.post(f"{server}/api/linkedin/{path}")
    page.goto(server + "/#/outreach")
    page.wait_for_selector("text=Pick a job")
    shot(page, "70_outreach_pick", full=False)
    if page.locator(".item button:has-text('Find people')").count():
        page.locator(".item button:has-text('Find people')").first.click()
    else:
        page.fill("input[aria-label=Company]", "VisionCo")
        page.fill("input[aria-label=Role]", "Machine Learning Engineer")
        page.click("button:has-text('Find people') >> nth=-1")
    page.wait_for_selector("text=Agent view")
    page.wait_for_selector(".contact-card", timeout=40000)
    assert page.locator(".contact-card").count() == 3
    first = page.locator(".contact-card").first
    assert "/200" in first.inner_text()
    page.wait_for_timeout(900)
    shot(page, "71_outreach_result")
    first.locator("button:has-text('Follow-up message')").click()
    assert "/700" in first.inner_text()
    first.locator("button:has-text('Copy message')").click()
    page.wait_for_selector("text=Copied to clipboard")
    first.locator("select").select_option("sent")
    page.wait_for_selector("text=: Sent")
    second = page.locator(".contact-card").nth(1)
    second.locator("input.input").fill("more casual")
    second.locator("button:has-text('Rewrite')").click()
    page.wait_for_selector("text=Rewritten.")
    page.reload()
    page.wait_for_selector(".contact-card")
    assert page.locator(".contact-card select").first.input_value() == "sent"  # status survives a refresh
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(600)
    assert no_overflow(page)
    shot(page, "72_outreach_mobile")
    page.click("button:has-text('Other jobs')")
    page.wait_for_selector("text=Previous outreach")
    assert not page.errors, page.errors
    page.context.close()


def test_autopilot_screen(server, browser):
    page = new_page(browser)
    for path in ("launch", "check", "check"):
        page.request.post(f"{server}/api/linkedin/{path}")
    page.goto(server + "/#/autopilot")
    page.wait_for_selector("text=Start autopilot")
    page.locator(".range").fill("4")
    page.locator(".switch:has-text('Include')").count()  # (setup has no include-seen toggle; seen jobs come from earlier tests)
    page.evaluate("() => { const f = JSON.parse(localStorage.getItem('ja.pipeline.form')); f.include_seen = true; localStorage.setItem('ja.pipeline.form', JSON.stringify(f)); }")
    page.reload()
    page.wait_for_selector("text=Start autopilot")
    assert "left today" in page.inner_text(".budget")
    shot(page, "80_autopilot_setup", full=False)
    page.click("button:has-text('Start autopilot')")
    page.wait_for_selector("text=Agent view")
    shot(page, "81_autopilot_scouting", full=False)
    page.wait_for_selector("text=Checkpoint 1", timeout=40000)
    assert page.locator(".pick-row").count() == 4
    assert page.locator(".pick-row.done").count() >= 1  # strong/good pre-selected
    shot(page, "82_autopilot_pick")
    # keep only the first job
    for i in range(page.locator(".pick-row").count()):
        row = page.locator(".pick-row").nth(i)
        if i == 0 and "done" not in (row.get_attribute("class") or ""):
            row.click()
        elif i > 0 and "done" in (row.get_attribute("class") or ""):
            row.click()
    assert "Continue with 1 job" in page.inner_text(".actionbar")
    page.click("button:has-text('Continue with 1 job')")
    page.wait_for_selector("text=Checkpoint 2", timeout=40000)
    assert page.locator(".diff").count() >= 1
    page.wait_for_timeout(1500)
    shot(page, "83_autopilot_review")
    page.reload()  # the checkpoint survives a refresh
    page.wait_for_selector("text=Checkpoint 2")
    page.click("button:has-text('Approve & continue')")
    page.wait_for_selector("text=Run complete", timeout=40000)
    assert page.locator(".todo-card").count() == 1
    assert "resume saved" in page.inner_text(".todo-card").lower()
    page.wait_for_timeout(900)
    shot(page, "84_autopilot_summary")
    page.click("text=open messages")
    page.wait_for_selector(".contact-card")
    page.goto(server + "/#/autopilot")
    page.wait_for_selector("text=Run complete")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(600)
    assert no_overflow(page)
    shot(page, "85_autopilot_mobile")
    assert not page.errors, page.errors
    page.context.close()


def test_resume_editor_screen(server, browser):
    page = new_page(browser)
    page.goto(server + "/#/editor")
    page.wait_for_selector(".ed-pick")
    shot(page, "70_editor_picker")
    page.click(".ed-pick >> text=Base resume")
    page.wait_for_selector(".ed-sec .ed-entry")
    assert page.locator(".ed-status.clean").is_visible()
    n_sections = page.locator(".ed-sec:not(.ed-top)").count()
    assert n_sections >= 4
    shot(page, "71_editor_desktop")

    # edit a bullet -> unsaved, draft kept, live checks
    first = page.locator(".ed-entry .ed-bullet textarea").first
    first.fill("Built and shipped vision models used daily on smart glasses.")
    page.wait_for_selector(".ed-status.dirty")
    # Enter adds a new bullet below and focuses it
    first.press("End")
    first.press("Enter")
    page.keyboard.type("Reduced inference latency to 4321 ms")
    page.wait_for_selector(".ed-issue >> text=not in your knowledge base", timeout=8000)  # 4321 is invented
    page.keyboard.press("Control+a")
    page.keyboard.press("Backspace")
    page.keyboard.press("Backspace")  # empty bullet + Backspace deletes it
    page.wait_for_timeout(400)
    assert page.locator(".ed-entry").first.locator(".ed-bullet").count() >= 1

    # move a section down with the button; the title order changes
    titles = lambda: page.locator(".ed-sec-title").evaluate_all("els => els.map(e => e.value)")
    before = titles()
    page.locator(".ed-sec:not(.ed-top)").first.locator("[aria-label='Move section down']").click()
    page.wait_for_timeout(500)
    after = titles()
    assert after[0] == before[1] and after[1] == before[0]
    page.click("text=Undo")
    page.wait_for_timeout(400)
    assert titles() == before

    # page view renders the live text
    page.click("[role=tab] >> text=Page view")
    page.wait_for_selector(".paper .p-title")
    assert "smart glasses" in page.inner_text(".paper")
    shot(page, "72_editor_page_view", full=False)

    # refresh keeps the draft
    page.reload()
    page.wait_for_selector("text=You have unsaved edits")
    page.click("text=Restore draft")
    page.wait_for_selector(".ed-status.dirty")
    assert page.locator(".ed-entry .ed-bullet textarea").first.input_value().startswith("Built and shipped vision")

    # save (Ctrl+S) -> clean, a version is kept, survives reload
    page.keyboard.press("Control+s")
    page.wait_for_selector(".ed-status.clean", timeout=15000)
    page.wait_for_selector(".toast >> text=Saved")
    page.reload()
    page.wait_for_selector(".ed-sec .ed-entry")
    assert not page.locator("text=You have unsaved edits").count()
    assert page.locator(".ed-entry .ed-bullet textarea").first.input_value().startswith("Built and shipped vision")
    page.click("button:has-text('Versions')")
    page.wait_for_selector(".ed-version")
    shot(page, "73_editor_versions", full=False)
    page.once("dialog", lambda d: d.accept())
    page.locator(".ed-version button").first.click()
    page.wait_for_selector(".toast >> text=Restored")
    page.wait_for_timeout(300)
    assert not page.locator(".ed-entry .ed-bullet textarea").first.input_value().startswith("Built and shipped vision")
    assert not page.errors, page.errors
    page.context.close()

    for w, hgt, name in ((390, 844, "74_editor_mobile"), (900, 1100, "75_editor_tablet")):
        page = new_page(browser, w, hgt, dark=w > 400)
        page.goto(server + "/#/editor/base")
        page.wait_for_selector(".ed-sec .ed-entry")
        page.wait_for_timeout(600)
        assert no_overflow(page), name
        page.locator(".ed-entry").first.locator("[aria-label='Delete bullet']").first.click()
        page.wait_for_selector(".ed-status.dirty")
        shot(page, name)
        assert not page.errors, page.errors
        page.context.close()


def test_message_a_person_screen(server, browser):
    page = new_page(browser)
    for path in ("launch", "check", "check"):
        page.request.post(f"{server}/api/linkedin/{path}")
    page.goto(server + "/#/outreach")
    page.wait_for_selector("text=Message a person")
    page.evaluate("() => localStorage.removeItem('jobagent.outreach.show')")
    page.fill("textarea[aria-label='LinkedIn profile links']",
              "https://www.linkedin.com/in/priya-shah-demo/\nhttps://www.linkedin.com/in/dev-kumar-demo/")
    assert "about 6 LinkedIn pages" in page.inner_text("body")
    page.click("button:has-text('Referral')")
    page.click("button:has-text('Read profiles & draft')")
    page.wait_for_selector(".contact-card", timeout=40000)
    assert page.locator(".contact-card").count() == 2
    assert "Messages for Priya, Dev" in page.inner_text("body")
    priya, dev = page.locator(".contact-card").nth(0), page.locator(".contact-card").nth(1)
    assert "Both studied at Riverside College of Engineering" in priya.inner_text()
    assert "From their profile" in priya.inner_text() and "/200" in priya.inner_text()
    assert "/700" in dev.inner_text() and "already connected" in dev.inner_text()  # 1st-degree: message only
    page.wait_for_timeout(700)
    shot(page, "73_message_a_person")
