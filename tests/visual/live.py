"""Playwright built entry to real FastAPI via in-process transport, with isolated directory claims."""

import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright
from test_integration import Environment, Pilot, create_app

pytest_plugins = ["test_integration"]


def test_workspace(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    out = Path(os.environ["BROWSER_REPORT"])
    out.mkdir(parents=True, exist_ok=False)
    assert os.environ.get("GATEWAY_TEST_MANAGEMENT_DSN")
    from gateway.enterprise import identity

    for key, value in {
        "ISSUER": "https://issuer.test",
        "ORIGIN": "https://gateway.test",
        "DIRECTORY": "ldap",
        "CLIENTS": "cli",
        "WEB_CLIENT": "workspace",
    }.items():
        monkeypatch.setenv("GATEWAY_ENTERPRISE_" + key, value)
    now = int(time.time())

    def directory(endpoint: str, fields: dict[str, str]) -> dict[str, Any]:
        token = fields["token"]
        user = token.split(".")[0]
        web = token.endswith(".web")
        return {
            "iss": "https://issuer.test",
            "directory": "ldap",
            "sub": user,
            "stable_id": user,
            "preferred_username": "employee",
            "name": "Employee",
            "active": True,
            "directory_active": True,
            "scope": "workspace" if web else "gateway.read",
            "aud": "https://gateway.test/me" if web else "https://gateway.test/mcp",
            "sid": token,
            "exp": now + 600,
            "iat": now,
            "auth_time": now,
            "client_id": "workspace" if web else "cli",
        }

    monkeypatch.setattr(identity, "remote", directory)
    app = create_app(env.settings)

    with (
        TestClient(
            app, base_url="http://127.0.0.1:8000", client=("127.0.0.97", 5000)
        ) as web,
        sync_playwright() as pw,
    ):
        b = pw.chromium.launch()
        results = []
        for account in ["employee", "owner"]:
            web.cookies.clear()
            if account == "employee":
                web.cookies.set(
                    identity.COOKIE,
                    env.settings.sql_original_cipher.encrypt(b"visual.web").decode(),
                )
            else:
                Pilot(web, env).login(env.owner_username, env.owner_password)
            page = b.new_page(
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                viewport={"width": 1440, "height": 1000},
            )
            errors = []
            page.on(
                "pageerror",
                lambda err, errors=errors: errors.append(type(err).__name__),
            )

            def forward(route, req, *, account=account):
                url = urlsplit(req.url)
                assert url.netloc == "127.0.0.1:4178"
                if not url.path.startswith("/api/"):
                    return route.continue_()
                assert req.method == "GET"
                if account == "employee":
                    assert not url.path.startswith("/api/admin/")
                response = web.get(
                    url.path + ("?" + url.query if url.query else ""),
                    follow_redirects=False,
                )
                results.append(
                    {
                        "identity": account,
                        "path": url.path,
                        "status": response.status_code,
                    }
                )
                (out / "api.json").write_text(json.dumps(results, indent=2))
                assert response.status_code == 200, (url.path, response.status_code)
                return route.fulfill(
                    content_type="application/json", body=response.content
                )

            page.route("**/*", forward)
            page.goto(
                "http://127.0.0.1:4178"
                + ("/me" if account == "employee" else "/enterprise/")
            )
            expect(page.locator("#page .card").first).to_be_visible(timeout=35000)
            assert not errors
            page.screenshot(path=out / (account + ".png"), full_page=True)
            buttons = page.locator("aside button").all()
            assert len(buttons) >= (6 if account == "employee" else 17)
            seen = 0
            for n, button in enumerate(buttons):
                if not button.is_visible() or button.count() == 0:
                    continue
                if n >= (6 if account == "employee" else 17):
                    break
                label = button.inner_text().strip()
                button.click()
                expect(page.locator("#page h1")).to_have_text(label)
                assert page.evaluate("document.documentElement.scrollWidth") <= 1440
                seen += 1
                print(account, n, page.url.split("4178")[-1], "ok", flush=True)
                page.screenshot(
                    path=out / (account + "-" + str(n) + ".png"), full_page=True
                )
                assert not errors
            assert seen == (6 if account == "employee" else 17)
            page.close()
        b.close()
        assert any(v["path"] == "/api/me" for v in results)
        assert any(v["path"].endswith("/navigation") for v in results)
