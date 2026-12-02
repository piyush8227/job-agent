"""Progress events from inside graph nodes.

Nodes call emit(...). LangGraph delivers these through stream_mode="custom", so the CLI can print them and
the web UI can animate them, without the nodes knowing who is listening.
"""

from __future__ import annotations

import time

from langgraph.config import get_stream_writer


def emit(stage: str, message: str, **data) -> None:
    payload = {"stage": stage, "message": message, "ts": time.time(), **data}
    try:
        writer = get_stream_writer()
    except Exception:  # called outside a graph run
        writer = None
    if writer:
        writer(payload)


def run_cli(graph, inp, config, on_interrupt) -> dict:
    """Drive a graph in the terminal: print progress, ask on interrupts, return final state."""
    from langgraph.types import Command

    nxt = inp
    while True:
        pending = None
        for mode, chunk in graph.stream(nxt, config, stream_mode=["custom", "updates"]):
            if mode == "custom":
                print(f"  - {chunk['message']}")
            elif mode == "updates" and "__interrupt__" in chunk:
                pending = chunk["__interrupt__"][0].value
        if pending is None:
            return graph.get_state(config).values
        nxt = Command(resume=on_interrupt(pending))
