# Job Agent

**A human-in-the-loop AI agent for job searching.** It scouts LinkedIn jobs, audits your profile, tailors your resume to each job without inventing anything, and drafts outreach messages. You stay in control: the agent only *reads* LinkedIn. You apply, connect and send messages yourself.

Built with **LangGraph**, **Gemini**, **FastAPI**, **Playwright** and **python-docx**. It runs entirely on your own machine.

![Overview](docs/screenshots/overview.png)

---

## Why it exists

Tailoring a resume for every job is slow, and AI tools that do it tend to *invent* skills and numbers. Job Agent takes the opposite approach:

- **A knowledge base is the single source of truth.** Your career facts live in YAML files. Every achievement has an id.
- **Every AI-proposed resume edit must cite the facts it is based on.**
- **A deterministic fact checker (plain Python, not an LLM) rejects edits** that add an unsupported skill, a number that isn't in your facts, a job you never held, or anything you marked "not used". Rejected edits go back to the LLM to fix.
- **You approve every resume** before it is saved, at a checkpoint where you see each edit next to the facts it cites.

## Features

| Module | What it does |
|---|---|
| **Autopilot** | One run: scout jobs → *you pick* → tailor a resume per job → *you approve* → draft outreach → summary. Built as a LangGraph orchestrator that delegates to the other agents and pauses at human checkpoints. |
| **Job Scout** | A browser agent clicks through LinkedIn job cards, reads each post in full, and scores it against your knowledge base (skills, experience, role fit, location, legitimacy). |
| **Tailor** | Paste a job description; get a fact-checked, ATS-friendly `.docx` + `.pdf` that keeps your resume's formatting and page count. |
| **Resume editor** | Edit any saved resume section by section: reorder, add or delete lines, with live keyword-match and honesty checks, version history and undo. |
| **Profile audit** | Reads your LinkedIn profile, compares it with your knowledge base and with what employers ask for, and suggests fixes (headline options, About rewrite, missing skills, inconsistencies). |
| **Outreach** | Finds the right people for a job (hiring team, team leads, alumni, recruiters), or reads the profiles you paste, and drafts a short connection note and a follow-up for each, built on real common ground. Drafts are checked for length, clichés and invented claims about you or them. |
| **Interview** | Grows the knowledge base: answer questions in plain language; Gemini turns your answer into structured facts that you review before they're saved. |

<table>
  <tr>
    <td><img src="docs/screenshots/autopilot_review.png" alt="Autopilot review checkpoint"><br><sub><b>Autopilot checkpoint</b>: each edit with the facts it cites</sub></td>
    <td><img src="docs/screenshots/job_scout.png" alt="Job Scout results"><br><sub><b>Job Scout</b>: jobs read and scored against the knowledge base</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/resume_editor.png" alt="Resume editor"><br><sub><b>Resume editor</b>: section-by-section editing with a live page view</sub></td>
    <td><img src="docs/screenshots/profile_audit.png" alt="Profile audit"><br><sub><b>Profile audit</b>: LinkedIn vs knowledge base vs market demand</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/outreach.png" alt="Outreach drafts"><br><sub><b>Outreach</b>: ranked contacts with drafts under LinkedIn's 200-character limit</sub></td>
    <td align="center"><img src="docs/screenshots/mobile.png" alt="Mobile layout" width="190"> <img src="docs/screenshots/light_mode.png" alt="Light mode" width="330"><br><sub><b>Responsive</b>, dark-first with a light theme</sub></td>
  </tr>
</table>

> All screenshots and samples use a **fictional candidate** (`examples/sample_data`). No real personal data is in this repository.

## Sample output

[`examples/sample_application/`](examples/sample_application) shows one real tailoring run, produced by Gemini, for the fictional candidate and a fictional job:

- [`jd.md`](examples/sample_application/jd.md): the job description and its parsed requirements
- [`fact_check_report.md`](examples/sample_application/fact_check_report.md): every edit, its reason and the knowledge-base facts it cites; requirements that were **not** added because there was no evidence
- `Alex_Rivera_Resume.docx` / `.pdf`: the tailored resume (keyword match 54.5% → 67.3%, still 2 pages)

## Architecture

```mermaid
flowchart LR
    UI["Web UI<br/>(vanilla JS SPA)"] <-->|REST + event polling| API["FastAPI server<br/>background job runner"]
    API --> P["Autopilot graph<br/>(orchestrator)"]
    P --> S["Scout graph"]
    P --> T["Tailor graph"]
    P --> O["Outreach graph"]
    API --> A["Audit graph"]
    API --> I["Interview graph"]
    S & A & O --> B["Browser agent<br/>Playwright over CDP<br/>read-only, guarded clicks"]
    S & T & A & O & I --> G["Gemini<br/>Pydantic structured outputs"]
    T --> V["Fact checker<br/>(deterministic)"]
    T & I & V --> KB[("Knowledge base<br/>YAML")]
    T --> D["python-docx + MS Word<br/>.docx / .pdf / page count"]
```

**Tailor graph** (each step is a LangGraph node):

```mermaid
flowchart LR
    parse["Parse JD<br/>+ score match"] --> plan["Gemini plans edits<br/>citing achievement ids"]
    plan --> check{"Fact checker<br/>+ page count"}
    check -- "rejected (max 3 tries)" --> plan
    check -- passed --> review["✋ Human review<br/>(interrupt)"]
    review -- "feedback" --> plan
    review -- "approve" --> save["Save .docx, .pdf,<br/>jd.md, tracker row"]
    review -- "discard" --> stop([end])
```

