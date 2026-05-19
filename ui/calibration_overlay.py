"""
Calibration Overlay — полноэкранный прозрачный оверлей который поверх игры
рисует кружки с подписями для всех откалиброванных точек.

Используется для визуальной проверки правильна ли калибровка:
  - Зелёные кружки = позиции лотов (lot_1..8)
  - Синий = buy (кнопка купить вверху)
  - Розовый = buy_alt (кнопка купить внизу)
  - Жёлтый = confirm (подтверждение)
  - Оранжевый = back (назад)

Окно полупрозрачное, click-through, закрывается ESC или клик мышью.
"""
import ctypes
from PyQt6.QtWidgets import QWidget, QApplication
from PyQt6.QtCore import Qt, QTimer, QRect
from PyQt6.QtGui import QPainter, QColor, QPen, QFont, QBrush

import pyautogui

from .theme import *


# WinAPI для проверки ESC
_user32 = ctypes.windll.user32
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
VK_ESCAPE = 0x1B


def _esc_pressed():
    try:
        return (_user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000) != 0
    except Exception:
        return False


# Цвета точек — для визуализации
POINT_COLORS = {
    "lot_1": "#34D399", "lot_2": "#34D399", "lot_3": "#34D399", "lot_4": "#34D399",
    "lot_5": "#34D399", "lot_6": "#34D399", "lot_7": "#34D399", "lot_8": "#34D399",
    "buy": "#3B82F6",          # синий — кнопка купить (после скролла)
    "scroll_click": "#A78BFA", # фиолетовый — клик по скроллбару
    "confirm": "#FBBF24",       # жёлтый — подтвердить
    "back": "#F97316",          # оранжевый — назад
}


# Подписи (короткие)
POINT_LABELS = {
    "lot_1": "1", "lot_2": "2", "lot_3": "3", "lot_4": "4",
    "lot_5": "5", "lot_6": "6", "lot_7": "7", "lot_8": "8",
    "buy": "BUY",
    "scroll_click": "SCROLL",
    "confirm": "CONFIRM",
    "back": "BACK",
}


class CalibrationOverlay(QWidget):
    """Полноэкранный оверлей с кружками для всех точек калибровки."""

    def __init__(self, calibration, parent=None):
        super().__init__(parent)
        self.cal = calibration

        # Полноэкранное прозрачное окно поверх всех
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool |
            Qt.WindowType.WindowTransparentForInput |
            Qt.WindowType.X11BypassWindowManagerHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        try:
            sw, sh = pyautogui.size()
        except Exception:
            sw, sh = 1920, 1080
        self.setGeometry(0, 0, sw, sh)

        # Авто-закрытие через 8 секунд
        self._auto_close = QTimer(self)
        self._auto_close.setSingleShot(True)
        self._auto_close.timeout.connect(self.close)
        self._auto_close.start(8000)

        # Опрос ESC
        self._esc_timer = QTimer(self)
        self._esc_timer.timeout.connect(self._check_esc)
        self._esc_timer.start(50)

        # Анимация для пульсации
        self._pulse = 0
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._anim_step)
        self._anim_timer.start(33)

    def _check_esc(self):
        if _esc_pressed():
            self.close()

    def _anim_step(self):
        self._pulse = (self._pulse + 1) % 60
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Полупрозрачная заливка чтоб точки были видимее
        p.fillRect(self.rect(), QColor(0, 0, 0, 80))

        # Подсказка вверху по центру
        p.setPen(QColor(255, 255, 255, 240))
        p.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        hint_rect = QRect(0, 30, self.width(), 60)
        p.drawText(
            hint_rect, Qt.AlignmentFlag.AlignCenter,
            "Проверка калибровки  ·  ESC — закрыть  ·  закроется автоматически через 8 сек"
        )

        # Легенда сверху
        p.setFont(QFont("Segoe UI", 10))
        legend_y = 80
        legend_x = 30
        legend_items = [
            ("●", "#34D399", "Позиции лотов 1-8"),
            ("●", "#A78BFA", "Скроллбар (клик ЛКМ)"),
            ("●", "#3B82F6", "Кнопка купить"),
            ("●", "#FBBF24", "Подтвердить"),
            ("●", "#F97316", "Назад"),
        ]
        for icon, color, text in legend_items:
            p.setPen(QColor(color))
            p.drawText(legend_x, legend_y, icon)
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(legend_x + 18, legend_y, text)
            legend_y += 18

        # Рисуем все точки
        pulse_radius = 22 + int(4 * abs(30 - self._pulse) / 30)

        for key, pos in self.cal.points.items():
            color = QColor(POINT_COLORS.get(key, "#FFFFFF"))
            label = POINT_LABELS.get(key, key)
            x, y = pos

            # Внешнее кольцо (пульс)
            ring = QColor(color)
            ring.setAlpha(80)
            p.setBrush(QBrush(ring))
            p.setPen(QPen(QColor(color), 2))
            p.drawEllipse(x - pulse_radius, y - pulse_radius,
                          pulse_radius * 2, pulse_radius * 2)

            # Центральная точка
            p.setBrush(QBrush(color))
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawEllipse(x - 8, y - 8, 16, 16)

            # Чёрная подложка под текст (читаемость)
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            text_rect = QRect(x + 14, y - 12, 120, 24)
            bg = QColor(0, 0, 0, 200)
            p.fillRect(QRect(x + 14, y - 11, p.fontMetrics().horizontalAdvance(label) + 12, 22), bg)
            p.setPen(QColor(color))
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "  " + label)

        p.end()
