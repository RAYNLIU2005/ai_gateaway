#!/usr/bin/env python3
"""Optional local-only render of the handoff for diagnosing environment differences."""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

bundle = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=False)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(offline=True)
    page.goto((bundle / "Gallery.html").as_uri())
    assert page.locator("img").count() == 64
    page.goto((bundle / "Gateway-MCP.html").as_uri())
    for row in json.loads((bundle / "screens.json").read_text()):
        w, h = row["viewport"]
        page.set_viewport_size({"width": w, "height": h})
        page.evaluate(row["prototype_only"])
        page.evaluate("document.fonts.ready.then(()=>window.scrollTo(0,0))")
        page.screenshot(
            path=out / row["file"],
            full_page=row["full_page"],
            animations="disabled",
            caret="hide",
        )
    browser.close()
