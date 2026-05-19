"""
Сессионная статистика: дневные траты, лимит, авто-стоп.

Хранит за каждый день:
  · сколько потратил
  · сколько лотов купил
  · в какое время

При превышении дневного лимита автоматически выключает sniper.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Optional

STATS_PATH = "logs/session_stats.json"


@dataclass
class DayStats:
    date: str = ""           # YYYY-MM-DD
    spent: int = 0           # всего потрачено сегодня
    bought: int = 0          # всего лотов куплено сегодня
    last_purchase_ts: float = 0.0


@dataclass
class SessionStats:
    """Глобальный учёт трат + дневной лимит."""
    daily_limit: int = 0     # 0 = без лимита
    days: dict[str, DayStats] = field(default_factory=dict)

    def today(self) -> DayStats:
        d = time.strftime("%Y-%m-%d")
        if d not in self.days:
            self.days[d] = DayStats(date=d)
        return self.days[d]

    def record_purchase(self, price: int):
        t = self.today()
        t.spent += int(price or 0)
        t.bought += 1
        t.last_purchase_ts = time.time()
        self.save()

    def is_limit_reached(self) -> bool:
        if self.daily_limit <= 0:
            return False
        return self.today().spent >= self.daily_limit

    def remaining_today(self) -> Optional[int]:
        if self.daily_limit <= 0:
            return None
        return max(0, self.daily_limit - self.today().spent)

    def set_limit(self, value: int):
        self.daily_limit = max(0, int(value or 0))
        self.save()

    def save(self):
        try:
            os.makedirs("logs", exist_ok=True)
            data = {
                "daily_limit": self.daily_limit,
                "days": {
                    d: {"date": s.date, "spent": s.spent, "bought": s.bought,
                        "last_purchase_ts": s.last_purchase_ts}
                    for d, s in self.days.items()
                },
            }
            with open(STATS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def load(self):
        if not os.path.exists(STATS_PATH):
            return
        try:
            with open(STATS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.daily_limit = int(data.get("daily_limit", 0) or 0)
            self.days = {}
            for d, sd in (data.get("days") or {}).items():
                self.days[d] = DayStats(
                    date=sd.get("date", d),
                    spent=int(sd.get("spent", 0) or 0),
                    bought=int(sd.get("bought", 0) or 0),
                    last_purchase_ts=float(sd.get("last_purchase_ts", 0) or 0),
                )
        except Exception:
            pass


# Глобальный singleton
_stats: Optional[SessionStats] = None


def get_stats() -> SessionStats:
    global _stats
    if _stats is None:
        _stats = SessionStats()
        _stats.load()
    return _stats
