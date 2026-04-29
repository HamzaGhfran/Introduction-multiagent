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


async def build_initial_graph(resume_text: str, jd_text: str) -> KnowledgeGraph:
    """Single Gemini call: resume + JD -> fully-weighted graph skeleton."""
    client = get_client()
    user_prompt = prompts.BUILD_GRAPH_USER.format(
        resume=resume_text.strip(),
        jd=jd_text.strip(),
    )
    raw = await client.generate_json(
        model=config.MODEL_CONVERSATION,
        user_prompt=user_prompt,
        system=prompts.BUILD_GRAPH_SYSTEM,
        temperature=0.1,
    )
    raw = _strip_code_fences(raw)
    data = json.loads(raw)

    graph = KnowledgeGraph()
    for item in data.get("nodes", []):
        try:
            node = Node(**item)
        except Exception:
            continue
        graph.nodes[node.key] = node

    graph.recalculate_coverage(config.COVERAGE_THRESHOLD)
    return graph
