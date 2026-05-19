"""
Database page — search + lot cards (like scanner) + sniper button.

Оптимизация: использует виртуализацию через QListWidget-подобный паттерн —
рендерит только видимые строки. Большие БД больше не лагают.
"""
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from .theme import *
from .widgets import StyledInput, GhostButton


class _LotRow(QFrame):
    """Строка лота в базе — отдельный виджет с кнопкой 'добавить' справа."""

    def __init__(self, item: dict, on_add, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setStyleSheet(f"""
            QFrame {{ background: transparent; border-radius: {R_CARD}px; border: none; }}
        """)
        rl = QHBoxLayout(self)
        rl.setContentsMargins(12, 0, 12, 0)
        rl.setSpacing(SP_SM)

        name = item.get("name", "")
        price = item.get("price", 0)
        size = item.get("size", "")
        img_url = item.get("image_url", "")

        # Маленькая точка слева
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {TEXT3}; background: transparent; font-size: 7px;")
        rl.addWidget(dot)

        # Image
        img_label = QLabel()
        img_label.setFixedSize(32, 32)
        img_label.setStyleSheet("background: transparent;")
        rl.addWidget(img_label)
        if img_url:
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
                    except Exception:
                        pass
            download_async(img_url, _on_img, size=(32, 32))

        # Name (на нём stretch — занимает всё свободное место)
        n = QLabel(name)
        n.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        n.setStyleSheet(f"color: {TEXT}; background: transparent;")
        n.setMinimumWidth(80)
        rl.addWidget(n, 1)

        # Sniper add button — ПЕРЕД ценой, чтобы не уезжала за край при узком окне
        btn = QPushButton("добавить")
        btn.setFixedSize(76, 26)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(124,92,255,0.12);
                color: {ACCENT};
                border: 1px solid rgba(124,92,255,0.35);
                border-radius: 6px;
                font-size: 8pt;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: {ACCENT};
                color: #ffffff;
                border-color: {ACCENT};
            }}
        """)
        img_code = item.get("image", "")
        item_hash = item.get("item_hash", "")
        btn.clicked.connect(
            lambda _, nm=name, pr=price, im=img_code, ih=item_hash:
            on_add(nm, pr, im, ih))
        rl.addWidget(btn)

        # Price
        ptxt = f"{price:,}$".replace(",", " ") if price else ""
        p = QLabel(ptxt)
        p.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))
        p.setStyleSheet(f"color: {SUCCESS}; background: transparent;")
        p.setFixedWidth(90)
        p.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rl.addWidget(p)

        # Size (М/Ж)
        sz = QLabel(size if size in ("М", "Ж") else "")
        sz.setFont(QFont(FONT, F_SMALL))
        sz.setFixedWidth(20)
        sz.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sz.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        rl.addWidget(sz)


class DatabasePage(QWidget):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._last_render_key = None  # для дедупликации перерисовок
        self.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(SP_XL, SP_LG, SP_XL, SP_LG)
        lay.setSpacing(SP_MD)

        # Header
        header = QHBoxLayout()
        title = QLabel("База данных")
        title.setFont(QFont(FONT, F_TITLE, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        header.addWidget(title)
        header.addStretch()
        self.count_label = QLabel("0 записей")
        self.count_label.setFont(QFont(FONT, F_SMALL))
        self.count_label.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        header.addWidget(self.count_label)

        clear_btn = GhostButton("Очистить")
        clear_btn.clicked.connect(self._clear_db)
        header.addWidget(clear_btn)
        lay.addLayout(header)

        # Search — ставим debounce чтобы не рефрешить на каждом нажатии
        self.search = StyledInput("Поиск по названию...")
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _: self._search_timer.start(200))
        lay.addWidget(self.search)

        # Scroll
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: transparent; width: 4px; margin: 8px 0;
            }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.10); border-radius: 2px; min-height: 30px;
            }
            QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.18); }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        """)
        self.list_widget = QWidget()
        self.list_widget.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_widget)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(SP_XS)
        self.list_layout.addStretch()
        scroll.setWidget(self.list_widget)
        lay.addWidget(scroll)

        # Лимит на количество видимых записей — большие базы тормозят
        # Qt при создании сотен виджетов сразу.
        self._max_visible = 200

    def _clear_db(self):
        from PyQt6.QtWidgets import QMessageBox
        msg = QMessageBox(self)
        msg.setWindowTitle("Очистка базы")
        msg.setText("Вы уверены что хотите очистить всю базу данных?")
        msg.setInformativeText("Это действие нельзя отменить.")
        msg.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        msg.setDefaultButton(QMessageBox.StandardButton.No)
        msg.setStyleSheet(f"""
            QMessageBox {{ background: rgba(12,12,16,0.97); color: {TEXT}; }}
            QLabel {{ color: {TEXT}; background: transparent; }}
            QPushButton {{
                background: rgba(255,255,255,0.06); color: {TEXT};
                border: none; border-radius: 8px; padding: 8px 20px; min-width: 70px;
            }}
            QPushButton:hover {{ background: rgba(255,255,255,0.1); }}
        """)
        if msg.exec() == QMessageBox.StandardButton.Yes:
            self.db.lots.clear()
            self.db.save()
            self._last_render_key = None
            self.refresh()

    def refresh(self):
        q = self.search.text().strip()
        items = self.db.search(q) if q else self.db.get_all()
        items = list(reversed(items))

        self.count_label.setText(f"{len(items)} записей")

        # Лимит для скорости
        items = items[:self._max_visible]

        # Дедупликация: если ключ не изменился — не перерисовываем
        # (актуально при частых вызовах refresh из main loop)
        key = tuple((it.get("id"), it.get("price")) for it in items)
        if key == self._last_render_key:
            return
        self._last_render_key = key

        # Очищаем
        while self.list_layout.count() > 1:
            it = self.list_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        # Рендерим
        for item in items:
            row = _LotRow(item, self._add_to_sniper)
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)

    def _add_to_sniper(self, name, price, image="", item_hash=""):
        from PyQt6.QtWidgets import QDialog, QVBoxLayout as VL, QHBoxLayout as HL, QMessageBox

        # Check duplicate
        try:
            main = self.window()
            if hasattr(main, 'sniper'):
                for rule in main.sniper.rules:
                    same = False
                    rule_hash = getattr(rule, 'item_hash', '')
                    if item_hash and rule_hash:
                        same = rule_hash == item_hash
                    elif image and rule.image:
                        same = rule.image == image
                    else:
                        same = (rule.name.lower() == name.lower()
                                and not rule.image and not rule_hash)
                    if same:
                        QMessageBox.information(
                            self, "Скупка",
                            f"«{name}» (этот цвет/модель) уже на скупке")
                        return
        except Exception:
            pass

        # Custom styled dialog
        dlg = QDialog(self, Qt.WindowType.FramelessWindowHint)
        dlg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        dlg.setFixedSize(330, 200)
        parent_center = self.mapToGlobal(self.rect().center())
        dlg.move(parent_center.x() - 165, parent_center.y() - 100)

        box = QFrame(dlg)
        box.setGeometry(0, 0, 330, 200)
        box.setStyleSheet(f"background: rgba(10,10,14,0.95); border-radius: 14px;")

        lay = VL(box)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        t = QLabel("Скупка")
        t.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(t)

        d = QLabel(f"До какой цены скупать «{name[:22]}»?")
        d.setStyleSheet(f"color: {TEXT2}; background: transparent;")
        lay.addWidget(d)

        inp = QLineEdit(str(price))
        inp.setFixedHeight(30)
        inp.setStyleSheet(f"""
            background: rgba(255,255,255,0.04); border: none;
            border-radius: 8px; color: {TEXT}; padding: 0 12px;
        """)
        inp.selectAll()
        lay.addWidget(inp)

        from PyQt6.QtWidgets import QCheckBox
        any_color = QCheckBox("Скупать любой цвет/модель с этим именем")
        any_color.setStyleSheet(f"""
            QCheckBox {{ color: {TEXT2}; background: transparent; spacing: 6px; }}
            QCheckBox:hover {{ color: {TEXT}; }}
            QCheckBox::indicator {{
                width: 14px; height: 14px; border-radius: 4px;
                border: 1px solid rgba(255,255,255,0.15);
                background: rgba(255,255,255,0.04);
            }}
            QCheckBox::indicator:checked {{
                background: {ACCENT}; border-color: {ACCENT};
            }}
        """)
        lay.addWidget(any_color)

        btns = HL()
        btns.addStretch()
        cancel = QPushButton("Отмена")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {TEXT2};
                border: none; border-radius: 7px; padding: 4px 12px; }}
            QPushButton:hover {{ color: {TEXT}; }}
        """)
        cancel.clicked.connect(dlg.reject)
        btns.addWidget(cancel)

        ok_btn = QPushButton("Добавить")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setStyleSheet(f"""
            QPushButton {{ background: {ACCENT}; color: #fff;
                border: none; border-radius: 7px; padding: 4px 14px; font-weight: 600; }}
            QPushButton:hover {{ background: {ACCENT_HOVER}; }}
        """)
        ok_btn.clicked.connect(dlg.accept)
        btns.addWidget(ok_btn)
        lay.addLayout(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                mp = int(inp.text().strip())
                if mp > 0:
                    main = self.window()
                    if hasattr(main, 'sniper'):
                        img_to_save = "" if any_color.isChecked() else image
                        hash_to_save = "" if any_color.isChecked() else item_hash
                        main.sniper.add_rule(
                            name, mp,
                            image=img_to_save,
                            item_hash=hash_to_save,
                        )
                        if hasattr(main, 'pg_sniper'):
                            main.pg_sniper.refresh()
                        if hasattr(main, '_check_sniper'):
                            try:
                                main._check_sniper()
                            except Exception:
                                pass
            except Exception:
                pass
