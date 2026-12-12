"""Compare the business tools with the sample output in the bookstore repo
(queries 02_top_books_by_revenue.sql and 06_top_customers.sql, seed 42 data)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

Q02 = [
    ("The Last River", "Ava Patel", 320, 7578.4),
    ("The Lost River", "Amir Garcia", 146, 5168.14),
    ("The Hidden Orchard", "Liam Cohen", 196, 4634.84),
    ("The Salt River", "Mia Fox", 111, 3499.69),
    ("The Red Garden", "Ava Cohen", 85, 3107.15),
    ("The Silver Archive", "Oscar Patel", 104, 2971.46),
    ("The Paper Engine", "Ethan Singh", 88, 2779.92),
    ("The Broken Orchard", "Noah Novak", 79, 2426.51),
    ("The Lost Letter", "Chloe Khan", 42, 1390.18),
    ("The Silver Kitchen", "Ava Hughes", 43, 1265.57),
]
Q06 = [
    ("Omar Kim", "Geelong", 43, 2249.9), ("Yuki Park", "Melbourne", 42, 1955.49),
    ("Isla Fox", "Melbourne", 42, 1919.2), ("Amir Chen", "Melbourne", 44, 1670.7),
    ("Ruby Cohen", "Hobart", 37, 1665.41), ("Noah Clarke", "Brisbane", 35, 1520.23),
    ("Ava Wilson", "Adelaide", 26, 1334.86), ("Mateo Khan", "Melbourne", 25, 1208.02),
    ("Sam Haddad", "Brisbane", 21, 1051.8), ("Liam Novak", "Canberra", 19, 939.21),
]


def test_top_books_matches_q02():
    assert [tuple(r) for r in server.top_books(10)["rows"]] == Q02


def test_top_customers_matches_q06():
    assert [tuple(r) for r in server.top_customers(10)["rows"]] == Q06


def test_sqlite_errors_become_clean_messages():
    # Unknown table and a denied action both surface as ValueError, not a raw sqlite3 error.
    for sql in ("SELECT * FROM no_such_table", "WITH x AS (SELECT 1) DELETE FROM books"):
        with pytest.raises(ValueError, match="SQL error"):
            server.run_select(sql)


def test_ties_are_ordered_by_name():
    # Several books share the same revenue, so the order must not depend on SQLite's grouping.
    rows = server.top_books(500)["rows"]
    assert rows == sorted(rows, key=lambda r: (-r[3], r[0]))
    rows = server.top_customers(500)["rows"]
    assert rows == sorted(rows, key=lambda r: (-r[3], r[0]))


def _raw(sql, params=()):
    import sqlite3
    con = sqlite3.connect(Path(__file__).resolve().parent.parent / "data" / "bookstore.db")
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _expected_monthly(year=None):
    # Recomputed in Python from raw rows, not with the tool's SQL.
    totals: dict[str, tuple[set[int], int]] = {}
    for order_id, day, qty, cents in _raw(
        "SELECT o.order_id, o.ordered_on, oi.quantity, oi.unit_price_cents FROM orders o "
        "JOIN order_items oi ON oi.order_id = o.order_id WHERE o.status = 'completed'"
    ):
        if year is not None and day[:4] != str(year):
            continue
        orders, total = totals.setdefault(day[:7], (set(), 0))
        orders.add(order_id)
        totals[day[:7]] = (orders, total + qty * cents)
    return [[m, len(o), round(c / 100, 2)] for m, (o, c) in sorted(totals.items())]


def test_monthly_sales_all_years():
    r = server.monthly_sales()
    assert r["columns"] == ["month", "orders", "revenue"]
    assert r["rows"] == _expected_monthly()
    assert len(r["rows"]) == 24 and not r["truncated"]
    assert r["rows"][0] == ["2024-01", 21, 967.3]


def test_monthly_sales_year_filter():
    rows = server.monthly_sales(2025)["rows"]
    assert rows == _expected_monthly(2025)
    assert [m for m, _, _ in rows] == [f"2025-{n:02d}" for n in range(1, 13)]


def test_monthly_sales_excludes_cancelled_and_returned():
    statuses = {s for (s,) in _raw("SELECT DISTINCT status FROM orders")}
    assert {"cancelled", "returned"} <= statuses
    total_orders = sum(r[1] for r in server.monthly_sales()["rows"])
    (completed,) = _raw("SELECT COUNT(*) FROM orders WHERE status = 'completed'")[0]
    assert total_orders == completed


def test_monthly_sales_year_without_orders_is_empty():
    r = server.monthly_sales(1999)
    assert r["rows"] == [] and r["row_count"] == 0


def _stock():
    stock: dict[str, int] = {}
    for title, change in _raw(
        "SELECT b.title, m.quantity_change FROM books b JOIN inventory_movements m ON m.book_id = b.book_id"
    ):
        stock[title] = stock.get(title, 0) + change
    return stock


def test_low_stock_default_threshold():
    r = server.low_stock()
    assert r["columns"] == ["title", "stock"]
    expected = sorted(([t, s] for t, s in _stock().items() if s <= 5), key=lambda x: (x[1], x[0]))
    assert r["rows"] == expected
    assert r["rows"][0] == ["The Hidden Atlas", 3] and r["row_count"] == 9


def test_low_stock_threshold_is_inclusive():
    assert [t for t, s in server.low_stock(3)["rows"]] == [
        "The Hidden Atlas", "The Long Mirror", "The Lost Letter", "The Salt River",
    ]
    assert server.low_stock(2)["rows"] == []


def test_low_stock_large_threshold_is_capped_at_default_rows():
    # Every book qualifies, but the tool returns the default 100 rows and says it was cut.
    r = server.low_stock(10**9)
    assert len(_stock()) > 100
    assert r["row_count"] == 100 and r["truncated"] is True
