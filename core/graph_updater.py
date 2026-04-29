from __future__ import annotations

import json
import re

from . import config, prompts
from .gemini_client import get_client
from .models import KnowledgeGraph, Node


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text)
    return text.strip()


async def extract_updates(graph: KnowledgeGraph, candidate_message: str) -> dict:
    """Call Flash-Lite to diff the candidate's message against the graph."""
    client = get_client()
    user_prompt = prompts.UPDATE_GRAPH_USER.format(
        node_index=json.dumps(graph.compact_node_index(), ensure_ascii=False),
        message=candidate_message.strip(),
    )
    raw = await client.generate_json(
        model=config.MODEL_EXTRACTION,
        user_prompt=user_prompt,
        system=prompts.UPDATE_GRAPH_SYSTEM,
        temperature=0.0,
    )
    raw = _strip_code_fences(raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"confirmed": [], "new_nodes": []}


def apply_updates(graph: KnowledgeGraph, updates: dict) -> None:
    """Merge Flash-Lite's output into the graph in-place."""
    for entry in updates.get("confirmed", []):
        key = entry.get("key")
        desc = entry.get("description")
        if not key or key not in graph.nodes:
            continue
        node = graph.nodes[key]
        node.verbally_confirmed = True
        if desc:
            node.candidate_description = desc

    for entry in updates.get("new_nodes", []):
        key = entry.get("key")
        if not key or key in graph.nodes:
            continue
        try:
            node = Node(
                key=key,
                type=entry.get("type", "other"),
                label=entry.get("label", key.replace("_", " ").title()),
                resume_mentioned=False,
                verbally_confirmed=True,
                candidate_description=entry.get("description"),
                is_recent=bool(entry.get("is_recent", False)),
                weight=2.0 if entry.get("is_recent") else 1.0,
                priority=entry.get("priority", "medium"),
            )
        except Exception:
            continue
        graph.nodes[key] = node

    graph.recalculate_coverage(config.COVERAGE_THRESHOLD)
