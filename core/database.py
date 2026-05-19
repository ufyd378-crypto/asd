"""
Database — сохраняет все сканированные лоты.

Дедупликация по триплету (name, image, type):
  - один и тот же товар (тот же цвет/модель) — обновляем цену если ниже
  - разные цвета/модели одного товара — отдельные записи
  - разные типы (ITEM vs HOUSE_RENT) при одинаковом имени — отдельные записи
"""
from __future__ import annotations
import json
import os
from typing import Optional
from .mem_market import MarketLot

DB_PATH = "logs/lots_database.json"


def _dedup_key(name: str, image: str, lot_type: str) -> str:
    """Стабильный ключ для дедупликации."""
    return f"{(name or '').strip().lower()}||{image or ''}||{lot_type or ''}"


class LotsDatabase:
    def __init__(self):
        # Ключ — dedup_key (name+image+type), значение — словарь лота
        self.lots: dict[str, dict] = {}
        self.load()

    def add(self, lot: MarketLot) -> str:
        """Добавляет/обновляет лот. Возвращает статус: added/updated/skipped."""
        if not lot.name and not lot.image:
            return "skipped"

        key = _dedup_key(lot.name, lot.image, lot.type)
        existing = self.lots.get(key)

        if existing is None:
            # Новый товар — добавляем
            self.lots[key] = lot.to_dict()
            return "added"

        # Тот же товар (имя+картинка+тип) — смотрим цену
        new_price = lot.price or 0
        old_price = existing.get("price", 0) or 0

        if new_price > 0 and (old_price <= 0 or new_price < old_price):
            # Цена ниже → обновляем цену + id + дату (свежий лот)
            existing["price"] = new_price
            existing["id"] = lot.id
            existing["date_from"] = lot.date_from
            existing["date_to"] = lot.date_to
            # Иногда при ребуке появляется description с размером — обновим
            if lot.description and not existing.get("description"):
                existing["description"] = lot.description
            return "updated"

        return "skipped"

    def add_many(self, lots: list[MarketLot]) -> dict:
        """Добавляет список лотов. Save отложенный — флаг _dirty.
        Реальная запись на диск через flush() (вызывается из таймера)."""
        stats = {"added": 0, "updated": 0, "skipped": 0}
        for lot in lots:
            status = self.add(lot)
            stats[status] = stats.get(status, 0) + 1
        if stats["added"] or stats["updated"]:
            self._dirty = True
        return stats

    def flush(self):
        """Сбрасывает изменения на диск если есть."""
        if getattr(self, '_dirty', False):
            self.save()
            self._dirty = False

    def get_all(self) -> list[dict]:
        return list(self.lots.values())

    def count(self) -> int:
        return len(self.lots)

    def search(self, query: str) -> list[dict]:
        q = query.lower()
        return [l for l in self.lots.values() if q in l.get("name", "").lower()]

    def save(self):
        os.makedirs("logs", exist_ok=True)
        # Сохраняем только значения — ключи восстановятся при load
        with open(DB_PATH, "w", encoding="utf-8") as f:
            json.dump(list(self.lots.values()), f, ensure_ascii=False, indent=2)

    def load(self):
        if not os.path.exists(DB_PATH):
            return
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Ремигрируем все записи на новые dedup ключи.
            # Если у двух старых записей был один и тот же (name,image,type),
            # сольём их по правилу "минимальная цена выигрывает".
            for item in data:
                if not isinstance(item, dict):
                    continue
                name = item.get("name", "")
                image = item.get("image", "")
                lot_type = item.get("type", "")
                key = _dedup_key(name, image, lot_type)

                existing = self.lots.get(key)
                if existing is None:
                    self.lots[key] = item
                else:
                    # Дубликат по ключу — оставляем более низкую цену
                    new_p = item.get("price", 0) or 0
                    old_p = existing.get("price", 0) or 0
                    if new_p > 0 and (old_p <= 0 or new_p < old_p):
                        self.lots[key] = item
        except Exception:
            pass
