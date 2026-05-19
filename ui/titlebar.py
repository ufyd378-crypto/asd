"""
Titlebar — merged with app, minimal, gray buttons right.
"""
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from .theme import *
from .widgets import PulsingDot


class TitleBar(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self._parent = parent
        self._drag = None
        self.setFixedHeight(52)
        self.setStyleSheet(f"background: transparent;")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 10, 0)
        lay.setSpacing(8)

        # Logo
        title = QLabel("BuyVito")
        title.setFont(QFont("Bounded", 40, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(title)

        lay.addStretch()

        # ── Live info: card balance + marketplace state ──
        self.info_lbl = QLabel("")
        self.info_lbl.setFont(QFont(FONT, F_SMALL))
        self.info_lbl.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(self.info_lbl)

        lay.addSpacing(12)

        # Status
        self.dot = PulsingDot("#6a9a7a")
        lay.addWidget(self.dot)

        self.status = QLabel("ready")
        self.status.setFont(QFont(FONT, F_SMALL))
        self.status.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(self.status)

        lay.addSpacing(12)

        # Minimize button
        min_btn = QPushButton("─")
        min_btn.setFixedSize(28, 28)
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {TEXT3};
                border: none;
                font-size: 12px;
            }}
            QPushButton:hover {{ color: {TEXT}; }}
        """)
        min_btn.clicked.connect(parent.showMinimized)
        lay.addWidget(min_btn)

        # Close button
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {TEXT3};
                border: none;
                font-size: 11px;
            }}
            QPushButton:hover {{ color: {ERROR}; }}
        """)
        close_btn.clicked.connect(parent.close)
        lay.addWidget(close_btn)

        # Live info updater (карта + маркет)
        self._info_timer = QTimer(self)
        self._info_timer.timeout.connect(self._update_info)
        self._info_timer.start(800)  # часто, но дешево — берём из shared dict
        self._update_info()

    def _update_info(self):
        """Обновляет надпись «карта 1.2M · маркет: Одежда · → Штаны CR Project».
        НИКАКИХ сканов памяти в Qt thread — берём готовое из MemoryWatcher."""
        try:
            from core.mem_watcher import get_watcher
            watcher = get_watcher()
            if watcher is None:
                return
            state = watcher.get()

            card = state.get("card")
            market = state.get("market")
            open_lot = state.get("open_lot")

            from core.mem_player import MARKETPLACE_CATEGORIES

            parts = []
            if card is not None:
                if card >= 1_000_000:
                    parts.append(f"💳 {card / 1_000_000:.1f}M$")
                elif card >= 1_000:
                    parts.append(f"💳 {card // 1000}K$")
                else:
                    parts.append(f"💳 {card}$")

            if market is not None:
                cat = MARKETPLACE_CATEGORIES.get(market['category_id'], '?')
                short = cat if len(cat) < 18 else cat[:16] + '…'
                parts.append(f"🛒 {short}")

                # Если юзер ищет конкретный hash — пытаемся резолвить в имя
                if open_lot and open_lot.get("hash"):
                    h = open_lot["hash"]
                    name = self._resolve_hash_to_name(h)
                    if name:
                        n = name if len(name) < 24 else name[:22] + '…'
                        parts.append(f"→ {n}")
                    else:
                        # Просто показываем hash в укороченном виде
                        parts.append(f"→ {h[:18]}")

            self.info_lbl.setText(" · ".join(parts) if parts else "")
        except Exception:
            pass

    def _resolve_hash_to_name(self, item_hash: str) -> str:
        """Пытается найти имя лота по itemHash в нашей БД."""
        try:
            db = getattr(self._parent, 'db', None)
            if db is None:
                return ""
            for lot in db.lots.values():
                if lot.get("item_hash") == item_hash:
                    return lot.get("name", "")
        except Exception:
            pass
        return ""

    def set_status(self, text: str, active: bool = False):
        self.status.setText(text)
        self.dot.set_color(SUCCESS if active else TEXT3)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self._parent.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag:
            self._parent.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None
