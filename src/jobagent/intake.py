"""Intake interview: turns your answers into knowledge-base facts, with your approval.

Graph:
    pick_question -> ask (interrupt, or a pre-filled answer from the web UI) -> extract (Gemini)
         ^                                                                          |
         |                     +----------------- feedback -------------------------+
         +---- save <---- review (interrupt: y / n / correction)

Modes:
    questions  - work through every open question (terminal)
    single     - one answer (pre-filled) to one question or a free fact, then stop (web UI)
    free       - keep taking free-form facts (terminal)

Usage:
    uv run python -m jobagent.intake [--free] [--retry-skipped]
"""

from __future__ import annotations

import argparse
import re
import threading
import uuid
from typing import TypedDict

import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import config
from .config import get_llm
from .kb import KB_LOCK, KBPatch, KnowledgeBase
from .progress import emit, run_cli

FREE_PROMPT = "Tell me any fact about your work, projects, skills or preferences."
_Q_LOCK = threading.Lock()

SYSTEM_PROMPT = """You maintain a factual career knowledge base for a job seeker.
Convert the user's answer into a KBPatch. Rules:
- Record ONLY what the user actually said. Never add skills, numbers, scope or impact they did not state.
- metrics: only numbers the user gave. If none, leave it empty.
- If the work belongs to an existing experience or project, add it as new_achievements with that parent_id.
  If it is a new job/contract/internship, use new_experiences; a new project, use new_projects.
- Dates are YYYY-MM (use the 1st month of a year only if the user gave just the year, and say so in a note).
- Skill names: reuse the exact names from 'Known skills' when it is the same skill; otherwise use the common
  industry name (e.g. 'Power BI', 'scikit-learn'). Include technique skills the user described doing
  (e.g. 'Fine-tuning' if they fine-tuned a model), not only tools.
- If the user says they never really used a listed skill, add a skill_update for it with note
  'NOT USED - remove from resume'. If they used it only lightly, say exactly that in the note.
- Set source='interview'. Set on_resume=false for anything not already on the resume.
- If the user marks something as private or not for the resume, set ok_for_resume=false.
- Vague or unplaceable information goes in notes. If the answer has no facts, return an empty patch.
"""


class IntakeState(TypedDict, total=False):
    mode: str
    retry_skipped: bool
    question_id: str | None
    question: str
    prefill: str | None
    asked: bool
    answer: str
    feedback: str | None
    patch: dict
    saved_log: list[str]
    outcome: str


# ---------- question file helpers (regex edits keep the comments in the YAML) ----------

def questions_file():
    return config.KB_DIR / "open_questions.yaml"


def load_questions() -> list[dict]:
    with _Q_LOCK:
        return yaml.safe_load(questions_file().read_text(encoding="utf-8")) or []


def next_question(retry_skipped: bool) -> dict | None:
    wanted = {"open", "skipped"} if retry_skipped else {"open"}
    return next((q for q in load_questions() if q.get("status") in wanted), None)


def mark_question(qid: str | None, status: str) -> None:
    if not qid:
        return
    with _Q_LOCK:
        path = questions_file()
        text = path.read_text(encoding="utf-8")
        text = re.sub(rf"(- id: {re.escape(qid)}\n\s+status: )\w+", rf"\g<1>{status}", text)
        path.write_text(text, encoding="utf-8")


# ---------- nodes ----------

def pick_question(state: IntakeState) -> Command:
    mode = state.get("mode")
    if mode == "single":
        if state.get("asked"):
            return Command(goto=END)
        qid = state.get("question_id")
        q = next((q for q in load_questions() if q["id"] == qid), None) if qid else None
        text = " ".join(q["question"].split()) if q else FREE_PROMPT
        return Command(goto="ask", update={"question": text, "asked": True})
    if mode == "free":
        return Command(goto="ask", update={"question_id": None, "question": FREE_PROMPT})
    q = next_question(state.get("retry_skipped", False))
    if q is None:
        emit("done", "No open questions left.")
        return Command(goto=END)
    return Command(goto="ask", update={"question_id": q["id"], "question": " ".join(q["question"].split())})


