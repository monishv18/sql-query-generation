"""MySQL connection helpers: catalog, schema DDL, safe query execution."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from backend.config import Settings, get_settings
from backend.sql.validator import validate_sql

logger = logging.getLogger(__name__)

SYSTEM_SCHEMAS = {
    "information_schema",
    "mysql",
    "performance_schema",
    "sys",
}


class MySQLClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def configured(self) -> bool:
        return bool(self.settings.mysql_host and self.settings.mysql_user)

    def _connect_kwargs(self, database: str | None = None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "host": self.settings.mysql_host,
            "port": self.settings.mysql_port,
            "user": self.settings.mysql_user,
            "password": self.settings.mysql_password,
            "charset": "utf8mb4",
            "cursorclass": DictCursor,
            "connect_timeout": 8,
            "read_timeout": 60,
            "write_timeout": 60,
            "autocommit": True,
        }
        db = database if database is not None else self.settings.mysql_database
        if db:
            kwargs["database"] = db
        return kwargs

    @contextmanager
    def connection(self, database: str | None = None) -> Iterator[Connection]:
        if not self.configured:
            raise RuntimeError(
                "MySQL is not configured. Set MYSQL_HOST / MYSQL_USER / MYSQL_PASSWORD in .env"
            )
        conn = pymysql.connect(**self._connect_kwargs(database))
        try:
            yield conn
        finally:
            conn.close()

    def health(self) -> bool:
        if not self.configured:
            return False
        try:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 AS ok")
                    cur.fetchone()
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("MySQL health check failed: %s", exc)
            return False

    def list_databases(self) -> list[str]:
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SHOW DATABASES")
                rows = cur.fetchall()
        names = []
        for row in rows:
            name = next(iter(row.values()))
            if name and str(name).lower() not in SYSTEM_SCHEMAS:
                names.append(str(name))
        return sorted(names)

    def get_catalog(
        self,
        database: str | None = None,
        include_views: bool = True,
    ) -> list[dict[str, str]]:
        """Return rows with database_name, schema_name, table_name, table_type."""
        dbs = [database] if database else self.list_databases()
        if self.settings.mysql_database and not database:
            # Prefer configured DB first in listing order, still include others
            preferred = self.settings.mysql_database
            dbs = sorted(dbs, key=lambda n: (0 if n == preferred else 1, n))

        catalog: list[dict[str, str]] = []
        types = ("BASE TABLE", "VIEW") if include_views else ("BASE TABLE",)

        with self.connection() as conn:
            with conn.cursor() as cur:
                for db in dbs:
                    placeholders = ",".join(["%s"] * len(types))
                    cur.execute(
                        f"""
                        SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE
                        FROM information_schema.TABLES
                        WHERE TABLE_SCHEMA = %s
                          AND TABLE_TYPE IN ({placeholders})
                        ORDER BY TABLE_NAME
                        """,
                        (db, *types),
                    )
                    for row in cur.fetchall():
                        schema = str(row["TABLE_SCHEMA"])
                        catalog.append(
                            {
                                "database_name": schema,
                                "schema_name": schema,  # MySQL: schema == database
                                "table_name": str(row["TABLE_NAME"]),
                                "table_type": str(row["TABLE_TYPE"]),
                            }
                        )
        return catalog

    def get_table_columns(self, schema: str, table: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COLUMN_NAME,
                        COLUMN_TYPE,
                        IS_NULLABLE,
                        COLUMN_KEY,
                        COLUMN_DEFAULT,
                        EXTRA,
                        COLUMN_COMMENT
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                    ORDER BY ORDINAL_POSITION
                    """,
                    (schema, table),
                )
                return list(cur.fetchall())

    def build_schema_documents(
        self,
        database: str | None = None,
    ) -> list[dict[str, Any]]:
        """Build text docs (DDL-like) per table for RAG indexing."""
        catalog = self.get_catalog(database=database, include_views=True)
        docs: list[dict[str, Any]] = []

        for item in catalog:
            schema = item["schema_name"]
            table = item["table_name"]
            columns = self.get_table_columns(schema, table)
            col_lines = []
            for col in columns:
                nullable = "NULL" if col["IS_NULLABLE"] == "YES" else "NOT NULL"
                key = f" {col['COLUMN_KEY']}" if col.get("COLUMN_KEY") else ""
                default = (
                    f" DEFAULT {col['COLUMN_DEFAULT']}"
                    if col.get("COLUMN_DEFAULT") is not None
                    else ""
                )
                extra = f" {col['EXTRA']}" if col.get("EXTRA") else ""
                comment = (
                    f" -- {col['COLUMN_COMMENT']}" if col.get("COLUMN_COMMENT") else ""
                )
                col_lines.append(
                    f"  {col['COLUMN_NAME']} {col['COLUMN_TYPE']} {nullable}{key}{default}{extra}{comment}"
                )

            ddl = (
                f"Database/Schema: {schema}\n"
                f"Table: {schema}.{table} ({item['table_type']})\n"
                f"CREATE TABLE `{schema}`.`{table}` (\n"
                + ",\n".join(col_lines)
                + "\n);"
            )
            docs.append(
                {
                    "content": ddl,
                    "schema_name": schema,
                    "table_name": table,
                    "database_name": schema,
                    "table_type": item["table_type"],
                }
            )
        return docs

    def execute_query(
        self,
        sql: str,
        *,
        database: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Execute a read-only SQL statement and return tabular results."""
        ok, message = validate_sql(sql, allow_writes=False)
        if not ok:
            raise ValueError(f"Query rejected: {message}")

        # message is formatted SQL when valid
        sql_clean = message.rstrip(";")
        max_rows = limit or self.settings.mysql_query_row_limit

        with self.connection(database=database) as conn:
            with conn.cursor() as cur:
                cur.execute(sql_clean)
                rows = cur.fetchmany(max_rows + 1)
                columns = [d[0] for d in (cur.description or [])]

        truncated = len(rows) > max_rows
        rows = rows[:max_rows]
        data = [_serialize_row(r, columns) for r in rows]
        return {
            "columns": columns,
            "rows": data,
            "row_count": len(data),
            "truncated": truncated,
            "sql": message if message.endswith(";") else message + ";",
        }


def _serialize_row(row: dict[str, Any], columns: list[str]) -> list[Any]:
    out: list[Any] = []
    for col in columns:
        val = row.get(col)
        if isinstance(val, (datetime, date)):
            out.append(val.isoformat())
        elif isinstance(val, Decimal):
            out.append(float(val))
        elif isinstance(val, (bytes, bytearray)):
            out.append(val.decode("utf-8", errors="replace"))
        else:
            out.append(val)
    return out


_client: MySQLClient | None = None


def get_mysql_client() -> MySQLClient:
    global _client
    if _client is None:
        _client = MySQLClient()
    return _client
