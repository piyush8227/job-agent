"""Unit tests for the fact checker and the .docx editor."""

import pytest
from docx import Document

from jobagent import config
from jobagent.kb import KnowledgeBase
from jobagent.match import MatchReport, TermStatus
from jobagent.resume_doc import BulletDraft, ResumeEdit, apply_edits, classify
from jobagent.verify import Verifier


@pytest.fixture(scope="module")
def ctx():
    kb = KnowledgeBase.load(config.KB_DIR)
    paras = classify(config.BASE_RESUME)
    rep = MatchReport(score=0, terms=[TermStatus(term="Kubernetes", kind="required", kb_skill=None, in_resume=False,
                                                 kb_status="none")])
    return kb, paras, Verifier(kb, paras, rep)


def find(paras, kind, contains=""):
    return next(p.index for p in paras if p.kind == kind and contains.lower() in p.text.lower())


def E(**k):
    return ResumeEdit(reason="t", **k)


CONV = "conversational AI pipeline"

CASES = {
    "faithful rewrite": (True, lambda P: E(op="replace_text", target=find(P, "bullet", "currency detection"),
                                           cited_ids=["exp-acme-2024-a4"],
                                           text="Built a multi-country currency detection pipeline using YOLO, achieving 93% accuracy across four countries.")),
    "invented number": (False, lambda P: E(op="replace_text", target=find(P, "bullet", "YOLO-based"),
                                           cited_ids=["exp-acme-2024-a3"], text="Optimized YOLO models, cutting latency by 40%.")),
    "unsupported skill": (False, lambda P: E(op="replace_text", target=find(P, "bullet", "PyQt5"), cited_ids=["exp-acme-2024-a5"],
                                             text="Built a PyQt5 annotation tool deployed with Docker.")),
    "gap skill": (False, lambda P: E(op="insert_bullet_after", target=find(P, "bullet", CONV), cited_ids=["exp-acme-2024-a1"],
                                     text="Deployed on Kubernetes.")),
    "no citation": (False, lambda P: E(op="insert_bullet_after", target=find(P, "bullet", CONV), text="Did prompt engineering.")),
    "unknown id": (False, lambda P: E(op="insert_bullet_after", target=find(P, "bullet", CONV), cited_ids=["exp-fake-a1"],
                                      text="Did things.")),
    "locked paragraph": (False, lambda P: E(op="replace_text", target=find(P, "education"), text="PhD")),
    "out of range": (False, lambda P: E(op="replace_text", target=999, text="x")),
    "delete non-bullet": (False, lambda P: E(op="delete", target=find(P, "job_header"))),
    "fake job": (False, lambda P: E(op="add_experience", target=find(P, "bullet", CONV), title="Data Scientist",
                                    company_location="Google, Pune", dates="2023",
                                    bullets=[BulletDraft(text="x", cited_ids=["exp-acme-2024-a1"])])),
    "wrong title": (False, lambda P: E(op="add_experience", target=find(P, "bullet", CONV), title="Senior Data Scientist",
                                       company_location="Brightpath Analytics, Pune", dates="2024",
                                       bullets=[BulletDraft(text="Presented insights with Power BI.",
                                                            cited_ids=["exp-brightpath-2024-a1"])])),
    "hidden job ok": (True, lambda P: E(op="add_experience", target=find(P, "bullet", CONV), title="Data Analyst",
                                        company_location="Brightpath Analytics, Pune", dates="May 2024 - June 2024",
                                        bullets=[BulletDraft(text="Structured 3000-5000 daily records and presented insights with Power BI.",
                                                             cited_ids=["exp-brightpath-2024-a1"])])),
    "skill line ok": (True, lambda P: E(op="replace_text", target=find(P, "skill_line", "Programming"),
                                        text="Python, Java, SQL, Power BI")),
    "skill line gap": (False, lambda P: E(op="replace_text", target=find(P, "skill_line", "Programming"), text="Python, Kubernetes")),
    "too long": (False, lambda P: E(op="insert_bullet_after", target=find(P, "bullet", CONV), cited_ids=["exp-acme-2024-a8"],
                                    text="Prompt engineering " * 20)),
    "promotion blocked": (False, lambda P: E(op="insert_bullet_after", target=find(P, "bullet", CONV),
                                            cited_ids=["exp-acme-2024-a11"], text="Promoted to Machine Learning Engineer.")),
    "promotion via other fact": (False, lambda P: E(op="replace_text", target=find(P, "bullet", CONV), cited_ids=["exp-acme-2024-a6"],
                                                   text="Promoted after building a conversational AI pipeline with speech-to-text.")),
    "rag now backed": (True, lambda P: E(op="replace_text", target=find(P, "skill_line", "NLP"),
                                         text="RAG, Prompt Engineering, Natural Language Processing")),
}


@pytest.mark.parametrize("name", CASES)
def test_verifier(ctx, name):
    _, paras, v = ctx
    should_pass, build = CASES[name]
    valid, errors = v.check([build(paras)])
    assert bool(valid) == should_pass, errors


def test_same_paragraph_twice_rejected(ctx):
    _, paras, v = ctx
    e = E(op="replace_text", target=find(paras, "skill_line", "Programming"), text="Python, SQL")
    valid, errors = v.check([e, e])
    assert len(valid) == 1 and "already edited" in errors[0]


def test_classify_kinds(ctx):
    _, paras, _ = ctx
    kinds = {p.index: p.kind for p in paras}
    assert kinds[0] == "name" and kinds[1] == "headline" and kinds[2] == "contact"
    assert "Acme" in paras[find(paras, "job_header")].text
    assert find(paras, "skill_line", "Programming") > find(paras, "section_header", "SKILLS")
    assert find(paras, "education") > find(paras, "section_header", "EDUCATION")
    assert sum(p.kind == "bullet" for p in paras) >= 20


def test_apply_edits_keeps_formatting(ctx, tmp_path):
    _, paras, _ = ctx
    out = tmp_path / "r.docx"
    conv = find(paras, "bullet", CONV)
    apply_edits(config.BASE_RESUME, out, [
        E(op="replace_text", target=find(paras, "skill_line", "Programming"), text="Python, SQL"),
        E(op="replace_text", target=find(paras, "bullet", "deployed machine learning models"), text="Rewritten bullet."),
        E(op="insert_bullet_after", target=conv, text="New Acme bullet."),
        E(op="add_experience", target=conv, title="Data Analyst", company_location="Brightpath, Pune", dates="May 2024",
          bullets=[BulletDraft(text="Brightpath bullet.")]),
        E(op="delete", target=find(paras, "bullet", "DSA problems")),
    ], paras)
    ps = Document(str(out)).paragraphs
    texts = [p.text for p in ps]
    skill = next(p for p in ps if p.text.startswith("Programming:"))
    assert skill.runs[0].bold and skill.text == "Programming: Python, SQL"
    i = texts.index("New Acme bullet.")
    assert texts[i + 1].startswith("Data Analyst - Brightpath, Pune")  # new bullet stays inside Acme, above the new job
    assert texts[i + 2] == "Brightpath bullet."
    header = ps[i + 1]
    assert header.runs[0].bold and any(r.italic and "May 2024" in r.text for r in header.runs)
    assert ps[i + 2]._p.pPr.numPr is not None  # still a real bullet
    assert not any("simple DSA problems" in x for x in texts)
    assert len(ps) == len(paras) + 2
