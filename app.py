from __future__ import annotations

import asyncio
import time

import streamlit as st

from core import graph_store, session as session_mgr
from core.models import Session
from core.pdf import read_pdf_bytes


st.set_page_config(page_title="Tekdex Interview - Intro Agent", layout="wide")


def _run(coro):
    """Run an async coroutine from Streamlit's sync context."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            raise RuntimeError("loop already running")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


async def _collect_stream(agen):
    out = []
    async for chunk in agen:
        out.append(chunk)
    return "".join(out)


def _session() -> Session | None:
    return st.session_state.get("session")


def _render_sidebar(session: Session | None) -> None:
    st.sidebar.title("Interview State")

    if graph_store.is_configured():
        st.sidebar.caption("Neo4j: enabled")
    else:
        st.sidebar.caption("Neo4j: disabled (in-memory only)")

    if session is None:
        st.sidebar.info("Upload a resume and a JD to begin.")
        return

    g = session.graph
    st.sidebar.metric("Coverage", f"{int(g.coverage_score * 100)}%")
    st.sidebar.write(f"**Status:** `{session.status}`")
    st.sidebar.write(f"**Session:** `{session.session_id[:8]}…`")
    st.sidebar.write(f"**Ready to advance:** `{g.ready_to_advance}`")
    st.sidebar.write(
        f"**Confirmed weight:** {g.weighted_confirmed:.1f} / {g.weighted_total:.1f}"
    )
    st.sidebar.divider()

    priority_order = {"high": 0, "medium": 1, "low": 2}
    nodes = sorted(
        g.nodes.values(),
        key=lambda n: (priority_order.get(n.priority, 3), n.type, n.label),
    )

    with st.sidebar.expander("Nodes", expanded=True):
        for n in nodes:
            mark = "[x]" if n.verbally_confirmed else "[ ]"
            recent = " (recent)" if n.is_recent else ""
            st.sidebar.write(
                f"{mark} **{n.label}** `{n.type}` · {n.priority}{recent}"
            )
            if n.candidate_description:
                st.sidebar.caption(n.candidate_description)


def _upload_form() -> None:
    st.title("Tekdex — Introduction Agent")
    st.write(
        "Upload a candidate resume and paste the job description to start the "
        "introduction interview."
    )

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Resume")
        resume_file = st.file_uploader(
            "PDF or text file", type=["pdf", "txt", "md"], key="resume_file"
        )
        resume_pasted = st.text_area(
            "…or paste the resume text directly",
            key="resume_pasted",
            height=220,
            placeholder="Paste resume text here",
        )

    with col2:
        st.subheader("Job Description")
        jd_pasted = st.text_area(
            "Paste the JD",
            key="jd_pasted",
            height=300,
            placeholder="Paste the job description here",
        )

    start = st.button("Start Interview", type="primary", use_container_width=True)
    if not start:
        return

    resume_text = ""
    if resume_file is not None:
        if resume_file.type == "application/pdf" or resume_file.name.lower().endswith(
            ".pdf"
        ):
            resume_text = read_pdf_bytes(resume_file.read())
        else:
            resume_text = resume_file.read().decode("utf-8", errors="ignore")
    if not resume_text.strip():
        resume_text = resume_pasted

    if not resume_text.strip():
        st.error("Please upload or paste a resume.")
        return
    if not jd_pasted.strip():
        st.error("Please paste a job description.")
        return

    session = session_mgr.create_session(resume_text.strip(), jd_pasted.strip())

    t0 = time.perf_counter()
    with st.spinner("Building candidate knowledge graph from resume and JD…"):
        _run(session_mgr.initialize_interview(session))
    build_ms = int((time.perf_counter() - t0) * 1000)

    st.session_state["session"] = session
    st.session_state["build_ms"] = build_ms
    st.session_state["greeting_sent"] = False
    st.rerun()


def _chat_view() -> None:
    session: Session = st.session_state["session"]
    st.title("Introduction Interview")
    build_ms = st.session_state.get("build_ms")
    if build_ms is not None:
        st.caption(
            f"Graph built in {build_ms} ms · {len(session.graph.nodes)} nodes extracted"
        )

    for msg in session.history:
        with st.chat_message("assistant" if msg.role == "assistant" else "user"):
            st.markdown(msg.content)

    if not st.session_state.get("greeting_sent"):
        with st.chat_message("assistant"):
            placeholder = st.empty()
            text = ""

            async def run_greeting():
                nonlocal text
                async for chunk in session_mgr.open_interview(session):
                    text += chunk
                    placeholder.markdown(text + "▌")
                placeholder.markdown(text)

            _run(run_greeting())
        st.session_state["greeting_sent"] = True
        st.rerun()

    disabled = session.status == "intro_complete"
    prompt = st.chat_input(
        "Complete — ready for next stage" if disabled else "Your response",
        disabled=disabled,
    )

    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            placeholder = st.empty()
            text = ""
            t0 = time.perf_counter()
            first_token_ms: float | None = None

            async def run_turn():
                nonlocal text, first_token_ms
                async for chunk in session_mgr.handle_candidate_turn(session, prompt):
                    if first_token_ms is None:
                        first_token_ms = (time.perf_counter() - t0) * 1000
                    text += chunk
                    placeholder.markdown(text + "▌")
                placeholder.markdown(text)

            _run(run_turn())
            total_ms = int((time.perf_counter() - t0) * 1000)
            parts = [f"total {total_ms} ms"]
            if first_token_ms is not None:
                parts.insert(0, f"first token {int(first_token_ms)} ms")
            st.caption(" · ".join(parts))

        st.rerun()

    if session.status == "intro_complete":
        st.success(
            "Introduction complete. The candidate has covered enough context to move "
            "to the technical stage."
        )

    with st.expander("Raw graph JSON"):
        st.json(session.graph.model_dump())


def main() -> None:
    _render_sidebar(_session())
    if _session() is None:
        _upload_form()
    else:
        _chat_view()
        if st.sidebar.button("Restart", use_container_width=True):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()


if __name__ == "__main__":
    main()
