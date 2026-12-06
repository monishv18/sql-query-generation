"""Lightweight SQL validation and cleanup."""

from __future__ import annotations

import re

import sqlparse


FORBIDDEN_KEYWORDS = (
    "DROP",
    "DELETE",
    "TRUNCATE",
    "ALTER",
    "UPDATE",
    "INSERT",
    "CREATE",
    "GRANT",
    "REVOKE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "EXEC",
    "EXECUTE",
    "CALL",
)


def extract_sql(raw: str) -> str:
    """Pull SQL out of markdown fences or mixed LLM output."""
    text = raw.strip()
    fence = re.search(r"```(?:sql)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()

    # If model also wrote an explanation after the query, keep first statement-ish block
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if lines:
                break
            continue
        # Stop on common explanation markers after SQL started
        if lines and re.match(
            r"^(explanation|note|this query|here|the query)\b",
            stripped,
            re.IGNORECASE,
        ):
            break
        lines.append(line)

    sql = "\n".join(lines).strip().rstrip(";")
    if sql:
        sql += ";"
    return sql


def validate_sql(sql: str, *, allow_writes: bool = False) -> tuple[bool, str]:
    if not sql or not sql.strip():
        return False, "Empty SQL"

    parsed = sqlparse.parse(sql)
    if not parsed:
        return False, "Could not parse SQL"

    statement = str(parsed[0]).strip()
    if not statement:
        return False, "Empty statement"

    upper = statement.upper()
    # Must look like a SELECT / WITH query for safety by default
    if not allow_writes:
        first_token = upper.lstrip().split(None, 1)[0] if upper.strip() else ""
        if first_token not in {"SELECT", "WITH", "EXPLAIN", "SHOW", "DESCRIBE", "PRAGMA"}:
            # Allow PRAGMA only blocked below; SHOW/DESCRIBE are read-ish
            if first_token not in {"SELECT", "WITH", "EXPLAIN", "SHOW", "DESCRIBE"}:
                return False, f"Only read queries are allowed (got {first_token or 'unknown'})"

        for kw in FORBIDDEN_KEYWORDS:
            # Word-boundary-ish check
            if re.search(rf"\b{kw}\b", upper):
                return False, f"Forbidden keyword detected: {kw}"

    formatted = sqlparse.format(statement, reindent=True, keyword_case="upper")
    return True, formatted.strip()
