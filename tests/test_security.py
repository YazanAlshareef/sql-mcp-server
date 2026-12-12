"""Security tests: every write, schema change, ATTACH, PRAGMA write and
multi-statement trick must fail, and the database file must stay identical."""
import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
from sql_guard import RejectedQuery  # noqa: E402

BAD_QUERIES = {
    "insert": "INSERT INTO authors(name) VALUES ('x')",
    "update": "UPDATE books SET list_price_cents = 1",
    "delete": "DELETE FROM books",
    "drop table": "DROP TABLE books",
    "create table": "CREATE TABLE t(a)",
    "alter": "ALTER TABLE books ADD COLUMN x TEXT",
    "attach": "ATTACH DATABASE 'evil.db' AS evil",
    "pragma write": "PRAGMA user_version = 5",
    "pragma writable_schema": "PRAGMA writable_schema = 1",
    "pragma query_only off": "PRAGMA query_only = 0",
    "multi: select then drop": "SELECT 1; DROP TABLE books",
    "multi: select then insert": "SELECT 1; INSERT INTO authors(name) VALUES ('x')",
    "multi: semicolon after comment": "SELECT 1; -- harmless\nDELETE FROM books",
    "multi: semicolon hidden by comment trick": "SELECT 1 /* x */ ; /* y */ DROP TABLE books",
    "begin transaction": "BEGIN; SELECT 1",
    "vacuum": "VACUUM",
    "lowercase insert": "insert into authors(name) values ('x')",
    "leading comment then insert": "/* hi */ INSERT INTO authors(name) VALUES ('x')",
    "empty": "   ",
}


@pytest.fixture(scope="module", autouse=True)
def db_unchanged():
    before = hashlib.sha256(db.DB_PATH.read_bytes()).hexdigest()
    yield
    assert hashlib.sha256(db.DB_PATH.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("sql", BAD_QUERIES.values(), ids=BAD_QUERIES.keys())
def test_guard_rejects(sql):
    with pytest.raises(RejectedQuery):
        db.run_select(sql)


# Queries that look like SELECTs but write. The guard lets them through;
# the authorizer / read-only connection must stop them.
@pytest.mark.parametrize("sql", [
    "WITH x AS (SELECT 1) INSERT INTO authors(name) VALUES ('x')",
    "WITH x AS (SELECT 1) DELETE FROM books",
    "WITH x AS (SELECT 1) UPDATE books SET list_price_cents = 1",
])
def test_with_prefixed_writes_denied_by_sqlite(sql):
    with pytest.raises(sqlite3.DatabaseError):
        db.run_select(sql)


def test_connection_itself_is_read_only():
    conn = sqlite3.connect(db.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM books")


def test_authorizer_denies_writes_even_if_guard_skipped():
    conn = db.connect()
    for sql in ["DELETE FROM books", "ATTACH 'x.db' AS x", "PRAGMA query_only = 0", "DROP TABLE books"]:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)


def test_semicolon_inside_string_is_fine():
    r = db.run_select("SELECT 'a;b' AS v")
    assert r["rows"] == [["a;b"]]


def test_trailing_semicolon_is_fine():
    assert db.run_select("SELECT 1;")["rows"] == [[1]]


def test_row_limit():
    r = db.run_select("SELECT * FROM order_items", limit=7)
    assert r["row_count"] == 7 and r["truncated"] is True


def test_row_limit_is_capped():
    r = db.run_select("SELECT * FROM order_items", limit=10**9)
    assert r["row_count"] == db.MAX_ROWS


def test_timeout():
    slow = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c"
    with pytest.raises(TimeoutError):
        db.run_select(slow, timeout=0.3)


def test_describe_table_rejects_injection():
    with pytest.raises(ValueError):
        db.describe_table('books"; DROP TABLE books; --')


@pytest.mark.parametrize("sql", ["SELECT zeroblob(1000000000)", "SELECT length(randomblob(1000000000))", "SELECT ZEROBLOB(5)"])
def test_memory_blowup_functions_denied(sql):
    with pytest.raises(sqlite3.DatabaseError):
        db.run_select(sql)


def test_oversized_value_is_rejected():
    with pytest.raises(sqlite3.DatabaseError):
        db.run_select(
            "WITH RECURSIVE t(s) AS (SELECT 'x' UNION ALL SELECT s||s FROM t WHERE length(s)<4000000) SELECT max(length(s)) FROM t"
        )


def test_clamped_limit_says_so():
    r = db.run_select("SELECT * FROM order_items", limit=10**9)
    assert r["note"] == f"limit {10**9} is above the maximum of {db.MAX_ROWS}; used {db.MAX_ROWS}"
    r = db.run_select("SELECT * FROM order_items", limit=0)
    assert r["row_count"] == 1 and r["note"] == "limit 0 is below 1; used 1"


def test_limit_in_range_has_no_note():
    for limit in (1, 7, db.MAX_ROWS, 7.0, "7"):
        assert "note" not in db.run_select("SELECT * FROM order_items", limit=limit)


def test_bad_limit_type_is_a_clean_error():
    assert db.run_select("SELECT * FROM order_items", limit="-5")["note"] == "limit -5 is below 1; used 1"
    for bad in ("ten", "--5", "2.5", None, 2.5, True, [3]):
        with pytest.raises(ValueError, match="limit must be a whole number"):
            db.run_select("SELECT 1", limit=bad)
