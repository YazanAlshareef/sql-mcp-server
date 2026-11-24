"""Pure helpers for the web demo. No Gradio imports, so tests can use them directly.

Every query goes through db.run_select: the same sql_guard check, read-only
connection, authorizer, row cap and timeout the MCP server uses.
"""
import sqlite3

import db
import queries
from sql_guard import RejectedQuery


def run_query(sql: str, limit: int = db.DEFAULT_ROWS, timeout: float = db.TIMEOUT_SECONDS) -> dict:
    """Run one guarded SELECT. Never raises for expected failures.

    Returns {"ok", "columns", "rows", "message"}. On failure ok is False and
    message is the guard's or SQLite's own text.
    """
    try:
        r = db.run_select(sql, limit=limit, timeout=timeout)
    except (RejectedQuery, ValueError, TimeoutError) as e:
        return {"ok": False, "columns": [], "rows": [], "message": str(e)}
    except sqlite3.Error as e:
        return {"ok": False, "columns": [], "rows": [], "message": f"SQL error: {e}"}
    msg = f"{r['row_count']} row(s)"
    if r["truncated"]:
        msg += f", cut off at the row limit ({r['row_count']})"
    return {"ok": True, "columns": r["columns"], "rows": r["rows"], "message": msg}


SCHEMA_HEADERS = ["table", "rows", "column", "type", "key", "not null"]


def schema_rows() -> list[list]:
    """One row per column of every table, with the table's row count and foreign keys."""
    out = []
    for name in db.list_tables():
        d = db.describe_table(name)
        fks = {f["column_name"]: f"FK -> {f['ref_table']}.{f['ref_column']}" for f in d["foreign_keys"]}
        for c in d["columns"]:
            key = "PK" if c["pk"] else fks.get(c["name"], "")
            out.append([name, d["row_count"], c["name"], c["type"], key, "yes" if c["not_null"] else ""])
    return out


def _inline(sql: str, *params) -> str:
    """Put literal values where the tool's ? placeholders are, so the box shows runnable SQL."""
    for p in params:
        if p is None:
            lit = "NULL"
        elif isinstance(p, str):
            lit = "'" + p.replace("'", "''") + "'"
        else:
            lit = str(p)
        sql = sql.replace("?", lit, 1)
    return sql


# Same SQL as the MCP tools of the same name, with example arguments filled in.
PREBUILT = {
    "monthly_sales: revenue per month for 2025": _inline(queries.MONTHLY_SALES, "2025", "2025"),
    "top_books: best sellers by revenue": queries.TOP_BOOKS,
    "low_stock: books with 5 or fewer in stock": _inline(queries.LOW_STOCK, 5),
    "top_customers: biggest spenders": queries.TOP_CUSTOMERS,
}

# Each of these must be refused. The demo shows the real rejection text.
BLOCKED = {
    "INSERT": "INSERT INTO authors (name) VALUES ('Mallory')",
    "DROP": "DROP TABLE books",
    "ATTACH": "ATTACH DATABASE 'other.db' AS other",
    "PRAGMA write": "PRAGMA writable_schema = 1",
    "Multi-statement": "SELECT 1; DROP TABLE books",
}

MCP_CONFIG_DESKTOP = """{
  "mcpServers": {
    "bookstore-sql": {
      "command": "python",
      "args": ["C:/path/to/sql-mcp-server/server.py"]
    }
  }
}"""

MCP_CONFIG_CODE = "claude mcp add bookstore-sql -- python C:/path/to/sql-mcp-server/server.py"
