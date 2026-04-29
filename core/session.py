from __future__ import annotations

import asyncio
from typing import AsyncIterator

from . import conversation, graph_builder, graph_store, graph_updater
from .models import Message, Session


_sessions: dict[str, Session] = {}


def create_session(resume_text: str, jd_text: str) -> Session:
    session = Session(resume_text=resume_text, jd_text=jd_text, status="awaiting_upload")
    _sessions[session.session_id] = session
    return session


def get_session(session_id: str) -> Session | None:
    return _sessions.get(session_id)


async def initialize_interview(session: Session) -> Session:
    """Build the resume/JD graph and flip status to 'intro'.
    Persists the skeleton graph to Neo4j if configured."""
    session.graph = await graph_builder.build_initial_graph(
        session.resume_text, session.jd_text
    )
    session.status = "intro"

    if graph_store.is_configured():
        await graph_store.ensure_constraints_safe()
        await graph_store.sync_graph_safe(session.session_id, session.graph)

    return session


async def open_interview(session: Session) -> AsyncIterator[str]:
    """Greeting turn. No candidate input yet, no graph update."""
    full = ""
    async for chunk in conversation.stream_reply(session, candidate_message=""):
        full += chunk
        yield chunk
    session.history.append(Message(role="assistant", content=full))


async def handle_candidate_turn(
    session: Session, candidate_message: str
) -> AsyncIterator[str]:
    """Run extraction + response in parallel. Stream tokens as they arrive.
    Apply graph updates once extraction finishes (usually before streaming ends),
    then persist to Neo4j after the stream closes."""
    session.history.append(Message(role="user", content=candidate_message))

    extraction_task = asyncio.create_task(
        graph_updater.extract_updates(session.graph, candidate_message)
    )

    full = ""
    async for chunk in conversation.stream_reply(session, candidate_message):
        full += chunk
        yield chunk

    session.history.append(Message(role="assistant", content=full))

    try:
        updates = await extraction_task
        graph_updater.apply_updates(session.graph, updates)
    except Exception:
        pass

    if session.graph.ready_to_advance:
        session.status = "intro_complete"

    if graph_store.is_configured():
        await graph_store.sync_graph_safe(session.session_id, session.graph)