def ask(state: IntakeState) -> Command:
    answer = state.get("prefill") or str(interrupt({"kind": "question", "text": state["question"],
                                                     "question_id": state.get("question_id")}))
    answer = answer.strip()
    if answer.lower() in {"quit", "exit", "q"}:
        return Command(goto=END, update={"prefill": None})
    if answer.lower() in {"", "skip", "s"}:
        mark_question(state.get("question_id"), "skipped")
        return Command(goto="pick_question", update={"prefill": None})
    return Command(goto="extract", update={"answer": answer, "feedback": None, "prefill": None})


def extract(state: IntakeState) -> Command:
    kb = KnowledgeBase.load(config.KB_DIR)
    prompt = (
        f"Current knowledge base outline:\n{kb.outline()}\n\n"
        f"Question asked: {state['question']}\n\nUser's answer:\n{state['answer']}"
    )
    if state.get("feedback"):
        prompt += (
            f"\n\nYour previous patch:\n{yaml.safe_dump(state['patch'], sort_keys=False)}"
            f"\nUser's correction: {state['feedback']}\nProduce a corrected patch."
        )
    emit("extract", "Gemini is structuring your answer into facts...")
    llm = get_llm(fast=True, timeout=30).with_structured_output(KBPatch).with_fallbacks(
        [get_llm(timeout=120).with_structured_output(KBPatch)]
    )
    patch: KBPatch = llm.invoke([SystemMessage(SYSTEM_PROMPT), HumanMessage(prompt)])
    if patch is None or patch.is_empty():
        patch = KBPatch(notes=[state["answer"]])
    emit("extract_done", "Facts ready for your review.")
    return Command(goto="review", update={"patch": patch.model_dump(exclude_defaults=True)})


def review(state: IntakeState) -> Command:
    shown = yaml.safe_dump(state["patch"], sort_keys=False, allow_unicode=True, width=100)
    decision = str(interrupt({"kind": "review", "text": shown, "patch": state["patch"],
                              "question": state["question"], "answer": state["answer"]})).strip()
    if decision.lower() in {"y", "yes"}:
        return Command(goto="save")
    if decision.lower() in {"n", "no"}:
        if state.get("mode") != "single":  # in the web UI a discard just means "not this version"
            mark_question(state.get("question_id"), "skipped")
        return Command(goto="pick_question", update={"outcome": "discarded"})
    return Command(goto="extract", update={"feedback": decision})


def save(state: IntakeState) -> Command:
    with KB_LOCK:
        kb = KnowledgeBase.load(config.KB_DIR)
        log = kb.apply(KBPatch.model_validate(state["patch"]))
        kb.save(config.KB_DIR)
    mark_question(state.get("question_id"), "answered")
    emit("saved", "Saved to your knowledge base.", log=log)
    return Command(goto="pick_question", update={"saved_log": log, "outcome": "saved"})


def build_graph():
    g = StateGraph(IntakeState)
    for name, fn in [("pick_question", pick_question), ("ask", ask), ("extract", extract),
                     ("review", review), ("save", save)]:
        g.add_node(name, fn)
    g.add_edge(START, "pick_question")
    return g.compile(checkpointer=InMemorySaver())


# ---------- CLI driver ----------

def read_multiline() -> str:
    lines = []
    while True:
        line = input("> " if not lines else "  (Enter again to submit) ")
        if not line.strip():
            break
        lines.append(line)
    return "\n".join(lines)


def _cli_interrupt(payload: dict) -> str:
    if payload["kind"] == "question":
        print(f"\nQ: {payload['text']}")
        return read_multiline()
    print("\nProposed knowledge-base update:\n" + payload["text"])
    return input("Save? [y = save / n = discard / or type a correction]: ")


def main() -> None:
    parser = argparse.ArgumentParser(description="Knowledge-base intake interview")
    parser.add_argument("--free", action="store_true", help="dictate free-form facts")
    parser.add_argument("--retry-skipped", action="store_true", help="also ask skipped questions")
    args = parser.parse_args()
    print("Tip: the web app (python -m jobagent.server) is nicer for this.")
    print("Press Enter TWICE to submit. Blank answer or 'skip' = skip, 'quit' = stop.\n")
    config_ = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 10_000}
    run_cli(build_graph(), {"mode": "free" if args.free else "questions", "retry_skipped": args.retry_skipped},
            config_, _cli_interrupt)


if __name__ == "__main__":
    main()
