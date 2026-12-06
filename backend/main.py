"""FastAPI entrypoint for the text-to-SQL service."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.db.mysql_client import get_mysql_client
from backend.llm.ollama_client import OllamaClient
from backend.rag.indexer import (
    bootstrap_index,
    ingest_example,
    ingest_schema_text,
    sync_mysql_schema,
)
from backend.rag.vectorstore import get_vector_store
from backend.schemas.models import (
    CatalogItem,
    CatalogResponse,
    ExecuteSQLRequest,
    ExecuteSQLResponse,
    GenerateSQLRequest,
    GenerateSQLResponse,
    HealthResponse,
    IngestExampleRequest,
    IngestSchemaRequest,
    SchemaListResponse,
    SyncMySQLRequest,
)
from backend.sql.generator import SQLGenerator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    logger.info("Starting Text-to-SQL API with model=%s", settings.ollama_model)
    result = bootstrap_index(settings)
    logger.info("RAG bootstrap: %s", result)
    yield
    logger.info("Shutting down Text-to-SQL API")


app = FastAPI(
    title="Text-to-SQL Generator",
    description="RAG-powered SQL generation using a local Ollama LLM + MySQL",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    llm = OllamaClient(settings)
    store = get_vector_store()
    mysql = get_mysql_client()
    ollama_ok = await llm.health()
    mysql_ok = mysql.health()
    status = "ok" if ollama_ok and mysql_ok else "degraded"
    return HealthResponse(
        status=status,
        ollama=ollama_ok,
        mysql=mysql_ok,
        model=settings.ollama_model,
        rag_documents=store.count,
        mysql_database=settings.mysql_database or None,
    )


@app.post("/generate", response_model=GenerateSQLResponse)
async def generate_sql(request: GenerateSQLRequest) -> GenerateSQLResponse:
    try:
        generator = SQLGenerator()
        return await generator.generate(request)
    except Exception as exc:  # noqa: BLE001
        logger.exception("SQL generation failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/execute", response_model=ExecuteSQLResponse)
async def execute_sql(request: ExecuteSQLRequest) -> ExecuteSQLResponse:
    mysql = get_mysql_client()
    if not mysql.health():
        raise HTTPException(status_code=503, detail="MySQL is not connected")
    try:
        result = mysql.execute_query(
            request.sql,
            database=request.database,
            limit=request.limit,
        )
        return ExecuteSQLResponse(
            columns=result["columns"],
            rows=result["rows"],
            row_count=result["row_count"],
            truncated=result["truncated"],
            sql=result["sql"],
            database=request.database,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("SQL execution failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/db/catalog", response_model=CatalogResponse)
async def db_catalog(
    database: str | None = Query(default=None, description="Filter to one database/schema"),
) -> CatalogResponse:
    mysql = get_mysql_client()
    if not mysql.configured:
        return CatalogResponse(
            connected=False,
            message="MySQL not configured. Set MYSQL_* values in .env",
        )
    if not mysql.health():
        return CatalogResponse(
            connected=False,
            message="Cannot connect to MySQL. Check host/user/password and that the server is running.",
        )
    try:
        databases = mysql.list_databases()
        items = [
            CatalogItem(**row)
            for row in mysql.get_catalog(database=database)
        ]
        return CatalogResponse(connected=True, databases=databases, items=items)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Catalog listing failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/db/sync")
async def db_sync(request: SyncMySQLRequest | None = None) -> dict:
    """Re-index live MySQL schema into the RAG vector store."""
    req = request or SyncMySQLRequest()
    result = sync_mysql_schema(
        database=req.database,
        clear_existing=req.clear_existing,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=result.get("error", "Sync failed"))
    return result


@app.post("/ingest/schema")
async def ingest_schema(request: IngestSchemaRequest) -> dict:
    count = ingest_schema_text(request.name, request.ddl, request.description)
    return {"ingested_chunks": count, "schema_name": request.name}


@app.post("/ingest/example")
async def ingest_example_endpoint(request: IngestExampleRequest) -> dict:
    doc_id = ingest_example(
        request.question,
        request.sql,
        schema_name=request.schema_name,
        dialect=request.dialect,
    )
    return {"id": doc_id}


@app.get("/schemas", response_model=SchemaListResponse)
async def list_schemas() -> SchemaListResponse:
    store = get_vector_store()
    return SchemaListResponse(
        schemas=store.list_schema_names(),
        document_count=store.count,
    )


@app.post("/reindex")
async def reindex() -> dict:
    return bootstrap_index(force=True)


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
    )
