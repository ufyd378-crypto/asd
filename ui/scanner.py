"""
Scanner page — tabs: Лоты / Фильтры (full page switch).
"""
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from .theme import *
from .widgets import LotRow


class FilterCheckbox(QCheckBox):
    def __init__(self, text, checked=True, parent=None):
        super().__init__(text, parent)
        self.setChecked(checked)
        self.setFont(QFont(FONT, F_BODY))
        self.setStyleSheet(f"""
            QCheckBox {{ color: {TEXT2}; background: transparent; spacing: 8px; outline: none; }}
            QCheckBox:focus {{ outline: none; border: none; }}
            QCheckBox:hover {{ color: {TEXT}; }}
            QCheckBox::indicator {{
                width: 16px; height: 16px; border-radius: 5px;
                border: 1px solid rgba(255,255,255,0.1); background: rgba(255,255,255,0.04);
            }}
            QCheckBox::indicator:hover {{ border-color: rgba(255,255,255,0.3); }}
            QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
            QCheckBox::indicator:checked:hover {{ background: {ACCENT_HOVER}; }}
        """)


class TabButton(QPushButton):
    """Tab-style button for Лоты/Фильтры switch."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {TEXT2};
                border: none;
                border-radius: 8px;
                padding: 0 14px;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.06);
                color: {TEXT};
            }}
            QPushButton:checked {{
                background: rgba(255,255,255,0.08);
                color: {TEXT};
            }}
        """)


class ScannerPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(SP_XL, SP_LG, SP_XL, SP_LG)
        lay.setSpacing(SP_SM)

        # ── Header: tab buttons + status ──
        header = QHBoxLayout()

        self.tab_lots = TabButton("Лоты")
        self.tab_lots.setChecked(True)
        self.tab_lots.clicked.connect(lambda: self._switch_tab("lots"))
        header.addWidget(self.tab_lots)

        self.tab_filters = TabButton("Фильтры")
        self.tab_filters.clicked.connect(lambda: self._switch_tab("filters"))
        header.addWidget(self.tab_filters)

        header.addStretch()

        self.status_label = QLabel("F9 — запуск")
        self.status_label.setFont(QFont(FONT, F_SMALL))
        self.status_label.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        header.addWidget(self.status_label)
        lay.addLayout(header)

        # ── Stacked content ──
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background: transparent;")

        # Page 1: Lots feed
        self.lots_page = QWidget()
        self.lots_page.setStyleSheet("background: transparent;")
        lots_lay = QVBoxLayout(self.lots_page)
        lots_lay.setContentsMargins(0, 0, 0, 0)
        lots_lay.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: transparent;
                width: 4px;
                margin: 8px 0;
            }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.10);
                border-radius: 2px;
                min-height: 30px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(255,255,255,0.18);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        """)
        self.feed_widget = QWidget()
        self.feed_widget.setStyleSheet("background: transparent;")
        self.feed_layout = QVBoxLayout(self.feed_widget)
        self.feed_layout.setContentsMargins(0, 0, 0, 0)
        self.feed_layout.setSpacing(SP_XS)
        self.feed_layout.addStretch()
        scroll.setWidget(self.feed_widget)
        lots_lay.addWidget(scroll)

        # Page 2: Filters
        self.filters_page = QWidget()
        self.filters_page.setStyleSheet("background: transparent;")
        filters_lay = QVBoxLayout(self.filters_page)
        filters_lay.setContentsMargins(0, SP_LG, 0, 0)
        filters_lay.setSpacing(SP_MD)

        self.f_no_rent = FilterCheckbox("Без аренды", True)
        self.f_no_ads = FilterCheckbox("Без объявлений", True)
        self.f_no_female = FilterCheckbox("Без женских", True)
        self.f_no_houses = FilterCheckbox("Без домов/бизнесов", True)
        self.f_no_vehicles = FilterCheckbox("Без транспорта", False)
        self.f_only_clothes = FilterCheckbox("Только одежда", False)
        filters_lay.addWidget(self.f_no_rent)
        filters_lay.addWidget(self.f_no_ads)
        filters_lay.addWidget(self.f_no_female)
        filters_lay.addWidget(self.f_no_houses)
        filters_lay.addWidget(self.f_no_vehicles)
        filters_lay.addWidget(self.f_only_clothes)
        filters_lay.addStretch()

        self.stack.addWidget(self.lots_page)
        self.stack.addWidget(self.filters_page)
        lay.addWidget(self.stack)

    def _switch_tab(self, tab):
        if tab == "lots":
            self.stack.setCurrentIndex(0)
            self.tab_lots.setChecked(True)
            self.tab_filters.setChecked(False)
        else:
            self.stack.setCurrentIndex(1)
            self.tab_lots.setChecked(False)
            self.tab_filters.setChecked(True)

    def update_feed(self, lots):
        # Оптимизация: если топ-id и количество не изменились — пропускаем
        filtered = self._apply_filters(lots)
        new_ids = tuple((l.id, l.price) for l in filtered[:14])
        if getattr(self, '_last_feed_ids', None) == new_ids:
            return
        self._last_feed_ids = new_ids

        while self.feed_layout.count() > 1:
            it = self.feed_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for lot in filtered[:14]:
            row = LotRow(lot.name, lot.price, lot.size, lot.type, lot.image_url,
                         item_hash=getattr(lot, 'item_hash', ''))
            self.feed_layout.insertWidget(self.feed_layout.count() - 1, row)

    def _apply_filters(self, lots):
        result = []
        for lot in lots:
            if self.f_no_rent.isChecked() and "RENT" in lot.type:
                continue
            if self.f_no_ads.isChecked() and lot.type == "OTHER":
                continue
            if self.f_no_female.isChecked() and lot.size == "Ж":
                continue
            if self.f_no_houses.isChecked() and ("HOUSE" in lot.type or "BUSINESS" in lot.type):
                continue
            if self.f_no_vehicles.isChecked() and lot.type == "VEHICLE":
                continue
            if self.f_only_clothes.isChecked():
                if not (lot.type == "ITEM" and lot.image and lot.image.startswith("{C}")):
                    continue
            result.append(lot)
        return result
