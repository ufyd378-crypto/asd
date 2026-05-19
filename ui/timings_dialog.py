"""
Диалог настроек таймингов скупки.

Позволяет настроить каждый клик и паузу. Изменения сохраняются в
logs/sniper_timings.json и применяются мгновенно (читается на каждой покупке).
"""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QSlider, QScrollArea, QWidget, QLineEdit
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtGui import QKeySequence, QShortcut

import json
import os

from .theme import *
from core.sniper import DEFAULT_TIMINGS, TIMINGS_PATH, _load_timings


# Описания каждого тайминга для UI
TIMING_DESCRIPTIONS = {
    "after_lot_click": (
        "После клика по лоту",
        "Ждём пока сервер вернёт данные лота и окно откроется.",
        0.3, 3.0,
    ),
    "after_scroll": (
        "После скролла",
        "Пауза после клика по скроллбару (даём контенту встать на место).",
        0.0, 1.5,
    ),
    "after_buy_click": (
        "После клика «Купить»",
        "Ждём появление модалки подтверждения покупки.",
        0.2, 2.0,
    ),
    "after_confirm_click": (
        "После «Подтвердить»",
        "Ждём закрытие модалки и обработку покупки сервером.",
        0.2, 2.0,
    ),
    "after_back_click": (
        "После «Назад»",
        "Ждём возврат к списку лотов.",
        0.1, 1.5,
    ),
}


