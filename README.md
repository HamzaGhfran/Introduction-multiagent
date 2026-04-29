# Tekdex — AI Interview Agent (Introduction Module)

A low-latency AI interviewer that runs the *introduction* phase. It builds a
weighted knowledge graph from the candidate's resume + JD, then lets the
candidate walk through their background in their own words. The agent updates
the graph in parallel with streaming its reply, persists it to Neo4j, and
moves to the next stage once the candidate has covered enough of their recent
experience and projects.

## Architecture

```
Resume + JD ──► Flash (one-shot build) ──► Knowledge Graph (Pydantic, in-memory)
                                                  │
                                                  └──► Neo4j (persisted)
Per turn:
  ├─► Flash-Lite extraction  ──┐
  │                            ├─► merge into in-memory graph ──► Neo4j sync
  └─► Flash streamed reply   ──┘          (after stream ends)
```

- **Graph build** — one Gemini Flash call converts resume + JD into a weighted
  graph skeleton (nodes marked by priority and recency).
- **Per-turn parallelism** — extraction (Flash-Lite) and reply (Flash) fire
  simultaneously via `asyncio`. The reply streams to the UI immediately; the
  graph update applies as soon as the lighter extraction call finishes.
- **Persistence** — after the stream ends, the graph is synced to Neo4j with
  MERGE (idempotent). User-visible latency is unaffected.
- **Completion** — weighted coverage ≥ 70% AND recent experience + recent
  project both verbally confirmed.

## Neo4j schema

```
(:Candidate {session_id, created_at})
    -[:HAS_NODE]->
(:Node {
  session_id, key, type, label,
  weight, priority, is_recent,
  resume_mentioned, verbally_confirmed,
  candidate_description
})

(:Node)-[:RELATED_TO]->(:Node)
```

All nodes are keyed by `(session_id, key)` so a single Neo4j database can hold
many interviews without collision.

## Project layout

```
tekdex/
├── app.py                 # Streamlit UI
├── core/
│   ├── config.py          # env + model names + Neo4j settings
│   ├── models.py          # Pydantic: Node, KnowledgeGraph, Session
│   ├── prompts.py         # all prompts in one place
│   ├── gemini_client.py   # async google-genai wrapper
│   ├── graph_builder.py   # resume + JD -> initial graph
│   ├── graph_updater.py   # per-turn extraction + merge
│   ├── graph_store.py     # Neo4j async persistence
│   ├── conversation.py    # streaming interviewer
│   ├── session.py         # orchestration (in-memory store + Neo4j sync)
│   └── pdf.py             # PDF text extraction
├── requirements.txt
└── .env.example
```

## Setup

### 1. Python

```bash
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # add your GEMINI_API_KEY
```

### 2. Neo4j (optional but recommended)

Fastest path — Docker:

```bash
docker run -d --name tekdex-neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/change-me \
  neo4j:5.20
```

Then in `.env`:

```
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=change-me
NEO4J_DATABASE=neo4j
```

Leave `NEO4J_URI` blank to run in-memory only (no persistence).

Neo4j browser: http://localhost:7474

## Run

```bash
streamlit run app.py
```

1. Upload a resume (PDF/TXT) or paste it, paste a JD, click **Start Interview**.
2. The app builds the graph (one Flash call) and persists it to Neo4j.
3. Chat with the candidate. The sidebar live-updates as nodes get confirmed,
   and the graph in Neo4j updates after every turn.
4. The app marks the intro complete once coverage + recency thresholds are met.

## Useful Cypher queries

Open the Neo4j browser and try these:

```cypher
// Full graph for one session
MATCH (c:Candidate {session_id: $sid})-[:HAS_NODE]->(n:Node)
OPTIONAL MATCH (n)-[r:RELATED_TO]->(m:Node)
RETURN c, n, r, m;

// High-priority skills this candidate has NOT verbally covered
MATCH (:Candidate {session_id: $sid})-[:HAS_NODE]->(n:Node)
WHERE n.type = "skill"
  AND n.priority = "high"
  AND n.verbally_confirmed = false
RETURN n.label, n.weight
ORDER BY n.weight DESC;

// Coverage report
MATCH (:Candidate {session_id: $sid})-[:HAS_NODE]->(n:Node)
WHERE n.type IN ["skill", "experience", "project"]
RETURN
  sum(n.weight)                                            AS total,
  sum(CASE WHEN n.verbally_confirmed THEN n.weight ELSE 0 END) AS confirmed;

// All skills a project used (traversal)
MATCH (p:Node {session_id: $sid, type: "project"})-[:RELATED_TO]->(s:Node {type: "skill"})
RETURN p.label AS project, collect(s.label) AS skills;

// Cross-candidate: who else confirmed this skill?
MATCH (c:Candidate)-[:HAS_NODE]->(n:Node {key: "react", verbally_confirmed: true})
RETURN c.session_id, n.candidate_description;
```

## Latency notes

- Graph build (one-shot, blocking): ~1.5–3 s depending on resume length.
- Per-turn first-token target: **< 900 ms** (shown as a caption in the UI).
- Flash-Lite extraction typically finishes before the streamed reply does, so
  merging adds near-zero user-visible latency.
- Neo4j sync runs **after** the streamed reply closes — a typical MERGE of
  ~100 nodes takes 30–80 ms locally and never blocks the candidate.

## Tuning

- `COVERAGE_THRESHOLD` in `.env` (default 0.70).
- Swap models via `GEMINI_MODEL_CONVERSATION` / `GEMINI_MODEL_EXTRACTION` — try
  `gemini-2.5-pro` for the interviewer if Flash's follow-ups feel shallow.
- Leave `NEO4J_URI=` blank to disable persistence (useful for quick local tests).
