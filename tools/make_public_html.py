# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""make_public_html.py : converts docs/public/callsign-encoding.md into one self-contained HTML page for the website.
usage: python3 tools/make_public_html.py [out.html]      (needs the Python package `markdown`: pip install markdown)"""
import sys, pathlib
import markdown
ROOT = pathlib.Path(__file__).resolve().parents[1]
md = (ROOT / "docs" / "public" / "callsign-encoding.md").read_text(encoding="utf-8")
body = markdown.markdown(md, extensions=["tables", "fenced_code"])
css = ("body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:50em;margin:2em auto;padding:0 1em;line-height:1.45;color:#222}"
       "table{border-collapse:collapse;margin:1em 0}th,td{border:1px solid #999;padding:.25em .6em;text-align:left;vertical-align:top}th{background:#eee}"
       "code,pre{font-family:ui-monospace,Consolas,monospace;font-size:.92em;background:#f4f4f4}pre{padding:.6em;overflow-x:auto}code{padding:0 .2em}h1{font-size:1.5em}h2{font-size:1.2em;margin-top:1.6em}")
html = ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Station identification in the OE3TEC packet modem (frame v1)</title><style>" + css + "</style></head><body>\n" + body + "\n</body></html>\n")
out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "public" / "callsign-encoding.html"
out.write_text(html, encoding="utf-8"); print("written", out)
