"""Exercise the deployed entry, including employee scoping. Use the packaged API input only."""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from adapter import NOW, entries, navigation, workspace
from playwright.sync_api import expect, sync_playwright

base, bundle, destination = sys.argv[1:]
assert urlsplit(base).hostname in {"127.0.0.1", "localhost"}
fixture = json.loads((Path(bundle) / "fixture.json").read_text())
out = Path(destination)
out.mkdir(parents=True, exist_ok=False)
report = []


def verify(b, width, mine):
    page = b.new_page(
        viewport={"width": width, "height": 1000},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
    )
    page.clock.set_fixed_time(NOW)
    page.set_default_timeout(18000)
    failed = []
    page.on("pageerror", lambda e: failed.append(str(e)))
    payload = workspace(fixture, "D01" if mine else "A01", mine)
    payload["service"]["address"] = None
    payload["service"]["enabled"] = False
    calls, logs = entries(fixture, mine)
    directory = {} if mine else navigation(fixture, payload, logs)
    paths = []
    state = {"attempts": 0}

    def dispatch(route):
        req = route.request
        path = urlsplit(req.url).path.removeprefix("/api/")
        paths.append(path)
        if path in ("admin/auth/me", "me"):
            return route.fulfill(
                json={
                    "id": "EMP-001",
                    "role": "owner" if not mine else "employee",
                    "username": "console",
                    "name": fixture["users"][0][0],
                    "csrf_token": "isolated",
                }
            )
        if path in ("admin/enterprise/overview", "me/workspace"):
            return route.fulfill(json=payload)
        if path == "admin/enterprise/navigation":
            return route.fulfill(json=directory)
        if path == "me/applications" and req.method == "POST":
            assert req.headers.get("x-csrf-token") == "isolated"
            assert "employee" not in req.post_data_json
            assert req.post_data_json["reason"] == "contract test"
            state["attempts"] += 1
            return route.fulfill(
                status=409,
                json={"error": {"message": "Conflict", "request_id": "REQ-1"}},
            )
        assert path in (
            "admin/mcp-calls",
            "admin/enterprise/requests",
            "me/sql-requests",
        ), path
        items = logs[:60] if path.endswith("/requests") else calls
        return route.fulfill(
            json={"items": items, "total": len(items), "offset": 0, "limit": 100}
        )

    page.route("**/api/**", dispatch)
    address = "/me" if mine else "/enterprise/"
    page.goto(base + address)
    expect(page.locator("#page")).not_to_contain_text("正在加载记录…", timeout=45000)
    try:
        expect(page.locator("#page .card").first).to_be_visible(timeout=16000)
    except AssertionError:
        print(width, mine, paths[-3:], failed, page.locator("body").inner_text()[-155:])
        raise
    assert "模拟数据" not in page.locator("body").inner_text()
    assert "切换角色" not in page.locator("body").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    label = ("employee" if mine else "admin") + "-" + str(width)
    page.screenshot(path=out / (label + ".png"), full_page=True)

    def menu(text):
        if width <= 850:
            page.locator("header .mobile").click()
        page.locator("aside").get_by_role("button", name=text, exact=True).click()
        expect(page.locator("#page h1")).to_have_text(text)
        assert page.evaluate("document.documentElement.scrollWidth") <= width

    if mine:
        menu("目录与权限")
        key = fixture["objs"][3]["n"]
        button = (
            page.locator("tr")
            .filter(has_text=key)
            .get_by_role("button", name="申请权限")
        )
        button.click()
        page.keyboard.press("Escape")
        expect(button).to_be_focused()
        button.click()
        page.locator("#reason").fill("contract test")
        page.locator("dialog").get_by_role("button", name="提交 OA 申请").click()
        expect(page.locator("dialog")).to_contain_text("记录已更新")
        expect(page.locator("#reason")).to_have_value("contract test")
        assert state["attempts"] == 1
        page.keyboard.press("Escape")
        page.go_back()
        expect(page.locator("#page h1")).to_have_text("我的工作台")
        assert not any(x.startswith("admin/") for x in paths)
        menu("MCP 接入")
        expect(page.locator("body")).not_to_contain_text("模拟 LDAP 登录")
        page.screenshot(
            path=out / ("connection-" + str(width) + ".png"), full_page=True
        )
    else:
        menu("企业用户")
        page.locator("#page").get_by_role(
            "button", name=fixture["users"][0][0], exact=True
        ).click()
        page.get_by_role("button", name="＋ 直接授权", exact=True).click()
        expect(page.locator("dialog input")).to_be_visible()
        page.keyboard.press("Escape")
        page.go_back()
        expect(page.locator("#page h1")).to_have_text("企业用户")
        menu("MCP 服务")
        expect(page.locator("body")).not_to_contain_text("example.com")
        assert not any(x.startswith("me/") for x in paths)
    assert not failed, failed
    report.append(
        {"viewport": width, "identity": label, "api": paths, "errors": failed}
    )
    (out / "checks.json").write_text(json.dumps(report, indent=2))
    print(label, "passed", flush=True)
    page.close()


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for width in (850, 390, 1440, 1100):
        for mine in (True, False):
            verify(b, width, mine)
    b.close()
