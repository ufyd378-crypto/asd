"""
MemoryWatcher — фоновый поток, который периодически читает состояние игрока
и маркетплейса. Главный Qt-поток никогда не делает тяжёлый скан памяти,
а просто берёт последние результаты из shared dict.

Это устраняет лаги UI которые возникали когда таймеры в Qt thread
вызывали read_*() методы (каждый = полный скан 50+ MB регионов).
"""
from __future__ import annotations
import threading
import time
from typing import Optional

from .mem_player import (
    read_player_cash, read_card_balance, read_marketplace_state,
    read_open_lot,
)
from .mem_marketbuy import read_marketbuy_list


class MemoryWatcher:
    """Фоновый ридер памяти. Singleton-подобный — один на приложение."""

    def __init__(self, interval_sec: float = 2.5):
        self.interval = interval_sec
        self._lock = threading.Lock()
        self._state = {
            "cash": None,
            "card": None,
            "market": None,
            "open_lot": None,
            "marketbuy_list": None,
            "last_update": 0.0,
        }
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def _loop(self):
        while self._running:
            try:
                # Читаем всё последовательно (НЕ в main thread)
                # Cash дешёвый — чек только если давно не обновляли
                try:
                    cash = read_player_cash()
                except Exception:
                    cash = None
                try:
                    card = read_card_balance()
                except Exception:
                    card = None
                try:
                    market = read_marketplace_state()
                except Exception:
                    market = None
                try:
                    open_lot = read_open_lot()
                except Exception:
                    open_lot = None
                # marketbuy.list — список лотов в открытом 5VITO у игрока
                # (тот же порядок что использует сервер при покупке по индексу)
                try:
                    mb_list = read_marketbuy_list()
                except Exception:
                    mb_list = None

                with self._lock:
                    # Сохраняем последние известные значения
                    # (если новое чтение вернуло None — оставляем старое только для cash/card,
                    # для market/open_lot обновляем, потому что None = "закрыто")
                    if cash is not None:
                        self._state["cash"] = cash
                    if card is not None:
                        self._state["card"] = card
                    self._state["market"] = market
                    self._state["open_lot"] = open_lot
                    self._state["marketbuy_list"] = mb_list
                    self._state["last_update"] = time.time()
            except Exception:
                pass
            # Спим интервал
            for _ in range(int(self.interval * 10)):
                if not self._running:
                    return
                time.sleep(0.1)

    def get(self) -> dict:
        """Возвращает копию текущего состояния (thread-safe)."""
        with self._lock:
            return dict(self._state)


# Глобальный инстанс
_watcher: Optional[MemoryWatcher] = None


def start_watcher(interval_sec: float = 2.5) -> MemoryWatcher:
    """Возвращает (создаёт при первом вызове) глобальный watcher."""
    global _watcher
    if _watcher is None:
        _watcher = MemoryWatcher(interval_sec)
        _watcher.start()
    return _watcher


def get_watcher() -> Optional[MemoryWatcher]:
    return _watcher
