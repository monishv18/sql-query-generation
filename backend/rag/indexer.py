"""Load schema DDL and few-shot examples into the vector store."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from backend.config import Settings, get_settings
from backend.rag.vectorstore import VectorStore, chunk_text, get_vector_store

logger = logging.getLogger(__name__)


def index_schema_file(
    path: Path,
    store: VectorStore | None = None,
    schema_name: str | None = None,
) -> int:
    store = store or get_vector_store()
    name = schema_name or path.stem
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        return 0

    chunks = chunk_text(content)
    docs = []
    metas = []
    ids = []
    for i, chunk in enumerate(chunks):
        docs.append(chunk)
        metas.append(
            {
                "type": "schema",
                "schema_name": name,
                "source": path.name,
                "chunk_index": i,
            }
        )
        ids.append(f"schema_{name}_{i}")

    store.add_documents(docs, metas, ids)
    return len(docs)


def index_examples_file(
    path: Path,
    store: VectorStore | None = None,
) -> int:
    store = store or get_vector_store()
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return 0

    examples = json.loads(raw)
    docs = []
    metas = []
    ids = []
    for i, ex in enumerate(examples):
        question = ex.get("question", "").strip()
        sql = ex.get("sql", "").strip()
        if not question or not sql:
            continue
        doc = f"Question: {question}\nSQL: {sql}"
        docs.append(doc)
        metas.append(
            {
                "type": "example",
                "schema_name": ex.get("schema_name") or "default",
                "dialect": ex.get("dialect") or "sqlite",
                "source": path.name,
            }
        )
        ids.append(f"example_{path.stem}_{i}")

    if docs:
        store.add_documents(docs, metas, ids)
    return len(docs)


def ingest_schema_text(
    name: str,
    ddl: str,
    description: str | None = None,
    store: VectorStore | None = None,
) -> int:
    store = store or get_vector_store()
    parts = []
    if description:
        parts.append(f"Schema: {name}\nDescription: {description}\n\n{ddl}")
    else:
        parts.append(f"Schema: {name}\n\n{ddl}")

    text = "\n".join(parts)
    chunks = chunk_text(text)
    docs, metas, ids = [], [], []
    for i, chunk in enumerate(chunks):
        docs.append(chunk)
        metas.append(
            {
                "type": "schema",
                "schema_name": name,
                "source": "api_ingest",
                "chunk_index": i,
            }
        )
        ids.append(f"schema_{name}_api_{i}")
    store.add_documents(docs, metas, ids)
    return len(docs)


def ingest_example(
    question: str,
    sql: str,
    schema_name: str | None = None,
    dialect: str = "sqlite",
    store: VectorStore | None = None,
) -> str:
    store = store or get_vector_store()
    doc = f"Question: {question}\nSQL: {sql}"
    meta = {
        "type": "example",
        "schema_name": schema_name or "default",
        "dialect": dialect,
        "source": "api_ingest",
    }
    ids = store.add_documents([doc], [meta])
    return ids[0]


def sync_mysql_schema(
    database: str | None = None,
    *,
    clear_existing: bool = True,
    store: VectorStore | None = None,
) -> dict:
    """Pull live MySQL table metadata into the vector store for RAG."""
    from backend.db.mysql_client import get_mysql_client

    store = store or get_vector_store()
    client = get_mysql_client()
    if not client.configured:
        return {"ok": False, "error": "MySQL not configured", "document_count": store.count}
    if not client.health():
        return {"ok": False, "error": "MySQL connection failed", "document_count": store.count}

    docs_meta = client.build_schema_documents(database=database or None)
    if clear_existing:
        store.clear()

    docs, metas, ids = [], [], []
    for i, item in enumerate(docs_meta):
        schema = item["schema_name"]
        table = item["table_name"]
        docs.append(item["content"])
        metas.append(
            {
                "type": "schema",
                "schema_name": schema,
                "table_name": table,
                "database_name": item["database_name"],
                "source": "mysql_live",
                "chunk_index": 0,
            }
        )
        ids.append(f"mysql_{schema}_{table}")

    if docs:
        store.add_documents(docs, metas, ids)

    logger.info(
        "Synced %d MySQL tables into RAG (db=%s), total docs=%d",
        len(docs),
        database or "(all)",
        store.count,
    )
    return {
        "ok": True,
        "tables_indexed": len(docs),
        "database": database or "(all)",
        "document_count": store.count,
    }


def bootstrap_index(settings: Settings | None = None, force: bool = False) -> dict:
    """Prefer live MySQL schema; fall back to sample files under data/."""
    settings = settings or get_settings()
    store = get_vector_store()

    # Try MySQL first when enabled
    if settings.mysql_sync_on_startup or force:
        from backend.db.mysql_client import get_mysql_client

        client = get_mysql_client()
        if client.configured and client.health():
            db = settings.mysql_database or None
            result = sync_mysql_schema(
                database=db,
                clear_existing=True,
                store=store,
            )
            result["source"] = "mysql"
            return result

    if store.count > 0 and not force:
        logger.info("Vector store already has %d docs; skipping bootstrap", store.count)
        return {"skipped": True, "document_count": store.count, "source": "existing"}

    if force:
        store.clear()

    return _bootstrap_sample_files(settings, store)


def _bootstrap_sample_files(settings: Settings, store: VectorStore) -> dict:
    schema_dir = Path(settings.schema_dir)
    examples_dir = Path(settings.examples_dir)
    schema_count = 0
    example_count = 0

    if schema_dir.exists():
        for path in sorted(schema_dir.glob("*.sql")) + sorted(schema_dir.glob("*.md")):
            schema_count += index_schema_file(path, store)

    if examples_dir.exists():
        for path in sorted(examples_dir.glob("*.json")):
            example_count += index_examples_file(path, store)

    logger.info(
        "Sample bootstrap complete: %d schema chunks, %d examples, total=%d",
        schema_count,
        example_count,
        store.count,
    )
    return {
        "skipped": False,
        "schema_chunks": schema_count,
        "examples": example_count,
        "document_count": store.count,
        "source": "sample_files",
    }
