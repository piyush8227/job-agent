"""A fake Gemini for tests: same interface as the LangChain chat model, canned structured outputs."""

from __future__ import annotations

import time

from jobagent.kb import Achievement, Experience, KBPatch, SkillUpdate
from jobagent.match import JDInfo, JDSkill
from jobagent.resume_doc import BulletDraft, EditPlan, ResumeEdit

SAMPLE_JD = """Machine Learning Engineer - GenAI & Computer Vision
Northwind Vision Labs (sample company) - Bengaluru (Hybrid)
We build on-device vision and voice assistants. Train and optimize object detection and segmentation models (YOLO)
for edge devices, deploy to mobile with TensorFlow Lite, build LLM conversational features with Gemini, prompt
engineering and guardrails (PII, hallucination control), own data annotation pipelines, build Power BI dashboards.
Requirements: 2-4 years ML engineering, Python, PyTorch, computer vision, LLM APIs, SQL.
Nice to have: Kubernetes, MLflow, AWS, speech-to-text, Java / Android.
"""


def _text(messages) -> str:
    return "\n".join(str(getattr(m, "content", m)) for m in messages)


class Calls:
    plan = 0
    delay = 0.0


def kbpatch(messages) -> KBPatch:
    text = _text(messages)
    answer = text.split("User's answer:")[-1]
    if "FAIL" in answer:
        raise RuntimeError("simulated Gemini failure")
    time.sleep(Calls.delay)
    if "2 months" in text:  # correction round
        return KBPatch(new_experiences=[Experience(title="Data Analyst", company="Test Contract Co", employment_type="contract",
                                                   start="2023-03", end="2023-05", achievements=[Achievement(
                                                       text="Built 3 Power BI dashboards with SQL.", skills=["Power BI", "SQL"])])])
    if "contract" in answer.lower():
        return KBPatch(new_experiences=[Experience(title="Data Analyst", company="Test Contract Co", employment_type="contract",
                                                   start="2023-03", end="2023-04", achievements=[Achievement(
                                                       text="Built 3 Power BI dashboards with SQL.", skills=["Power BI", "SQL"],
                                                       metrics="3 dashboards")])],
                       skill_updates=[SkillUpdate(name="Milvus", note="NOT USED - remove from resume")])
    return KBPatch(notes=[answer.strip()[:200]])


def jdinfo(messages) -> JDInfo:
    time.sleep(Calls.delay)
    return JDInfo(
        company="Northwind Vision Labs", role="Machine Learning Engineer", location="Bengaluru", work_mode="hybrid",
        years_required="2-4 years",
        skills=[JDSkill(name="Python", importance="required", kb_skill="Python"),
                JDSkill(name="PyTorch", importance="required", kb_skill="PyTorch"),
                JDSkill(name="Object Detection", importance="required", kb_skill="Object Detection"),
                JDSkill(name="Prompt Engineering", importance="required", kb_skill="Prompt Engineering"),
                JDSkill(name="PII detection", importance="required", kb_skill="PII detection"),
                JDSkill(name="Power BI", importance="preferred", kb_skill="Power BI"),
                JDSkill(name="Kubernetes", importance="preferred", kb_skill=None),
                JDSkill(name="AWS", importance="preferred", kb_skill=None)],
        keywords=["computer vision", "edge devices"], responsibilities=["train CV models"],
        red_flags=["Salary not disclosed"])


GOOD_EDITS = [
    ResumeEdit(op="replace_text", target=1, text="Machine Learning Engineer | Computer Vision | Python | Prompt Engineering",
               reason="match title"),
    ResumeEdit(op="insert_bullet_after", target=10, text="Applied prompt engineering for blind-user-friendly answers with PII detection.",
               cited_ids=["exp-acme-2024-a8"], reason="prompt engineering + PII"),
    ResumeEdit(op="add_experience", target=10, title="Data Analyst", company_location="Brightpath Analytics, Pune",
               dates="May 2024 - June 2024", reason="Power BI",
               bullets=[BulletDraft(text="Cleaned and structured 3000-5000 daily records and presented insights with Power BI.",
                                    cited_ids=["exp-brightpath-2024-a1"])]),
]
BAD_EDIT = ResumeEdit(op="insert_bullet_after", target=10, text="Deployed models on Kubernetes and AWS.",
                      cited_ids=["exp-acme-2024-a1"], reason="kubernetes")


