import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import playground  # noqa: E402


def _db_hash():
    return hashlib.sha256(db.DB_PATH.read_bytes()).hexdigest()


@pytest.mark.parametrize("label", list(playground.BLOCKED))
def test_blocked_statement_is_rejected_and_db_untouched(label):
    before = _db_hash()
    r = playground.run_query(playground.BLOCKED[label])
    assert r["ok"] is False
    assert r["message"]
    assert r["rows"] == []
    assert _db_hash() == before


def test_blocked_messages_come_from_the_guard():
    msgs = {k: playground.run_query(v)["message"] for k, v in playground.BLOCKED.items()}
    assert msgs["Multi-statement"] == "only one statement is allowed"
    for k in ("INSERT", "DROP", "ATTACH", "PRAGMA write"):
        assert msgs[k] == "only SELECT queries are allowed"


def test_select_returns_rows():
    r = playground.run_query("SELECT title FROM books ORDER BY title")
    assert r["ok"] and r["columns"] == ["title"] and r["rows"]


@pytest.mark.parametrize("label", list(playground.PREBUILT))
def test_prebuilt_questions_return_rows(label):
    r = playground.run_query(playground.PREBUILT[label])
    assert r["ok"], r["message"]
    assert r["rows"]
    assert "?" not in playground.PREBUILT[label]


def test_row_limit_truncates():
    r = playground.run_query("SELECT * FROM books", limit=1)
    assert len(r["rows"]) == 1
    assert "row limit" in r["message"]


def test_limit_is_capped_at_max_rows():
    r = playground.run_query(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 1000) SELECT i FROM n",
        limit=10_000,
    )
    assert len(r["rows"]) == db.MAX_ROWS


def test_timeout_is_reported():
    r = playground.run_query(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n",
        timeout=0.2,
    )
    assert r["ok"] is False
    assert "stopped after" in r["message"]


def test_bad_sql_gives_message_not_exception():
    r = playground.run_query("SELECT * FROM no_such_table")
    assert r["ok"] is False and r["message"].startswith("SQL error")


def test_schema_rows_cover_every_table():
    rows = playground.schema_rows()
    assert {r[0] for r in rows} == set(db.list_tables())
    assert all(len(r) == len(playground.SCHEMA_HEADERS) for r in rows)
    assert any(r[4].startswith("FK ->") for r in rows)


def test_database_opens_read_only():
    conn = db.connect()
    try:
        with pytest.raises(Exception):
            conn.execute("CREATE TABLE x (a)")
    finally:
        conn.close()
