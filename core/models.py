from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

NodeType = Literal["skill", "experience", "project", "education", "other"]
Priority = Literal["high", "medium", "low"]
Role = Literal["user", "assistant"]
Status = Literal["awaiting_upload", "intro", "intro_complete"]


class Node(BaseModel):
    key: str
    type: NodeType
    label: str
    resume_mentioned: bool = True
    verbally_confirmed: bool = False
    candidate_description: Optional[str] = None
    weight: float = 1.0
    priority: Priority = "medium"
    is_recent: bool = False
    related_to: list[str] = Field(default_factory=list)


class KnowledgeGraph(BaseModel):
    nodes: dict[str, Node] = Field(default_factory=dict)
    coverage_score: float = 0.0
    weighted_total: float = 0.0
    weighted_confirmed: float = 0.0
    ready_to_advance: bool = False

    def recalculate_coverage(self, threshold: float = 0.70) -> None:
        total = 0.0
        confirmed = 0.0
        for node in self.nodes.values():
            if node.type not in ("skill", "experience", "project"):
                continue
            total += node.weight
            if node.verbally_confirmed:
                confirmed += node.weight
        self.weighted_total = total
        self.weighted_confirmed = confirmed
        self.coverage_score = (confirmed / total) if total > 0 else 0.0
        recent_experience_ok = self._recent_covered("experience")
        recent_project_ok = self._recent_covered("project")
        self.ready_to_advance = (
            self.coverage_score >= threshold
            and recent_experience_ok
            and recent_project_ok
        )

    def _recent_covered(self, node_type: NodeType) -> bool:
        recent = [n for n in self.nodes.values() if n.type == node_type and n.is_recent]
        if not recent:
            return True
        return any(n.verbally_confirmed for n in recent)

    def summary_for_prompt(self) -> dict:
        uncovered_high = [
            {"key": n.key, "label": n.label, "type": n.type, "is_recent": n.is_recent}
            for n in self.nodes.values()
            if n.priority == "high"
            and not n.verbally_confirmed
            and n.type in ("skill", "experience", "project")
        ]
        covered = [
            {"key": n.key, "label": n.label, "type": n.type}
            for n in self.nodes.values()
            if n.verbally_confirmed
        ]
        return {
            "coverage_score": round(self.coverage_score, 2),
            "ready_to_advance": self.ready_to_advance,
            "uncovered_high_priority": uncovered_high,
            "covered": covered,
        }

    def compact_node_index(self) -> list[dict]:
        return [
            {
                "key": n.key,
                "label": n.label,
                "type": n.type,
                "verbally_confirmed": n.verbally_confirmed,
            }
            for n in self.nodes.values()
        ]


class Message(BaseModel):
    role: Role
    content: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class Session(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    resume_text: str = ""
    jd_text: str = ""
    graph: KnowledgeGraph = Field(default_factory=KnowledgeGraph)
    history: list[Message] = Field(default_factory=list)
    status: Status = "awaiting_upload"
    created_at: datetime = Field(default_factory=datetime.utcnow)