def editplan(messages) -> EditPlan:
    Calls.plan += 1
    time.sleep(Calls.delay)
    text = _text(messages)
    if "PLANFAIL" in text:
        raise RuntimeError("simulated planner failure")
    if "rejected by the fact checker" in text or "candidate reviewed" in text:
        return EditPlan(headline_note="fixed plan", edits=GOOD_EDITS)
    return EditPlan(headline_note="first plan", edits=GOOD_EDITS + [BAD_EDIT])


RESPONDERS = {"KBPatch": kbpatch, "JDInfo": jdinfo, "EditPlan": editplan}


class FakeRunnable:
    def __init__(self, fn):
        self.fn = fn

    def with_fallbacks(self, _):
        return self

    def invoke(self, messages):
        return self.fn(messages)


class FakeLLM:
    def with_structured_output(self, schema):
        return FakeRunnable(RESPONDERS[schema.__name__])


def install() -> None:
    import jobagent.audit
    import jobagent.intake
    import jobagent.outreach
    import jobagent.person
    import jobagent.match
    import jobagent.scout
    import jobagent.tailor

    fake = lambda *a, **k: FakeLLM()  # noqa: E731
    for mod in (jobagent.intake, jobagent.match, jobagent.tailor, jobagent.scout, jobagent.audit, jobagent.outreach,
                jobagent.person):
        mod.get_llm = fake


# ---------- fake LinkedIn browser (for API + UI tests) ----------

PROFILE_TEXT = """Alex Rivera
NLP Engineer | Machine Learning Engineer | Python | NER | RAG
Bengaluru, Karnataka, India
About
Machine learning engineer building assistive AI for smart glasses.
Experience
Machine Learning Engineer
Acme Vision Labs Pvt Ltd · Full-time
Jun 2024 - Present
Skills
Python · YOLO · TensorFlow Lite"""


class FakeBrowserAgent:
    """closed -> (launch) signed_out -> (2nd check) signed_in."""

    def __init__(self):
        self.state, self.checks, self.pages = "closed", 0, 0

    def _s(self):
        msgs = {"closed": "The agent's Chrome window is closed.", "signed_out": "Sign in to LinkedIn.",
                "signed_in": "Signed in to LinkedIn."}
        return {"state": self.state, "message": msgs[self.state], "chrome": "C:/chrome.exe", "profile": "browser_profile",
                "usage": {"date": "today", "pages": self.pages, "cap": 120}, "pace": [4, 9], "port": 9222, "url": ""}

    def status(self):
        return self._s()

    def launch(self):
        if self.state == "closed":
            self.state = "signed_out"
        return self._s()

    def check_login(self):
        self.checks += 1
        if self.state == "signed_out" and self.checks >= 2:
            self.state = "signed_in"
        return self._s()

    def read(self, url):
        from jobagent.browser import NotSignedIn
        if self.state != "signed_in":
            raise NotSignedIn("Not signed in to LinkedIn. Sign in in the agent's Chrome window first.")
        time.sleep(Calls.delay)
        self.pages += 1
        return {"url": url, "final_url": "https://www.linkedin.com/in/alex-rivera-demo/", "title": "Alex Rivera | LinkedIn",
                "headings": ["Alex Rivera", "About", "Experience", "Skills"], "text": PROFILE_TEXT,
                "chars": len(PROFILE_TEXT), "seconds": 6.2}


def install_browser():
    from jobagent import browser
    agent = FakeBrowserAgent()
    browser.set_agent(agent)
    return agent


# ---------- fake job search (scout) ----------

FAKE_JOBS = {
    "9000001": dict(title="Machine Learning Engineer", company="VisionCo", location="Bengaluru", years="2+ years",
                    skills=[("Python", "required", "Python"), ("YOLO", "required", "YOLO"),
                            ("Object Detection", "required", "Object Detection"), ("TensorFlow Lite", "preferred", "TensorFlow Lite")],
                    role_fit=0.95, legit="ok"),
    "9000002": dict(title="GenAI Engineer", company="LLM Labs", location="Pune", years="2-4 years",
                    skills=[("Python", "required", "Python"), ("Prompt Engineering", "required", "Prompt Engineering"),
                            ("Kubernetes", "required", None), ("AWS", "preferred", None)],
                    role_fit=0.8, legit="ok"),
    "9000003": dict(title="Senior ML Architect", company="BigCorp", location="Bengaluru", years="8+ years",
                    skills=[("Python", "required", "Python"), ("MLOps", "required", None)], role_fit=0.4, legit="ok"),
    "9000004": dict(title="AI Developer (Work from home)", company="QuickHire Agency", location="Remote", years=None,
                    skills=[("Python", "required", "Python")], role_fit=0.6, legit="suspicious"),
}


