"""RAG-augmented text-to-SQL generation pipeline."""

from __future__ import annotations

import logging
import re

from backend.config import Settings, get_settings
from backend.llm.ollama_client import OllamaClient
from backend.rag.vectorstore import VectorStore, get_vector_store
from backend.schemas.models import (
    GenerateSQLRequest,
    GenerateSQLResponse,
    RetrievedContext,
)
from backend.sql.validator import extract_sql, validate_sql

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert SQL engineer. Convert natural language questions into correct, efficient SQL.

Rules:
1. Output ONLY a single SQL query inside a ```sql``` code fence.
2. Use ONLY tables and columns present in the provided schema context.
3. Prefer readable aliases and explicit JOINs.
4. Do not invent tables, columns, or functions that are not supported by the dialect.
5. Generate read-only SELECT / WITH queries unless the user explicitly asks for a write.
6. Match the requested SQL dialect.
"""


def _build_context_block(hits: list[dict]) -> str:
    if not hits:
        return "No schema context retrieved. Infer carefully and keep the query simple."

    schema_parts: list[str] = []
    example_parts: list[str] = []
    for hit in hits:
        meta = hit.get("metadata") or {}
        content = hit.get("content") or ""
        if meta.get("type") == "example":
            example_parts.append(content)
        else:
            schema_parts.append(content)

    blocks: list[str] = []
    if schema_parts:
        blocks.append("### Database Schema\n" + "\n\n---\n\n".join(schema_parts))
    if example_parts:
        blocks.append("### Similar Examples\n" + "\n\n---\n\n".join(example_parts))
    return "\n\n".join(blocks)


def _build_user_prompt(question: str, dialect: str, context: str) -> str:
    return f"""SQL dialect: {dialect}

{context}

### User Question
{question}

Return the SQL query now.
"""


class SQLGenerator:
    def __init__(
        self,
        settings: Settings | None = None,
        llm: OllamaClient | None = None,
        store: VectorStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm or OllamaClient(self.settings)
        self.store = store or get_vector_store()

    def retrieve(self, question: str, schema_name: str | None = None) -> list[dict]:
        where = None
        if schema_name:
            where = {"schema_name": schema_name}
        try:
            return self.store.query(
                question,
                top_k=self.settings.top_k_retrieval,
                where=where,
            )
        except Exception as exc:  # noqa: BLE001
            # Chroma where filters can fail if metadata missing; fall back
            logger.warning("Filtered retrieval failed (%s); retrying without filter", exc)
            return self.store.query(question, top_k=self.settings.top_k_retrieval)

    async def generate(self, request: GenerateSQLRequest) -> GenerateSQLResponse:
        hits = self.retrieve(request.question, request.schema_name)
        context = _build_context_block(hits)
        user_prompt = _build_user_prompt(request.question, request.dialect, context)

        raw = await self.llm.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ]
        )

        sql = extract_sql(raw)
        is_valid, validation = validate_sql(sql)
        if is_valid:
            sql = validation  # formatted
            validation_message = None
        else:
            validation_message = validation

        explanation: str | None = None
        if request.include_explanation and sql:
            explanation = await self._explain(request.question, sql, request.dialect)

        return GenerateSQLResponse(
            question=request.question,
            sql=sql or raw,
            explanation=explanation,
            dialect=request.dialect,
            retrieved_context=[
                RetrievedContext(
                    content=h["content"],
                    metadata=h.get("metadata") or {},
                    score=h.get("score"),
                )
                for h in hits
            ],
            model=self.llm.model,
            is_valid=is_valid,
            validation_message=validation_message,
        )

    async def _explain(self, question: str, sql: str, dialect: str) -> str:
        prompt = (
            f"In 2-4 short sentences, explain what this {dialect} SQL query does "
            f"and how it answers the question.\n\n"
            f"Question: {question}\n\nSQL:\n{sql}\n\nExplanation:"
        )
        try:
            text = await self.llm.generate(prompt, temperature=0.2, max_tokens=256)
            # Strip accidental code fences
            text = re.sub(r"```.*?```", "", text, flags=re.DOTALL).strip()
            return text
        except Exception as exc:  # noqa: BLE001
            logger.warning("Explanation generation failed: %s", exc)
            return None  # type: ignore[return-value]
