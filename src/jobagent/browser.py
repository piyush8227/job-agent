"""The agent's own Chrome window, opened from the command line and driven through Playwright.

Safety by design:
- Separate Chrome profile (job-agent/browser_profile): never touches your everyday Chrome.
- You sign in yourself; no password is ever stored or typed by the agent.
- Navigation-only clicks: the agent never types. Every click goes through _safe_click(), which checks the
  exact element under the cursor and allows only: a job card, a "… more / see more" expander, or "Next" page.
  Apply / Easy Apply / Save / Message / Connect / Follow / feedback buttons are always refused.
- Human pace: random 4-9 s gap between page loads / job opens, and a daily page cap (default 120).

CLI:
    uv run python -m jobagent.browser open           # launch Chrome on LinkedIn
    uv run python -m jobagent.browser status
    uv run python -m jobagent.browser check          # open the feed and report: signed in / sign-in page / verification
    uv run python -m jobagent.browser read <linkedin url>
"""

from __future__ import annotations

import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import Future
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from . import config

CDP_PORT = int(os.getenv("JOBAGENT_CDP_PORT", "9222"))
DAILY_CAP = int(os.getenv("JOBAGENT_DAILY_PAGES", "120"))
PACE = tuple(float(x) for x in os.getenv("JOBAGENT_PACE", "4,9").split(","))  # seconds between page loads
HEADLESS = os.getenv("JOBAGENT_CHROME_HEADLESS") == "1"  # tests only
FEED_URL = "https://www.linkedin.com/feed/"

LOGIN_PATHS = ("/login", "/uas/login", "/authwall", "/signup", "/signin", "/uas/request-password-reset")
CHECKPOINT_PATHS = ("/checkpoint", "/challenge")


class BrowserError(RuntimeError):
    """A problem the user can act on (message is shown as-is)."""


class NotSignedIn(BrowserError):
    pass


# ---------- pure helpers (unit-tested) ----------

def profile_dir() -> Path:
    return Path(os.getenv("JOBAGENT_BROWSER_PROFILE", config.DATA / "browser_profile"))


def usage_file() -> Path:
    return config.DATA / "browser_usage.json"