def jobreading(messages):
    from jobagent.scout import JobReading
    text = _text(messages)
    jid = next((k for k in FAKE_JOBS if f"FAKEJOB {k}" in text), "9000001")
    j = FAKE_JOBS[jid]
    time.sleep(Calls.delay / 2)
    return JobReading(company=j["company"], title=j["title"], location=j["location"],
                      work_mode="remote" if j["location"] == "Remote" else "on-site", posted="1 day ago",
                      applicants="Over 100 applicants", easy_apply=True, years_required=j["years"],
                      min_years=float(j["years"].split("+")[0].split("-")[0]) if j["years"] else None,
                      skills=[JDSkill(name=n, importance=i, kb_skill=k) for n, i, k in j["skills"]],
                      role_fit=j["role_fit"], role_fit_reason="Title matches your target roles" if j["role_fit"] > .7 else "Seniority is higher than yours",
                      legitimacy=j["legit"], legitimacy_reasons=["Asks to contact on WhatsApp"] if j["legit"] == "suspicious" else [],
                      summary=f"{j['title']} building things")


RESPONDERS["JobReading"] = jobreading


def _fake_search(self, url, want=15, max_pages=3):
    from jobagent.browser import NotSignedIn
    if self.state != "signed_in":
        raise NotSignedIn("Not signed in to LinkedIn.")
    time.sleep(Calls.delay)
    self.pages += 1
    return [{"id": k, "url": f"https://www.linkedin.com/jobs/view/{k}/", "title": v["title"], "company": v["company"],
             "location": v["location"], "posted": "1 day ago", "viewed": False, "applied": False, "page": 0}
            for k, v in FAKE_JOBS.items()][:want]


def _fake_read_job(self, job_id, shot_path=None):
    from jobagent.browser import BrowserError
    if job_id == self.fail_id:
        raise BrowserError("simulated read failure")
    time.sleep(Calls.delay)
    self.pages += 1
    if shot_path:
        shot_path.parent.mkdir(parents=True, exist_ok=True)
        # tiny valid JPEG (1x1)
        shot_path.write_bytes(bytes.fromhex(
            "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c"
            "20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f000001050101010101010000"
            "0000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191"
            "a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a"
            "737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8"
            "d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9"))
    j = FAKE_JOBS[job_id]
    text = (f"{j['company']}\n{j['title']}\n{j['location']} · 1 day ago\nAbout the job\nFAKEJOB {job_id}\n"
            f"We need {', '.join(s[0] for s in j['skills'])}. {j['years'] or ''}\nAbout the company\n{j['company']} is great.")
    return {"id": job_id, "url": f"https://www.linkedin.com/jobs/view/{job_id}/", "via": "click", "fallback_reason": None,
            "text": text, "chars": len(text), "seconds": 3.1}


FakeBrowserAgent.fail_id = None
FakeBrowserAgent.search_jobs = _fake_search
FakeBrowserAgent.read_job = _fake_read_job


# ---------- fake profile audit ----------

def _fake_read(self, url, shot_path=None):
    from jobagent.browser import NotSignedIn
    if self.state != "signed_in":
        raise NotSignedIn("Not signed in to LinkedIn. Sign in in the agent's Chrome window first.")
    time.sleep(Calls.delay)
    self.pages += 1
    if shot_path:
        shot_path.parent.mkdir(parents=True, exist_ok=True)
        shot_path.write_bytes(b"\xff\xd8\xff\xd9")
    return {"url": url, "final_url": "https://www.linkedin.com/in/alex-rivera-demo/", "title": "Alex Rivera | LinkedIn",
            "headings": ["Alex Rivera", "About", "Experience", "Skills"], "text": PROFILE_TEXT + f"\n[{url}]",
            "chars": len(PROFILE_TEXT), "seconds": 3.0}


FakeBrowserAgent.read = _fake_read


def profilesnapshot(messages):
    from jobagent.audit import LICert, LIExperience, LIProject, ProfileSnapshot
    time.sleep(Calls.delay / 2)
    return ProfileSnapshot(
        name="Alex Rivera", headline="AI Engineer | Agentic AI · RAG · LLM Systems | LangGraph",
        about="I build ML systems for smart glasses. Shipped 10+ features.",
        experiences=[
            LIExperience(title="Machine Learning Engineer", company="Acme Vision Labs Pvt Ltd", start="2025-06", end="present",
                         description="Production ML for smart glasses."),
            LIExperience(title="Jr. ML Engineer", company="Acme Vision Labs Pvt Ltd", start="2024-06", end="2025-05",
                         description="Object detection for walking assistant."),
            LIExperience(title="Machine Learning Intern", company="Orbit Robotics Pvt Ltd", start="2021-11", end="2021-12",
                         description="Predictive analytics on ICMR data."),
        ],
        skills=["Python (Programming Language)", "Retrieval-Augmented Generation (RAG)", "LangChain", "Computer Vision",
                "Amazon Web Services (AWS)", "Guardian Chatbot - AI Assistant for Vision Glasses", "Machine Learning"],
        projects=[LIProject(name="Guardian Chatbot - AI Assistant for Vision Glasses",
                            description="Offline voice assistant with RAG-based knowledge injection and LangChain.")],
        certifications=[LICert(name="Oracle Cloud Infrastructure 2026 Certified Agentic AI Foundations Associate", issuer="Oracle")])


