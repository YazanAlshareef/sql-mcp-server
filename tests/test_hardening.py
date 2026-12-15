"""Adversarial tests for resource limits and tool error handling."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import server  # noqa: E402
from sql_guard import RejectedQuery  # noqa: E402

BIG_ROWS = "with recursive c(x) as (select 1 union all select x+1 from c limit 600) select printf('%999999d',x) v from c"


def test_total_result_size_is_capped():
    r = db.run_select(BIG_ROWS, limit=500)
    assert r["truncated"] is True
    assert r["row_count"] <= 3
    assert "cut at" in r["note"]
    assert sum(len(row[0]) for row in r["rows"]) <= db.MAX_RESULT_BYTES


def test_single_row_over_cap_is_refused():
    cols = ", ".join("printf('%999999d', 1)" for _ in range(3))
    with pytest.raises(ValueError, match="single row"):
        db.run_select(f"SELECT {cols}")


def test_small_results_have_no_size_note():
    r = db.run_select("SELECT * FROM books LIMIT 5")
    assert "note" not in r and r["truncated"] is False


def test_overlong_sql_rejected():
    with pytest.raises(RejectedQuery, match="longer than"):
        db.run_select("SELECT 1 /*" + "x" * 30_000 + "*/")


@pytest.mark.parametrize("sql", [
    "select load_extension('x')",
    "select fts3_tokenizer('simple')",
    "select zeroblob(100)",
    "select randomblob(100)",
    "select * from pragma_database_list",
    "select * from pragma_compile_options",
])
def test_dangerous_functions_and_pragmas_denied(sql):
    with pytest.raises(sqlite3.Error):
        db.run_select(sql)


def test_deep_expression_rejected():
    with pytest.raises(sqlite3.Error):
        db.run_select("SELECT " + "1+(" * 150 + "1" + ")" * 150)


def test_big_compound_select_rejected():
    with pytest.raises(sqlite3.Error):
        db.run_select(" UNION ALL ".join(["SELECT 1"] * 40))


def test_huge_like_pattern_rejected():
    with pytest.raises(sqlite3.Error):
        db.run_select("SELECT 'a' LIKE '" + "%a" * 600 + "'")


def test_cartesian_blowup_hits_timeout():
    with pytest.raises(TimeoutError):
        db.run_select(
            "SELECT count(*) FROM books a, books b, books c, books d, books e, books f, books g, books h",
            timeout=0.5,
        )


def test_user_placeholders_cannot_bind_nothing():
    with pytest.raises(sqlite3.Error):
        db.run_select("SELECT ?")


def test_describe_table_quotes_in_name(tmp_path, monkeypatch):
    path = tmp_path / "q.db"
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE "we""ird" (id INTEGER)')
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    assert db.describe_table('we"ird')["row_count"] == 0


def test_describe_table_rejects_injection_name():
    with pytest.raises(ValueError, match="unknown table"):
        db.describe_table('books"; DROP TABLE books; --')


def test_unexpected_error_is_generic_and_leaks_no_path(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "secret-location" / "missing.db")
    with pytest.raises(ValueError) as e:
        server.list_tables()
    assert "secret-location" not in str(e.value)


def test_unexpected_exception_type_becomes_internal_error(monkeypatch):
    def boom():
        raise RuntimeError("/home/x/secret/path exploded")
    monkeypatch.setattr(db, "list_tables", boom)
    with pytest.raises(ValueError) as e:
        server.list_tables()
    assert "internal error" in str(e.value)
    assert "secret" not in str(e.value)
