"""Pydantic request / response models."""

from typing import Any

from pydantic import BaseModel, Field


class GenerateSQLRequest(BaseModel):
    question: str = Field(..., min_length=3, description="Natural language question")
    dialect: str = Field(default="mysql", description="SQL dialect: mysql, postgres, sqlite")
    schema_name: str | None = Field(
        default=None,
        description="Optional schema/database name to scope RAG retrieval",
    )
    include_explanation: bool = Field(default=True)


class RetrievedContext(BaseModel):
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    score: float | None = None


class GenerateSQLResponse(BaseModel):
    question: str
    sql: str
    explanation: str | None = None
    dialect: str
    retrieved_context: list[RetrievedContext] = Field(default_factory=list)
    model: str
    is_valid: bool = True
    validation_message: str | None = None


class IngestSchemaRequest(BaseModel):
    name: str = Field(..., description="Schema / collection identifier")
    ddl: str = Field(..., description="CREATE TABLE DDL or schema description")
    description: str | None = None


class IngestExampleRequest(BaseModel):
    question: str
    sql: str
    schema_name: str | None = None
    dialect: str = "mysql"


class HealthResponse(BaseModel):
    status: str
    ollama: bool
    mysql: bool
    model: str
    rag_documents: int
    mysql_database: str | None = None


class SchemaListResponse(BaseModel):
    schemas: list[str]
    document_count: int


class CatalogItem(BaseModel):
    database_name: str
    schema_name: str
    table_name: str
    table_type: str = "BASE TABLE"


class CatalogResponse(BaseModel):
    connected: bool
    databases: list[str] = Field(default_factory=list)
    items: list[CatalogItem] = Field(default_factory=list)
    message: str | None = None


class ExecuteSQLRequest(BaseModel):
    sql: str = Field(..., min_length=3)
    database: str | None = Field(
        default=None,
        description="Optional database/schema to USE before running the query",
    )
    limit: int | None = Field(default=None, ge=1, le=1000)


class ExecuteSQLResponse(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool = False
    sql: str
    database: str | None = None


class SyncMySQLRequest(BaseModel):
    database: str | None = Field(
        default=None,
        description="Sync one database/schema; omit to sync all user databases",
    )
    clear_existing: bool = True
