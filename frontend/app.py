"""Streamlit UI for the Text-to-SQL application (MySQL + RAG)."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

API_BASE = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
DEFAULT_DIALECT = os.getenv("DEFAULT_SQL_DIALECT", "mysql")

st.set_page_config(
    page_title="Text → SQL",
    page_icon="🗄️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 1.5rem; max-width: 1200px; }
      .stCodeBlock { border-radius: 8px; }
      div[data-testid="stMetricValue"] { font-size: 1.2rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def api_get(path: str, timeout: float = 15.0) -> dict:
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(f"{API_BASE}{path}")
        resp.raise_for_status()
        return resp.json()


def api_post(path: str, payload: dict, timeout: float = 180.0) -> dict:
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(f"{API_BASE}{path}", json=payload)
        if resp.status_code >= 400:
            detail = resp.text
            try:
                detail = resp.json().get("detail", detail)
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(detail)
        return resp.json()


# ── Sidebar ──────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("Text → SQL")
    st.caption("Local LLM + MySQL + RAG")

    try:
        health = api_get("/health")
        if health.get("ollama") and health.get("mysql"):
            st.success("API · Ollama · MySQL OK")
        else:
            bits = []
            bits.append("Ollama ✓" if health.get("ollama") else "Ollama ✗")
            bits.append("MySQL ✓" if health.get("mysql") else "MySQL ✗")
            st.warning(" · ".join(bits))
        st.metric("RAG documents", health.get("rag_documents", 0))
        st.code(health.get("model", "?"), language=None)
        if health.get("mysql_database"):
            st.caption(f"Default DB: `{health['mysql_database']}`")
    except Exception as exc:  # noqa: BLE001
        st.error("API unreachable — start the FastAPI backend first.")
        st.caption(str(exc))
        health = {}

    st.divider()
    dialect_options = ["mysql", "postgres", "sqlite"]
    dialect_index = (
        dialect_options.index(DEFAULT_DIALECT)
        if DEFAULT_DIALECT in dialect_options
        else 0
    )
    dialect = st.selectbox("SQL dialect", dialect_options, index=dialect_index)

    schema_options = ["(all)"]
    try:
        schema_data = api_get("/schemas")
        schema_options += schema_data.get("schemas", [])
    except Exception:  # noqa: BLE001
        pass
    schema_choice = st.selectbox("Schema scope (RAG)", schema_options)
    schema_name = None if schema_choice == "(all)" else schema_choice

    include_explanation = st.toggle("Include explanation", value=True)
    run_on_mysql = st.checkbox(
        "Run SQL on MySQL and show results",
        value=True,
        help="After generation, execute the query against your MySQL server and display rows.",
    )

    st.divider()
    st.subheader("MySQL RAG sync")
    sync_db = st.text_input(
        "Database to sync (blank = all)",
        value=os.getenv("MYSQL_DATABASE", ""),
        placeholder="e.g. my_app_db",
    )
    if st.button("Sync MySQL schema → RAG", use_container_width=True):
        try:
            result = api_post(
                "/db/sync",
                {
                    "database": sync_db.strip() or None,
                    "clear_existing": True,
                },
            )
            st.success(
                f"Indexed {result.get('tables_indexed')} tables · "
                f"{result.get('document_count')} RAG docs"
            )
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc))


# ── Main ─────────────────────────────────────────────────────────────────────
st.header("Generate SQL from natural language")
st.write(
    "Browse your MySQL databases below, ask a question about those tables, "
    "then generate SQL with the local LLM (RAG uses your live schema)."
)

# Catalog table
st.subheader("Available databases, schemas & tables")
catalog = None
try:
    catalog = api_get("/db/catalog")
except Exception as exc:  # noqa: BLE001
    st.warning(f"Could not load catalog: {exc}")

if catalog and catalog.get("connected"):
    items = catalog.get("items") or []
    db_list = catalog.get("databases") or []
    c1, c2 = st.columns(2)
    c1.metric("Databases", len(db_list))
    c2.metric("Tables / views", len(items))

    filter_db = st.selectbox(
        "Filter catalog by database",
        options=["(all)", *db_list],
        index=0,
    )
    rows = items
    if filter_db != "(all)":
        rows = [r for r in items if r.get("database_name") == filter_db]

    if rows:
        df = pd.DataFrame(rows)[
            ["schema_name", "table_name", "table_type"]
        ]
        df = df.rename(
            columns={
                "schema_name": "Schema",
                "table_name": "Table",
                "table_type": "Type",
            }
        )
        st.dataframe(df, use_container_width=True, hide_index=True, height=280)
        st.caption(
            "Use schema names in your questions."
        )
    else:
        st.info("No tables found for this filter.")
elif catalog and not catalog.get("connected"):
    st.error(catalog.get("message") or "MySQL not connected")
    st.info(
        "Set `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, and optionally "
        "`MYSQL_DATABASE` in `.env`, then restart the API and click "
        "**Sync MySQL schema → RAG**."
    )

st.divider()

question = st.text_area(
    "Your question",
    value=st.session_state.get("question", ""),
    height=100,
    placeholder="e.g. Show the 10 most recent rows from customers ordered by created_at",
)

col_a, col_b = st.columns([1, 3])
with col_a:
    generate = st.button("Generate SQL", type="primary", use_container_width=True)

if generate:
    if not question.strip():
        st.warning("Enter a question first.")
    else:
        with st.spinner("Retrieving MySQL schema context and generating SQL..."):
            try:
                result = api_post(
                    "/generate",
                    {
                        "question": question.strip(),
                        "dialect": dialect,
                        "schema_name": schema_name,
                        "include_explanation": include_explanation,
                    },
                )
                st.session_state["last_result"] = result
                st.session_state.pop("last_exec", None)

                if run_on_mysql and result.get("sql") and result.get("is_valid"):
                    exec_db = schema_name or os.getenv("MYSQL_DATABASE") or None
                    with st.spinner("Running query on MySQL..."):
                        try:
                            exec_result = api_post(
                                "/execute",
                                {
                                    "sql": result["sql"],
                                    "database": exec_db,
                                },
                            )
                            st.session_state["last_exec"] = exec_result
                        except Exception as exc:  # noqa: BLE001
                            st.session_state["last_exec"] = {"error": str(exc)}
            except Exception as exc:  # noqa: BLE001
                st.error(f"Generation failed: {exc}")

result = st.session_state.get("last_result")
if result:
    st.subheader("Generated SQL")
    if result.get("is_valid"):
        st.success("Query passed basic validation")
    else:
        st.warning(f"Validation: {result.get('validation_message')}")

    st.code(result.get("sql", ""), language="sql")

    # Manual run if checkbox was off during generate, or retry
    if result.get("is_valid") and result.get("sql"):
        if st.button("Execute on MySQL"):
            exec_db = schema_name or os.getenv("MYSQL_DATABASE") or None
            try:
                exec_result = api_post(
                    "/execute",
                    {"sql": result["sql"], "database": exec_db},
                )
                st.session_state["last_exec"] = exec_result
            except Exception as exc:  # noqa: BLE001
                st.session_state["last_exec"] = {"error": str(exc)}

    exec_result = st.session_state.get("last_exec")
    if exec_result:
        st.subheader("Query results")
        if exec_result.get("error"):
            st.error(exec_result["error"])
        else:
            cols = exec_result.get("columns") or []
            rows = exec_result.get("rows") or []
            if not cols:
                st.info("Query returned no columns.")
            else:
                out_df = pd.DataFrame(rows, columns=cols)
                st.dataframe(out_df, use_container_width=True, hide_index=True)
                msg = f"{exec_result.get('row_count', 0)} row(s)"
                if exec_result.get("truncated"):
                    msg += " (truncated to row limit)"
                if exec_result.get("database"):
                    msg += f" · database `{exec_result['database']}`"
                st.caption(msg)

    if result.get("explanation"):
        st.subheader("Explanation")
        st.write(result["explanation"])

    with st.expander("Retrieved RAG context", expanded=False):
        ctx = result.get("retrieved_context") or []
        if not ctx:
            st.info("No documents retrieved.")
        for i, item in enumerate(ctx, 1):
            meta = item.get("metadata") or {}
            score = item.get("score")
            header = (
                f"{i}. {meta.get('type', 'doc')} · "
                f"{meta.get('schema_name', '?')}"
            )
            if meta.get("table_name"):
                header += f".{meta['table_name']}"
            if score is not None:
                header += f" · score={score}"
            st.markdown(f"**{header}**")
            st.code(item.get("content", ""), language=None)

    st.caption(f"Model: {result.get('model')} · Dialect: {result.get('dialect')}")
