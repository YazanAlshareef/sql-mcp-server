"""Gradio playground for the read-only bookstore SQL server. Run: python app.py"""
import gradio as gr
import pandas as pd

import db
import playground


def run_sql(sql, limit):
    """SQL box -> (results table, status line)."""
    r = playground.run_query(sql, limit=int(limit))
    return pd.DataFrame(r["rows"], columns=r["columns"]), ("" if r["ok"] else "Error: ") + r["message"]


def fill_prebuilt(label):
    return playground.PREBUILT.get(label) or gr.skip()


def show_blocked(label):
    """Send one forbidden statement through the same path as the SQL box."""
    sql = playground.BLOCKED[label]
    r = playground.run_query(sql)
    return sql, ("Allowed (unexpected): " if r["ok"] else "Rejected: ") + r["message"]


with gr.Blocks(title="Bookstore SQL playground") as demo:
    gr.Markdown(
        "# Bookstore SQL playground\n"
        "Read-only SQLite over a fake bookstore. One SELECT (or WITH ... SELECT) per run, "
        f"at most {db.MAX_ROWS} rows, stopped after {db.TIMEOUT_SECONDS:g} seconds. "
        "Every query goes through the same `sql_guard` check and read-only connection as the MCP server."
    )
    with gr.Row():
        with gr.Column(scale=2):
            gr.Markdown("### Schema")
            gr.Dataframe(
                value=playground.schema_rows(), headers=playground.SCHEMA_HEADERS, interactive=False, max_height=500
            )
        with gr.Column(scale=3):
            gr.Markdown("### Run a SELECT")
            prebuilt = gr.Dropdown(choices=list(playground.PREBUILT), value=None, label="Business questions (fills the box)")
            sql_box = gr.Code(value="SELECT * FROM books LIMIT 5", language="sql", label="SQL", lines=8)
            limit = gr.Slider(1, db.MAX_ROWS, value=db.DEFAULT_ROWS, step=1, label="Row limit")
            run = gr.Button("Run", variant="primary")
            status = gr.Textbox(label="Status", interactive=False)
            results = gr.Dataframe(label="Results", interactive=False)

    gr.Markdown("### Blocked statements\nEach button sends a write or injection attempt through the same path. Nothing is executed.")
    with gr.Row():
        blocked_buttons = {label: gr.Button(label) for label in playground.BLOCKED}
    sent = gr.Textbox(label="Statement sent", interactive=False)
    reply = gr.Textbox(label="Guard response", interactive=False)

    gr.Markdown("### Use it from an MCP client\nPoint the client at `server.py` from a local clone. Use your own absolute path.")
    gr.Code(value=playground.MCP_CONFIG_DESKTOP, language="json", label="Claude Desktop (claude_desktop_config.json)", interactive=False)
    gr.Code(value=playground.MCP_CONFIG_CODE, language="shell", label="Claude Code", interactive=False)

    prebuilt.change(fill_prebuilt, prebuilt, sql_box)
    run.click(run_sql, [sql_box, limit], [results, status])
    for label, btn in blocked_buttons.items():
        btn.click(lambda label=label: show_blocked(label), None, [sent, reply])

if __name__ == "__main__":
    demo.launch()
