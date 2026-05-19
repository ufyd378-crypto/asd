"""
API Sniffer — перехватывает сетевые запросы CEF к бэкенду 5VITO.
Записывает URL, методы, заголовки, тела запросов/ответов.
Цель: определить структуру API маркетплейса.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from .cdp_client import CdpClient, NetworkRequest


SNIFF_LOG_PATH = "logs/api_sniff.json"


@dataclass
class ApiEndpoint:
    """Обнаруженный API-эндпоинт."""
    url: str
    method: str
    headers: dict[str, str] = field(default_factory=dict)
    request_body: str = ""
    response_status: int = 0
    response_body: str = ""
    timestamp: str = ""
    category: str = ""  # "items", "buy", "auth", "other"

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "method": self.method,
            "headers": self.headers,
            "request_body": self.request_body[:2000],
            "response_status": self.response_status,
            "response_body": self.response_body[:5000],
            "timestamp": self.timestamp,
            "category": self.category,
        }


class ApiSniffer:
    """Перехватывает и анализирует API-запросы 5VITO."""

    def __init__(self, cdp: CdpClient):
        self.cdp = cdp
        self.endpoints: list[ApiEndpoint] = []
        self._capturing = False
        self._request_map: dict[str, dict] = {}  # requestId → data

        # callbacks
        self.on_request: Callable[[ApiEndpoint], None] = lambda ep: None
        self.on_log: Callable[[str], None] = lambda msg: None

    async def start(self):
        """Начинает перехват."""
        self._capturing = True
        self.endpoints.clear()
        self._request_map.clear()

        # Подписываемся на CDP-события
        self.cdp.on_event("Network.requestWillBeSent", self._on_request_sent)
        self.cdp.on_event("Network.responseReceived", self._on_response)
        self.cdp.on_event("Network.loadingFinished", self._on_loading_finished)

        await self.cdp.send("Network.enable", {
            "maxTotalBufferSize": 50 * 1024 * 1024,
        })
        self.on_log("Сниффер запущен — открой 5VITO в игре")

    async def stop(self):
        """Останавливает перехват."""
        self._capturing = False
        await self.cdp.send("Network.disable")
        self._save_log()
        self.on_log(f"Сниффер остановлен. Перехвачено: {len(self.endpoints)} запросов")

    def _on_request_sent(self, params: dict):
        """Обработчик исходящего запроса."""
        if not self._capturing:
            return

        request_id = params.get("requestId", "")
        request = params.get("request", {})
        url = request.get("url", "")
        method = request.get("method", "GET")
        headers = request.get("headers", {})
        body = request.get("postData", "")

        # Фильтруем — нас интересуют только API-запросы, не статика
        if self._is_static(url):
            return

        self._request_map[request_id] = {
            "url": url,
            "method": method,
            "headers": headers,
            "body": body,
            "timestamp": datetime.now().strftime("%H:%M:%S.%f")[:-3],
        }

    def _on_response(self, params: dict):
        """Обработчик ответа."""
        if not self._capturing:
            return

        request_id = params.get("requestId", "")
        response = params.get("response", {})
        status = response.get("status", 0)

        if request_id in self._request_map:
            self._request_map[request_id]["status"] = status
            self._request_map[request_id]["response_headers"] = (
                response.get("headers", {}))

    def _on_loading_finished(self, params: dict):
        """Когда загрузка завершена — пытаемся получить тело ответа."""
        if not self._capturing:
            return

        request_id = params.get("requestId", "")
        if request_id not in self._request_map:
            return

        data = self._request_map.pop(request_id)

        # Получаем тело ответа асинхронно
        asyncio.ensure_future(self._fetch_body(request_id, data))

    async def _fetch_body(self, request_id: str, data: dict):
        """Получает тело ответа и сохраняет endpoint."""
        response_body = ""
        try:
            result = await self.cdp.send("Network.getResponseBody", {
                "requestId": request_id,
            })
            response_body = result.get("result", {}).get("body", "")
        except Exception:
            pass

        ep = ApiEndpoint(
            url=data["url"],
            method=data["method"],
            headers=data.get("headers", {}),
            request_body=data.get("body", ""),
            response_status=data.get("status", 0),
            response_body=response_body,
            timestamp=data.get("timestamp", ""),
            category=self._categorize(data["url"], data["method"]),
        )

        self.endpoints.append(ep)
        self.on_request(ep)

    def _categorize(self, url: str, method: str) -> str:
        """Определяет категорию запроса по URL."""
        url_lower = url.lower()
        if any(w in url_lower for w in ("item", "product", "lot", "goods",
                                         "catalog", "market")):
            return "items"
        if any(w in url_lower for w in ("buy", "purchase", "order", "cart")):
            return "buy"
        if any(w in url_lower for w in ("auth", "login", "token", "session")):
            return "auth"
        if any(w in url_lower for w in ("user", "profile", "account")):
            return "user"
        return "other"

    @staticmethod
    def _is_static(url: str) -> bool:
        """Фильтрует статические ресурсы."""
        static_ext = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
                      ".css", ".js", ".woff", ".woff2", ".ttf", ".eot",
                      ".map", ".webp")
        url_lower = url.lower().split("?")[0]
        if any(url_lower.endswith(ext) for ext in static_ext):
            return True
        # CDN / google / analytics
        skip_domains = ("google", "analytics", "facebook", "cdn.",
                        "fonts.", "cloudflare")
        if any(d in url_lower for d in skip_domains):
            return True
        return False

    def _save_log(self):
        """Сохраняет перехваченные запросы в JSON."""
        os.makedirs("logs", exist_ok=True)
        data = [ep.to_dict() for ep in self.endpoints]
        with open(SNIFF_LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_api_base_url(self) -> Optional[str]:
        """Пытается определить базовый URL API из перехваченных запросов."""
        from urllib.parse import urlparse
        urls = [ep.url for ep in self.endpoints
                if ep.category in ("items", "buy", "auth")]
        if not urls:
            urls = [ep.url for ep in self.endpoints]
        if not urls:
            return None

        # Считаем частоту доменов
        domains: dict[str, int] = {}
        for url in urls:
            parsed = urlparse(url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            domains[base] = domains.get(base, 0) + 1

        if domains:
            return max(domains, key=domains.get)
        return None