def find_chrome() -> Path | None:
    candidates = [os.getenv("JOBAGENT_CHROME")] if os.getenv("JOBAGENT_CHROME") else []
    for base in (os.getenv("PROGRAMFILES"), os.getenv("PROGRAMFILES(X86)"), os.getenv("LOCALAPPDATA")):
        if base:
            candidates.append(str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    return next((Path(c) for c in candidates if c and Path(c).exists()), None)


def is_allowed(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and (host == "linkedin.com" or host.endswith(".linkedin.com"))


def classify_url(url: str) -> str:
    """login | checkpoint | linkedin | other"""
    if not is_allowed(url):
        return "other"
    path = urlparse(url).path.lower()
    if any(path.startswith(p) for p in CHECKPOINT_PATHS):
        return "checkpoint"
    if any(path.startswith(p) for p in LOGIN_PATHS) or path in ("", "/"):
        return "login"  # the logged-out home page is the sign-up/sign-in page
    return "linkedin"


def clean_text(text: str) -> str:
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    out, blank = [], 0
    for ln in lines:
        blank = blank + 1 if not ln else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out).strip()


# ---------- click guard (unit-tested) ----------

FORBIDDEN_CLICK = re.compile(
    r"\b(apply|applied|save|saved|unsave|message|messaging|connect|follow|following|unfollow|send|submit|post|"
    r"like|comment|repost|share|invite|interested|dismiss|hide|report|block|withdraw|delete|remove|helpful|"
    r"mark suggestion|update my profile|premium|subscribe|sign out|sign in|log out|not for me|reply|endorse|"
    r"download|upload|edit|add|pay|buy|try)\b", re.I)
EXPAND_LABEL = re.compile(r"^\s*(…|\.\.\.)?\s*(see|show)?\s*more\s*(…|\.\.\.)?\s*$", re.I)
NEXT_LABEL = re.compile(r"^\s*(next|view next page)\s*$", re.I)


def click_allowed(kind: str, label: str, tag: str = "", component_key: str = "", role: str = "",
                  aria: str | None = None) -> bool:
    """Decide from what is actually under the cursor.

    label = aria-label or visible text of the nearest clickable; aria = its aria-label alone (None = unknown).
    """
    label = re.sub(r"\s+", " ", label or "").strip()
    tag, role = (tag or "").upper(), (role or "").lower()
    if kind == "job_card":
        # the card body (identified by LinkedIn's component key); never a control inside it (e.g. "Dismiss job")
        if not component_key.startswith("job-card-component-ref-"):
            return False
        if tag in ("BUTTON", "INPUT", "SELECT", "TEXTAREA"):
            return False  # real buttons inside a card (e.g. "Dismiss job") are never clicked
        if role == "button" or tag == "A":
            # LinkedIn makes the whole card a <div role=button>. Its visible text includes badges such as
            # "Easy Apply", so judge it by its own aria-label (when known), not by every word inside it.
            return not FORBIDDEN_CLICK.search(label if aria is None else aria)
        return True
    if kind == "expand":
        # expanders must be real buttons: a "…see more" *link* navigates away (e.g. opens a post)
        if tag == "A" or tag not in ("BUTTON", "") and role != "button":
            return False
        return bool(EXPAND_LABEL.match(label)) and not FORBIDDEN_CLICK.search(label)
    if kind == "next_page":
        return bool(NEXT_LABEL.match(label))
    return False


JS_SCROLLERS = """() => [...document.querySelectorAll('div,ul,section,main')].filter(e =>
    e.scrollHeight > e.clientHeight + 50 && ['auto','scroll'].includes(getComputedStyle(e).overflowY)
    && e.getBoundingClientRect().width > 200)"""

JS_CURSOR = """([x, y]) => {
  let c = document.getElementById('__ja_cursor');
  if (!c) {
    c = document.createElement('div'); c.id = '__ja_cursor';
    c.style.cssText = 'position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;' +
      'transition:transform .5s cubic-bezier(.2,.8,.2,1);filter:drop-shadow(0 2px 4px rgba(0,0,0,.35))';
    c.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2l6.5 19 2.6-7.6L21 11z" ' +
      'fill="#4f46e5" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.documentElement.appendChild(c);
  }
  c.style.transform = `translate(${x - 4}px, ${y - 2}px)`;
}"""

JS_HIT = """([x, y]) => {
  const el = document.elementFromPoint(x, y);
  if (!el) return null;
  const clickable = el.closest('button, a, [role=button], input, select, textarea') || el;
  const card = el.closest('[componentkey^="job-card-component-ref-"]');
  return {tag: clickable.tagName, role: clickable.getAttribute('role') || '',
          aria: clickable.getAttribute('aria-label') || '',
          label: (clickable.getAttribute('aria-label') || clickable.innerText || '').slice(0, 200),
          component_key: card ? card.getAttribute('componentkey') : ''};
}"""


def parse_card(lines: list[str]) -> dict:
    dedup = []
    for ln in lines:
        ln = ln.replace("(Verified job)", "").strip()
        if ln and (not dedup or dedup[-1] != ln):
            dedup.append(ln)
    posted = next((ln for ln in dedup if re.search(r"\bago\b|^posted|just now", ln, re.I)), None)
    return {"title": dedup[0] if dedup else "", "company": dedup[1] if len(dedup) > 1 else "",
            "location": dedup[2] if len(dedup) > 2 else "", "posted": posted,
            "viewed": any(ln.lower() in ("viewed", "applied") for ln in dedup),
            "applied": any(ln.lower() == "applied" for ln in dedup)}


FOOTER_MARKERS = ("\nSelect language", "\nLinkedIn Corporation ©", "\nAbout\nAccessibility", "\nAbout\n\nAccessibility",
                  "\nAccessibility\n\nTalent Solutions", "\nAccessibility\nTalent Solutions")


def trim_footer(text: str) -> str:
    cut = min((i for i in (text.find(m) for m in FOOTER_MARKERS) if i > 0), default=len(text))
    return text[:cut].rstrip()


SIDEBAR_MARKERS = ("\nWho your viewers also viewed", "\nPeople you may know", "\nPeople also viewed",
                   "\nYou might like", "\nProfile language\n", "\nPublic profile & URL",
                   "\nMore profiles for you", "\nExplore Premium profiles")


def trim_sidebar(text: str) -> str:
    """Drop LinkedIn's right-hand rail and footer: it lists *other people* (never stored or sent to Gemini)."""
    cut = min((i for i in (text.find(m) for m in SIDEBAR_MARKERS) if i > 0), default=len(text))
    return trim_footer(text[:cut]).rstrip()


def job_description(text: str) -> str:
    """The 'About the job' part of a job page, for tailoring (falls back to the whole text)."""
    start = text.find("About the job")
    if start < 0:
        return text
    end = len(text)
    for marker in ("\nAbout the company", "\nShow less", "\nBenefits found in job post", "\nPeople also viewed",
                   "\nMore jobs", "\nSimilar jobs", "\nLooking for talent?"):
        i = text.find(marker, start + 20)
        if 0 < i < end:
            end = i
    return text[start + len("About the job"):end].strip()


TPR = {1: "r86400", 7: "r604800", 30: "r2592000"}  # LinkedIn "Date posted": past 24 h / week / month


def search_url(keywords: str, location: str = "", days: int = 1) -> str:
    from urllib.parse import urlencode
    params = {"keywords": keywords, "f_TPR": TPR.get(days, TPR[1]), "sortBy": "DD"}
    if location:
        params["location"] = location
    return "https://www.linkedin.com/jobs/search/?" + urlencode(params)


def keep_filters(wanted: str, landed: str) -> str | None:
    """LinkedIn redirects old search URLs (e.g. /jobs/search/ -> /jobs/search-results/) and can drop the
    date filter and sort on the way. Return the landed URL with our filters put back, or None if nothing was lost."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    want_q = dict(parse_qsl(urlsplit(wanted).query))
    parts = urlsplit(landed)
    got_q = dict(parse_qsl(parts.query))
    missing = {k: v for k, v in want_q.items() if k in ("f_TPR", "sortBy", "keywords", "location") and got_q.get(k) != v}
    if not missing or "/jobs/" not in parts.path:
        return None
    return urlunsplit(parts._replace(query=urlencode({**got_q, **missing})))


AGE_RE = re.compile(r"(\d+)\+?\s*(minute|min|hour|hr|h|day|d|week|wk|w|month|mo|year|yr|y)s?\b", re.I)
AGE_UNIT = {"minute": 1 / 1440, "min": 1 / 1440, "hour": 1 / 24, "hr": 1 / 24, "h": 1 / 24, "day": 1, "d": 1,
            "week": 7, "wk": 7, "w": 7, "month": 30, "mo": 30, "year": 365, "yr": 365, "y": 365}


def posted_days(text: str | None) -> float | None:
    """'Posted 3 hours ago' -> 0.125, 'Reposted 2 weeks ago' -> 14. None when the card shows no age."""
    if not text:
        return None
    low = text.lower()
    if "just now" in low or "moment" in low or "today" in low:
        return 0.0
    m = AGE_RE.search(low)
    return int(m.group(1)) * AGE_UNIT[m.group(2)] if m else None


def is_recent(posted: str | None, days: int) -> bool:
    """True if the card is within the window. Cards with no readable age are kept (LinkedIn already filtered)."""
    age = posted_days(posted)
    return age is None or age <= days


def cdp_version(port: int = CDP_PORT) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return json.loads(r.read())
    except Exception:
        return None


# ---------- usage (daily cap) ----------

_USAGE_LOCK = threading.Lock()


def usage() -> dict:
    with _USAGE_LOCK:
        try:
            data = json.loads(usage_file().read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if data.get("date") != str(date.today()):
            data = {"date": str(date.today()), "pages": 0}
        return {**data, "cap": DAILY_CAP}


def _count_page() -> None:
    with _USAGE_LOCK:
        try:
            data = json.loads(usage_file().read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if data.get("date") != str(date.today()):
            data = {"date": str(date.today()), "pages": 0}
        data["pages"] += 1
        tmp = usage_file().with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, usage_file())


# ---------- the agent ----------

class BrowserAgent:
    """Owns one Playwright connection on one worker thread (Playwright's sync API is single-threaded)."""

    def __init__(self, port: int = CDP_PORT):
        self.port = port
        self._q: queue.Queue = queue.Queue()
        self._pw = self._browser = self._page = None
        self._last_nav = 0.0
        self._proc: subprocess.Popen | None = None
        threading.Thread(target=self._loop, daemon=True, name="browser-agent").start()

    # -- worker plumbing --
    def _loop(self) -> None:
        while True:
            fn, fut = self._q.get()
            if fut.set_running_or_notify_cancel():
                try:
                    fut.set_result(fn())
                except BaseException as exc:  # hand every error back to the caller
                    fut.set_exception(exc)

    def _call(self, fn, timeout: float = 120):
        fut: Future = Future()
        self._q.put((fn, fut))
        return fut.result(timeout=timeout)

    # -- connection --
    def _disconnect(self) -> None:
        try:
            if self._browser:
                self._browser.close()  # for CDP connections this only detaches; Chrome stays open
        except Exception:
            pass
        self._browser = self._page = None

    def _connect(self):
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        self._disconnect()
        if not cdp_version(self.port):
            raise BrowserError("The agent's Chrome window is not open. Click 'Open Chrome' first.")
        if self._pw is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}", timeout=15000)
        return self._browser

    def _tab(self):
        browser = self._connect()
        if self._page is not None and not self._page.is_closed():
            return self._page
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        pages = [p for p in ctx.pages if not p.is_closed()]
        self._page = next((p for p in pages if "linkedin.com" in p.url), None) or (pages[0] if pages else ctx.new_page())
        return self._page

    def _signed_in_cookie(self) -> bool:
        ctx = self._connect().contexts
        if not ctx:
            return False
        return any(c["name"] == "li_at" and c.get("value") for c in ctx[0].cookies("https://www.linkedin.com"))

    # -- public API --
    def status(self) -> dict:
        return self._call(self._status, timeout=30)

    def _status(self) -> dict:
        chrome = find_chrome()
        base = {"chrome": str(chrome) if chrome else None, "profile": str(profile_dir()), "usage": usage(),
                "pace": list(PACE), "port": self.port}
        if not chrome and not cdp_version(self.port):
            return {**base, "state": "chrome_missing", "message": "Google Chrome was not found on this PC."}
        if not cdp_version(self.port):
            self._disconnect()
            return {**base, "state": "closed", "message": "The agent's Chrome window is closed."}
        try:
            signed = self._signed_in_cookie()
            url = self._tab().url
        except Exception as exc:
            self._disconnect()
            return {**base, "state": "closed", "message": f"Could not connect to Chrome: {exc}"}
        kind = classify_url(url)
        if kind == "checkpoint":
            state, msg = "verification", "LinkedIn wants to verify it's you. Finish the check in the Chrome window."
        elif signed and kind != "login":
            state, msg = "signed_in", "Signed in to LinkedIn."
        else:
            state, msg = "signed_out", "Sign in to LinkedIn in the Chrome window, then click 'Check sign-in'."
        return {**base, "state": state, "message": msg, "url": url}

    def launch(self) -> dict:
        return self._call(self._launch, timeout=60)

    def _launch(self) -> dict:
        if cdp_version(self.port):
            try:
                self._tab().bring_to_front()
            except Exception:
                pass
            return self._status()
        chrome = find_chrome()
        if not chrome:
            raise BrowserError("Google Chrome was not found. Install it, or set JOBAGENT_CHROME to chrome.exe.")
        profile_dir().mkdir(parents=True, exist_ok=True)
        args = [str(chrome), f"--remote-debugging-port={self.port}", f"--user-data-dir={profile_dir()}",
                "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                # keep working while the window is covered or in the background (otherwise Chrome throttles it)
                "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                "--disable-background-timer-throttling",
                "--window-size=1280,900"]
        if HEADLESS:
            args.append("--headless=new")
        args.append(FEED_URL)
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        for _ in range(60):
            if cdp_version(self.port):
                break
            time.sleep(0.25)
        else:
            raise BrowserError("Chrome started but its remote-control port did not open. Close any Chrome windows "
                               f"using the agent profile and try again (port {self.port}).")
        time.sleep(1.5)  # let the first page start loading
        return self._status()

    def close(self) -> None:
        """Close the agent's Chrome window (only the agent's own window)."""
        def _close():
            try:
                browser = self._connect()
                cdp = browser.new_browser_cdp_session()
                cdp.send("Browser.close")
            except Exception:
                pass
            self._disconnect()
        self._call(_close, timeout=30)

    def check_login(self) -> dict:
        return self._call(self._check_login, timeout=120)

    def _check_login(self) -> dict:
        page = self._tab()
        if classify_url(page.url) != "checkpoint":  # never navigate away from a security check
            self._goto(page, FEED_URL, count=False)
        return self._status()

    def read(self, url: str, shot_path: Path | None = None) -> dict:
        return self._call(lambda: self._read(url, shot_path), timeout=240)

    def _read(self, url: str, shot_path: Path | None = None) -> dict:
        if not is_allowed(url):
            raise BrowserError("Only https://www.linkedin.com pages can be read.")
        if usage()["pages"] >= DAILY_CAP:
            raise BrowserError(f"Daily limit of {DAILY_CAP} LinkedIn pages reached. This keeps your account safe; "
                               "try again tomorrow.")
        if not self._signed_in_cookie():
            raise NotSignedIn("Not signed in to LinkedIn. Sign in in the agent's Chrome window first.")
        page = self._tab()
        started = time.time()
        self._goto(page, url)
        kind = classify_url(page.url)
        if kind == "login":
            raise NotSignedIn("LinkedIn showed its sign-in page. Sign in again in the agent's Chrome window.")
        if kind == "checkpoint":
            raise BrowserError("LinkedIn is asking to verify it's you. Finish the check in the Chrome window.")
        self._scroll(page)
        self._scroll_inner(page)
        self._expand_all(page, root_js="document")
        data = page.evaluate(r"""() => {
            const root = document.querySelector('main') || document.body;
            const heads = [...root.querySelectorAll('h1,h2,h3')].map(h => h.innerText.trim()).filter(Boolean);
            const seen = new Set();
            const links = [...root.querySelectorAll('a[href*="/in/"]')].map(a => ({
                href: a.href.split('?')[0].replace(/\/$/, ''), text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 300)}))
              .filter(l => /linkedin\.com\/in\/[^/]+$/.test(l.href) && !seen.has(l.href + l.text) && seen.add(l.href + l.text));
            return {title: document.title, text: root.innerText || '', headings: [...new Set(heads)].slice(0, 80), links: links.slice(0, 150)};
        }""")
        text = trim_sidebar(clean_text(data["text"]))
        if shot_path:
            try:
                page.evaluate("() => window.scrollTo(0, 0)")
                page.wait_for_timeout(300)
                shot_path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(shot_path), type="jpeg", quality=55)
            except Exception:
                pass
        return {"url": url, "final_url": page.url, "title": data["title"], "headings": data["headings"], "links": data["links"],
                "text": text, "chars": len(text), "seconds": round(time.time() - started, 1)}

    # -- jobs (mouse-driven) --
    def search_jobs(self, url: str, want: int = 15, max_pages: int = 3) -> list[dict]:
        return self._call(lambda: self._search_jobs(url, want, max_pages), timeout=600)

    def _search_jobs(self, url: str, want: int, max_pages: int) -> list[dict]:
        if not is_allowed(url):
            raise BrowserError("Only linkedin.com searches are allowed.")
        self._require_session()
        page = self._tab()
        self._goto(page, url)
        if classify_url(page.url) == "login":
            raise NotSignedIn("LinkedIn showed its sign-in page. Sign in again in the agent's Chrome window.")
        fixed = keep_filters(url, page.url)
        if fixed and is_allowed(fixed):  # the redirect dropped the date filter: load it again with the filter
            self._goto(page, fixed)
            if classify_url(page.url) == "login":
                raise NotSignedIn("LinkedIn showed its sign-in page. Sign in again in the agent's Chrome window.")
        self.last_search_url = page.url
        cards: dict[str, dict] = {}
        for page_no in range(max_pages):
            try:
                page.wait_for_selector('[componentkey^="job-card-component-ref-"]', timeout=15000)
            except Exception:
                break  # no results
            stale = 0
            for _ in range(25):  # scroll inside the results list, collecting cards as they render
                before = len(cards)
                for c in page.evaluate("""() => [...document.querySelectorAll('[componentkey^="job-card-component-ref-"]')]
                        .map(c => ({key: c.getAttribute('componentkey'),
                                    lines: c.innerText.split('\\n').map(s => s.trim()).filter(Boolean)}))"""):
                    jid = c["key"].replace("job-card-component-ref-", "")
                    if jid.isdigit() and jid not in cards:
                        cards[jid] = {"id": jid, "url": f"https://www.linkedin.com/jobs/view/{jid}/", "page": page_no,
                                      **parse_card(c["lines"])}
                if len(cards) >= want:
                    break
                stale = stale + 1 if len(cards) == before else 0
                moved = page.evaluate("""() => {
                    const card = document.querySelector('[componentkey^="job-card-component-ref-"]');
                    let el = card; while (el && !(el.scrollHeight > el.clientHeight + 50 &&
                        ['auto','scroll'].includes(getComputedStyle(el).overflowY))) el = el.parentElement;
                    if (!el) return false;
                    const top = el.scrollTop; el.scrollBy(0, Math.round(el.clientHeight * 0.8)); return el.scrollTop > top;
                }""")
                page.wait_for_timeout(random.randint(500, 1100))
                if not moved and stale >= 2:
                    break
            if len(cards) >= want or page_no == max_pages - 1:
                break
            nxt = page.locator('[data-testid="pagination-controls-next-button-visible"], button[aria-label="View next page"]')
            if nxt.count() == 0 or not self._safe_click(page, nxt.first, "next_page"):
                break
            self._last_nav = time.time()
            _count_page()
            page.wait_for_timeout(random.randint(int(PACE[0] * 1000), int(PACE[1] * 1000)))
        return list(cards.values())[:want]

    def read_job(self, job_id: str, shot_path: Path | None = None) -> dict:
        return self._call(lambda: self._read_job(job_id, shot_path), timeout=240)

    def _read_job(self, job_id: str, shot_path: Path | None) -> dict:
        if not str(job_id).isdigit():
            raise BrowserError("Invalid job id.")
        if usage()["pages"] >= DAILY_CAP:
            raise BrowserError(f"Daily limit of {DAILY_CAP} LinkedIn pages reached. Try again tomorrow.")
        self._require_session()
        page = self._tab()
        started = time.time()
        wait = random.uniform(*PACE) - (time.time() - self._last_nav)
        if wait > 0:
            time.sleep(wait)
        card = page.locator(f'[componentkey="job-card-component-ref-{job_id}"]')
        clicked = False
        if card.count():
            card.first.scroll_into_view_if_needed(timeout=5000)
            page.wait_for_timeout(random.randint(300, 700))
            clicked = self._safe_click(page, card.first, "job_card", expect_key=f"job-card-component-ref-{job_id}")
        if clicked:
            try:
                # poll on a timer: requestAnimationFrame polling stalls when the window is covered
                page.wait_for_function(f"() => location.href.includes('{job_id}')", polling=500, timeout=12000)
            except Exception:
                clicked = False
        fallback_reason = None if clicked else (self.last_click["reason"] if card.count() else "card not in the list")
        if not clicked:  # card not on screen any more: open the job's own page instead
            page.goto(f"https://www.linkedin.com/jobs/view/{job_id}/", wait_until="domcontentloaded", timeout=45000)
        self._last_nav = time.time()
        _count_page()
        page.wait_for_timeout(random.randint(1500, 2500))
        if classify_url(page.url) == "login":
            raise NotSignedIn("LinkedIn showed its sign-in page. Sign in again in the agent's Chrome window.")
        detail_js = self._detail_root_js()
        try:  # the details pane re-renders after the click: wait for the new job's description
            page.wait_for_function(f"() => {{ const r = {detail_js}; return !!r && r.innerText.includes('About the job'); }}",
                                   polling=500, timeout=12000)
        except Exception:
            pass
        self._expand_all(page, root_js=detail_js)
        self._scroll_container(page, detail_js)
        self._expand_all(page, root_js=detail_js)  # sections that rendered while scrolling
        text = trim_sidebar(clean_text(page.evaluate(
            f"() => {{ const r = {detail_js}; return r ? r.innerText : document.body.innerText; }}")))
        if len(text) < 800:  # still loading: give it one more chance
            page.wait_for_timeout(2500)
            text = trim_sidebar(clean_text(page.evaluate(
                f"() => {{ const r = {detail_js}; return r ? r.innerText : document.body.innerText; }}")))
        if shot_path:
            try:
                page.evaluate(f"() => {{ const r = {detail_js}; if (r) r.scrollTo(0, 0); }}")
                page.wait_for_timeout(300)
                shot_path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(shot_path), type="jpeg", quality=55)
            except Exception:
                pass
        return {"id": job_id, "url": f"https://www.linkedin.com/jobs/view/{job_id}/", "via": "click" if clicked else "open", "fallback_reason": fallback_reason,
                "text": text, "chars": len(text), "seconds": round(time.time() - started, 1)}

    # -- mouse --
    def _safe_click(self, page, locator, kind: str, expect_key: str = "") -> bool:
        """Move a visible cursor to the element and click it, only if what's under the cursor is allowed.

        Re-measures up to 3 times (lists may still be scrolling). For job cards, the element under the cursor
        must belong to exactly the card we aimed at (`expect_key`).
        """
        self.last_click = {"kind": kind, "ok": False, "reason": "not attempted"}
        for attempt in range(3):
            page.wait_for_timeout(250 + 250 * attempt)  # let smooth scrolling settle
            try:
                box = locator.bounding_box(timeout=5000)
            except Exception:
                box = None
            if not box or box["width"] < 4 or box["height"] < 4:
                self.last_click["reason"] = "element not visible"
                continue
            vw, vh = page.evaluate("() => [window.innerWidth, window.innerHeight]")
            # aim at the left/upper part of a card (its title), the middle of a small button
            fx, fy = (0.3, 0.3) if kind == "job_card" else (0.5, 0.5)
            x = box["x"] + box["width"] * fx + random.uniform(-3, 3)
            y = box["y"] + box["height"] * fy + random.uniform(-2, 2)
            if not (0 < x < vw and 0 < y < vh):
                self.last_click["reason"] = "target outside the window"
                locator.scroll_into_view_if_needed(timeout=5000)
                continue
            hit = page.evaluate(JS_HIT, [x, y])
            if not hit:
                self.last_click["reason"] = "nothing under the cursor"
                continue
            if expect_key and hit["component_key"] != expect_key:
                self.last_click["reason"] = f"cursor is over a different element ({hit['component_key'] or hit['tag']})"
                continue
            if not click_allowed(kind, hit["label"], hit["tag"], hit["component_key"], hit["role"], hit["aria"]):
                self.last_click["reason"] = f"refused by safety guard: {hit['tag']} '{hit['label'][:60]}'"
                return False  # a forbidden target is never retried
            try:
                page.evaluate(JS_CURSOR, [x, y])  # the visible cursor glides there (CSS transition, ~0.5 s)
            except Exception:
                pass
            # few real mouse steps: every step makes LinkedIn re-render hover states (24 steps cost ~20 s)
            page.mouse.move(x, y, steps=random.randint(2, 3))
            page.wait_for_timeout(random.randint(450, 750))
            page.mouse.click(x, y, delay=random.randint(40, 110))
            self.last_click = {"kind": kind, "ok": True, "reason": "clicked"}
            return True
        return False

    def _detail_root_js(self) -> str:
        """JS expression for the job-details pane: the right-most scrollable panel, else <main>."""
        return ("([...document.querySelectorAll('div,section,main')].filter(e => e.scrollHeight > e.clientHeight + 50"
                " && ['auto','scroll'].includes(getComputedStyle(e).overflowY) && e.getBoundingClientRect().width > 300)"
                ".sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x)[0]"
                " || document.querySelector('main'))")

    def _expand_all(self, page, root_js: str, limit: int = 8) -> int:
        """Click '… more' / 'see more' expanders inside root (guarded), so collapsed text is read in full."""
        done = 0
        for _ in range(limit):
            idx = page.evaluate(f"""() => {{
                const root = {root_js}; if (!root) return -1;
                const btns = [...root.querySelectorAll('[data-testid="expandable-text-button"], button, [role=button]')]
                    .filter(b => b.tagName !== 'A' && !b.closest('a'));
                const re = /^\\s*(…|\\.\\.\\.)?\\s*(see|show)?\\s*more\\s*(…|\\.\\.\\.)?\\s*$/i;
                const b = btns.find(b => !b.dataset.jaDone && re.test((b.innerText || b.getAttribute('aria-label') || '').trim())
                                         && b.getBoundingClientRect().height > 0);
                if (!b) return -1;
                b.dataset.jaDone = '1'; b.dataset.jaTarget = '1'; b.scrollIntoView({{block: 'center'}});
                return 1;
            }}""")
            if idx < 0:
                break
            target = page.locator("[data-ja-target='1']").first
            before = page.url.split("#")[0]
            ok = self._safe_click(page, target, "expand")
            if ok:
                page.wait_for_timeout(600)
                if page.url.split("#")[0] != before:  # an expander must never navigate: undo and stop
                    try:
                        page.go_back(wait_until="domcontentloaded", timeout=20000)
                    except Exception:
                        page.goto(before, wait_until="domcontentloaded", timeout=45000)
                    break
            page.evaluate("() => document.querySelectorAll('[data-ja-target]').forEach(e => e.removeAttribute('data-ja-target'))")
            if ok:
                done += 1
                page.wait_for_timeout(random.randint(350, 700))
        return done

    def _scroll_container(self, page, root_js: str, steps: int = 14) -> None:
        for _ in range(steps):
            moved = page.evaluate(f"""() => {{ const r = {root_js}; if (!r || r === document.body) return false;
                const t = r.scrollTop; r.scrollBy(0, Math.round(r.clientHeight * 0.8)); return r.scrollTop > t; }}""")
            page.wait_for_timeout(random.randint(300, 650))
            if not moved:
                break

    def _scroll_inner(self, page) -> None:
        for i in range(page.evaluate(f"() => ({JS_SCROLLERS})().length")):
            self._scroll_container(page, f"(({JS_SCROLLERS})()[{i}])", steps=8)

    def _require_session(self) -> None:
        if not self._signed_in_cookie():
            raise NotSignedIn("Not signed in to LinkedIn. Sign in in the agent's Chrome window first.")

    # -- internals --
    def _goto(self, page, url: str, count: bool = True) -> None:
        wait = random.uniform(*PACE) - (time.time() - self._last_nav)
        if wait > 0 and self._last_nav:
            time.sleep(wait)  # human pace between page loads
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_load_state("load", timeout=15000)
        except Exception as exc:
            msg = str(exc)
            if "ERR_TOO_MANY_REDIRECTS" in msg:
                # LinkedIn loops like this when the session cookie is expired or broken: clear it so a fresh
                # sign-in works, and tell the user what to do.
                try:
                    page.context.clear_cookies(name="li_at")
                except Exception:
                    pass
                raise NotSignedIn("Your LinkedIn session has expired. Sign in again in the agent's Chrome window.")
            if "ERR_INTERNET_DISCONNECTED" in msg or "ERR_NAME_NOT_RESOLVED" in msg:
                raise BrowserError("No internet connection. Check your network and try again.")
            if "Timeout" not in type(exc).__name__ and "timeout" not in msg.lower():
                raise BrowserError(f"Could not open the page: {msg.splitlines()[0]}")
        finally:
            self._last_nav = time.time()
        if count:
            _count_page()

    def _scroll(self, page, steps: int = 8) -> None:
        last = -1
        for _ in range(steps):
            y = page.evaluate("() => { window.scrollBy(0, Math.round(window.innerHeight * 0.85)); return window.scrollY; }")
            page.wait_for_timeout(random.randint(450, 950))
            if y == last:
                break
            last = y
        page.evaluate("() => window.scrollTo(0, 0)")


_agent: BrowserAgent | None = None
_agent_lock = threading.Lock()


def get_agent() -> BrowserAgent:
    global _agent
    with _agent_lock:
        if _agent is None:
            _agent = BrowserAgent()
        return _agent


def set_agent(agent) -> None:
    """Tests swap in a fake."""
    global _agent
    _agent = agent


def main(argv: list[str]) -> None:
    agent = get_agent()
    cmd = argv[0] if argv else "status"
    try:
        if cmd == "open":
            print(agent.launch()["message"])
        elif cmd == "status":
            s = agent.status()
            print(f"{s['state']}: {s['message']}  (pages today {s['usage']['pages']}/{s['usage']['cap']})")
        elif cmd == "check":
            print(agent.check_login()["message"])
        elif cmd == "read" and len(argv) > 1:
            r = agent.read(argv[1])
            print(f"{r['title']}  ({r['chars']} chars, {r['seconds']} s)\n\n{r['text'][:3000]}")
        else:
            print(__doc__)
    except BrowserError as exc:
        print(exc)


if __name__ == "__main__":
    main(sys.argv[1:])
