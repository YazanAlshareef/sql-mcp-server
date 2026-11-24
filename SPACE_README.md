---
title: Bookstore SQL playground
emoji: 📚
colorFrom: blue
colorTo: indigo
sdk: gradio
sdk_version: 6.32.0
python_version: "3.12"
app_file: app.py
pinned: false
license: mit
---

Read-only SQL playground over a fake bookstore SQLite database. Every query runs through the same SQL guard, read-only connection, row limit and timeout as the MCP server in this repo.
