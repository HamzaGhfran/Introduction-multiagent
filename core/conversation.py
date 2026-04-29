from __future__ import annotations

from typing import AsyncIterator

from . import config, prompts
from .gemini_client import get_client
from .models import Session


def _build_system(session: Session) -> str:
    return prompts.CONVERSATION_SYSTEM.format(jd=session.jd_text.strip())


def _build_user_turn(session: Session, candidate_message: str) -> str:
    summary = session.graph.summary_for_prompt()
    uncovered = ", ".join(
        f"{n['label']} ({n['type']}{', recent' if n['is_recent'] else ''})"
        for n in summary["uncovered_high_priority"]
    ) or "none"

    recent_exp_ok = session.graph._recent_covered("experience")
    recent_proj_ok = session.graph._recent_covered("project")

    state_block = prompts.CONVERSATION_USER_TEMPLATE.format(
        coverage_pct=int(summary["coverage_score"] * 100),
        ready=str(summary["ready_to_advance"]).lower(),
        uncovered=uncovered,
        recent_exp_ok=str(recent_exp_ok).lower(),
        recent_proj_ok=str(recent_proj_ok).lower(),
    )
    if candidate_message:
        return f"{state_block}\n\nCANDIDATE: {candidate_message.strip()}"
    return state_block


def _history_payload(session: Session) -> list[dict]:
    out: list[dict] = []
    for msg in session.history:
        role = "user" if msg.role == "user" else "model"
        out.append({"role": role, "content": msg.content})
    return out


async def stream_reply(session: Session, candidate_message: str) -> AsyncIterator[str]:
    """Stream the assistant's reply. `candidate_message` can be empty string for
    the opening greeting."""
    client = get_client()
    system = _build_system(session)
    user_turn = _build_user_turn(session, candidate_message)
    history = _history_payload(session)

    async for chunk in client.stream_text(
        model=config.MODEL_CONVERSATION,
        user_prompt=user_turn,
        system=system,
        history=history,
        temperature=0.7,
    ):
        yield chunk
