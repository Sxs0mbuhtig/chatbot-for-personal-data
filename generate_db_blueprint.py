import os
import sqlite3
from pathlib import Path

db_paths = [
    "chuon_nath_fts.db",
    "app/chuon_nath_fts.db",
    "lexicon.db",
    "km_lexicon.db",
    "corpus.db",
]

html_content = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>km_lexicon Database Ecosystem Blueprint</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 40px; background: #f4f6f9; color: #333; }
        h1, h2, h3 { color: #1a365d; }
        .db-card { background: #fff; padding: 25px; margin-bottom: 30px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.05); }
        .badge { display: inline-block; padding: 4px 8px; font-size: 12px; font-weight: bold; border-radius: 4px; background: #e2e8f0; color: #4a5568; }
        .ro { background: #fed7d7; color: #9b2c2c; }
        .rw { background: #c6f6d5; color: #22543d; }
        table { width: 100%; border-collapse: collapse; margin-top: 15px; margin-bottom: 20px; font-size: 13px; }
        th, td { border: 1px solid #cbd5e0; padding: 8px 12px; text-align: left; word-break: break-word; }
        th { background: #edf2f7; color: #2d3748; }
        tr:nth-child(even) { background: #f7fafc; }
        .table-container { overflow-x: auto; }
    </style>
</head>
<body>
    <h1>km_lexicon Database Ecosystem Blueprint</h1>
    <p>Comprehensive structural audit of table schemas, column headers, and top 5 sample rows across all SQLite databases.</p>
"""

for path_str in db_paths:
    p = Path(path_str)
    html_content += f'<div class="db-card"><h2>Database: <code>{p.name}</code></h2>'
    html_content += f"<p><strong>Relative Path:</strong> <code>{p}</code> | <strong>Absolute Path:</strong> <code>{p.resolve()}</code></p>"

    if not p.exists():
        html_content += '<p style="color: red;"><strong>Status:</strong> File not found on disk.</p></div>'
        continue

    is_writable = os.access(p, os.W_OK)
    status_badge = (
        '<span class="badge ro">Locked (Read-Only / RO)</span>'
        if not is_writable
        else '<span class="badge rw">Read-Write (RW)</span>'
    )
    size_mb = round(p.stat().st_size / (1024 * 1024), 2)
    html_content += f"<p><strong>Size:</strong> {size_mb} MB | <strong>File Permission Access:</strong> {status_badge}</p>"

    try:
        conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = cursor.fetchall()

        if not tables:
            html_content += "<p><em>No tables found in this database.</em></p>"

        for table in tables:
            t_name = table[0]
            html_content += f"<h3>Table: <code>{t_name}</code></h3>"

            # Columns metadata
            cursor.execute(f"PRAGMA table_info({t_name});")
            cols = cursor.fetchall()
            html_content += '<div class="table-container"><table><tr><th>CID</th><th>Column Name</th><th>Type</th><th>Not Null</th><th>PK</th></tr>'
            for c in cols:
                html_content += f"<tr><td>{c[0]}</td><td><strong>{c[1]}</strong></td><td>{c[2]}</td><td>{c[3]}</td><td>{c[5]}</td></tr>"
            html_content += "</table></div>"

            # Top 5 sample rows
            cursor.execute(f"SELECT * FROM {t_name} LIMIT 5;")
            rows = cursor.fetchall()
            col_names = [c[1] for c in cols]

            html_content += "<h4>Sample Records (Top 5 Elements):</h4>"
            if rows:
                html_content += '<div class="table-container"><table><tr>'
                for cn in col_names:
                    html_content += f"<th>{cn}</th>"
                html_content += "</tr>"
                for r in rows:
                    html_content += "<tr>"
                    for val in r:
                        val_str = (
                            str(val)
                            if val is not None
                            else '<span style="color:#a0aec0; font-style:italic;">NULL</span>'
                        )
                        if len(val_str) > 120:
                            val_str = val_str[:117] + "..."
                        html_content += f"<td>{val_str}</td>"
                    html_content += "</tr>"
                html_content += "</table></div>"
            else:
                html_content += "<p><em>Table contains 0 rows.</em></p>"

        conn.close()
    except (OSError, sqlite3.Error) as e:
        html_content += f'<p style="color: red;"><strong>Error inspecting database:</strong> {e}</p>'

    html_content += "</div>"

html_content += "</body></html>"

with open("database_blueprint.html", "w", encoding="utf-8") as f:
    f.write(html_content)

print("[SUCCESS] Generated database_blueprint.html successfully!")
