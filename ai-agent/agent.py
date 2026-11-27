"""Standalone Feishu private-chat smoke test for ai-chat-gateway."""

import json
import logging
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.client import HTTPException
from queue import Full, Queue
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    P2ImMessageReceiveV1,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
)

DEFAULT_SQL = (
    "SELECT table_schema, table_name FROM information_schema.tables "
    "ORDER BY table_schema, table_name LIMIT 5"
)
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
KNOWN_ERRORS = frozenset(
    {
        "audit_unavailable",
        "data_source_not_allowed",
        "execution_busy",
        "execution_outcome_pending",
        "execution_timed_out",
        "execution_unavailable",
        "execution_version_unsupported",
        "invalid_execution_token",
        "object_not_granted",
        "query_failed",
        "source_scope_mismatch",
        "unsupported_sql",
    }
)
UNKNOWN_OUTCOME = "网关结果未知，请查看网关运行记录；未自动重试。"
MAX_RESPONSE_BYTES = 12 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    app_id: str
    app_secret: str = field(repr=False)
    tenant_key: str
    allowed_open_ids: frozenset[str]
    gateway_url: str
    execution_token: str = field(repr=False)
    data_source_id: str
    sql: str = field(repr=False)


def is_identifier(value: object) -> bool:
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def load_settings(env: Mapping[str, str]) -> Settings:
    def required(name: str) -> str:
        value = env.get(name, "").strip()
        if not value:
            raise ValueError(f"缺少 {name}")
        return value

    def identifier(name: str) -> str:
        value = required(name)
        if not is_identifier(value):
            raise ValueError(f"{name} 格式无效")
        return value

    url = required("GATEWAY_BASE_URL")
    bad_url = "GATEWAY_BASE_URL 必须是 HTTPS origin，或本机回环 HTTP origin"
    try:
        origin = urlsplit(url)
        port = origin.port
    except ValueError:
        raise ValueError(bad_url) from None
    if (
        not origin.hostname
        or origin.username is not None
        or origin.password is not None
        or origin.path not in ("", "/")
        or "?" in url
        or "#" in url
        or port == 0
        or any(ord(char) <= 32 or ord(char) == 127 for char in url)
        or "\\" in url
        or (
            origin.scheme != "https"
            and not (
                origin.scheme == "http" and origin.hostname in ("127.0.0.1", "::1")
            )
        )
    ):
        raise ValueError(bad_url)

    users = frozenset(
        part.strip() for part in required("FEISHU_ALLOWED_OPEN_IDS").split(",")
    )
    if any(not user.startswith("ou_") or not is_identifier(user) for user in users):
        raise ValueError("FEISHU_ALLOWED_OPEN_IDS 必须是逗号分隔的飞书 open_id")
    token = required("GATEWAY_EXECUTION_TOKEN")
    if any(not 33 <= ord(char) <= 126 for char in token):
        raise ValueError("GATEWAY_EXECUTION_TOKEN 格式无效")
    sql = env.get("GATEWAY_SMOKE_SQL", "").strip() or DEFAULT_SQL
    if len(sql) > 16384 or "\x00" in sql:
        raise ValueError("GATEWAY_SMOKE_SQL 格式无效")
    return Settings(
        identifier("FEISHU_APP_ID"),
        required("FEISHU_APP_SECRET"),
        identifier("FEISHU_TENANT_KEY"),
        users,
        url.rstrip("/"),
        token,
        identifier("GATEWAY_DATA_SOURCE_ID"),
        sql,
    )


def get_context(
    event: P2ImMessageReceiveV1, settings: Settings
) -> dict[str, str] | None:
    header = event.header
    if (
        not header
        or header.app_id != settings.app_id
        or header.tenant_key != settings.tenant_key
    ):
        return None
    data = event.event
    if not data or not data.sender or not data.message:
        return None
    sender, message = data.sender, data.message
    if (
        sender.sender_type != "user"
        or not sender.sender_id
        or sender.tenant_key not in (None, "", header.tenant_key)
        or not is_identifier(sender.sender_id.open_id)
        or sender.sender_id.open_id not in settings.allowed_open_ids
        or message.chat_type != "p2p"
        or message.message_type != "text"
        or not is_identifier(message.chat_id)
        or not is_identifier(message.message_id)
        or not isinstance(message.content, str)
        or len(message.content) > 256
    ):
        return None
    try:
        content = json.loads(message.content)
    except ValueError:
        return None
    if not isinstance(content, dict) or content.keys() != {"text"}:
        return None
    text = content["text"]
    if not isinstance(text, str) or text.strip() != "/sql smoke":
        return None
    return {
        "app_id": header.app_id,
        "tenant_key": header.tenant_key,
        "chat_type": message.chat_type,
        "sender_open_id": sender.sender_id.open_id,
        "chat_id": message.chat_id,
        "message_id": message.message_id,
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def response_dict(response) -> dict:
    try:
        body = response.read(MAX_RESPONSE_BYTES + 1)
        value = json.loads(body) if len(body) <= MAX_RESPONSE_BYTES else None
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def request_id_suffix(result: dict) -> str:
    request_id = result.get("request_id")
    if isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id):
        return f"\nrequest_id: {request_id}"
    return ""


