"""
5VITO API Client — работает с бэкендом маркетплейса напрямую.
Использует токены, перехваченные через CDP.

ВАЖНО: структура API определяется динамически через сниффер.
Этот модуль предоставляет базовый HTTP-клиент с авторизацией.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Optional

import httpx

from .cdp_client import TokenData


TOKENS_PATH = "logs/tokens.json"
API_CONFIG_PATH = "logs/api_config.json"


@dataclass
class MarketItem:
    """Товар с маркетплейса."""
    id: str = ""
    name: str = ""
    price: int = 0
    size: str = ""
    color: str = ""
    category: str = ""
    image_url: str = ""
    seller: str = ""
    quantity: int = 1
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "price": self.price,
            "size": self.size,
            "color": self.color,
            "category": self.category,
            "image_url": self.image_url,
            "seller": self.seller,
            "quantity": self.quantity,
        }


@dataclass
class ApiConfig:
    """Конфигурация API (определяется через сниффер)."""
    base_url: str = ""
    items_endpoint: str = ""       # GET /items или подобное
    buy_endpoint: str = ""         # POST /buy
    categories_endpoint: str = ""  # GET /categories
    auth_header_name: str = "Cookie"  # какой заголовок используется
    auth_header_value: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "base_url": self.base_url,
            "items_endpoint": self.items_endpoint,
            "buy_endpoint": self.buy_endpoint,
            "categories_endpoint": self.categories_endpoint,
            "auth_header_name": self.auth_header_name,
            "auth_header_value": self.auth_header_value,
            "extra_headers": self.extra_headers,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ApiConfig":
        return cls(
            base_url=d.get("base_url", ""),
            items_endpoint=d.get("items_endpoint", ""),
            buy_endpoint=d.get("buy_endpoint", ""),
            categories_endpoint=d.get("categories_endpoint", ""),
            auth_header_name=d.get("auth_header_name", "Cookie"),
            auth_header_value=d.get("auth_header_value", ""),
            extra_headers=d.get("extra_headers", {}),
        )


class VitorApiClient:
    """HTTP-клиент для API 5VITO."""

    def __init__(self):
        self.tokens: Optional[TokenData] = None
        self.config = ApiConfig()
        self._client: Optional[httpx.AsyncClient] = None

    # ============================================================
    # SETUP
    # ============================================================
    def set_tokens(self, tokens: TokenData):
        """Устанавливает токены авторизации."""
        self.tokens = tokens
        self._save_tokens()
        self._rebuild_client()

    def set_config(self, config: ApiConfig):
        """Устанавливает конфигурацию API."""
        self.config = config
        self._save_config()
        self._rebuild_client()

    def load_saved(self) -> bool:
        """Загружает сохранённые токены и конфиг."""
        loaded = False
        if os.path.exists(TOKENS_PATH):
            try:
                with open(TOKENS_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.tokens = TokenData(
                    cookies=data.get("cookies", {}),
                    local_storage=data.get("local_storage", {}),
                    session_storage=data.get("session_storage", {}),
                    headers=data.get("headers", {}),
                    raw_cookie_string=data.get("raw_cookie_string", ""),
                )
                loaded = True
            except Exception:
                pass

        if os.path.exists(API_CONFIG_PATH):
            try:
                with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.config = ApiConfig.from_dict(data)
                loaded = True
            except Exception:
                pass

        if loaded:
            self._rebuild_client()
        return loaded

    def _rebuild_client(self):
        """Пересоздаёт HTTP-клиент с актуальными заголовками."""
        headers = {}

        # Авторизация
        if self.config.auth_header_value:
            headers[self.config.auth_header_name] = self.config.auth_header_value
        elif self.tokens:
            # Пробуем разные варианты
            auth = self.tokens.get_auth_header()
            if auth:
                headers["Authorization"] = auth
            elif self.tokens.raw_cookie_string:
                headers["Cookie"] = self.tokens.raw_cookie_string

        # Доп. заголовки
        headers.update(self.config.extra_headers)

        # User-Agent как у CEF
        headers.setdefault("User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36")

        self._client = httpx.AsyncClient(
            headers=headers,
            timeout=15.0,
            follow_redirects=True,
        )

    # ============================================================
    # API CALLS
    # ============================================================
    async def get_items(self, page: int = 1, category: str = "",
                        search: str = "") -> list[MarketItem]:
        """Получает список товаров."""
        if not self._client or not self.config.items_endpoint:
            return []

        url = self.config.base_url + self.config.items_endpoint
        params = {}
        if page > 1:
            params["page"] = page
        if category:
            params["category"] = category
        if search:
            params["search"] = search

        try:
            r = await self._client.get(url, params=params)
            if r.status_code != 200:
                return []
            data = r.json()
            return self._parse_items(data)
        except Exception:
            return []

    async def buy_item(self, item_id: str) -> dict:
        """Покупает товар по ID."""
        if not self._client or not self.config.buy_endpoint:
            return {"success": False, "error": "API не настроен"}

        url = self.config.base_url + self.config.buy_endpoint
        try:
            r = await self._client.post(url, json={"id": item_id})
            return {"success": r.status_code == 200, "data": r.json()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def check_connection(self) -> bool:
        """Проверяет что токены валидны."""
        if not self._client or not self.config.base_url:
            return False
        try:
            # Пробуем любой эндпоинт
            url = self.config.base_url
            if self.config.items_endpoint:
                url += self.config.items_endpoint
            r = await self._client.get(url)
            return r.status_code in (200, 201, 204)
        except Exception:
            return False

    # ============================================================
    # RAW REQUEST (для ручного тестирования)
    # ============================================================
    async def raw_get(self, url: str, params: dict = None) -> dict:
        """Сырой GET-запрос."""
        if not self._client:
            return {"error": "клиент не инициализирован"}
        try:
            r = await self._client.get(url, params=params)
            return {
                "status": r.status_code,
                "headers": dict(r.headers),
                "body": r.text[:10000],
            }
        except Exception as e:
            return {"error": str(e)}

    async def raw_post(self, url: str, body: dict = None) -> dict:
        """Сырой POST-запрос."""
        if not self._client:
            return {"error": "клиент не инициализирован"}
        try:
            r = await self._client.post(url, json=body)
            return {
                "status": r.status_code,
                "headers": dict(r.headers),
                "body": r.text[:10000],
            }
        except Exception as e:
            return {"error": str(e)}

    # ============================================================
    # PARSING (будет адаптирован под реальный формат API)
    # ============================================================
    def _parse_items(self, data) -> list[MarketItem]:
        """Парсит ответ API в список товаров.
        Формат определяется после сниффинга — пока универсальный.
        """
        items = []

        # Пробуем разные форматы
        item_list = []
        if isinstance(data, list):
            item_list = data
        elif isinstance(data, dict):
            # Ищем массив в ответе
            for key in ("items", "data", "products", "lots", "results",
                        "goods", "list"):
                if key in data and isinstance(data[key], list):
                    item_list = data[key]
                    break

        for raw in item_list:
            if not isinstance(raw, dict):
                continue
            item = MarketItem(
                id=str(raw.get("id", raw.get("_id", ""))),
                name=raw.get("name", raw.get("title", "")),
                price=self._parse_price(raw),
                size=raw.get("size", raw.get("sz", "")),
                color=raw.get("color", raw.get("colour", "")),
                category=raw.get("category", raw.get("cat", "")),
                image_url=raw.get("image", raw.get("img", raw.get("photo", ""))),
                seller=raw.get("seller", raw.get("owner", "")),
                quantity=raw.get("quantity", raw.get("qty", 1)),
                raw=raw,
            )
            if item.name or item.id:
                items.append(item)

        return items

    @staticmethod
    def _parse_price(raw: dict) -> int:
        """Извлекает цену из разных форматов."""
        for key in ("price", "cost", "amount", "buyPrice", "buy_price"):
            if key in raw:
                val = raw[key]
                if isinstance(val, (int, float)):
                    return int(val)
                if isinstance(val, str):
                    try:
                        return int(val.replace(" ", "").replace(",", ""))
                    except ValueError:
                        pass
        return 0

    # ============================================================
    # PERSISTENCE
    # ============================================================
    def _save_tokens(self):
        if not self.tokens:
            return
        os.makedirs("logs", exist_ok=True)
        with open(TOKENS_PATH, "w", encoding="utf-8") as f:
            json.dump(self.tokens.to_dict(), f, ensure_ascii=False, indent=2)

    def _save_config(self):
        os.makedirs("logs", exist_ok=True)
        with open(API_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(self.config.to_dict(), f, ensure_ascii=False, indent=2)
