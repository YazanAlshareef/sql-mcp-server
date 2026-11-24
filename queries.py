"""SQL behind the named business tools. Shared by server.py and the web demo."""

# Line revenue in dollars. Each query below adds its own WHERE o.status = 'completed'.
REVENUE = "SUM(oi.quantity * oi.unit_price_cents) / 100.0"

# Params: (year, year). Pass None for all years.
MONTHLY_SALES = (
    "SELECT substr(o.ordered_on, 1, 7) AS month, COUNT(DISTINCT o.order_id) AS orders, "
    f"ROUND({REVENUE}, 2) AS revenue FROM orders o JOIN order_items oi ON oi.order_id = o.order_id "
    "WHERE o.status = 'completed' AND (? IS NULL OR substr(o.ordered_on, 1, 4) = ?) "
    "GROUP BY month ORDER BY month"
)

TOP_BOOKS = (
    f"SELECT b.title, a.name AS author, SUM(oi.quantity) AS units, ROUND({REVENUE}, 2) AS revenue "
    "FROM order_items oi JOIN orders o ON o.order_id = oi.order_id "
    "JOIN books b ON b.book_id = oi.book_id JOIN authors a ON a.author_id = b.author_id "
    "WHERE o.status = 'completed' GROUP BY b.book_id ORDER BY revenue DESC, b.title"
)

# Params: (threshold,)
LOW_STOCK = (
    "SELECT b.title, SUM(m.quantity_change) AS stock FROM books b "
    "JOIN inventory_movements m ON m.book_id = b.book_id "
    "GROUP BY b.book_id HAVING stock <= ? ORDER BY stock, b.title"
)

TOP_CUSTOMERS = (
    "SELECT c.first_name || ' ' || c.last_name AS customer, c.city, "
    f"COUNT(DISTINCT o.order_id) AS orders, ROUND({REVENUE}, 2) AS spent "
    "FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
    "JOIN order_items oi ON oi.order_id = o.order_id "
    "WHERE o.status = 'completed' GROUP BY c.customer_id ORDER BY spent DESC, customer"
)
