"""
Reusable UI components — cards, badges, inputs, buttons.
"""
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from .theme import *


class Badge(QLabel):
    """Small colored badge (М/Ж, type, status)."""
    def __init__(self, text: str, color: str = ACCENT, parent=None):
        super().__init__(text, parent)
        self.setFont(QFont(FONT, 9, QFont.Weight.Bold))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(22, 18)
        self.setStyleSheet(f"""
            background: {color};
            color: #fff;
            border-radius: {R_BADGE}px;
            padding: 0 4px;
        """)


class PulsingDot(QLabel):
    """Animated status dot."""
    def __init__(self, color: str = SUCCESS, parent=None):
        super().__init__("●", parent)
        self._color = color
        self._on = True
        self.setFont(QFont(FONT, 8))
        self.setStyleSheet(f"color: {color}; background: transparent;")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pulse)
        self._timer.start(800)

    def _pulse(self):
        self._on = not self._on
        opacity = "1.0" if self._on else "0.4"
        self.setStyleSheet(f"color: {self._color}; background: transparent; opacity: {opacity};")

    def set_color(self, color: str):
        self._color = color
        self.setStyleSheet(f"color: {color}; background: transparent;")


class StyledInput(QLineEdit):
    """Styled text input."""
    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setFixedHeight(36)
        self.setFont(QFont(FONT, F_BODY))
        self.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(20,20,25,0.8);
                border: 1px solid {BORDER};
                border-radius: {R_INPUT}px;
                color: {TEXT};
                padding: 0 12px;
            }}
            QLineEdit:focus {{
                border-color: {ACCENT};
                background: rgba(25,25,32,0.9);
            }}
            QLineEdit::placeholder {{
                color: {TEXT3};
            }}
        """)


class AccentButton(QPushButton):
    """Primary action button."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        self.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT};
                color: #fff;
                border: none;
                border-radius: {R_BTN}px;
                padding: 0 18px;
            }}
            QPushButton:hover {{
                background: {ACCENT_HOVER};
            }}
            QPushButton:pressed {{
                background: #6548dd;
            }}
        """)


class GhostButton(QPushButton):
    """Secondary transparent button."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(QFont(FONT, F_SMALL))
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {TEXT2};
                border: none;
                border-radius: {R_BTN}px;
                padding: 0 12px;
            }}
            QPushButton:hover {{
                color: {TEXT};
            }}
        """)


class StatBlock(QFrame):
    """Compact stat display (number + label)."""
    def __init__(self, label: str, value: str = "0", color: str = ACCENT, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"""
            QFrame {{
                background: {CARD};
                border-radius: {R_CARD}px;
                border: 1px solid {BORDER};
            }}
            QFrame:hover {{
                border-color: {BORDER_HOVER};
            }}
        """)
        self.setFixedHeight(72)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)

        self._val = QLabel(value)
        self._val.setFont(QFont(FONT, 20, QFont.Weight.Bold))
        self._val.setStyleSheet(f"color: {TEXT}; background: transparent; letter-spacing: -0.5px;")
        lay.addWidget(self._val)

        lbl = QLabel(label)
        lbl.setFont(QFont(FONT, F_TINY))
        lbl.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(lbl)

        # Bottom accent line
        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(f"background: {color}; border: none; border-radius: 1px;")
        lay.addWidget(line)

    def set_value(self, v: str):
        self._val.setText(v)


class LotRow(QFrame):
    """Single lot in the feed — clean, no borders."""
    def __init__(self, name: str, price: int, size: str, lot_type: str,
                 image_url: str = "", item_hash: str = "", parent=None):
        super().__init__(parent)
        self._image_url = image_url
        self._item_hash = item_hash
        self.setFixedHeight(46)
        self.setStyleSheet(f"""
            QFrame {{
                background: {CARD};
                border-radius: {R_CARD}px;
                border: none;
            }}
        """)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(SP_SM)

        # Image (32x32)
        img_label = QLabel()
        img_label.setFixedSize(32, 32)
        img_label.setStyleSheet("background: transparent;")
        lay.addWidget(img_label)
        if image_url:
            from core.image_cache import download_async
            def _on_img(pil_img, lbl=img_label):
                if pil_img and lbl:
                    from PyQt6.QtGui import QPixmap, QImage
                    from PIL.ImageQt import ImageQt
                    try:
                        qimg = ImageQt(pil_img.convert("RGBA"))
                        pixmap = QPixmap.fromImage(QImage(qimg))
                        lbl.setPixmap(pixmap.scaled(28, 28,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation))
                    except:
                        pass
            download_async(image_url, _on_img, size=(32, 32))

        # Name
        n = QLabel(name)
        n.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        n.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(n, 1)

        # Price (always green)
        ptxt = f"{price:,}$".replace(",", " ") if price else ""
        p = QLabel(ptxt)
        p.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))
        p.setStyleSheet(f"color: {SUCCESS}; background: transparent;")
        p.setMinimumWidth(70)
        p.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(p)

        # Size after price
        sz_text = size if size in ("М", "Ж") else ""
        sz = QLabel(sz_text)
        sz.setFont(QFont(FONT, F_SMALL))
        sz.setFixedWidth(20)
        sz.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sz.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(sz)

        # Type — don't show at all (size is enough)
