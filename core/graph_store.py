from __future__ import annotations

import logging
from typing import Optional

from . import config
from .models import KnowledgeGraph

log = logging.getLogger(__name__)


class Neo4jStore:
    """Async Neo4j persistence for candidate knowledge graphs.

    Each session writes to a namespaced subgraph keyed by `session_id`, so one
    Neo4j database can hold many interviews without collision.

    Schema
    ------
      (:Candidate {session_id, created_at})-[:HAS_NODE]->(:Node {
         session_id, key, type, label, weight, priority, is_recent,
         resume_mentioned, verbally_confirmed, candidate_description
      })
      (:Node)-[:RELATED_TO]->(:Node)
    """

    def __init__(self, uri: str, user: str, password: str, database: str) -> None:
        from neo4j import AsyncGraphDatabase

        self._driver = AsyncGraphDatabase.driver(uri, auth=(user, password))
        self._database = database

    async def close(self) -> None:
        await self._driver.close()

    async def ensure_constraints(self) -> None:
        async with self._driver.session(database=self._database) as s:
            await s.run(
                "CREATE CONSTRAINT candidate_session_id IF NOT EXISTS "
                "FOR (c:Candidate) REQUIRE c.session_id IS UNIQUE"
            )
            await s.run(
                "CREATE CONSTRAINT node_session_key IF NOT EXISTS "
                "FOR (n:Node) REQUIRE (n.session_id, n.key) IS UNIQUE"
            )

    async def ping(self) -> bool:
        try:
            async with self._driver.session(database=self._database) as s:
                await s.run("RETURN 1")
            return True
        except Exception as e:
            log.warning(f"Neo4j ping failed: {e}")
            return False

    async def sync_graph(self, session_id: str, graph: KnowledgeGraph) -> None:
        """Idempotent upsert of the full graph (candidate + nodes + edges).

        Called after the streamed reply ends, so per-turn user latency is
        unaffected. Safe to call repeatedly — all operations are MERGE.
        """
        async with self._driver.session(database=self._database) as s:
            await s.execute_write(self._sync_tx, session_id, graph)

    @staticmethod
    async def _sync_tx(tx, session_id: str, graph: KnowledgeGraph) -> None:
        await tx.run(
            "MERGE (c:Candidate {session_id: $sid}) "
            "ON CREATE SET c.created_at = datetime()",
            sid=session_id,
        )

        for node in graph.nodes.values():
            props = node.model_dump(exclude={"related_to"})
            props["session_id"] = session_id
            await tx.run(
                """
                MATCH (c:Candidate {session_id: $sid})
                MERGE (n:Node {session_id: $sid, key: $key})
                SET n += $props
                MERGE (c)-[:HAS_NODE]->(n)
                """,
                sid=session_id,
                key=node.key,
                props=props,
            )

        valid_keys = set(graph.nodes.keys())
        for node in graph.nodes.values():
            for related in node.related_to:
                if related not in valid_keys:
                    continue
                await tx.run(
                    """
                    MATCH (a:Node {session_id: $sid, key: $src})
                    MATCH (b:Node {session_id: $sid, key: $dst})
                    MERGE (a)-[:RELATED_TO]->(b)
                    """,
                    sid=session_id,
                    src=node.key,
                    dst=related,
                )


_store: Optional[Neo4jStore] = None
_store_init_failed: bool = False


def is_configured() -> bool:
    return bool(config.NEO4J_URI)


def get_store() -> Optional[Neo4jStore]:
    """Returns a singleton Neo4jStore if configured, else None.
    Failures to construct the driver are cached so we don't retry every turn.
    """
    global _store, _store_init_failed
    if _store_init_failed:
        return None
    if not is_configured():
        return None
    if _store is None:
        try:
            _store = Neo4jStore(
                config.NEO4J_URI,
                config.NEO4J_USER,
                config.NEO4J_PASSWORD,
                config.NEO4J_DATABASE,
            )
        except Exception as e:
            log.warning(f"Neo4j driver init failed: {e}")
            _store_init_failed = True
            return None
    return _store


async def sync_graph_safe(session_id: str, graph: KnowledgeGraph) -> bool:
    """Sync and swallow errors. Returns True on success, False otherwise."""
    store = get_store()
    if store is None:
        return False
    try:
        await store.sync_graph(session_id, graph)
        return True
    except Exception as e:
        log.warning(f"Neo4j sync failed for session {session_id}: {e}")
        return False


async def ensure_constraints_safe() -> bool:
    store = get_store()
    if store is None:
        return False
    try:
        await store.ensure_constraints()
        return True
    except Exception as e:
        log.warning(f"Neo4j constraint setup failed: {e}")
        return False