def advice(messages):
    from jobagent.audit import Action, Advice, ExperienceSuggestion
    time.sleep(Calls.delay / 2)
    return Advice(
        headline_options=["Machine Learning Engineer | Computer Vision & Conversational AI | Python, YOLO, LangGraph",
                          "ML Engineer | Edge AI | PyTorch, Kubernetes",
                          "NLP & ML Engineer | Python, TensorFlow Lite"],
        about_rewrite="I am a Machine Learning Engineer. I built a currency pipeline with 93% accuracy across four countries.",
        experience_suggestions=[ExperienceSuggestion(company="Acme Vision Labs Pvt Ltd", title="Machine Learning Engineer",
                                                     bullets=["Built YOLO models deployed with TensorFlow Lite."],
                                                     cited_ids=["exp-acme-2024-a3"])],
        actions=[Action(title="Resolve RAG conflict", why="KB says not used", how="Confirm or remove", impact="high", section="consistency"),
                 Action(title="Add TensorFlow Lite to Skills", why="Backed", how="Add it", impact="medium", section="skills")])


RESPONDERS["ProfileSnapshot"] = profilesnapshot
RESPONDERS["Advice"] = advice


# ---------- fake outreach ----------

PEOPLE_TEXT = """FAKEPEOPLE
Asha Rao • 2nd
Engineering Manager, ML Platform at VisionCo
Bengaluru
Current: Engineering Manager at VisionCo
Ravi Iyer is a mutual connection
Kiran Patil • 2nd
Talent Acquisition Partner at VisionCo
Meera Nair • 3rd+
Machine Learning Engineer at VisionCo | Lakeside Institute of Technology
Tom Smith • 2nd
Sales at OtherCorp"""
PEOPLE_LINKS = [{"href": "https://www.linkedin.com/in/asha-rao", "text": "Asha Rao  •  2nd  Engineering Manager"},
                {"href": "https://www.linkedin.com/in/kiran-patil", "text": "Kiran Patil"},
                {"href": "https://www.linkedin.com/in/meera-nair", "text": "Meera Nair"}]

_orig_fake_read = _fake_read


def _fake_read_outreach(self, url, shot_path=None):
    r = _orig_fake_read(self, url, shot_path)
    if "search/results/people" in url:
        return {**r, "text": PEOPLE_TEXT, "links": PEOPLE_LINKS}
    return {**r, "links": []}


FakeBrowserAgent.read = _fake_read_outreach


def peoplelist(messages):
    from jobagent.outreach import Person, PeopleList
    if "FAKEPEOPLE" not in _text(messages):
        return PeopleList(people=[])
    return PeopleList(people=[
        Person(name="Asha Rao", headline="Engineering Manager, ML Platform at VisionCo", degree="2nd",
               current="Engineering Manager at VisionCo", mutual="Ravi Iyer is a mutual connection", works_at_company=True),
        Person(name="Kiran Patil", headline="Talent Acquisition Partner at VisionCo", degree="2nd", works_at_company=True),
        Person(name="Meera Nair", headline="Machine Learning Engineer at VisionCo | Lakeside Institute of Technology", degree="3rd+",
               works_at_company=True),
        Person(name="Tom Smith", headline="Sales at OtherCorp", degree="2nd", works_at_company=False)])


class DraftCalls:
    n = 0


