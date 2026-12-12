"""Direct tests for sql_guard edge cases."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sql_guard import RejectedQuery, check_select  # noqa: E402


@pytest.mark.parametrize("sql", [
    "SELECT 'unterminated",
    'SELECT "unterminated',
    "SELECT `unterminated",
    "SELECT [unterminated",
    "SELECT 1 /* unterminated",
])
def test_unterminated_input_is_rejected(sql):
    with pytest.raises(RejectedQuery):
        check_select(sql)


@pytest.mark.parametrize("sql", [
    "SELECT 'a;b' AS x",
    "SELECT [a;b] FROM t",
    "SELECT 'it''s; ok'",
    "SELECT 1 -- ; DROP TABLE t",
    "SELECT 1 /* ; */",
])
def test_semicolon_inside_literal_or_comment_is_allowed(sql):
    assert check_select(sql).startswith("SELECT")


def test_trailing_semicolon_is_trimmed():
    assert check_select("SELECT 1;  ") == "SELECT 1"


@pytest.mark.parametrize("sql", ["", "   ", None, 5])
def test_empty_or_non_string_is_rejected(sql):
    with pytest.raises(RejectedQuery):
        check_select(sql)


@pytest.mark.parametrize("sql", ["SELECT(1)", "select(1)as x", "SELECT'a'", 'SELECT"a"', "WITH t(x) AS (SELECT 1) SELECT x FROM t"])
def test_select_without_space_after_keyword_is_allowed(sql):
    assert check_select(sql) == sql


@pytest.mark.parametrize("sql", ["SELECTX 1", "SELECT_1", "(DELETE FROM t)", "DELETE(1)", "(SELECT 1)"])
def test_other_first_words_are_rejected(sql):
    # (SELECT 1) is a syntax error in SQLite, so the guard keeps rejecting it
    with pytest.raises(RejectedQuery):
        check_select(sql)


@pytest.mark.parametrize("sql", [
    "SELECT 'a''b'; DELETE FROM t",   # doubled quote does not hide the real end of the literal
    'SELECT "a""b"; DELETE FROM t',
    "SELECT [a'b]; DELETE FROM t",     # a quote inside brackets does not open a literal
    "-- only a comment",
    "/* only a comment */",
])
def test_second_statement_or_comment_only_is_rejected(sql):
    with pytest.raises(RejectedQuery):
        check_select(sql)


@pytest.mark.parametrize("sql", [
    "SELECT 'DELETE FROM t'",
    "SELECT [a'b] FROM t",
    "/* note */ SELECT 1",
    "-- note\nSELECT 1",
])
def test_keywords_in_literals_and_leading_comments_are_allowed(sql):
    assert check_select(sql) == sql
