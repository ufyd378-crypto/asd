"""
BuyVito — Auto-Buyer для 5VITO через перехват CEF-токенов.
Главное окно приложения.
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import sys
import time
import threading
from datetime import datetime
from typing import Optional

import customtkinter as ctk
import keyboard

from core.cef_finder import (
    find_cef_processes, find_debug_port_by_scan,
    find_debug_port_wmic, check_debug_port,
    get_pages, find_5vito_page, find_rage_processes,
    CefTarget, CefPage,
)
from core.cdp_client import CdpClient, TokenData
from core.sniffer import ApiSniffer, ApiEndpoint
from core.api_client import VitorApiClient, ApiConfig, MarketItem
from core.memory_reader import (
    full_scan, find_network_service_pid, find_renderer_pids,
    MemoryScanResult,
)
from core.mem_market import (
    MarketScanner, MarketLot,
    read_marketplace_from_memory, parse_marketplace_response,
    find_renderer_pids as find_renderer_pids_market,
)
from core.image_cache import download_async, THUMB_SIZE

ctk.set_appearance_mode("dark")


# ============================================================
# COLORS & FONTS
# ============================================================
class C:
    bg          = "#0a0a0f"
    bg_panel    = "#0f0f18"
    bg_card     = "#141420"
    bg_hover    = "#1c1c2e"
    border      = "#1f1f35"
    border_hi   = "#2d2d4a"
    text        = "#e8e8f2"
    text_dim    = "#9898b0"
    text_mute   = "#5c5c78"
    text_faint  = "#3a3a52"
    accent      = "#ff6b2b"       # BuyVito orange
    accent_hi   = "#ff8f55"
    green       = "#10d27e"
    red         = "#ff2d55"
    cyan        = "#22d3ee"
    yellow      = "#fbbf24"
    purple      = "#a855f7"

F_TITLE    = ("Segoe UI Black", 16)
F_SUBTITLE = ("Segoe UI Semibold", 13)
F_BODY     = ("Segoe UI", 12)
F_BOLD     = ("Segoe UI Semibold", 12)
F_SMALL    = ("Segoe UI", 11)
F_TINY     = ("Segoe UI", 10)
F_MONO     = ("Cascadia Mono", 11)
F_BTN      = ("Segoe UI Semibold", 12)


# ============================================================
# APP
# ============================================================
class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("BuyVito")
        self.geometry("1100x720+150+100")
        self.configure(fg_color=C.bg)
        self.minsize(900, 600)

        self._ui_queue: queue.Queue = queue.Queue()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None

        # Core
        self.cdp: Optional[CdpClient] = None
        self.sniffer: Optional[ApiSniffer] = None
        self.api = VitorApiClient()
        self.api.load_saved()

        # State
        self._cef_port: Optional[int] = None
        self._connected = False
        self._tokens_ready = False
        self._sniffing = False

        self.pages: dict = {}
        self._build_ui()
        self._show_page("connect")

        # poll queue
        self.after(50, self._poll_queue)

        # async loop
        self._start_async_loop()

        # Hotkey F7 — скан маркетплейса из памяти (работает из игры)
        try:
            keyboard.on_press_key("f7",
                lambda _: self._ui_queue.put(("call", self._read_market_memory_instant)))
        except Exception:
            pass

        # Hotkey F8 — калибровка кнопки обновления (наведи мышь и нажми F8)
        try:
            keyboard.on_press_key("f8", lambda _: self._ui_queue.put(("call", self._calibrate_refresh_btn)))
        except Exception:
            pass

    # ============================================================
    # ASYNC LOOP
    # ============================================================
    def _start_async_loop(self):
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(
            target=self._loop.run_forever, daemon=True)
        self._loop_thread.start()

    def _run_async(self, coro):
        """Запускает корутину в фоновом loop."""
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    # ============================================================
    # UI QUEUE
    # ============================================================
    def _poll_queue(self):
        try:
            while True:
                msg = self._ui_queue.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self._append_log(msg[1], msg[2])
                elif kind == "status":
                    self._set_status(msg[1], msg[2])
                elif kind == "tokens_ready":
                    self._on_tokens_ready(msg[1])
                elif kind == "sniff_request":
                    self._on_sniff_request(msg[1])
                elif kind == "items":
                    self._on_items_loaded(msg[1])
                elif kind == "new_items":
                    self._on_new_items_incremental(msg[1])
                elif kind == "call":
                    msg[1]()
        except queue.Empty:
            pass
        except Exception as e:
            print("poll err:", e)
        self.after(50, self._poll_queue)

    def _q_log(self, msg: str, color: str = "text"):
        self._ui_queue.put(("log", msg, color))

    def _q_status(self, text: str, color: str = C.text_dim):
        self._ui_queue.put(("status", text, color))

    # ============================================================
    # BUILD UI
    # ============================================================
    def _build_ui(self):
        # titlebar
        tb = ctk.CTkFrame(self, fg_color=C.bg_panel, height=44, corner_radius=0)
        tb.pack(fill="x")
        tb.pack_propagate(False)

        # accent strip
        ctk.CTkFrame(tb, fg_color=C.accent, height=2, corner_radius=0
                     ).pack(side="bottom", fill="x")

        ctk.CTkLabel(tb, text="◆", font=("Segoe UI", 14),
                     text_color=C.accent, fg_color="transparent"
                     ).pack(side="left", padx=(16, 0))
        ctk.CTkLabel(tb, text="BuyVito", font=("Segoe UI Black", 15),
                     text_color=C.text, fg_color="transparent"
                     ).pack(side="left", padx=(10, 0))
        ctk.CTkLabel(tb, text="v1.0", font=("Segoe UI Light", 11),
                     text_color=C.text_mute, fg_color="transparent"
                     ).pack(side="left", padx=(8, 0))

        self.tb_status = ctk.CTkLabel(tb, text="", font=F_SMALL,
                                      text_color=C.text_mute,
                                      fg_color="transparent")
        self.tb_status.pack(side="right", padx=20)

        # body
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)

        # sidebar
        self.sidebar = ctk.CTkFrame(body, fg_color=C.bg_panel, width=190,
                                    corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        # content
        self.content = ctk.CTkFrame(body, fg_color=C.bg, corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)

        self._build_pages()

    def _build_sidebar(self):
        ctk.CTkFrame(self.sidebar, fg_color="transparent", height=12
                     ).pack(fill="x")

        self.nav_btns: dict[str, ctk.CTkLabel] = {}
        items = [
            ("connect",  "⚡  Подключение"),
            ("sniffer",  "📡  Сниффер"),
            ("market",   "🛒  Маркет"),
            ("settings", "⚙  Настройки"),
        ]
        for key, label in items:
            btn = ctk.CTkLabel(
                self.sidebar, text=label, font=F_BODY,
                text_color=C.text_mute, fg_color="transparent",
                anchor="w", height=40, cursor="hand2",
            )
            btn.pack(fill="x", padx=12, pady=1)
            btn.bind("<Button-1>", lambda _e, k=key: self._show_page(k))
            btn.bind("<Enter>", lambda _e, b=btn, k=key: (
                b.configure(text_color=C.text)
                if not self.nav_btns.get(k + "_active") else None))
            btn.bind("<Leave>", lambda _e, b=btn, k=key: (
                b.configure(text_color=C.text_mute)
                if not self.nav_btns.get(k + "_active") else None))
            self.nav_btns[key] = btn

    def _show_page(self, key):
        for k in list(self.nav_btns.keys()):
            if k.endswith("_active"):
                continue
            btn = self.nav_btns[k]
            if k == key:
                btn.configure(text_color=C.accent, fg_color=C.bg_card)
                self.nav_btns[k + "_active"] = True
            else:
                btn.configure(text_color=C.text_mute, fg_color="transparent")
                self.nav_btns[k + "_active"] = False
        for p in self.pages.values():
            p.pack_forget()
        if key in self.pages:
            self.pages[key].pack(fill="both", expand=True)

    def _build_pages(self):
        self.pages["connect"] = self._build_connect_page()
        self.pages["sniffer"] = self._build_sniffer_page()
        self.pages["market"] = self._build_market_page()
        self.pages["settings"] = self._build_settings_page()


    # ============================================================
    # PAGE: CONNECT
    # ============================================================
    def _build_connect_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")

        # header
        header = ctk.CTkFrame(page, fg_color=C.bg_panel, corner_radius=12,
                              height=70)
        header.pack(fill="x", padx=16, pady=(16, 10))
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="⚡  Подключение к CEF", font=F_TITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(side="left", padx=20, pady=12)

        self.conn_status_lbl = ctk.CTkLabel(
            header, text="● не подключено", font=F_SMALL,
            text_color=C.red, fg_color="transparent")
        self.conn_status_lbl.pack(side="right", padx=20)

        # body
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # LEFT — действия
        left = ctk.CTkFrame(body, fg_color=C.bg_panel, corner_radius=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        ctk.CTkLabel(left, text="Автоматический поиск", font=F_SUBTITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(16, 4))

        ctk.CTkLabel(left, text=(
            "Ищет CEF-процессы RAGE:MP, проверяет remote debugging port,\n"
            "подключается и извлекает токены авторизации."
        ), font=F_SMALL, text_color=C.text_dim, fg_color="transparent",
            justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 12))

        btn_row = ctk.CTkFrame(left, fg_color="transparent")
        btn_row.pack(anchor="w", padx=18, pady=(0, 12))

        self.btn_auto_connect = ctk.CTkButton(
            btn_row, text="🔍  Найти и подключить",
            font=F_BTN, fg_color=C.accent, hover_color=C.accent_hi,
            text_color="#fff", height=42, corner_radius=8, width=220,
            command=self._auto_connect,
        )
        self.btn_auto_connect.pack(side="left", padx=(0, 8))

        self.btn_extract = ctk.CTkButton(
            btn_row, text="🔑  CDP токены",
            font=F_BTN, fg_color="#1e1e32", hover_color="#2a2a42",
            text_color=C.text_dim, height=42, corner_radius=8, width=160,
            command=self._extract_tokens, state="disabled",
        )
        self.btn_extract.pack(side="left")

        # divider
        ctk.CTkFrame(left, fg_color=C.border, height=1
                     ).pack(fill="x", padx=18, pady=12)

        # MEMORY SCAN
        ctk.CTkLabel(left, text="Перехват из памяти (без debug port)",
                     font=F_SUBTITLE, text_color=C.text,
                     fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))

        ctk.CTkLabel(left, text=(
            "Сканирует RAM процессов CEF на токены, cookies, URL.\n"
            "Работает даже без remote-debugging-port."
        ), font=F_SMALL, text_color=C.text_dim, fg_color="transparent",
            justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 8))

        self.btn_mem_scan = ctk.CTkButton(
            left, text="🧠  Сканировать память",
            font=F_BTN, fg_color=C.accent, hover_color=C.accent_hi,
            text_color="#fff", height=42, corner_radius=8, width=220,
            command=self._memory_scan,
        )
        self.btn_mem_scan.pack(anchor="w", padx=18, pady=(0, 12))

        # divider
        ctk.CTkFrame(left, fg_color=C.border, height=1
                     ).pack(fill="x", padx=18, pady=12)

        # manual port
        ctk.CTkLabel(left, text="Ручное подключение", font=F_SUBTITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))

        manual_row = ctk.CTkFrame(left, fg_color="transparent")
        manual_row.pack(anchor="w", padx=18, pady=(0, 16))

        ctk.CTkLabel(manual_row, text="Порт:", font=F_BODY,
                     text_color=C.text_dim, fg_color="transparent"
                     ).pack(side="left")

        self.port_entry = ctk.CTkEntry(
            manual_row, width=80, fg_color=C.bg, border_color=C.border_hi,
            text_color=C.text, font=F_BODY, justify="center", height=36,
        )
        self.port_entry.insert(0, "9222")
        self.port_entry.pack(side="left", padx=(8, 8))

        ctk.CTkButton(
            manual_row, text="Подключить", font=F_SMALL,
            fg_color="#1e1e32", hover_color="#2a2a42",
            text_color=C.text_dim, height=36, corner_radius=6, width=110,
            command=self._manual_connect,
        ).pack(side="left")

        # RIGHT — лог
        right = ctk.CTkFrame(body, fg_color=C.bg_panel, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        ctk.CTkLabel(right, text="Лог", font=F_SUBTITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(16, 6))

        self.log_box = ctk.CTkTextbox(
            right, font=F_MONO, fg_color=C.bg_card,
            text_color=C.text_dim, corner_radius=8, border_width=0,
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        for tag, color in (("ok", C.green), ("err", C.red),
                           ("warn", C.yellow), ("info", C.cyan),
                           ("text", C.text_dim), ("accent", C.accent)):
            self.log_box._textbox.tag_configure(tag, foreground=color)

        return page


    # ============================================================
    # PAGE: SNIFFER
    # ============================================================
    def _build_sniffer_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")

        header = ctk.CTkFrame(page, fg_color=C.bg_panel, corner_radius=12,
                              height=70)
        header.pack(fill="x", padx=16, pady=(16, 10))
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="📡  API Сниффер", font=F_TITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(side="left", padx=20, pady=12)

        btn_row = ctk.CTkFrame(header, fg_color="transparent")
        btn_row.pack(side="right", padx=20)

        self.btn_sniff_start = ctk.CTkButton(
            btn_row, text="▶  Старт", font=F_BTN,
            fg_color=C.green, hover_color="#15e88e",
            text_color="#000", height=38, corner_radius=8, width=110,
            command=self._start_sniff, state="disabled",
        )
        self.btn_sniff_start.pack(side="left", padx=(0, 6))

        self.btn_sniff_stop = ctk.CTkButton(
            btn_row, text="■  Стоп", font=F_BTN,
            fg_color=C.red, hover_color="#ff5577",
            text_color="#fff", height=38, corner_radius=8, width=100,
            command=self._stop_sniff, state="disabled",
        )
        self.btn_sniff_stop.pack(side="left")

        # info
        ctk.CTkLabel(page, text=(
            "Запусти сниффер, затем открой 5VITO в игре и полистай товары.\n"
            "Сниффер перехватит все API-запросы и определит эндпоинты."
        ), font=F_SMALL, text_color=C.text_dim, fg_color="transparent",
            justify="left"
        ).pack(anchor="w", padx=28, pady=(0, 8))

        # requests list
        self.sniff_scroll = ctk.CTkScrollableFrame(
            page, fg_color=C.bg_panel, corner_radius=12,
        )
        self.sniff_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        return page

    # ============================================================
    # PAGE: MARKET
    # ============================================================
    def _build_market_page(self):
        page = ctk.CTkFrame(self.content, fg_color="#1a1a1a")

        # === TOP BAR (Главная + Сортировать + Фильтр + Поиск) ===
        topbar = ctk.CTkFrame(page, fg_color="#1a1a1a", height=50)
        topbar.pack(fill="x", padx=0, pady=(0, 0))
        topbar.pack_propagate(False)

        ctk.CTkLabel(topbar, text="■ Главная", font=("Segoe UI Semibold", 14),
                     text_color="#fff", fg_color="transparent"
                     ).pack(side="left", padx=20, pady=10)

        # right buttons
        r_frame = ctk.CTkFrame(topbar, fg_color="transparent")
        r_frame.pack(side="right", padx=16)

        self.btn_autoscan = ctk.CTkButton(
            r_frame, text="▶ Авто-скан", font=("Segoe UI", 11),
            fg_color="#2d2d2d", hover_color="#3d3d3d", border_width=1,
            border_color="#444", text_color="#ccc", height=30,
            corner_radius=6, width=100, command=self._toggle_autoscan,
        )
        self.btn_autoscan.pack(side="left", padx=4)

        self.btn_mem_market = ctk.CTkButton(
            r_frame, text="🧠 Читать (F7)", font=("Segoe UI", 11),
            fg_color="#2d2d2d", hover_color="#3d3d3d", border_width=1,
            border_color="#444", text_color="#ccc", height=30,
            corner_radius=6, width=110, command=self._read_market_memory,
        )
        self.btn_mem_market.pack(side="left", padx=4)

        self.market_count_lbl = ctk.CTkLabel(
            r_frame, text="", font=("Segoe UI", 10), text_color="#666",
            fg_color="transparent")
        self.market_count_lbl.pack(side="left", padx=(10, 0))

        # === BODY: sidebar + grid ===
        body = ctk.CTkFrame(page, fg_color="#1a1a1a")
        body.pack(fill="both", expand=True)

        # LEFT SIDEBAR (категории как в 5VITO)
        sidebar = ctk.CTkFrame(body, fg_color="#111111", width=180,
                               corner_radius=0)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        # Logo
        ctk.CTkLabel(sidebar, text="5VITO", font=("Segoe UI Black", 22),
                     text_color="#fff", fg_color="transparent"
                     ).pack(anchor="w", padx=16, pady=(16, 20))

        # Categories
        self._all_market_items: list[MarketItem] = []
        self._current_filter = "all"

        categories = [
            ("all", "Главная"),
            ("ITEM", "Предметы"),
            ("CLOTHES", "Одежда и аксессуары"),
            ("VEHICLE", "Транспорт"),
            ("VEHICLE_RENT", "Аренда транспорта"),
            ("HOUSE", "Квартиры / Дома"),
            ("HOUSE_RENT", "Аренда жилья"),
            ("OTHER", "Услуги / Другое"),
        ]
        self._cat_labels: dict[str, ctk.CTkLabel] = {}
        for key, cat in categories:
            lbl = ctk.CTkLabel(sidebar, text=cat, font=("Segoe UI", 12),
                               text_color="#888", fg_color="transparent",
                               anchor="w", height=32, cursor="hand2")
            lbl.pack(fill="x", padx=16)
            lbl.bind("<Button-1>", lambda _e, k=key: self._filter_market(k))
            lbl.bind("<Enter>", lambda _e, l=lbl: l.configure(text_color="#fff"))
            lbl.bind("<Leave>", lambda _e, l=lbl, k=key: (
                l.configure(text_color="#e0e0e0" if k == self._current_filter else "#888")))
            self._cat_labels[key] = lbl

        # highlight "all" by default
        self._cat_labels["all"].configure(text_color="#e0e0e0")

        # RIGHT: grid of cards
        self.market_scroll = ctk.CTkScrollableFrame(
            body, fg_color="#1a1a1a", corner_radius=0,
        )
        self.market_scroll.pack(side="left", fill="both", expand=True)
        self.market_scroll.grid_columnconfigure(0, weight=1)
        self.market_scroll.grid_columnconfigure(1, weight=1)

        self._market_row = 0
        self._market_col = 0
        self._autoscan_running = False
        self._known_ids: set[str] = set()
        self._refresh_btn_x = 878  # координаты кнопки обновления в 5VITO
        self._refresh_btn_y = 75
        # Загружаем сохранённые координаты
        try:
            import json as _j
            cfg = _j.load(open("logs/autoscan_config.json", "r"))
            self._refresh_btn_x = cfg.get("refresh_btn_x", 878)
            self._refresh_btn_y = cfg.get("refresh_btn_y", 75)
        except Exception:
            pass

        return page

    # ============================================================
    # PAGE: SETTINGS
    # ============================================================
    def _build_settings_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")

        header = ctk.CTkFrame(page, fg_color=C.bg_panel, corner_radius=12,
                              height=70)
        header.pack(fill="x", padx=16, pady=(16, 10))
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="⚙  Настройки API", font=F_TITLE,
                     text_color=C.text, fg_color="transparent"
                     ).pack(side="left", padx=20, pady=12)

        card = ctk.CTkFrame(page, fg_color=C.bg_panel, corner_radius=12)
        card.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        # API base URL
        ctk.CTkLabel(card, text="Base URL", font=F_BOLD,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(16, 4))
        self.cfg_base_url = ctk.CTkEntry(
            card, fg_color=C.bg, border_color=C.border_hi,
            text_color=C.text, font=F_MONO, height=36, corner_radius=6,
        )
        self.cfg_base_url.pack(fill="x", padx=18, pady=(0, 10))
        self.cfg_base_url.insert(0, self.api.config.base_url)

        # Items endpoint
        ctk.CTkLabel(card, text="Items endpoint", font=F_BOLD,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))
        self.cfg_items_ep = ctk.CTkEntry(
            card, fg_color=C.bg, border_color=C.border_hi,
            text_color=C.text, font=F_MONO, height=36, corner_radius=6,
        )
        self.cfg_items_ep.pack(fill="x", padx=18, pady=(0, 10))
        self.cfg_items_ep.insert(0, self.api.config.items_endpoint)

        # Buy endpoint
        ctk.CTkLabel(card, text="Buy endpoint", font=F_BOLD,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))
        self.cfg_buy_ep = ctk.CTkEntry(
            card, fg_color=C.bg, border_color=C.border_hi,
            text_color=C.text, font=F_MONO, height=36, corner_radius=6,
        )
        self.cfg_buy_ep.pack(fill="x", padx=18, pady=(0, 10))
        self.cfg_buy_ep.insert(0, self.api.config.buy_endpoint)

        # Auth header
        ctk.CTkLabel(card, text="Auth header (Cookie / Authorization)",
                     font=F_BOLD, text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))
        self.cfg_auth = ctk.CTkEntry(
            card, fg_color=C.bg, border_color=C.border_hi,
            text_color=C.text, font=F_MONO, height=36, corner_radius=6,
        )
        self.cfg_auth.pack(fill="x", padx=18, pady=(0, 14))
        self.cfg_auth.insert(0, self.api.config.auth_header_value)

        # Save button
        ctk.CTkButton(
            card, text="💾  Сохранить", font=F_BTN,
            fg_color=C.accent, hover_color=C.accent_hi,
            text_color="#fff", height=42, corner_radius=8, width=160,
            command=self._save_settings,
        ).pack(anchor="w", padx=18, pady=(0, 18))

        # Tokens info
        ctk.CTkFrame(card, fg_color=C.border, height=1
                     ).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(card, text="Токены", font=F_BOLD,
                     text_color=C.text, fg_color="transparent"
                     ).pack(anchor="w", padx=18, pady=(0, 4))

        self.tokens_info = ctk.CTkLabel(
            card, text="не загружены", font=F_MONO,
            text_color=C.text_mute, fg_color="transparent",
            justify="left", anchor="nw", wraplength=700,
        )
        self.tokens_info.pack(anchor="w", padx=18, pady=(0, 18))

        self._refresh_tokens_info()
        return page


    # ============================================================
    # ACTIONS: CONNECT
    # ============================================================
    def _auto_connect(self):
        self._q_log("Поиск CEF-процессов...", "info")
        self._run_async(self._async_auto_connect())

    async def _async_auto_connect(self):
        # 1. Ищем процессы
        rage = find_rage_processes()
        if rage:
            self._q_log(f"Найден лаунчер: {rage[0]['name']} (PID {rage[0]['pid']})", "ok")
        else:
            self._q_log("RAGE:MP / FiveM не найден в процессах", "warn")

        # 2. Ищем CEF с debug port
        targets = find_cef_processes()
        if targets:
            self._q_log(f"CEF-процессы: {len(targets)}", "ok")
            for t in targets:
                self._q_log(f"  PID {t.pid} ({t.name}) port={t.port}", "text")
            port = targets[0].port
        else:
            self._q_log("CEF с --remote-debugging-port не найден", "warn")
            self._q_log("Сканирую типичные порты...", "info")

            # 3. Сканируем порты
            port = find_debug_port_by_scan()
            if not port:
                self._q_log("Пробую через WMIC...", "info")
                port = find_debug_port_wmic()

        if not port:
            self._q_log("❌ Не удалось найти debug port", "err")
            self._q_log("Убедись что:", "text")
            self._q_log("  • Игра запущена", "text")
            self._q_log("  • 5VITO открыт в игре", "text")
            self._q_log("  • CEF процессы доступны", "text")
            self._q_log("Попробуй ручное подключение (порт 9222)", "warn")
            return

        self._q_log(f"✓ Debug port: {port}", "ok")
        await self._connect_to_port(port)

    def _manual_connect(self):
        try:
            port = int(self.port_entry.get())
        except ValueError:
            self._q_log("Неверный порт", "err")
            return
        self._q_log(f"Подключение к порту {port}...", "info")
        self._run_async(self._connect_to_port(port))

    async def _connect_to_port(self, port: int):
        if not check_debug_port(port):
            self._q_log(f"Порт {port} не отвечает на /json", "err")
            return

        self._cef_port = port

        # Ищем страницу 5VITO
        page = find_5vito_page(port)
        if not page:
            self._q_log("Страницы не найдены на этом порту", "err")
            pages = get_pages(port)
            if pages:
                self._q_log(f"Доступные страницы ({len(pages)}):", "text")
                for p in pages[:5]:
                    self._q_log(f"  {p.title} — {p.url[:60]}", "text")
                # Берём первую с ws_url
                page = next((p for p in pages if p.ws_url), None)
            if not page:
                return

        self._q_log(f"Страница: {page.title}", "ok")
        self._q_log(f"URL: {page.url[:80]}", "text")

        # Подключаемся через CDP
        try:
            self.cdp = CdpClient(page.ws_url)
            await self.cdp.connect()
            self._connected = True
            self._q_log("✓ CDP подключен", "ok")
            self._q_status("подключено", C.green)
            self._ui_queue.put(("call", self._on_connected))
        except Exception as e:
            self._q_log(f"Ошибка CDP: {e}", "err")

    def _on_connected(self):
        self.conn_status_lbl.configure(text="● подключено", text_color=C.green)
        self.btn_extract.configure(state="normal")
        self.btn_sniff_start.configure(state="normal")

    # ============================================================
    # ACTIONS: MEMORY SCAN
    # ============================================================
    def _memory_scan(self):
        self._q_log("Сканирование памяти CEF...", "info")
        self.btn_mem_scan.configure(state="disabled")

        def worker():
            try:
                net_pid = find_network_service_pid()
                if net_pid:
                    self._q_log(f"Network service PID: {net_pid}", "ok")
                else:
                    self._q_log("Network service не найден", "warn")

                renderer_pids = find_renderer_pids()
                self._q_log(f"Renderer процессов: {len(renderer_pids)}", "info")

                result = full_scan()

                if result.errors:
                    for err in result.errors:
                        self._q_log(f"  ⚠ {err}", "warn")

                if result.urls_found:
                    self._q_log(f"URL найдено: {len(result.urls_found)}", "ok")
                    for url in result.urls_found[:20]:
                        self._q_log(f"  {url[:100]}", "text")

                if result.tokens:
                    self._q_log(f"Токенов найдено: {len(result.tokens)}", "ok")
                    for t in result.tokens[:15]:
                        val = t.value[:60] + "..." if len(t.value) > 60 else t.value
                        self._q_log(f"  [{t.token_type}] {val}", "accent")
                else:
                    self._q_log("Токены не найдены в памяти", "warn")

                if result.cookies_raw:
                    self._q_log(f"Cookie-строк: {len(result.cookies_raw)}", "ok")
                    for c in result.cookies_raw[:10]:
                        self._q_log(f"  {c[:80]}", "text")

                # Сохраняем результат
                import json, os
                os.makedirs("logs", exist_ok=True)
                dump = {
                    "tokens": [{"type": t.token_type, "value": t.value[:500],
                                "pid": t.source_pid}
                               for t in result.tokens],
                    "cookies": result.cookies_raw[:50],
                    "urls": result.urls_found[:50],
                }
                with open("logs/memory_scan.json", "w", encoding="utf-8") as f:
                    json.dump(dump, f, ensure_ascii=False, indent=2)
                self._q_log("Результат сохранён в logs/memory_scan.json", "ok")

                # Если нашли URL-ы 5vito — пробуем определить base_url
                vito_urls = [u for u in result.urls_found
                             if "vito" in u.lower() or "market" in u.lower()]
                if vito_urls:
                    from urllib.parse import urlparse
                    parsed = urlparse(vito_urls[0])
                    base = f"{parsed.scheme}://{parsed.netloc}"
                    self._q_log(f"Возможный base URL: {base}", "ok")

            except Exception as e:
                self._q_log(f"Ошибка сканирования: {e}", "err")
            finally:
                self._ui_queue.put(("call",
                    lambda: self.btn_mem_scan.configure(state="normal")))

        threading.Thread(target=worker, daemon=True).start()

    # ============================================================
    # ACTIONS: TOKENS
    # ============================================================
    def _extract_tokens(self):
        if not self.cdp or not self._connected:
            self._q_log("Сначала подключись к CEF", "warn")
            return
        self._q_log("Извлечение токенов...", "info")
        self._run_async(self._async_extract_tokens())

    async def _async_extract_tokens(self):
        try:
            tokens = await self.cdp.extract_tokens()
            self._q_log(f"Cookies: {len(tokens.cookies)}", "ok")
            self._q_log(f"localStorage: {len(tokens.local_storage)}", "ok")
            self._q_log(f"sessionStorage: {len(tokens.session_storage)}", "ok")

            if tokens.cookies:
                self._q_log("Cookies:", "text")
                for k, v in list(tokens.cookies.items())[:10]:
                    self._q_log(f"  {k} = {v[:40]}...", "text")

            if tokens.local_storage:
                self._q_log("localStorage:", "text")
                for k, v in list(tokens.local_storage.items())[:10]:
                    val = str(v)[:40]
                    self._q_log(f"  {k} = {val}...", "text")

            self.api.set_tokens(tokens)
            self._tokens_ready = True
            self._q_log("✓ Токены сохранены в logs/tokens.json", "ok")
            self._ui_queue.put(("tokens_ready", tokens))
        except Exception as e:
            self._q_log(f"Ошибка: {e}", "err")

    def _on_tokens_ready(self, tokens: TokenData):
        self._tokens_ready = True
        self.btn_load_items.configure(state="normal")
        self._refresh_tokens_info()

    # ============================================================
    # ACTIONS: SNIFFER
    # ============================================================
    def _start_sniff(self):
        if not self.cdp or not self._connected:
            self._q_log("Сначала подключись к CEF", "warn")
            return
        self._q_log("Запуск сниффера...", "info")
        self._run_async(self._async_start_sniff())

    async def _async_start_sniff(self):
        self.sniffer = ApiSniffer(self.cdp)
        self.sniffer.on_request = lambda ep: self._ui_queue.put(
            ("sniff_request", ep))
        self.sniffer.on_log = lambda msg: self._q_log(msg, "info")
        await self.sniffer.start()
        self._sniffing = True
        self._ui_queue.put(("call", lambda: (
            self.btn_sniff_start.configure(state="disabled"),
            self.btn_sniff_stop.configure(state="normal"),
        )))

    def _stop_sniff(self):
        if not self.sniffer:
            return
        self._run_async(self._async_stop_sniff())

    async def _async_stop_sniff(self):
        await self.sniffer.stop()
        self._sniffing = False

        # Определяем base URL
        base = self.sniffer.get_api_base_url()
        if base:
            self._q_log(f"Base URL: {base}", "ok")
            self.api.config.base_url = base

        # Ищем эндпоинты
        for ep in self.sniffer.endpoints:
            if ep.category == "items" and not self.api.config.items_endpoint:
                from urllib.parse import urlparse
                path = urlparse(ep.url).path
                self.api.config.items_endpoint = path
                self._q_log(f"Items endpoint: {path}", "ok")
            elif ep.category == "buy" and not self.api.config.buy_endpoint:
                from urllib.parse import urlparse
                path = urlparse(ep.url).path
                self.api.config.buy_endpoint = path
                self._q_log(f"Buy endpoint: {path}", "ok")

        self.api._save_config()
        self._q_log("Конфиг сохранён в logs/api_config.json", "ok")

        self._ui_queue.put(("call", lambda: (
            self.btn_sniff_start.configure(state="normal"),
            self.btn_sniff_stop.configure(state="disabled"),
        )))

    def _on_sniff_request(self, ep: ApiEndpoint):
        """Добавляет перехваченный запрос в UI."""
        row = ctk.CTkFrame(self.sniff_scroll, fg_color=C.bg_card,
                           corner_radius=6, border_width=1,
                           border_color=C.border, height=50)
        row.pack(fill="x", padx=4, pady=2)
        row.pack_propagate(False)

        # method badge
        method_colors = {"GET": C.cyan, "POST": C.green,
                         "PUT": C.yellow, "DELETE": C.red}
        mc = method_colors.get(ep.method, C.text_dim)
        ctk.CTkLabel(row, text=f" {ep.method} ", font=("Segoe UI Bold", 9),
                     text_color="#000", fg_color=mc, corner_radius=3
                     ).pack(side="left", padx=(10, 8), pady=8)

        # status
        sc = C.green if 200 <= ep.response_status < 300 else C.yellow
        ctk.CTkLabel(row, text=str(ep.response_status) if ep.response_status else "...",
                     font=F_SMALL, text_color=sc, fg_color="transparent"
                     ).pack(side="left", padx=(0, 8))

        # category badge
        if ep.category != "other":
            cat_colors = {"items": C.purple, "buy": C.green,
                          "auth": C.yellow, "user": C.cyan}
            ctk.CTkLabel(row, text=f" {ep.category} ",
                         font=("Segoe UI Bold", 9),
                         text_color=C.bg, fg_color=cat_colors.get(ep.category, C.text_mute),
                         corner_radius=3
                         ).pack(side="left", padx=(0, 8), pady=8)

        # url
        url_short = ep.url[:80] + ("..." if len(ep.url) > 80 else "")
        ctk.CTkLabel(row, text=url_short, font=F_SMALL,
                     text_color=C.text, fg_color="transparent", anchor="w"
                     ).pack(side="left", fill="x", expand=True)

        # time
        ctk.CTkLabel(row, text=ep.timestamp, font=F_TINY,
                     text_color=C.text_faint, fg_color="transparent"
                     ).pack(side="right", padx=10)


    # ============================================================
    # ACTIONS: MARKET
    # ============================================================
    def _read_market_memory(self):
        """Читает товары маркетплейса напрямую из памяти CEF (с таймером)."""
        self._q_log("Сканирование через 5 секунд — переключись в игру!", "warn")
        self.btn_mem_market.configure(state="disabled")

        def delayed():
            for i in range(5, 0, -1):
                self._q_log(f"  {i}...", "info")
                time.sleep(1)
                if not self.winfo_exists():
                    return
            self._do_market_scan()
            self._ui_queue.put(("call",
                lambda: self.btn_mem_market.configure(state="normal")))

        threading.Thread(target=delayed, daemon=True).start()

    def _read_market_memory_instant(self):
        """Скан без таймера — вызывается по F7."""
        self._q_log("F7 — сканирую маркетплейс...", "info")
        threading.Thread(target=self._do_market_scan, daemon=True).start()

    def _do_market_scan(self):
        """Общая логика скана маркетплейса из памяти."""
        try:
            pids = find_renderer_pids_market()
            if not pids:
                self._q_log("CEF renderer не найден", "err")
                return

            raw = read_marketplace_from_memory(pids)
            if not raw:
                return  # тихо — 5VITO может быть закрыт

            lots = parse_marketplace_response(raw)
            if not lots:
                return

            from core.api_client import MarketItem
            items = []
            for lot in lots:
                items.append(MarketItem(
                    id=str(lot.id),
                    name=lot.name,
                    price=lot.price,
                    size=lot.size,
                    category=lot.type,
                    image_url=lot.image_url,
                    raw=lot.to_dict(),
                ))

            # Первый скан или ручной — загружаем всё
            if not hasattr(self, '_known_ids') or not self._known_ids:
                self._ui_queue.put(("items", items))
                self._q_log(f"Загружено {len(items)} лотов", "ok")
            else:
                # Инкрементальный — только новые
                new_items = [i for i in items if i.id not in self._known_ids]
                if new_items:
                    self._ui_queue.put(("new_items", new_items))
                    self._q_log(f"+{len(new_items)} новых лотов", "ok")

        except Exception as e:
            self._q_log(f"Ошибка: {e}", "err")

    # ============================================================
    # AUTOSCAN
    # ============================================================
    def _toggle_autoscan(self):
        if self._autoscan_running:
            self._autoscan_running = False
            self.btn_autoscan.configure(text="▶  Авто-скан", fg_color=C.green)
            self._q_log("Авто-скан остановлен", "warn")
        else:
            self._autoscan_running = True
            self.btn_autoscan.configure(text="■  Стоп", fg_color=C.red)
            self._q_log(f"Авто-скан запущен (клик {self._refresh_btn_x},{self._refresh_btn_y})", "ok")
            threading.Thread(target=self._autoscan_loop, daemon=True).start()

    def _calibrate_refresh_btn(self):
        """F8 — запоминает текущую позицию мыши как кнопку обновления."""
        import pyautogui
        x, y = pyautogui.position()
        self._refresh_btn_x = x
        self._refresh_btn_y = y
        self._q_log(f"F8: Кнопка обновления = ({x}, {y})", "ok")
        # Сохраняем
        import json
        cfg_path = "logs/autoscan_config.json"
        os.makedirs("logs", exist_ok=True)
        with open(cfg_path, "w") as f:
            json.dump({"refresh_btn_x": x, "refresh_btn_y": y}, f)
        self._q_log("Сохранено. Теперь авто-скан будет кликать сюда.", "ok")

    def _autoscan_loop(self):
        """Фоновый цикл: клик обновления в 5VITO → ждём → читаем RAM."""
        import pyautogui
        import random

        while self._autoscan_running:
            try:
                # Клик по кнопке "Поиск/Обновить" в 5VITO
                x = self._refresh_btn_x + random.randint(-3, 3)
                y = self._refresh_btn_y + random.randint(-2, 2)
                pyautogui.click(x, y)

                # Ждём ответ сервера
                time.sleep(0.5)

                # Читаем из памяти
                self._do_market_scan()

                # Пауза между циклами
                time.sleep(1.5)

            except Exception as e:
                self._q_log(f"Авто-скан ошибка: {e}", "err")
                time.sleep(2.0)

    def _load_items(self):
        self._q_log("Загрузка товаров...", "info")
        self._run_async(self._async_load_items())

    async def _async_load_items(self):
        try:
            items = await self.api.get_items()
            if items:
                self._q_log(f"✓ Загружено {len(items)} товаров", "ok")
                self._ui_queue.put(("items", items))
            else:
                self._q_log("Товары не загружены (пустой ответ или ошибка)", "warn")
                self._q_log("Проверь настройки API и токены", "text")

                # Пробуем raw запрос для диагностики
                if self.api.config.base_url:
                    url = self.api.config.base_url
                    if self.api.config.items_endpoint:
                        url += self.api.config.items_endpoint
                    result = await self.api.raw_get(url)
                    self._q_log(f"Raw GET {url}:", "text")
                    self._q_log(f"  status: {result.get('status', '?')}", "text")
                    body = result.get("body", "")[:200]
                    self._q_log(f"  body: {body}", "text")
        except Exception as e:
            self._q_log(f"Ошибка: {e}", "err")

    def _on_items_loaded(self, items: list[MarketItem]):
        """Первая загрузка — рисуем всё."""
        self._all_market_items = items
        self._known_ids = {i.id for i in items}
        self._apply_filter()

    def _on_new_items_incremental(self, new_items: list[MarketItem]):
        """Инкрементальное обновление — добавляем только новые сверху."""
        if not new_items:
            return
        # Добавляем в общий список (в начало)
        self._all_market_items = new_items + self._all_market_items
        self._known_ids.update(i.id for i in new_items)
        self.market_count_lbl.configure(text=f"{len(self._all_market_items)} лотов")

        # Фильтруем новые по текущей категории
        filtered_new = self._filter_items(new_items)
        if not filtered_new:
            return

        # Вставляем карточки сверху (сдвигаем grid)
        # Проще: пересчитываем grid-позиции для новых + старых
        # Но чтобы не тормозило — просто вставляем новые в начало
        self._market_row_offset = len(filtered_new) // 2 + (1 if len(filtered_new) % 2 else 0)

        # Сдвигаем существующие карточки вниз
        for widget in self.market_scroll.winfo_children():
            info = widget.grid_info()
            if info:
                old_row = int(info.get("row", 0))
                old_col = int(info.get("column", 0))
                widget.grid_configure(row=old_row + self._market_row_offset)

        # Вставляем новые сверху
        col = 0
        row = 0
        for item in filtered_new:
            self._market_row = row
            self._market_col = col
            self._add_market_card(item)
            col += 1
            if col >= 2:
                col = 0
                row += 1

        # Восстанавливаем позицию для следующих добавлений
        total = len(self._filter_items(self._all_market_items))
        self._market_row = total // 2
        self._market_col = total % 2

    def _filter_market(self, key: str):
        """Фильтрует товары по категории."""
        self._current_filter = key
        # Подсветка активной категории
        for k, lbl in self._cat_labels.items():
            if k == key:
                lbl.configure(text_color="#e0e0e0", fg_color="#2a2a2a")
            else:
                lbl.configure(text_color="#888", fg_color="transparent")
        self._apply_filter()

    def _apply_filter(self):
        """Применяет текущий фильтр и перерисовывает карточки."""
        filtered = self._filter_items(self._all_market_items)

        for w in self.market_scroll.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        self._market_row = 0
        self._market_col = 0
        self.market_count_lbl.configure(text=f"{len(filtered)} лотов")
        for item in filtered[:60]:
            self._add_market_card(item)

    def _filter_items(self, items: list[MarketItem]) -> list[MarketItem]:
        """Фильтрует список по текущей категории."""
        if self._current_filter == "all":
            return items
        elif self._current_filter == "CLOTHES":
            return [i for i in items
                    if i.category == "ITEM" and i.raw
                    and str(i.raw.get("image", "")).startswith("{C}")]
        elif self._current_filter == "ITEM":
            return [i for i in items
                    if i.category == "ITEM" and i.raw
                    and not str(i.raw.get("image", "")).startswith("{C}")]
        elif self._current_filter == "HOUSE":
            return [i for i in items
                    if i.category in ("HOUSE",) and "RENT" not in (i.category or "")]
        elif self._current_filter == "HOUSE_RENT":
            return [i for i in items if i.category == "HOUSE_RENT"]
        else:
            return [i for i in items if i.category == self._current_filter]

    def _add_market_card(self, item: MarketItem):
        """Карточка как в 5VITO: картинка слева, инфо справа."""
        card = ctk.CTkFrame(self.market_scroll, fg_color="#222222",
                            corner_radius=8, border_width=1,
                            border_color="#333333")
        card.grid(row=self._market_row, column=self._market_col,
                  sticky="nsew", padx=5, pady=5)

        self._market_col += 1
        if self._market_col >= 2:
            self._market_col = 0
            self._market_row += 1

        # inner layout — horizontal
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=8, pady=8)

        # === IMAGE (left) ===
        img_frame = ctk.CTkFrame(inner, fg_color="#2a2a2a", width=120,
                                 height=130, corner_radius=6)
        img_frame.pack(side="left", fill="y")
        img_frame.pack_propagate(False)

        img_label = ctk.CTkLabel(img_frame, text="", fg_color="transparent")
        img_label.pack(expand=True)

        # Badge
        cat = item.category or ""
        if "RENT" in cat:
            ctk.CTkLabel(img_frame, text=" АРЕНДА ",
                         font=("Segoe UI Bold", 8),
                         text_color="#fff", fg_color="#e67e22",
                         corner_radius=3).place(x=4, y=4)
        elif cat == "VEHICLE":
            ctk.CTkLabel(img_frame, text=" АВТО ",
                         font=("Segoe UI Bold", 8),
                         text_color="#fff", fg_color="#3498db",
                         corner_radius=3).place(x=4, y=4)

        # Load image
        image_url = ""
        if hasattr(item, "image_url") and item.image_url:
            image_url = item.image_url
        elif item.raw:
            image_url = item.raw.get("image_url", "")
        if image_url:
            def on_img(pil_img, lbl=img_label):
                if pil_img and lbl.winfo_exists():
                    try:
                        ctk_img = ctk.CTkImage(light_image=pil_img,
                                               dark_image=pil_img,
                                               size=(100, 100))
                        self._ui_queue.put(("call",
                            lambda l=lbl, i=ctk_img: l.configure(image=i)))
                    except Exception:
                        pass
            download_async(image_url, on_img, size=(100, 100))

        # === INFO (right) ===
        info = ctk.CTkFrame(inner, fg_color="transparent")
        info.pack(side="left", fill="both", expand=True, padx=(12, 4))

        # Name
        name = item.name or "—"
        if len(name) > 42:
            name = name[:40] + "..."
        ctk.CTkLabel(info, text=name, font=("Segoe UI Semibold", 13),
                     text_color="#ffffff", fg_color="transparent",
                     anchor="w", justify="left", wraplength=260
                     ).pack(anchor="w")

        # Price
        if item.price:
            price_text = f"{item.price:,}$".replace(",", " ")
            suffix = " за час аренды" if "RENT" in cat else " цена выкупа"
            p_row = ctk.CTkFrame(info, fg_color="transparent")
            p_row.pack(anchor="w", pady=(4, 0))
            ctk.CTkLabel(p_row, text="Ⓢ", font=("Segoe UI", 11),
                         text_color="#4CAF50", fg_color="transparent"
                         ).pack(side="left")
            ctk.CTkLabel(p_row, text=f" {price_text}",
                         font=("Segoe UI Bold", 12), text_color="#fff",
                         fg_color="transparent").pack(side="left")
            ctk.CTkLabel(p_row, text=suffix, font=("Segoe UI", 10),
                         text_color="#888", fg_color="transparent"
                         ).pack(side="left", padx=(3, 0))

        # Description
        desc = ""
        if item.raw:
            desc = item.raw.get("description", "")
        if desc and len(desc) > 2:
            ctk.CTkLabel(info, text=desc[:55], font=("Segoe UI", 10),
                         text_color="#777", fg_color="transparent", anchor="w"
                         ).pack(anchor="w", pady=(3, 0))

        # Date
        if item.raw:
            df = item.raw.get("date_from", "")
            dt = item.raw.get("date_to", "")
            if df:
                ctk.CTkLabel(info, text=f"{df} (до {dt})",
                             font=("Segoe UI", 9), text_color="#555",
                             fg_color="transparent", anchor="w"
                             ).pack(anchor="w", pady=(4, 0))

    # ============================================================
    # SETTINGS
    # ============================================================
    def _save_settings(self):
        self.api.config.base_url = self.cfg_base_url.get().strip()
        self.api.config.items_endpoint = self.cfg_items_ep.get().strip()
        self.api.config.buy_endpoint = self.cfg_buy_ep.get().strip()
        auth_val = self.cfg_auth.get().strip()
        if auth_val:
            self.api.config.auth_header_value = auth_val
        self.api.set_config(self.api.config)
        self._q_log("Настройки сохранены", "ok")
        self.btn_load_items.configure(state="normal")

    def _refresh_tokens_info(self):
        if self.api.tokens and self.api.tokens.is_valid:
            n_cookies = len(self.api.tokens.cookies)
            n_ls = len(self.api.tokens.local_storage)
            auth = self.api.tokens.get_auth_header()
            text = f"cookies: {n_cookies}, localStorage: {n_ls}"
            if auth:
                text += f"\nauth: {auth[:50]}..."
            self.tokens_info.configure(text=text, text_color=C.green)
        else:
            self.tokens_info.configure(text="не загружены",
                                       text_color=C.text_mute)

    # ============================================================
    # LOG
    # ============================================================
    def _append_log(self, msg: str, color: str = "text"):
        ts = datetime.now().strftime("%H:%M:%S")
        try:
            self.log_box._textbox.configure(state="normal")
            self.log_box._textbox.insert("end", f"[{ts}] ", "text")
            self.log_box._textbox.insert("end", f"{msg}\n", color)
            self.log_box._textbox.see("end")
            # лимит
            lines = int(self.log_box._textbox.index("end-1c").split(".")[0])
            if lines > 500:
                self.log_box._textbox.delete("1.0", "150.0")
        except Exception:
            pass

    def _set_status(self, text: str, color: str):
        try:
            self.tb_status.configure(text=f"●  {text}", text_color=color)
        except Exception:
            pass


# ============================================================
# MAIN
# ============================================================
def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