def drafts(messages):
    import json as _json
    import re as _re
    from jobagent.outreach import Draft, Drafts
    DraftCalls.n += 1
    text = _text(messages)
    people = _json.loads(_re.search(r"PEOPLE:\n(\[.*?\])", text, _re.S).group(1))
    fixing = "broke these rules" in text
    out = []
    for p in people:
        first = p["name"].split()[0]
        note = f"Hi {first}, I work on on-device ML at Acme Vision Labs and would love to connect about the ML role."
        if not fixing and p["index"] == 0:
            note = f"Hi {first}, I hope this finds you well. " + note  # cliche -> must be rewritten
        out.append(Draft(contact_index=p["index"], angle="same field", ask="chat" if p["kind"] != "peer" else "referral",
                         connection_note=note,
                         message=f"Hi {first}, I built a currency detection pipeline with 93% accuracy across four countries. "
                                 "Would you be open to a 10-minute chat? No worries if not."
                                 + (" (more casual)" if "casual" in text else "")))
    return Drafts(drafts=out)


RESPONDERS["PeopleList"] = peoplelist
RESPONDERS["Drafts"] = drafts


# ---------- fake "message a person" ----------

_outreach_read = _fake_read_outreach


def _fake_read_person(self, url, shot_path=None):
    import re as _re
    r = _outreach_read(self, url, shot_path)
    m = _re.search(r"linkedin\.com/in/([^/]+)/(details/(\w+)/)?", url)
    if m and m.group(1) != "me" and m.group(1) != "alex-rivera-demo":
        page = m.group(3) or "profile"
        return {**r, "final_url": url, "text": f"FAKEPERSON {m.group(1)} PAGE {page}\n" + PERSON_PAGES.get(m.group(1), ""),
                "links": []}
    return r


FakeBrowserAgent.read = _fake_read_person

PERSON_PAGES = {
    "priya-shah-demo": "Priya Shah 2nd Senior ML Engineer at VisionCo. Riverside College of Engineering 2017-2021. "
                       "Computer vision, YOLO, Python. Bengaluru.",
    "dev-kumar-demo": "Dev Kumar 1st Data Engineer at Brightpath Analytics. Spark, SQL.",
}


def personprofile(messages):
    from jobagent.audit import LIEducation, LIExperience
    from jobagent.person import PersonProfile
    text = _text(messages)
    if "priya-shah-demo" in text:
        return PersonProfile(name="Priya Shah", headline="Senior ML Engineer at VisionCo | Computer Vision", location="Bengaluru, Karnataka",
                             degree="2nd", mutual="Ravi Iyer is a mutual connection",
                             experiences=[LIExperience(title="Senior ML Engineer", company="VisionCo", start="2023-01", end="present",
                                                       description="Leads the edge vision team; YOLO models on mobile."),
                                          LIExperience(title="ML Engineer", company="Northstar AI Pvt Ltd", start="2021-07", end="2022-12")],
                             education=[LIEducation(school="Riverside College of Engineering", degree="B.Tech, Computer Science",
                                                    dates="2017 - 2021")],
                             skills=["Python", "YOLO", "Computer Vision", "Kubernetes"])
    return PersonProfile(name="Dev Kumar", headline="Data Engineer at Brightpath Analytics", degree="1st",
                         experiences=[LIExperience(title="Data Engineer", company="Brightpath Analytics", start="2022-01", end="present")],
                         skills=["Spark", "SQL"])


class PersonCalls:
    n = 0


def persondraft(messages):
    from jobagent.person import PersonDraft
    PersonCalls.n += 1
    text = _text(messages)
    fixing = "broke these rules" in text
    first = "Priya" if '"name": "Priya Shah"' in text else "Dev"
    if first == "Priya":
        note = "Hi Priya, we both studied at Riverside College of Engineering and I work on on-device vision too. Would love to connect."
        msg = ("Hi Priya, I saw you lead the edge vision team at VisionCo. I built a currency detection pipeline with 93% "
               "accuracy across four countries. Would you be open to a 10-minute chat about the team? No worries if not.")
        facts = ["Senior ML Engineer at VisionCo", "Riverside College of Engineering"]
        if not fixing:
            msg = "Hi Priya, as we discussed, " + msg[len("Hi Priya, "):]  # invented relationship -> must be fixed
            facts.append("Won the Kaggle grand prize")  # not on her profile -> must be fixed
    else:
        note = "Hi Dev, would love to connect."  # 1st-degree: dropped, there is no connection note to send
        msg = ("Hi Dev, fellow alum here! " if not fixing else "Hi Dev, ") +             "I presented insights with Power BI. Could I ask how you moved into data engineering? No worries if not."
        facts = ["Data Engineer at Brightpath Analytics"]
    if "more casual" in text:
        msg = msg.replace("Would you be open", "Up for") + " (casual)"
    return PersonDraft(angle="same school" if first == "Priya" else "same company", ask="chat", connection_note=note,
                       message=msg, profile_facts=facts)


RESPONDERS["PersonProfile"] = personprofile
RESPONDERS["PersonDraft"] = persondraft
