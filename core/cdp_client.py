"""
CDP Client — подключение к CEF через Chrome DevTools Protocol.
Перехват токенов, cookies, localStorage, и сетевых запросов.
"""
from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

import websockets


@dataclass
class TokenData:
    """Собранные токены авторизации."""
    cookies: dict[str, str] = field(default_factory=dict)
    local_storage: dict[str, str] = field(default_factory=dict)
    session_storage: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    raw_cookie_string: str = ""

    @property
    def is_valid(self) -> bool:
        return bool(self.cookies or self.local_storage or self.headers)

    def get_auth_header(self) -> Optional[str]:
        """Ищет Authorization / Bearer токен."""
        for key in ("authorization", "Authorization", "token", "Token",
                    "x-token", "X-Token", "access_token"):
            if key in self.headers:
                return self.headers[key]
            if key in self.local_storage:
                return self.local_storage[key]
        return None

    def to_dict(self) -> dict:
        return {
            "cookies": self.cookies,
            "local_storage": self.local_storage,
            "session_storage": self.session_storage,
            "headers": self.headers,
            "raw_cookie_string": self.raw_cookie_string,
        }


@dataclass
class NetworkRequest:
    """Перехваченный сетевой запрос."""
    url: str
    method: str
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    response_status: int = 0
    response_body: str = ""


