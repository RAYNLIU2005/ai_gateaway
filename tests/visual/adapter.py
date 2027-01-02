"""Application-level API fixtures. No DOM, stylesheet, prototype or screenshot injection."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID

from playwright.sync_api import expect

TZ = timezone(timedelta(hours=8))
NOW = datetime(2027, 1, 2, 10, 43, tzinfo=TZ)
MENU = {
    0: "运行概览",
    1: "SQL 执行记录",
    2: "SQL 统计分析",
    3: "群与个人",
    4: "数据对象",
    5: "权限管理",
    6: "审批中心",
    7: "应用连接",
    8: "SQL 联调验证",
    9: "操作审计",
    10: "权限变更",
    11: "管理员",
    12: "全局设置",
    13: "应用分类",
    14: "企业用户",
    15: "MCP 服务",
    16: "MCP 调用审计",
    17: "企业审批",
    18: "我的工作台",
    19: "MCP 接入",
    20: "目录与权限",
    21: "我的申请",
    22: "我的查询",
    23: "授权设备",
}
ADMIN = [
    0,
    1,
    2,
    1,
    1,
    14,
    14,
    14,
    14,
    14,
    15,
    15,
    17,
    17,
    16,
    16,
    16,
    16,
    9,
    10,
    5,
    6,
    16,
    15,
]
SELF = [18, 19, 19, 20, 20, 20, 21, 21, 22, 22, 23, 23, 18, 22, 19]
LEGACY = [3, 4, 7, 8, 11, 12, 13]
SCREENS = {
    **{f"A{i + 1:02}": n for i, n in enumerate(ADMIN)},
    **{f"D{i + 1:02}": n for i, n in enumerate(SELF)},
    **{f"R{i + 1:02}": n for i, n in enumerate(LEGACY)},
    "S01": 16,
    "S02": 16,
    "S03": 16,
    "S04": -1,
}


def uid(i):
    return str(UUID(int=i + 1))


def workspace(f, screen, mine):
    members = []
    grants = []
    for i, (name, account, dept, enabled, allowed) in enumerate(f["users"]):
        if mine and i:
            continue
        members.append(
            {
                "id": "EMP-00" + str(i + 1),
                "display_name": name,
                "account": account,
                "department": dept,
                "enabled": enabled and screen != "D13",
                "directory_active": True,
                "version": 1,
                "mapped": True,
            }
        )
        for j in allowed:
            s, t = f["objs"][j]["n"].split(".")
            grants.append(
                {
                    "id": "G-" + str(310 + i),
                    "generation": uid(j),
                    "employee": members[-1]["id"],
                    "schema": s,
                    "object_name": t,
                    "kind": "table",
                }
            )
    objects = []
    for i, obj in enumerate(f["objs"]):
        if mine and i >= 6:
            continue
        s, t = obj["n"].split(".")
        objects.append(
            {
                "schema": s,
                "object_name": t,
                "discoverable": i < 6,
                "generation": uid(i) if obj["reg"] else None,
                "kind": "view" if i == 2 else "table",
            }
        )
    apps = []
    for i, r in enumerate(f["requests"]):
        if mine and r["u"] != 0:
            continue
        item = objects[r["o"]]
        apps.append(
            dict(
                **item,
                id="EA-" + str(110 + i),
                reason=r["why"],
                employee="EMP-00" + str(r["u"] + 1),
                oa_id="OA-" + str(i) if r["state"] else None,
                state=[
                    "queued",
                    "submitted",
                    "effective",
                    "rejected",
                    "withdrawn",
                    "approved_pending_grant",
                ][r["state"]],
                created_at=NOW.isoformat(),
            )
        )
    service = {
        "enabled": screen != "D15",
        "available_tools": f["tools"],
        "tools": f["tools"],
        "version": 1,
        "address": "https://mcp.example.com/mcp",
    }
    return {
        "users": members,
        "service": service,
        "objects": objects,
        "catalog": objects,
        "applications": apps,
        "grants": grants,
        "clients": f["clients"],
        "generated_at": NOW.isoformat(),
        "devices": [
            {
                "client": f["clients"][i],
                "id": uid(100 + i),
                "issued_at": NOW.isoformat(),
                "expires_at": (NOW + timedelta(days=2)).isoformat(),
            }
            for i, on in enumerate(f["devices"])
            if on
        ],
    }


def entries(f, mine):
    def base(x):
        i = x["i"]
        m = "tool" in x
        wall = NOW - timedelta(days=6 - x["d"])
        when = wall.strftime("%Y-%m-%dT") + x["t"] + "+08:00"
        return {
            "id": ("TC-" + str(5000 - i) if m else "GW-" + str(38620 - i)),
            "created_at": when,
            "client": f["clients"][x["c"]] if m else f["apps"][x["a"]]["n"],
            "channel": "mcp" if m else "feishu",
            "status": ["succeeded", "denied", "failed"][x["z"]],
            "elapsed_ms": x["ms"],
            "objects": [] if x["o"] == None else [f["objs"][x["o"]]["n"]],
            "row_count": x["rows"] if m else x["count"],
        }

    calls = []
    for x in f["calls"]:
        if mine and (x["u"] != 0 or x["tool"] == 0):
            continue
        i = x["i"]
        u = f["users"][x["u"]]
        calls.append(
            dict(
                **base(x),
                employee="EMP-00" + str(1 + x["u"]),
                tool=f["tools"][x["tool"]],
                query_id="MQ-" + str(9024 - i) if x["tool"] else None,
                instance="S-" + str(101 + x["u"] * 10 + x["c"]),
                actor_name=u[0],
                reason=None if x["z"] else "企业个人 · G-" + str(310 + x["u"]),
                error_code=["—", "OBJECT_DENIED", "TIMEOUT"][x["z"]],
            )
        )
    legacy = (
        [
            dict(
                **base(x),
                actor=f["subs"][x["s"]]["n"],
                sender=f["subs"][x["u"]]["n"],
                reason=["—", "对象未授权", "数据库超时", "SQL 策略拒绝", "令牌已失效"][
                    x["r"]
                ],
            )
            for x in f["logs"]
        ]
        if not mine
        else []
    )
    return calls, legacy


def prepare(page, url, row, fixture):
    key = row["screen"]
    index = SCREENS[key]
    role = row["role"]
    mine = key[0] == "D"
    page.set_default_timeout(20000)
    expect.set_options(timeout=20000)
    page.clock.set_fixed_time(NOW)
    payload = workspace(fixture, key, mine)
    calls, legacy = entries(fixture, mine)
    directory = navigation(fixture, payload, legacy) if not mine else {}
    from functools import lru_cache

    @lru_cache
    def result(path, offset, limit):
        records = legacy if path == "admin/enterprise/requests" else calls
        return json.dumps(
            {
                "items": records[offset : offset + limit],
                "total": len(records),
                "limit": limit,
                "offset": offset,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    responses = []

    def dispatch(route):
        req = route.request
        uri = urlsplit(req.url)
        path = uri.path.removeprefix("/api/")
        q = parse_qs(uri.query)
        responses.append(path)
        if path in ("admin/auth/me", "me"):
            if key == "S04":
                return route.fulfill(status=401, json={})
            return route.fulfill(
                json={
                    "id": "EMP-001" if mine else role,
                    "role": role,
                    "username": "林舟",
                    "name": fixture["users"][0][0],
                    "csrf_token": "isolated",
                }
            )
        if path == "admin/enterprise/navigation":
            return route.fulfill(json=directory)
        if path in ("admin/enterprise/overview", "me/workspace"):
            if key == "S01":
                return
            if key in ("S02", "S03"):
                return route.fulfill(
                    status=503 if key == "S02" else 403,
                    json={
                        "error": {
                            "message": "读取失败，请稍后重试。",
                            "request_id": "DEMO-01",
                        }
                    },
                )
            return route.fulfill(json=payload)
        if path in ("admin/enterprise/requests", "admin/mcp-calls", "me/sql-requests"):
            offset = int(q["offset"][0])
            limit = int(q["limit"][0])
            return route.fulfill(
                content_type="application/json", body=result(path, offset, limit)
            )
        if path.endswith("/original"):
            return route.fulfill(status=404, json={})
        return route.fulfill(
            status=404, json={"error": {"message": "Unknown contract"}}
        )

    page.route("**/api/**", dispatch)
    page.goto(
        url.rstrip("/")
        + "/visual/?"
        + urlencode(
            {
                "start": ("/me" if mine else "/") if index >= 0 else "/login",
                "role": {"employee": 4, "operator": 1, "auditor": 3}.get(role, 0),
                "personal": str(mine).lower(),
            }
        ),
        wait_until="domcontentloaded",
    )

    def click(text, root=None, number=0):
        where = root if root is not None else page.locator("#page")
        where.get_by_role("button", name=text, exact=True).nth(number).click()

    if key == "S04":
        expect(page.locator(".login h1")).to_be_visible()
        return
    side = page.locator("aside")
    expect(side).to_be_attached()
    if key == "A01":
        expect(page.locator(".metric")).to_have_count(4)
    if key not in ("S01", "S02", "S03"):
        expect(page.locator("#page")).not_to_contain_text("正在加载记录…")
    if index not in (0, 18) and key != "D13":
        if row["viewport"][0] <= 850:
            page.locator("header .mobile").click()
        click(MENU[7 if index == 13 else index], side)
        if index == 13:
            click("管理分类")
    if key.startswith("S"):
        expect(page.locator("#page .empty")).to_be_visible()
        return
    expect(page.locator("#page h1")).to_be_visible()
    expect(page.locator("#page")).not_to_contain_text("正在加载记录…")
    expect(page.locator("#page")).not_to_contain_text("读取失败")
    expect(page.locator("#page")).not_to_contain_text("请求编号 —")
    if key in ("A04", "A05"):
        click("企业 MCP" if key == "A04" else "飞书", page.locator(".pill").last)
    if key == "A05":
        expect(page.locator("#page table th")).to_have_count(9)
        expect(page.locator("#page tbody tr").first).to_contain_text(
            fixture["apps"][0]["n"]
        )
    if key in ("A07", "A08", "A09", "A10"):
        click(fixture["users"][0][0])
    if key == "A08":
        click("＋ 直接授权")
    if key == "A09":
        click("撤销")
    if key == "A10":
        click("停用用户")
    if key == "A12":
        click("停用", number=3)
    if key in ("A14", "D08"):
        click("查看进度")
    if key in ("A16", "A18"):
        click("TC-5000" if key == "A16" else "TC-4997")
    if key in ("A17", "A23", "D10"):
        click("MQ-9023" if key == "A23" else "MQ-9024")
    if key == "D03":
        click(fixture["clients"][1])
    if key == "D03":
        click("模拟 LDAP 登录")
    if key == "D15":
        click("重新授权")
    if key in ("D05", "D06"):
        click("申请权限", page.locator("tr").filter(has_text=fixture["objs"][3]["n"]))
        if key == "D06":
            submit = page.locator("dialog").get_by_role("button", name="提交 OA 申请")
            for _ in range(8):
                page.keyboard.press("Tab")
                if submit.evaluate("(el) => document.activeElement === el"):
                    break
            expect(submit).to_be_focused()
            page.keyboard.press("Enter")
            expect(page.locator("#err")).to_contain_text("请填写业务原因")
            for _ in range(3):
                page.keyboard.press("Shift+Tab")
    if key == "D12":
        click("撤销")
    if key == "D14":
        page.locator("#query").fill("ZZZ")
        page.locator("#query").press("Enter")
        page.locator("#page h1").click()
        expect(page.locator("#page .empty")).to_be_visible()
    if key in {
        "A08",
        "A09",
        "A10",
        "A12",
        "A14",
        "A16",
        "A17",
        "A18",
        "A23",
        "D03",
        "D05",
        "D06",
        "D08",
        "D10",
        "D12",
        "D15",
    }:
        expect(page.locator("dialog[open]")).to_be_visible()
        page.keyboard.press("Tab")
        page.keyboard.press("Shift+Tab")
        expect(page.locator("dialog button").first).to_be_focused()
    if key in ("A23", "D10"):
        assert page.locator("dialog pre").count() == 0
    if key == "D15":
        expect(page.locator("dialog")).to_contain_text("服务已停用")
    if key == "A24":
        assert page.locator("#page button.link").count() == 1
    assert urlsplit(page.url).path == urlsplit(row["route"]).path, (key, page.url)
    assert len(responses) > 1
    if row["viewport"][0] <= 850:
        expect(page.locator("aside")).not_to_be_visible()
    if key == "A01":
        expect(page.locator(".metric").first).to_contain_text("8,836")
        expect(page.locator(".metric").nth(1)).to_contain_text("94.85%")
    if key in ("A19", "A20", "A21", "A22") or key.startswith("R"):
        expect(page.locator("#page h1")).to_have_text(MENU[index])
        expect(page.locator("#page")).not_to_contain_text("管理数据暂不可用")

    page.mouse.move(0, 0)
    page.wait_for_timeout(260)  # Let the design's 150 ms transitions finish.
    if os.getenv("VISUAL_DOM"):
        Path(os.environ["VISUAL_DOM"], row["file"] + ".json").write_text(
            json.dumps(
                page.evaluate(
                    """() => [...document.querySelectorAll('aside *,header *,#page *,#modal[open] *')].filter(n=>n.offsetWidth&&n.offsetHeight&&n.children.length<1).map(n=>[n.tagName,n.innerText?.trim().slice(0,70),...['x','y','width','height'].map(k=>Math.round(n.getBoundingClientRect()[k]*10)/10)])"""
                ),
                ensure_ascii=False,
            )
        )


def navigation(f, data, logs):
    def subj(i):
        return f["subs"][i]["uid"]

    grants = [
        {
            "id": uid(i),
            "subject_id": subj(g["s"]),
            "schema": f["objs"][g["o"]]["n"].split(".")[0],
            "object_name": f["objs"][g["o"]]["n"].split(".")[1],
            "origin": g["src"],
            "revoked_at": None if g["on"] else NOW.isoformat(),
        }
        for i, g in enumerate(f["grants"])
    ]
    subjects = [
        {
            "id": x["uid"],
            "name": x["n"],
            "kind": "group" if x["g"] else "person",
            "objects": len(
                {
                    (p["schema"], p["object_name"])
                    for p in grants
                    if p["subject_id"] == x["uid"] and not p.get("revoked_at")
                }
            ),
        }
        for x in f["subs"]
    ]
    categories = [{"name": k} for k in ["未分类", "供应链", "营销", "通用"]]
    apps = [
        {
            "id": x["aid"],
            "name": x["n"],
            "category": categories[x["k"]]["name"],
            "enabled": x["on"],
            "capabilities": [
                n
                for j, n in enumerate(["发现对象", "只读 SQL", "读取元数据"])
                if x["caps"][j]
            ],
        }
        for x in f["apps"]
    ]
    admins = [
        {"username": name, "role": role, "enabled": True}
        for name, role in zip(
            ["rayn", "chenyu", "zhouqing", "audit"],
            ["owner", "operator", "approver", "auditor"],
        )
    ]
    audit = [
        {
            "id": uid(i),
            "created_at": NOW.strftime("%Y-%m-%dT") + x[0] + ":00+08:00",
            "actor": x[1],
            "action": x[2],
            "resource": x[3],
            "permission": x[4],
        }
        for i, x in enumerate(f["events"])
    ]
    approvals = [
        {
            "id": "OA-" + str(106 - i),
            "subject_id": subj(x["s"]),
            "objects": [data["objects"][x["o"]]],
            "status": ["pending", "syncing", "approved", "rejected", "local", "error"][
                x["status"]
            ],
            "source": x["start"],
        }
        for i, x in enumerate(f["orders"])
    ]
    return {
        "subjects": subjects,
        "apps": apps,
        "categories": categories,
        "admins": admins,
        "audit": audit,
        "permissions": grants,
        "approvals": approvals,
        "settings": {
            "excluded": "public\nstaging",
            "prefix": "dev_",
            "extra": '{\n  "display.timezone": "Asia/Shanghai"\n}',
        },
        "stamp": "01/02 10:30",
    }
