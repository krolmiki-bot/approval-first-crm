#!/usr/bin/env python3
"""Render synthetic `make demo` excerpts with a temporary headless Chrome profile."""

import html
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CHROME = os.environ.get(
    "CHROME_BIN", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)

STYLE = """
* { box-sizing: border-box; }
body { margin: 0; padding: 32px; background: #0b1220; color: #e6edf5;
       font: 16px/1.5 monospace; }
main { padding: 24px; border: 1px solid #34445c; border-radius: 12px;
       background: #111c2d; }
h1 { margin: 0; font-size: 24px; }
p { margin: 6px 0 20px; color: #b9c8db; }
pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.command { color: #86efac; }
"""


def render(work, name, title, excerpt, height):
    if str(ROOT) in excerpt or str(Path.home()) in excerpt:
        raise ValueError("Unexpected local path in demo output")
    source = work / f"{name}.html"
    source.write_text(
        f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{title}</title>
<style>{STYLE}</style>
<main><h1>{title}</h1>
<p>Excerpt from the terminal demo · Synthetic data</p>
<pre><span class="command">$ make demo</span>

{html.escape(excerpt)}</pre></main></html>
""",
        encoding="utf-8",
    )
    output = ROOT / "docs" / "img" / f"{name}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--disable-component-update",
            "--host-resolver-rules=MAP * ~NOTFOUND", "--no-proxy-server",
            f"--user-data-dir={work / 'chrome-profile'}",
            f"--window-size=1000,{height}", f"--screenshot={output}",
            source.as_uri(),
        ],
        check=True,
    )


def main():
    demo = subprocess.run(
        ["make", "--no-print-directory", "demo"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    _, review = demo.split("--- SIMULATED decision: approve a correct entry ---", 1)
    review, _ = review.split("\n\n--- SIMULATED decision:", 1)
    _, history = demo.split("\naudit trail (", 1)
    heading, first_history, _ = history.split("\n  PRP-", 2)

    with tempfile.TemporaryDirectory(prefix="crm-screenshots-") as tmp:
        work = Path(tmp)
        render(work, "review", "Review a proposed update", review.strip(), 690)
        render(work, "audit", "Trace the approved update",
               f"audit trail ({heading}\n  PRP-{first_history}", 480)


if __name__ == "__main__":
    main()
