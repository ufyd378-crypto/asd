"""
Sidebar navigation — minimal, with icons.
"""
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QLabel, QPushButton
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from .theme import *


class NavItem(QPushButton):
    def __init__(self, icon: str, label: str, parent=None):
        super().__init__(label, parent)
        self.setFont(QFont(FONT, F_BODY))
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {TEXT2};
                border: none;
                border-radius: {R_BTN}px;
                text-align: left;
                padding-left: 16px;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.05);
                color: {TEXT};
            }}
            QPushButton:checked {{
                background: rgba(255,255,255,0.06);
                color: {TEXT};
            }}
        """)


class Sidebar(QFrame):
    page_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(190)
        self.setStyleSheet(f"""
            background: rgba(10,10,14,0.5);
            border-right: 1px solid {BORDER};
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(SP_MD, SP_XL, SP_MD, 0)
        lay.setSpacing(SP_XS)

        # Nav items
        self._btns = {}
        items = [
            ("scanner", "", "Сканер"),
            ("database", "", "База"),
            ("sniper", "", "Скупка"),
            ("settings", "", "Настройки"),
        ]
        for key, icon, label in items:
            btn = NavItem(icon, label)
            btn.clicked.connect(lambda _, k=key: self._click(k))
            self._btns[key] = btn
            lay.addWidget(btn)

        lay.addStretch()

        # Footer
        footer = QLabel("@from_vinted")
        footer.setFont(QFont(FONT, 7))
        footer.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(footer)

    def _click(self, key):
        for k, b in self._btns.items():
            b.setChecked(k == key)
        self.page_changed.emit(key)

    def set_active(self, key):
        for k, b in self._btns.items():
            b.setChecked(k == key)