Design notes:

- **Human-in-the-loop.** Approvals use LangGraph `interrupt()` and a checkpointer. Each checkpoint lives in its own node, because LangGraph re-runs a node from the start when it resumes, and nothing that writes files may run twice.
- **Long-running work.** Graphs run as background jobs. The UI polls an incremental event log (`/api/jobs/{id}?since=N`), so runs survive page refreshes and server hiccups, and can be cancelled.
- **Reliability.** Every LLM call uses a Pydantic schema, a timeout, retries and a fallback model.
- **Formatting-safe resume edits.** Text is swapped inside existing Word runs, and new bullets are deep copies of existing ones, so fonts, numbering and tab stops carry over. MS Word (via COM) renders the PDF and checks the page count.

## Safety rules for LinkedIn

- The agent drives **its own Chrome window** (separate profile, `--remote-debugging-port`). Your everyday browser is never touched.
- **You sign in yourself.** No password is ever seen or stored.
- **It never types, and clicks are guarded.** Every click checks the exact element under the cursor and is allowed only on a job card, a "… more" expander or the "Next" page button. Apply, Easy Apply, Save, Message, Connect and Follow are always refused, and tests enforce this.
- **Human pace:** 4–9 s between pages and at most 120 pages a day (configurable).
- Other people's names shown in LinkedIn sidebars are stripped before anything is saved or sent to the LLM.

Use it for your own job search and respect LinkedIn's terms of service.

## Quick start

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Google Chrome, a [Gemini API key](https://aistudio.google.com/). MS Word on Windows is optional; it's used for PDF export and page counts.

```bash
git clone https://github.com/piyush8227/job-agent.git
cd job-agent
uv sync
uv run playwright install chromium     # only needed for the browser tests
cp .env.example .env                   # then add your GOOGLE_API_KEY
```

**Try it with the fictional sample candidate:**

```bash
cp -r examples/sample_data/knowledge_base examples/sample_data/base_resume .
uv run python -m jobagent.server       # opens http://127.0.0.1:8765
```

**Use your own data:** put your resume in `base_resume/` (any `*.docx`) and your facts in `knowledge_base/`, using the sample files as templates. Then grow the knowledge base from the **Interview** screen. Both folders are git-ignored, so your data stays private.

Command-line tools are also available:

```bash
uv run python -m jobagent.kb check                 # gaps, e.g. resume skills no real work backs
uv run python -m jobagent.kb evidence "YOLO"       # which achievements back a skill
uv run python -m jobagent.tailor --jd jd.txt       # tailor from a job description file
uv run python -m jobagent.browser open | check     # the agent's Chrome window
```

Configuration (`.env`): `GOOGLE_API_KEY`, `GEMINI_MODEL` (heavy steps), `GEMINI_FAST_MODEL` (interactive steps), `JOBAGENT_PACE`, `JOBAGENT_DAILY_PAGES`, `JOBAGENT_NO_WORD=1` to skip MS Word.

## Tests

```bash
uv run pytest -q
```

About 190 tests run against a throwaway copy of the sample data, with a fake Gemini and a fake browser, so they're fast, free and never touch your files. They cover:

- the fact checker and the resume editor's formatting guarantees
- every API endpoint, and every agent graph including interrupts and cancellation
- the click guard
- **Playwright end-to-end tests** of the web UI at desktop, tablet and phone sizes, plus a real headless-Chrome lifecycle test

## Project structure

```
src/jobagent/
  kb.py             knowledge base models (Pydantic) + YAML storage + evidence lookup
  intake.py         interview graph: answer → structured facts → your review → save
  match.py          job description parsing + keyword-coverage score
  tailor.py         tailoring graph (parse → plan → check → review → save)
  verify.py         deterministic fact checker for resume edits
  resume_doc.py     formatting-preserving .docx edits, Word PDF export
  resume_editor.py  section-by-section editor, live checks, versions
  browser.py        Chrome over CDP, login detection, guarded clicks, page reading
  scout.py          Job Scout graph: search → read each job → score → rank
  audit.py          LinkedIn profile audit graph
  outreach.py       contact finding + message drafting graph
  person.py         "message a person": profile link -> common ground -> checked drafts
  pipeline.py       Autopilot orchestrator graph with human checkpoints
  jobs.py           background job runner with incremental event logs
  server.py         FastAPI app (REST API + static web UI)
  web/              single-page app (no build step)
examples/
  sample_data/          fictional knowledge base + base resume
  sample_application/   one real tailoring run on the sample data
tests/                  pytest + Playwright suite with fakes
docs/screenshots/       README images
```

Generated at runtime and git-ignored: `knowledge_base/`, `base_resume/`, `applications/`, `scans/`, `outreach/`, `runs/`, `profile_review/`, `browser_profile/`, `tracker.csv`, `.env`.

## Limitations

- The keyword-match score approximates ATS keyword coverage. Real ATS systems differ, so use it to compare versions of a resume.
- The PDF export and page count need MS Word on Windows. Without it, everything else works and `.docx` files are still produced.
- LinkedIn's markup changes over time, so the browser agent's selectors may need updates.