class CdpClient:
    """Клиент Chrome DevTools Protocol через WebSocket."""

    def __init__(self, ws_url: str):
        self.ws_url = ws_url
        self._ws = None
        self._msg_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._event_handlers: dict[str, list[Callable]] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._connected = False

        # Собранные данные
        self.tokens = TokenData()
        self.requests: list[NetworkRequest] = []
        self._capturing = False

    # ============================================================
    # CONNECTION
    # ============================================================
    async def connect(self):
        """Подключается к WebSocket CDP."""
        self._ws = await websockets.connect(
            self.ws_url,
            max_size=50 * 1024 * 1024,  # 50MB для больших ответов
            ping_interval=20,
            ping_timeout=60,
        )
        self._connected = True
        asyncio.ensure_future(self._recv_loop())

    async def disconnect(self):
        self._connected = False
        if self._ws:
            await self._ws.close()
            self._ws = None

    async def _recv_loop(self):
        """Читает сообщения из WebSocket."""
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                # Ответ на команду
                if "id" in msg:
                    mid = msg["id"]
                    if mid in self._pending:
                        self._pending[mid].set_result(msg)
                        del self._pending[mid]
                # Событие
                elif "method" in msg:
                    method = msg["method"]
                    params = msg.get("params", {})
                    if method in self._event_handlers:
                        for handler in self._event_handlers[method]:
                            try:
                                handler(params)
                            except Exception:
                                pass
        except websockets.exceptions.ConnectionClosed:
            self._connected = False
        except Exception:
            self._connected = False

    async def send(self, method: str, params: dict = None) -> dict:
        """Отправляет CDP-команду и ждёт ответ."""
        if not self._ws or not self._connected:
            return {"error": "not connected"}
        self._msg_id += 1
        mid = self._msg_id
        msg = {"id": mid, "method": method}
        if params:
            msg["params"] = params

        future = asyncio.get_event_loop().create_future()
        self._pending[mid] = future

        await self._ws.send(json.dumps(msg))

        try:
            result = await asyncio.wait_for(future, timeout=10.0)
            return result
        except asyncio.TimeoutError:
            self._pending.pop(mid, None)
            return {"error": "timeout"}

    def on_event(self, method: str, handler: Callable):
        """Подписка на CDP-событие."""
        if method not in self._event_handlers:
            self._event_handlers[method] = []
        self._event_handlers[method].append(handler)

    # ============================================================
    # TOKEN EXTRACTION
    # ============================================================
    async def extract_tokens(self) -> TokenData:
        """Извлекает все токены из текущей страницы."""
        # 1. Cookies
        await self._extract_cookies()
        # 2. localStorage
        await self._extract_local_storage()
        # 3. sessionStorage
        await self._extract_session_storage()
        return self.tokens

    async def _extract_cookies(self):
        """Получает cookies через CDP."""
        result = await self.send("Network.getCookies")
        cookies_list = result.get("result", {}).get("cookies", [])
        for c in cookies_list:
            name = c.get("name", "")
            value = c.get("value", "")
            if name and value:
                self.tokens.cookies[name] = value
        # Формируем raw cookie string
        self.tokens.raw_cookie_string = "; ".join(
            f"{k}={v}" for k, v in self.tokens.cookies.items()
        )

    async def _extract_local_storage(self):
        """Получает localStorage через JS eval."""
        js = """
        (function() {
            var data = {};
            for (var i = 0; i < localStorage.length; i++) {
                var key = localStorage.key(i);
                data[key] = localStorage.getItem(key);
            }
            return JSON.stringify(data);
        })()
        """
        result = await self.send("Runtime.evaluate", {
            "expression": js,
            "returnByValue": True,
        })
        try:
            value = result.get("result", {}).get("result", {}).get("value", "{}")
            self.tokens.local_storage = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            pass

    async def _extract_session_storage(self):
        """Получает sessionStorage через JS eval."""
        js = """
        (function() {
            var data = {};
            for (var i = 0; i < sessionStorage.length; i++) {
                var key = sessionStorage.key(i);
                data[key] = sessionStorage.getItem(key);
            }
            return JSON.stringify(data);
        })()
        """
        result = await self.send("Runtime.evaluate", {
            "expression": js,
            "returnByValue": True,
        })
        try:
            value = result.get("result", {}).get("result", {}).get("value", "{}")
            self.tokens.session_storage = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            pass

    # ============================================================
    # NETWORK CAPTURE (сниффер)
    # ============================================================
    async def start_network_capture(self):
        """Включает перехват сетевых запросов."""
        self._capturing = True
        self.requests.clear()

        # Подписываемся на события
        self.on_event("Network.requestWillBeSent", self._on_request)
        self.on_event("Network.responseReceived", self._on_response)

        await self.send("Network.enable")

    async def stop_network_capture(self):
        """Останавливает перехват."""
        self._capturing = False
        await self.send("Network.disable")

    def _on_request(self, params: dict):
        """Обработчик исходящего запроса."""
        if not self._capturing:
            return
        request = params.get("request", {})
        url = request.get("url", "")
        method = request.get("method", "GET")
        headers = request.get("headers", {})

        # Сохраняем заголовки авторизации
        for key in ("Authorization", "authorization", "Cookie", "cookie",
                    "X-Token", "x-token", "Token", "token"):
            if key in headers:
                self.tokens.headers[key] = headers[key]

        self.requests.append(NetworkRequest(
            url=url, method=method, headers=headers,
        ))

    def _on_response(self, params: dict):
        """Обработчик ответа."""
        if not self._capturing:
            return
        response = params.get("response", {})
        url = response.get("url", "")
        status = response.get("status", 0)

        # Обновляем последний запрос с этим URL
        for req in reversed(self.requests):
            if req.url == url:
                req.response_status = status
                break

    async def get_response_body(self, request_id: str) -> str:
        """Получает тело ответа по requestId."""
        result = await self.send("Network.getResponseBody", {
            "requestId": request_id,
        })
        body = result.get("result", {}).get("body", "")
        return body

    # ============================================================
    # JS EXECUTION
    # ============================================================
    async def evaluate_js(self, expression: str) -> str:
        """Выполняет JS и возвращает результат как строку."""
        result = await self.send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
        })
        value = result.get("result", {}).get("result", {}).get("value", "")
        return str(value) if value else ""

    # ============================================================
    # SYNC WRAPPER (для вызова из UI-потока)
    # ============================================================
    def run_in_thread(self):
        """Запускает event loop в отдельном потоке."""
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever,
                                        daemon=True)
        self._thread.start()

    def run_async(self, coro):
        """Запускает корутину в фоновом loop и возвращает Future."""
        if not self._loop:
            self.run_in_thread()
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def stop_thread(self):
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)
            if self._thread:
                self._thread.join(timeout=3)
