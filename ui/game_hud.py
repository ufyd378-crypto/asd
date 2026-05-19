"""
Маленький HUD поверх игры — показывает статус бота и счётчик покупок
не отвлекая в alt-tab.

Окно frameless, всегда поверх, прозрачный фон, можно перетаскивать.
"""
from PyQt6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
)
from PyQt6.QtCore import Qt, QTimer, QPoint
from PyQt6.QtGui import QFont, QMouseEvent

from .theme import *


class GameHud(QWidget):
    """Маленькое окно с индикатором поверх игры."""

    def __init__(self, main_window):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.main = main_window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(220, 70)

        # По умолчанию — правый верхний угол
        try:
            from PyQt6.QtGui import QGuiApplication
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self.move(screen.right() - 240, screen.top() + 20)
        except Exception:
            self.move(1600, 30)

        box = QFrame(self)
        box.setGeometry(0, 0, 220, 70)
        box.setStyleSheet(f"""
            background: rgba(8,8,12,0.78);
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.08);
        """)

        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(2)

        # Top: BuyVito + статус
        top = QHBoxLayout()
        top.setSpacing(6)
        title = QLabel("BuyVito")
        title.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        top.addWidget(title)

        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color: {TEXT3}; background: transparent; font-size: 9px;")
        top.addWidget(self.dot)

        self.status_lbl = QLabel("выкл")
        self.status_lbl.setFont(QFont(FONT, F_TINY, QFont.Weight.DemiBold))
        self.status_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        top.addWidget(self.status_lbl)
        top.addStretch()

        # Кнопка закрытия HUD
        close_btn = QPushButton("×")
        close_btn.setFixedSize(16, 16)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {TEXT3};
                border: none; font-size: 12px; }}
            QPushButton:hover {{ color: {TEXT}; }}
        """)
        close_btn.clicked.connect(self.hide)
        top.addWidget(close_btn)
        lay.addLayout(top)

        # Stats line: лотов · куплено · трачено
        self.stats_lbl = QLabel("—")
        self.stats_lbl.setFont(QFont(FONT, F_TINY))
        self.stats_lbl.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(self.stats_lbl)

        # Last purchase
        self.last_lbl = QLabel("")
        self.last_lbl.setFont(QFont(FONT, F_TINY))
        self.last_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        self.last_lbl.setWordWrap(False)
        lay.addWidget(self.last_lbl)

        # Drag tracking
        self._drag_pos: QPoint | None = None

        # Periodic refresh
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(1000)

    def _refresh(self):
        try:
            main = self.main
            auto = bool(getattr(main, "_auto", False))
            sniper = getattr(main, "sniper", None)
            sniper_on = bool(getattr(sniper, "active", False)) if sniper else False
            n_lots = len(getattr(main, "_lots", []) or [])

            # Status
            if auto and sniper_on:
                self.status_lbl.setText("автоскупка")
                self.status_lbl.setStyleSheet(
                    f"color: {SUCCESS}; background: transparent;")
                self.dot.setStyleSheet(
                    f"color: {SUCCESS}; background: transparent; font-size: 9px;")
            elif auto:
                self.status_lbl.setText("сканер")
                self.status_lbl.setStyleSheet(
                    f"color: {ACCENT}; background: transparent;")
                self.dot.setStyleSheet(
                    f"color: {ACCENT}; background: transparent; font-size: 9px;")
            else:
                self.status_lbl.setText("выкл")
                self.status_lbl.setStyleSheet(
                    f"color: {TEXT3}; background: transparent;")
                self.dot.setStyleSheet(
                    f"color: {TEXT3}; background: transparent; font-size: 9px;")

            # Today stats
            try:
                from core.session_stats import get_stats
                st = get_stats().today()
                spent_str = f"{st.spent:,}".replace(",", " ")
                self.stats_lbl.setText(
                    f"{n_lots} лотов · сегодня {st.bought} × {spent_str}$")
            except Exception:
                self.stats_lbl.setText(f"{n_lots} лотов")

            # Last purchase
            try:
                if sniper and sniper.purchases:
                    p = sniper.purchases[-1]
                    pname = (p.name or "")[:20]
                    pprice = f"{p.price:,}".replace(",", " ") if p.price else ""
                    import time
                    ago = int(time.time() - p.timestamp)
                    if ago < 60:
                        ago_s = f"{ago}с"
                    elif ago < 3600:
                        ago_s = f"{ago // 60}м"
                    else:
                        ago_s = f"{ago // 3600}ч"
                    self.last_lbl.setText(f"{pname} · {pprice}$ · {ago_s}")
                else:
                    self.last_lbl.setText("покупок нет")
            except Exception:
                self.last_lbl.setText("")
        except Exception:
            pass

    # ── Drag ──
    def mousePressEvent(self, e: QMouseEvent):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e: QMouseEvent):
        if self._drag_pos is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)
            e.accept()

    def mouseReleaseEvent(self, e: QMouseEvent):
        self._drag_pos = None