class TimingsDialog(QDialog):
    """Полноценная настройка всех таймингов скупки."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(560, 580)

        # Центрируем относительно родителя
        if parent:
            try:
                pc = parent.window().mapToGlobal(parent.window().rect().center())
                self.move(pc.x() - 280, pc.y() - 290)
            except Exception:
                pass

        # Box с фоном
        box = QFrame(self)
        box.setGeometry(0, 0, 560, 580)
        box.setStyleSheet(f"""
            background: rgba(10,10,14,0.97);
            border-radius: 14px;
            border: 1px solid rgba(255,255,255,0.08);
        """)

        lay = QVBoxLayout(box)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title = QLabel("Тайминги скупки")
        title.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        header.addWidget(title)
        header.addStretch()
        self.applied_lbl = QLabel("сохраняется автоматически")
        self.applied_lbl.setFont(QFont(FONT, F_TINY))
        self.applied_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        header.addWidget(self.applied_lbl)
        lay.addLayout(header)

        # Scroll area со слайдерами
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: transparent; width: 4px; margin: 4px 0;
            }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.15); border-radius: 2px; min-height: 30px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        """)
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        clay = QVBoxLayout(content)
        clay.setContentsMargins(0, 0, 6, 0)
        clay.setSpacing(SP_SM)

        current = _load_timings()
        self._sliders = {}
        self._labels = {}
        self._inputs = {}

        for key, default_val in DEFAULT_TIMINGS.items():
            if key not in TIMING_DESCRIPTIONS:
                continue
            label_text, hint_text, vmin, vmax = TIMING_DESCRIPTIONS[key]
            cur_val = current.get(key, default_val)

            row = self._build_row(key, label_text, hint_text, cur_val, vmin, vmax)
            clay.addWidget(row)

        clay.addStretch()
        scroll.setWidget(content)
        lay.addWidget(scroll, 1)

        # Bottom buttons
        btns = QHBoxLayout()
        reset = QPushButton("Сбросить дефолты")
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {TEXT3};
                border: none; border-radius: 7px; padding: 6px 14px; }}
            QPushButton:hover {{ color: {TEXT2}; }}
        """)
        reset.clicked.connect(self._reset_defaults)
        btns.addWidget(reset)
        btns.addStretch()

        close = QPushButton("Закрыть")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ background: rgba(255,255,255,0.06); color: {TEXT};
                border: none; border-radius: 7px; padding: 6px 18px; }}
            QPushButton:hover {{ background: rgba(255,255,255,0.1); }}
        """)
        close.clicked.connect(self.accept)
        btns.addWidget(close)
        lay.addLayout(btns)

        # Esc — закрыть
        QShortcut(QKeySequence("Escape"), self, self.reject)

    def _build_row(self, key: str, label: str, hint: str,
                   cur_val: float, vmin: float, vmax: float) -> QFrame:
        row = QFrame()
        row.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px;")
        rlay = QVBoxLayout(row)
        rlay.setContentsMargins(14, 10, 14, 10)
        rlay.setSpacing(4)

        # Top: label + value input
        top = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        top.addWidget(lbl)
        top.addStretch()

        # Точное значение через QLineEdit
        inp = QLineEdit(f"{cur_val:.2f}")
        inp.setFixedSize(60, 22)
        inp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inp.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(255,255,255,0.06); color: {TEXT};
                border: 1px solid rgba(255,255,255,0.1); border-radius: 5px;
                padding: 1px 4px;
            }}
            QLineEdit:focus {{ border-color: {ACCENT}; }}
        """)
        top.addWidget(inp)
        sec_lbl = QLabel("с")
        sec_lbl.setFont(QFont(FONT, F_SMALL))
        sec_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        top.addWidget(sec_lbl)
        rlay.addLayout(top)

        # Hint
        hint_lbl = QLabel(hint)
        hint_lbl.setFont(QFont(FONT, F_TINY))
        hint_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        hint_lbl.setWordWrap(True)
        rlay.addWidget(hint_lbl)

        # Slider
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setMinimum(int(vmin * 100))
        sl.setMaximum(int(vmax * 100))
        sl.setValue(int(cur_val * 100))
        sl.setStyleSheet(f"""
            QSlider::groove:horizontal {{
                height: 4px; background: rgba(255,255,255,0.08); border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {ACCENT}; width: 14px; height: 14px;
                margin: -5px 0; border-radius: 7px;
            }}
            QSlider::handle:horizontal:hover {{ background: {ACCENT_HOVER}; }}
            QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
        """)
        rlay.addWidget(sl)

        self._sliders[key] = sl
        self._inputs[key] = inp

        sl.valueChanged.connect(lambda v, k=key: self._on_slider(k, v))
        inp.editingFinished.connect(lambda k=key: self._on_input(k))

        return row

    def _on_slider(self, key: str, value: int):
        sec = value / 100.0
        try:
            self._inputs[key].blockSignals(True)
            self._inputs[key].setText(f"{sec:.2f}")
            self._inputs[key].blockSignals(False)
        except Exception:
            pass
        self._save(key, sec)

    def _on_input(self, key: str):
        try:
            txt = self._inputs[key].text().replace(",", ".").strip()
            sec = float(txt)
            sl = self._sliders[key]
            sec = max(sl.minimum() / 100.0, min(sl.maximum() / 100.0, sec))
            sl.blockSignals(True)
            sl.setValue(int(sec * 100))
            sl.blockSignals(False)
            self._inputs[key].setText(f"{sec:.2f}")
            self._save(key, sec)
        except ValueError:
            # Восстанавливаем из слайдера
            sec = self._sliders[key].value() / 100.0
            self._inputs[key].setText(f"{sec:.2f}")

    def _save(self, key: str, value: float):
        try:
            os.makedirs("logs", exist_ok=True)
            data = {}
            try:
                with open(TIMINGS_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
            data[key] = round(value, 3)
            with open(TIMINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            try:
                self.applied_lbl.setText(f"✓ сохранено: {key} = {value:.2f}с")
                self.applied_lbl.setStyleSheet(
                    f"color: {SUCCESS}; background: transparent;")
                from PyQt6.QtCore import QTimer
                QTimer.singleShot(2000, lambda: (
                    self.applied_lbl.setText("сохраняется автоматически"),
                    self.applied_lbl.setStyleSheet(
                        f"color: {TEXT3}; background: transparent;")
                ))
            except Exception:
                pass
        except Exception:
            pass

    def _reset_defaults(self):
        for key, default_val in DEFAULT_TIMINGS.items():
            if key in self._sliders:
                self._sliders[key].setValue(int(default_val * 100))
        # _save вызовется через valueChanged
