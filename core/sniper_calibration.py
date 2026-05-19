"""
Sniper Calibration — координаты на экране для автопокупки.

Шаги:
  lot_1..lot_8  — 8 позиций лотов на странице маркетплейса
  buy           — кнопка "Купить" в верхнем положении (короткое описание)
  buy_alt       — кнопка "Купить" в нижнем положении (длинное описание)
  confirm       — кнопка "Подтвердить" в окне подтверждения
  back          — кнопка "Назад" в окне открытого лота (возврат к списку)

Для buy и buy_alt также сохраняется ЦВЕТ пикселя — чтобы определить
какая кнопка сейчас активна (зависит от длины описания лота).
"""
from __future__ import annotations
import json
import os
from dataclasses import dataclass, field
from typing import Optional

CALIBRATION_PATH = "logs/sniper_calibration.json"

# Список ключей точек в порядке калибровки
CALIBRATION_STEPS = [
    ("lot_1", "Наведи курсор на ЛОТ #1 (верхний левый) и нажми ENTER"),
    ("lot_2", "Наведи курсор на ЛОТ #2 (верхний правый) и нажми ENTER"),
    ("lot_3", "Наведи курсор на ЛОТ #3 (2-й ряд, левый) и нажми ENTER"),
    ("lot_4", "Наведи курсор на ЛОТ #4 (2-й ряд, правый) и нажми ENTER"),
    ("lot_5", "Наведи курсор на ЛОТ #5 (3-й ряд, левый) и нажми ENTER"),
    ("lot_6", "Наведи курсор на ЛОТ #6 (3-й ряд, правый) и нажми ENTER"),
    ("lot_7", "Наведи курсор на ЛОТ #7 (нижний левый) и нажми ENTER"),
    ("lot_8", "Наведи курсор на ЛОТ #8 (нижний правый) и нажми ENTER"),
    ("scroll_click", "ОТКРОЙ ЛЮБОЙ ЛОТ. Наведи на СКРОЛЛБАР (там где он сдвигает контент ВНИЗ одним кликом ЛКМ) и нажми ENTER"),
    ("buy",          "Кнопка «Купить» теперь на финальной позиции. Наведи на «КУПИТЬ ЗА X$» и нажми ENTER"),
    ("confirm",      "В окне «Подтверждение покупки» наведи на «ДА, КУПИТЬ» и нажми ENTER"),
    ("back",         "В окне открытого лота наведи на кнопку «ВЕРНУТЬСЯ НАЗАД» (вверху слева) и нажми ENTER"),
]


@dataclass
class SniperCalibration:
    """Координаты для скупки."""
    points: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Эталонные цвета пикселей (RGB) — для smart-detection кнопки "Купить"
    colors: dict[str, tuple[int, int, int]] = field(default_factory=dict)

    @property
    def is_complete(self) -> bool:
        keys = {k for k, _ in CALIBRATION_STEPS}
        return keys.issubset(self.points.keys())

    def lot_position(self, idx: int) -> Optional[tuple[int, int]]:
        return self.points.get(f"lot_{idx + 1}")

    def buy_button(self) -> Optional[tuple[int, int]]:
        return self.points.get("buy")

    def buy_alt_button(self) -> Optional[tuple[int, int]]:
        return self.points.get("buy_alt")

    def confirm_button(self) -> Optional[tuple[int, int]]:
        return self.points.get("confirm")

    def back_button(self) -> Optional[tuple[int, int]]:
        return self.points.get("back")

    def scroll_click(self) -> Optional[tuple[int, int]]:
        return self.points.get("scroll_click")

    def save(self):
        os.makedirs("logs", exist_ok=True)
        data = {
            "points": {k: list(v) for k, v in self.points.items()},
            "colors": {k: list(v) for k, v in self.colors.items()},
        }
        with open(CALIBRATION_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls) -> "SniperCalibration":
        c = cls()
        if not os.path.exists(CALIBRATION_PATH):
            return c
        try:
            with open(CALIBRATION_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Поддержка старого формата (плоский dict)
            if "points" in data:
                pts = data.get("points", {})
                cols = data.get("colors", {})
            else:
                pts = data
                cols = {}
            for k, v in pts.items():
                if isinstance(v, list) and len(v) == 2:
                    c.points[k] = (int(v[0]), int(v[1]))
            for k, v in cols.items():
                if isinstance(v, list) and len(v) == 3:
                    c.colors[k] = (int(v[0]), int(v[1]), int(v[2]))
        except Exception:
            pass
        return c
