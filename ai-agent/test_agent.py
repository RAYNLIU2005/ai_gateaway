import json
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

from agent import Agent, Gateway, Settings, build_reply, load_settings


RID = "0123456789abcdef0123456789abcdef"
CONFIG = Settings(
    "cli_example",
    "unused",
    "tenant_example",
    frozenset({"ou_example"}),
    "http://127.0.0.1:8000",
    "test-only",
    "department",
    "SELECT test_col FROM test.example",
)


def event(
    *,
    app="cli_example",
    tenant="tenant_example",
    sender_tenant=None,
    user="ou_example",
    sender_type="user",
    chat_type="p2p",
    message_type="text",
    content='{"text":"/sql smoke"}',
    message_id="om_example",
):
    return P2ImMessageReceiveV1(
        {
            "header": {"app_id": app, "tenant_key": tenant},
            "event": {
                "sender": {
                    "sender_id": {"open_id": user},
                    "sender_type": sender_type,
                    "tenant_key": tenant if sender_tenant is None else sender_tenant,
                },
                "message": {
                    "chat_id": "oc_example",
                    "chat_type": chat_type,
                    "message_id": message_id,
                    "message_type": message_type,
                    "content": content,
                },
            },
        }
    )


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.execute = Mock(return_value="ok")
        self.reply = Mock()
        self.agent = Agent(CONFIG, self.execute, self.reply)

    def test_only_valid_private_command_queues_once_and_replies_to_source(self):
        for kwargs in (
            {"app": None},
            {"app": "cli_other"},
            {"tenant": "other"},
            {"sender_tenant": "other"},
            {"user": "ou_other"},
            {"sender_type": "app"},
            {"chat_type": "group"},
            {"message_type": "post"},
            {"message_id": None},
            {"content": "{"},
            {"content": '{"text":"/sql smoke SELECT x"}'},
            {"content": '{"text":"/sql smoke", "tenant_key":"forged"}'},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertFalse(self.agent.accept(event(**kwargs)))
        self.assertTrue(self.agent.accept(event()))
        self.assertFalse(self.agent.accept(event()))
        self.execute.assert_not_called()
        self.agent.process_one()
        self.execute.assert_called_once_with(
            {
                "app_id": "cli_example",
                "chat_type": "p2p",
                "sender_open_id": "ou_example",
                "chat_id": "oc_example",
                "message_id": "om_example",
            }
        )
        self.reply.assert_called_once_with("om_example", "ok")

    def test_reply_error_is_not_retried_and_does_not_reexecute(self):
        self.reply.side_effect = RuntimeError("do not print this")
        self.assertTrue(self.agent.accept(event()))
        with patch("builtins.print") as output:
            self.agent.process_one()
        self.assertFalse(self.agent.accept(event()))
        self.execute.assert_called_once()
        self.reply.assert_called_once()
        self.assertNotIn("do not print this", str(output.call_args_list))

    def test_reply_sdk_request(self):
        request = build_reply("om_example", "status only")
        self.assertEqual(request.message_id, "om_example")
        self.assertEqual(request.request_body.msg_type, "text")
        self.assertEqual(
            json.loads(request.request_body.content), {"text": "status only"}
        )

    def test_configuration_rejects_nonloopback_http_and_credentials_in_url(self):
        env = {
            "FEISHU_APP_ID": "cli_example",
            "FEISHU_APP_SECRET": "unused",
            "FEISHU_TENANT_KEY": "tenant_example",
            "FEISHU_ALLOWED_OPEN_IDS": "ou_example",
            "GATEWAY_EXECUTION_TOKEN": "unused",
            "GATEWAY_DATA_SOURCE_ID": "department",
        }
        for url in [
            "http://example.org",
            "https://user:pass@example.org",
            "https://example.org/?q=1",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                load_settings({**env, "GATEWAY_BASE_URL": url})
        self.assertEqual(
            load_settings(
                {**env, "GATEWAY_BASE_URL": "http://127.0.0.1:8000/"}
            ).gateway_url,
            "http://127.0.0.1:8000",
        )


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        outer = self

        class Server(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                outer.calls.append((self.path, self.headers["Authorization"], payload))
                self.send_response(outer.status)
                self.send_header("Location", "/not-the-gateway-route")
                self.end_headers()
                self.wfile.write(json.dumps(outer.response).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.gateway = Gateway(
            replace(CONFIG, gateway_url=f"http://127.0.0.1:{server.server_port}")
        )

    def test_posts_fixed_sql_and_only_returns_result_summary(self):
        self.status = 200
        self.response = {
            "request_id": RID,
            "row_count": 1,
            "rows": [["hidden"]],
            "truncated": True,
        }
        result = self.gateway.execute({"message_id": "om_example"})
        self.assertIn(RID, result)
        self.assertIn("1 行", result)
        self.assertIn("截断", result)
        self.assertNotIn("hidden", result)
        self.assertEqual(
            self.calls,
            [
                (
                    "/api/sql-executions",
                    "Bearer test-only",
                    {
                        "data_source_id": "department",
                        "sql": CONFIG.sql,
                        "parameters": [],
                        "feishu_context": {"message_id": "om_example"},
                    },
                )
            ],
        )

    def test_error_does_not_leak_message_or_retry(self):
        self.status = 403
        self.response = {
            "error": {
                "code": "object_not_granted",
                "request_id": RID,
                "message": "hidden",
            }
        }
        result = self.gateway.execute({})
        self.assertIn("object_not_granted", result)
        self.assertIn(RID, result)
        self.assertNotIn("hidden", result)
        self.assertEqual(len(self.calls), 1)

    def test_redirect_is_never_followed(self):
        self.status = 307
        self.response = {}
        self.assertIn("307", self.gateway.execute({}))
        self.assertEqual(len(self.calls), 1)

    def test_timeout_is_not_retried(self):
        with patch.object(
            self.gateway.opener, "open", side_effect=TimeoutError
        ) as transport:
            self.assertIn("未知", self.gateway.execute({}))
        transport.assert_called_once()
