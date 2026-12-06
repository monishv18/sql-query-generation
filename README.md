# Text → SQL (Local LLM + MySQL + RAG)

End-to-end natural language to SQL application using:

- **FastAPI** — generation, MySQL catalog, execute, sync APIs
- **Streamlit** — UI with DB catalog table + run-query checkbox
- **Ollama** — local LLM (`sqlforge-3b` by default)
- **MySQL** — live schema for RAG + query execution (Workbench-compatible)
- **ChromaDB + sentence-transformers** — RAG over your real tables

## Architecture

```
User question
    │
    ▼
Streamlit UI  ──HTTP──►  FastAPI
                            │
                            ├─► MySQL information_schema (catalog)
                            ├─► RAG retrieve (live table DDL)
                            ├─► Ollama local LLM → SQL
                            └─► Optional: execute SELECT on MySQL → result table
```

## Prerequisites

1. [Ollama](https://ollama.com) running locally with a SQL model
2. MySQL Server running (same instance you open in MySQL Workbench)
3. Python 3.11+

## MySQL setup (required)

Edit `.env` with the same credentials you use in Workbench:

```env
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password_here
MYSQL_DATABASE=your_db_name
MYSQL_SYNC_ON_STARTUP=true
```

- Leave `MYSQL_DATABASE` blank to index **all** non-system databases.
- Set it to one schema (e.g. `sakila`) to scope sync + default execution.

Then restart the API (or click **Sync MySQL schema → RAG** in the sidebar).

## Setup

```bash
cd "SQL query generation"
pip install -r requirements.txt
```

## Run

Terminal 1 — API:

```bash
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Terminal 2 — UI:

```bash
streamlit run frontend/app.py
```

Open http://localhost:8501

## UI features

1. **Catalog table** — Database / Schema / Table names from MySQL
2. **Generate SQL** — RAG uses live MySQL DDL (not sample files when MySQL is connected)
3. **Checkbox** — “Run SQL on MySQL and show results” executes the generated query and shows a result grid

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Ollama + MySQL + RAG status |
| POST | `/generate` | Text → SQL |
| POST | `/execute` | Run read-only SQL on MySQL |
| GET | `/db/catalog` | List databases / schemas / tables |
| POST | `/db/sync` | Re-index live MySQL schema into RAG |
| POST | `/ingest/schema` | Manually add DDL to the vector store |
| GET | `/schemas` | List indexed schema names |
| POST | `/reindex` | Force bootstrap (MySQL first, else samples) |

### Example execute call

```bash
curl -X POST http://localhost:8000/execute ^
  -H "Content-Type: application/json" ^
  -d "{\"sql\":\"SELECT 1 AS ok\",\"database\":\"your_db\"}"
```

## Project layout

```
backend/
  main.py
  db/mysql_client.py   # catalog + execute
  rag/                 # embeddings, chroma, MySQL sync
  sql/                 # generator + validator
frontend/app.py
data/                  # fallback samples + chroma persist
```

## Safety

`/execute` only allows read queries (`SELECT` / `WITH` / `SHOW` / `DESCRIBE` / `EXPLAIN`). Write statements are rejected.
