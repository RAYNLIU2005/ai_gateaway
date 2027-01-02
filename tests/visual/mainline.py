#!/usr/bin/env python3
"""Capture the unmodified mainline with an isolated admin identity and empty API responses."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=False)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    page.route(
        "**/api/admin/**",
        lambda r: r.fulfill(
            json={
                "id": "owner",
                "username": "owner",
                "role": "owner",
                "csrf_token": "isolated",
            }
            if r.request.url.endswith("/auth/me")
            else {"items": [], "total": 0, "limit": 25, "offset": 0}
        ),
    )
    for path in (
        "dashboard",
        "sql-requests",
        "sql-analytics",
        "feishu-subjects",
        "objects",
        "permissions",
        "approvals",
        "gateway-apps",
        "sql-test",
        "audit-events",
        "permission-history",
        "administrators",
        "catalog-settings",
        "app-categories",
    ):
        page.goto(
            "http://127.0.0.1:4174/" + ("" if path == "dashboard" else path),
            wait_until="networkidle",
        )
        page.screenshot(path=out / (path + ".png"), full_page=True)
    browser.close()