class Gateway:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def execute(self, context: dict[str, str]) -> str:
        request = Request(
            f"{self.settings.gateway_url}/api/sql-executions",
            data=json.dumps(
                {
                    "data_source_id": self.settings.data_source_id,
                    "sql": self.settings.sql,
                    "parameters": [],
                    "feishu_context": context,
                }
            ).encode(),
            headers={
                "Authorization": f"Bearer {self.settings.execution_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            try:
                with self.opener.open(request, timeout=40) as response:
                    result = response_dict(response)
            except HTTPError as response:
                with response:
                    if 300 <= response.code < 400:
                        return f"网关返回 HTTP {response.code}，未跟随重定向。"
                    error = response_dict(response).get("error")
                    if not isinstance(error, dict):
                        error = {}
                    code = error.get("code")
                    detail = (
                        f" ({code})"
                        if isinstance(code, str) and code in KNOWN_ERRORS
                        else ""
                    )
                    return f"网关返回 HTTP {response.code}{detail}。{request_id_suffix(error)}"
        except (OSError, HTTPException):
            return UNKNOWN_OUTCOME
        count, truncated = result.get("row_count"), result.get("truncated")
        suffix = request_id_suffix(result)
        if (
            type(count) is not int
            or not 0 <= count <= 2**31 - 1
            or type(truncated) is not bool
            or not suffix
        ):
            return UNKNOWN_OUTCOME
        return f"执行成功：{count} 行{'（已截断）' if truncated else ''}。{suffix}"


class Agent:
    def __init__(
        self,
        settings: Settings,
        execute: Callable[[dict[str, str]], str],
        reply: Callable[[str, str], None],
    ):
        self.settings = settings
        self.execute = execute
        self.reply = reply
        self.pending: Queue[dict[str, str]] = Queue(maxsize=16)
        self.seen: OrderedDict[str, float] = OrderedDict()
        self.lock = threading.Lock()

    def accept(self, event: P2ImMessageReceiveV1) -> bool:
        context = get_context(event, self.settings)
        if context is None:
            return False
        message_id = context["message_id"]
        with self.lock:
            now = time.monotonic()
            while self.seen and next(iter(self.seen.values())) <= now:
                self.seen.popitem(last=False)
            if message_id in self.seen or len(self.seen) >= 4096:
                return False
            try:
                self.pending.put_nowait(context)
            except Full:
                return False
            self.seen[message_id] = now + 3600
        return True

    def process_one(self) -> None:
        context = self.pending.get()
        try:
            try:
                status = self.execute(context)
            except Exception:
                status = UNKNOWN_OUTCOME
            try:
                self.reply(context["message_id"], status)
            except Exception:
                print("飞书回复失败；未自动重试。", file=sys.stderr)
        finally:
            self.pending.task_done()

    def run_worker(self) -> None:
        while True:
            self.process_one()


def build_reply(message_id: str, text: str) -> ReplyMessageRequest:
    body = (
        ReplyMessageRequestBody.builder()
        .msg_type("text")
        .content(json.dumps({"text": text}, ensure_ascii=False))
        .build()
    )
    return (
        ReplyMessageRequest.builder().message_id(message_id).request_body(body).build()
    )


def main() -> int:
    # SDK traces may include connection URLs, payloads or exception messages.
    logging.disable(logging.CRITICAL)
    try:
        settings = load_settings(os.environ)
    except ValueError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    try:
        client = (
            lark.Client.builder()
            .app_id(settings.app_id)
            .app_secret(settings.app_secret)
            .domain(lark.FEISHU_DOMAIN)
            .timeout(10)
            .build()
        )

        def reply(message_id: str, text: str) -> None:
            if not client.im.v1.message.reply(build_reply(message_id, text)).success():
                raise RuntimeError("reply failed")

        agent = Agent(settings, Gateway(settings).execute, reply)

        def on_message(event: P2ImMessageReceiveV1) -> None:
            agent.accept(event)

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(on_message)
            .build()
        )
        ws = lark.ws.Client(
            settings.app_id,
            settings.app_secret,
            event_handler=handler,
            domain=lark.FEISHU_DOMAIN,
        )
        threading.Thread(target=agent.run_worker, daemon=True).start()
        print("正在连接飞书长连接；请在允许的私聊中发送 /sql smoke。", flush=True)
        ws.start()
    except KeyboardInterrupt:
        return 0
    except Exception:
        print(
            "飞书 Agent 启动或连接失败；请检查凭证、长连接配置和网络。", file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
