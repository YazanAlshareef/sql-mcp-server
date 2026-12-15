"""MCP server exposing a read-only view of the bookstore database (stdio)."""
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP

import db
import queries
from sql_guard import RejectedQuery

log = logging.getLogger("sql-mcp-server")

mcp = FastMCP("bookstore-sql", log_level="WARNING")


def _safe(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Turn expected failures into a clean error message for the client."""
    try:
        return fn(*args, **kwargs)
    except (RejectedQuery, ValueError, TimeoutError) as e:
        raise ValueError(str(e)) from None
    except sqlite3.Error as e:
        # Bad SQL, unknown table, or an action the authorizer denied.
        raise ValueError(f"SQL error: {e}") from None
    except Exception:
        # Anything unexpected (missing database file, disk error): log the detail
        # on stderr, tell the client only that it failed, so paths do not leak.
        log.exception("unexpected error in tool call")
        raise ValueError("internal error; see the server log") from None


@mcp.tool()
def list_tables() -> list[str]:
    """List the tables in the bookstore database."""
    return _safe(db.list_tables)


@mcp.tool()
def describe_table(table: str) -> dict:
    """Show columns, foreign keys and row count for one table."""
    return _safe(db.describe_table, table)


@mcp.tool()
def run_select(sql: str, limit: int = db.DEFAULT_ROWS) -> dict:
    """Run one read-only SELECT (or WITH ... SELECT). Anything else is rejected.
    Returns at most `limit` rows (max 500). Stops after 5 seconds."""
    return _safe(db.run_select, sql, limit=limit)


@mcp.tool()
def monthly_sales(year: int | None = None) -> dict:
    """Revenue and order count per month for completed orders. Optional year filter."""
    y = None if year is None else str(year)
    return _safe(db.run_select, queries.MONTHLY_SALES, (y, y), limit=db.MAX_ROWS)


@mcp.tool()
def top_books(limit: int = 10) -> dict:
    """Best-selling books by revenue (completed orders only)."""
    return _safe(db.run_select, queries.TOP_BOOKS, limit=limit)


@mcp.tool()
def low_stock(threshold: int = 5) -> dict:
    """Books whose stock on hand (sum of inventory movements) is at or below the threshold."""
    return _safe(db.run_select, queries.LOW_STOCK, (threshold,))


@mcp.tool()
def top_customers(limit: int = 10) -> dict:
    """Customers who spent the most on completed orders."""
    return _safe(db.run_select, queries.TOP_CUSTOMERS, limit=limit)


@mcp.resource("schema://bookstore")
def schema() -> str:
    """The CREATE statements of every table, as stored in the database."""
    r = db.run_select("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type DESC, name", limit=db.MAX_ROWS)
    return ";\n\n".join(row[0] for row in r["rows"]) + ";"


@mcp.prompt(title="Analyze sales by month")
def analyze_sales_by_month(year: str = "") -> str:
    """Ask the model to analyze monthly sales using this server's tools."""
    scope = f" for {year}" if year else ""
    return (
        f"Analyze sales by month{scope}. First call the monthly_sales tool"
        f"{' with year=' + year if year else ''}. Then report: the best and worst month, "
        "the month-to-month trend, and any month that looks unusual. "
        "If you need detail, use run_select. Say which numbers come from the tool "
        "and do not guess values you did not retrieve. Revenue counts completed orders only."
    )


if __name__ == "__main__":
    mcp.run()
