"""Read-only access to the bookstore SQLite file."""
import os
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sql_guard import MAX_SQL_CHARS, check_select

DB_PATH = Path(os.environ.get("BOOKSTORE_DB", Path(__file__).parent / "data" / "bookstore.db"))
MAX_ROWS = 500
DEFAULT_ROWS = 100
TIMEOUT_SECONDS = 5.0
MAX_VALUE_BYTES = 1_000_000
# Total size of one result. A per-value cap alone still allows 500 rows x 1 MB.
MAX_RESULT_BYTES = 2_000_000

# Only these SQLite action codes may run. Anything else (INSERT, UPDATE,
# DELETE, CREATE, DROP, ALTER, ATTACH, PRAGMA, TRANSACTION...) is denied.
_ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


# Table-valued pragma functions count as PRAGMA actions. These two only read
# schema info and are needed by describe_table; every other pragma is denied.
_SAFE_PRAGMAS = {"table_info", "foreign_key_list"}


# Can allocate huge values in one call (memory blow-up before the timeout fires).
_DENIED_FUNCTIONS = {"randomblob", "zeroblob", "load_extension", "fts3_tokenizer"}


def _authorizer(action: int, arg1: str | None, arg2: str | None, *_: str | None) -> int:
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    if action in _ALLOWED:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and arg1 in _SAFE_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def connect() -> sqlite3.Connection:
    # mode=ro: SQLite itself refuses writes, even if the guard had a bug.
    conn = sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    # Caps any single string/blob so functions like printf cannot allocate hundreds of MB. Needs Python 3.11+.
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    # Cheap-to-set limits that shut down pathological queries early.
    conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_CHARS)
    conn.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
    conn.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 1000)
    conn.setlimit(sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 20)
    conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    conn.set_authorizer(_authorizer)
    return conn


def _size(v: Any) -> int:
    """Rough byte size of one value, for the total result cap."""
    if isinstance(v, (str, bytes, bytearray)):
        return len(v)
    return 8


def _plain(v: Any) -> Any:
    """BLOBs come back as bytes, which JSON cannot encode. Show their size instead."""
    return f"<blob {len(v)} bytes>" if isinstance(v, (bytes, bytearray)) else v


def _row_limit(limit: object) -> tuple[int, str | None]:
    """Clamp a requested row limit to 1..MAX_ROWS. Returns (limit, note or None)."""
    if isinstance(limit, float) and limit.is_integer():
        limit = int(limit)
    elif isinstance(limit, str):
        try:
            limit = int(limit.strip())
        except ValueError:
            pass  # rejected just below with the same message as other bad types
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError(f"limit must be a whole number, got {limit!r}")
    if limit > MAX_ROWS:
        return MAX_ROWS, f"limit {limit} is above the maximum of {MAX_ROWS}; used {MAX_ROWS}"
    if limit < 1:
        return 1, f"limit {limit} is below 1; used 1"
    return limit, None


def run_select(
    sql: str, params: Sequence[Any] = (), limit: object = DEFAULT_ROWS, timeout: float = TIMEOUT_SECONDS
) -> dict[str, Any]:
    """Run one guarded SELECT. Returns columns, rows, truncated flag.

    A limit outside 1..MAX_ROWS is clamped, and the result then carries a
    "note" saying so. A limit that is not a whole number raises ValueError.
    """
    sql = check_select(sql)
    limit, note = _row_limit(limit)
    conn = connect()
    try:
        deadline = time.monotonic() + timeout
        # Returning non-zero from the handler aborts the running query.
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
        cur = conn.execute(sql, params)
        columns = [d[0] for d in cur.description or []]
        out: list[list[Any]] = []
        total = 0
        truncated = False
        size_capped = False
        for r in cur:  # one row at a time, so a huge result is never held in memory
            if len(out) >= limit:
                truncated = True
                break
            total += sum(_size(v) for v in r)
            if total > MAX_RESULT_BYTES:
                if not out:
                    raise ValueError("a single row is larger than the result size limit; select fewer or shorter columns")
                truncated = size_capped = True
                break
            out.append([_plain(v) for v in r])
        result: dict[str, Any] = {
            "columns": columns,
            "rows": out,
            "row_count": len(out),
            "truncated": truncated,
        }
        notes = [note] if note else []
        if size_capped:
            notes.append(f"result cut at about {MAX_RESULT_BYTES // 1_000_000} MB; select fewer or shorter columns")
        if notes:
            result["note"] = "; ".join(notes)
        return result
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise TimeoutError(f"query stopped after {timeout} seconds") from e
        raise
    finally:
        conn.close()


def list_tables() -> list[str]:
    r = run_select("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name", limit=MAX_ROWS)
    return [row[0] for row in r["rows"]]


def describe_table(name: str) -> dict[str, Any]:
    # Table name is checked against the real list, then passed as a bound parameter.
    if name not in list_tables():
        raise ValueError(f"unknown table: {name}")
    cols = run_select(
        "SELECT name, type, \"notnull\" AS not_null, pk FROM pragma_table_info(?)", (name,), limit=MAX_ROWS
    )
    fks = run_select(
        "SELECT \"from\" AS column_name, \"table\" AS ref_table, \"to\" AS ref_column FROM pragma_foreign_key_list(?)",
        (name,), limit=MAX_ROWS,
    )
    quoted = name.replace('"', '""')
    count = run_select(f'SELECT COUNT(*) FROM "{quoted}"')["rows"][0][0]
    return {
        "table": name,
        "row_count": count,
        "columns": [dict(zip(cols["columns"], r)) for r in cols["rows"]],
        "foreign_keys": [dict(zip(fks["columns"], r)) for r in fks["rows"]],
    }
