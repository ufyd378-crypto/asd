"""

Sniper page — add rules, calibrate, manage auto-buy, view history.

"""

import time

from PyQt6.QtWidgets import *

from PyQt6.QtCore import *

from PyQt6.QtGui import *

from .theme import *

from .widgets import GhostButton, PulsingDot

from .calibration_dialog import CalibrationDialog





class SniperPage(QWidget):

    # Thread-safe сигналы для обновления UI из потока покупки

    sig_refresh_history = pyqtSignal()

    sig_refresh_rules = pyqtSignal()



    def __init__(self, sniper, parent=None):

        super().__init__(parent)

        self.sniper = sniper

        self.setStyleSheet("background: transparent;")



        # Подключаем сигналы

        self.sig_refresh_history.connect(self._refresh_history)

        self.sig_refresh_rules.connect(self._refresh)



        # Получаем уведомления о новых покупках через сигнал (thread-safe)

        prev_logged = sniper.on_purchase_logged

        def _wrap(p, _prev=prev_logged):

            try: _prev(p)

            except: pass

            try:

                self.sig_refresh_history.emit()

            except Exception:

                pass

        sniper.on_purchase_logged = _wrap



        lay = QVBoxLayout(self)

        lay.setContentsMargins(SP_XL, SP_LG, SP_XL, SP_LG)

        lay.setSpacing(SP_MD)



        # ── Header ──

        header = QHBoxLayout()

        info = QLabel("Добавляйте товары на скупку из вкладки «База»")

        info.setFont(QFont(FONT, F_TITLE, QFont.Weight.DemiBold))

        info.setStyleSheet(f"color: {TEXT}; background: transparent;")

        header.addWidget(info)

        header.addStretch()



        self.dot = PulsingDot(SUCCESS if sniper.active else TEXT3)

        header.addWidget(self.dot)



        self.status_lbl = QLabel("активен" if sniper.active else "выкл")

        self.status_lbl.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))

        self.status_lbl.setStyleSheet(

            f"color: {SUCCESS if sniper.active else TEXT3}; background: transparent;")

        header.addWidget(self.status_lbl)



        header.addSpacing(SP_SM)

        toggle = GhostButton("вкл/выкл")

        toggle.clicked.connect(self._toggle)

        header.addWidget(toggle)

        lay.addLayout(header)



        # ── Readiness checklist (показывает что нужно для работы скупки) ──

        self.ready_lbl = QLabel("")

        self.ready_lbl.setFont(QFont(FONT, F_TINY))

        self.ready_lbl.setWordWrap(True)

        self.ready_lbl.setStyleSheet(f"color: {WARN}; background: transparent;")

        lay.addWidget(self.ready_lbl)



        # ── Calibration row ──

        cal_row = QFrame()

        cal_row.setFixedHeight(46)

        cal_row.setStyleSheet(

            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px;")

        crl = QHBoxLayout(cal_row)

        crl.setContentsMargins(14, 0, 10, 0)



        col = QVBoxLayout()

        col.setSpacing(0)

        cal_title = QLabel("Калибровка скупки")

        cal_title.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))

        cal_title.setStyleSheet(f"color: {TEXT}; background: transparent;")

        col.addWidget(cal_title)

        self.cal_status = QLabel("")

        self.cal_status.setFont(QFont(FONT, F_TINY))

        col.addWidget(self.cal_status)

        crl.addLayout(col, 1)



        cal_btn = QPushButton("Калибровать")

        cal_btn.setFixedHeight(28)

        cal_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        cal_btn.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};

                border: none; border-radius: 8px; padding: 0 14px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.09); color: {TEXT}; }}

        """)

        cal_btn.clicked.connect(self._open_calibration)

        crl.addWidget(cal_btn)



        test_btn = QPushButton("Тест")

        test_btn.setFixedHeight(28)

        test_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        test_btn.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};

                border: none; border-radius: 8px; padding: 0 14px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.09); color: {TEXT}; }}

        """)

        test_btn.clicked.connect(self._test_buy)

        crl.addWidget(test_btn)



        diag_btn = QPushButton("Диагностика")

        diag_btn.setFixedHeight(28)

        diag_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        diag_btn.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};

                border: none; border-radius: 8px; padding: 0 14px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.09); color: {TEXT}; }}

        """)

        diag_btn.clicked.connect(self._diagnose)

        crl.addWidget(diag_btn)



        show_btn = QPushButton("Показать точки")

        show_btn.setFixedHeight(28)

        show_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        show_btn.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};

                border: none; border-radius: 8px; padding: 0 14px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.09); color: {TEXT}; }}

        """)

        show_btn.clicked.connect(self._show_calibration_overlay)

        crl.addWidget(show_btn)

        lay.addWidget(cal_row)



        # ── Тайминги (открывает диалог настроек) ──

        timing_row = QFrame()

        timing_row.setFixedHeight(38)

        timing_row.setStyleSheet(

            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px;")

        trl = QHBoxLayout(timing_row)

        trl.setContentsMargins(14, 0, 10, 0)

        trl.setSpacing(SP_SM)



        timing_lbl = QLabel("Тайминги покупки")

        timing_lbl.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))

        timing_lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")

        trl.addWidget(timing_lbl)



        timing_hint = QLabel("настрой задержки между кликами")

        timing_hint.setFont(QFont(FONT, F_TINY))

        timing_hint.setStyleSheet(f"color: {TEXT3}; background: transparent;")

        trl.addWidget(timing_hint)



        trl.addStretch()



        timing_btn = QPushButton("Настроить")

        timing_btn.setFixedHeight(28)

        timing_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        timing_btn.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};

                border: none; border-radius: 8px; padding: 0 14px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.09); color: {TEXT}; }}

        """)

        timing_btn.clicked.connect(self._open_timings_dialog)

        trl.addWidget(timing_btn)

        lay.addWidget(timing_row)



        # ── Rules list header ──

        rules_label = QLabel("Товары на скупке")

        rules_label.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.DemiBold))

        rules_label.setStyleSheet(f"color: {TEXT}; background: transparent;")

        lay.addWidget(rules_label)



        # ── Rules scroll ──

        scroll = QScrollArea()

        scroll.setWidgetResizable(True)

        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scroll.setMaximumHeight(220)

        scroll.setStyleSheet("""

            QScrollArea { background: transparent; border: none; }

            QScrollBar:vertical { background: transparent; width: 4px; margin: 8px 0; }

            QScrollBar::handle:vertical { background: rgba(255,255,255,0.10); border-radius: 2px; min-height: 30px; }

            QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.18); }

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

        """)

        self.rules_widget = QWidget()

        self.rules_widget.setStyleSheet("background: transparent;")

        self.rules_layout = QVBoxLayout(self.rules_widget)

        self.rules_layout.setContentsMargins(0, 0, 0, 0)

        self.rules_layout.setSpacing(SP_XS)

        self.rules_layout.addStretch()

        scroll.setWidget(self.rules_widget)

        lay.addWidget(scroll)



        # ── History block ──

        hist_row = QHBoxLayout()

        hist_label = QLabel("�стория покупок")

        hist_label.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.DemiBold))

        hist_label.setStyleSheet(f"color: {TEXT}; background: transparent;")

        hist_row.addWidget(hist_label)

        hist_row.addStretch()

        self.hist_count = QLabel("0")

        self.hist_count.setFont(QFont(FONT, F_TINY))

        self.hist_count.setStyleSheet(f"color: {TEXT3}; background: transparent;")

        hist_row.addWidget(self.hist_count)

        lay.addLayout(hist_row)



        hist_scroll = QScrollArea()

        hist_scroll.setWidgetResizable(True)

        hist_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        hist_scroll.setStyleSheet("""

            QScrollArea { background: transparent; border: none; }

            QScrollBar:vertical { background: transparent; width: 4px; margin: 8px 0; }

            QScrollBar::handle:vertical { background: rgba(255,255,255,0.10); border-radius: 2px; min-height: 30px; }

            QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.18); }

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

        """)

        self.hist_widget = QWidget()

        self.hist_widget.setStyleSheet("background: transparent;")

        self.hist_layout = QVBoxLayout(self.hist_widget)

        self.hist_layout.setContentsMargins(0, 0, 0, 0)

        self.hist_layout.setSpacing(2)

        self.hist_layout.addStretch()

        hist_scroll.setWidget(self.hist_widget)

        lay.addWidget(hist_scroll, 1)



        self._refresh()

        self._refresh_history()

        self._update_cal_status()



        # Периодически обновляем чеклист готовности (баланс, маркетплейс)

        self._status_timer = QTimer(self)

        self._status_timer.timeout.connect(self._update_ready_status)

        self._status_timer.start(3000)



    # ── Calibration ──

    def _open_calibration(self):

        dlg = CalibrationDialog(self.sniper, self)

        dlg.exec()

        self._update_cal_status()



    def _update_cal_status(self):

        if self.sniper.calibration.is_complete:

            self.cal_status.setText("������������� � 11 / 11 �����")

            self.cal_status.setStyleSheet(f"color: {SUCCESS}; background: transparent;")

        else:

            n = len(self.sniper.calibration.points)

            self.cal_status.setText(f"��������� ���������� � {n} / 11 �����")

            self.cal_status.setStyleSheet(f"color: {WARN}; background: transparent;")

        self._update_ready_status()



    def _update_ready_status(self):

        """Показывает что нужно для работы скупки."""

        # ── Сначала синхронизируем визуальный статус с реальным sniper.active ──
        # Sniper.active мог быть выключен извне (F9 toggle, лимит трат и т.д.)
        try:
            real_active = bool(self.sniper.active)
            if self.status_lbl.text() == "активен" and not real_active:
                self.status_lbl.setText("выкл")
                self.status_lbl.setStyleSheet(
                    f"color: {TEXT3}; background: transparent;")
                self.dot.set_color(TEXT3)
            elif self.status_lbl.text() == "выкл" and real_active:
                self.status_lbl.setText("активен")
                self.status_lbl.setStyleSheet(
                    f"color: {SUCCESS}; background: transparent;")
                self.dot.set_color(SUCCESS)
        except Exception:
            pass

        problems = []

        if not self.sniper.active:

            problems.append("включи скупку (кнопка «вкл/выкл» справа)")

        if not self.sniper.calibration.is_complete:

            problems.append("сделай калибровку (F10)")

        if not self.sniper.rules:

            problems.append("добавь товары через вкладку «База»")

        # Проверяем включён ли автоскан

        try:

            main = self.window()

            if hasattr(main, '_auto') and not main._auto:

                problems.append("включи авто-скан (F9)")

        except Exception:

            pass



        if problems:

            self.ready_lbl.setText("Для автоскупки нужно: " + " · ".join(problems))

            self.ready_lbl.setStyleSheet(f"color: {WARN}; background: transparent;")

        else:

            # Всё готово — показываем балансы и состояние маркетплейса

            # �З КЕША MemoryWatcher (без блокирующего скана памяти)

            try:

                from core.mem_watcher import get_watcher

                from core.mem_player import MARKETPLACE_CATEGORIES

                watcher = get_watcher()

                state = watcher.get() if watcher else {}

                cash = state.get("cash")

                card = state.get("card")

                market = state.get("market")



                parts = ["Готово к работе"]

                if card is not None:

                    card_str = f"{card:,}".replace(",", " ")

                    parts.append(f"карта: {card_str}$")

                else:

                    parts.append("карта: проверь в ATM")

                if cash is not None:

                    cash_str = f"{cash:,}".replace(",", " ")

                    parts.append(f"наличные: {cash_str}$")

                if market is not None:

                    cat_name = MARKETPLACE_CATEGORIES.get(market['category_id'], f"кат.{market['category_id']}")

                    parts.append(f"маркет: {cat_name}")

                else:

                    parts.append("маркет НЕ открыт")

                self.ready_lbl.setText(" · ".join(parts))

                self.ready_lbl.setStyleSheet(f"color: {SUCCESS}; background: transparent;")

            except Exception:

                self.ready_lbl.setText("Готово к работе — ожидаем подходящий лот")

                self.ready_lbl.setStyleSheet(f"color: {SUCCESS}; background: transparent;")



    def _test_buy(self):

        """Проверка калибровки — проходит весь цикл (lot1 → купить → подтвердить → назад).

        �спользует ту же smart-detection кнопки что и реальная покупка."""

        import threading, time

        import pyautogui



        if not self.sniper.calibration.is_complete:

            self.cal_status.setText("сначала откалибруй (12 точек)")

            self.cal_status.setStyleSheet(f"color: {ERROR}; background: transparent;")

            return



        cal = self.sniper.calibration



        def run():

            try:

                orig = pyautogui.position()

            except Exception:

                orig = None

            try:

                time.sleep(2.0)  # время переключиться в игру



                # 1. Клик по лоту 1

                lot = cal.lot_position(0)

                if lot:

                    pyautogui.click(lot[0], lot[1])

                    time.sleep(0.55)



                # 1.5. Клик по скроллбару для нормализации позиции кнопки

                sc = cal.scroll_click()

                if sc:

                    pyautogui.click(sc[0], sc[1])

                    time.sleep(0.30)



                # 2. Кнопка купить (после скролла она в фиксированной позиции)

                target = self.sniper._pick_buy_button(None)

                if target:

                    pyautogui.click(target[0], target[1])

                    time.sleep(0.45)



                # 3. Подтвердить

                conf = cal.confirm_button()

                if conf:

                    pyautogui.click(conf[0], conf[1])

                    time.sleep(0.4)



                # 4. Назад

                back = cal.back_button()

                if back:

                    pyautogui.click(back[0], back[1])

                    time.sleep(0.25)



                if orig:

                    pyautogui.moveTo(orig.x, orig.y)

            except Exception as e:

                print(f"[test_buy] {e}")



        self.cal_status.setText("тест: переключайся в игру (2 сек)…")

        self.cal_status.setStyleSheet(f"color: {ACCENT}; background: transparent;")

        threading.Thread(target=run, daemon=True).start()

        QTimer.singleShot(5000, self._update_cal_status)



    def _open_timings_dialog(self):

        """Открывает диалог настройки всех таймингов скупки."""

        from .timings_dialog import TimingsDialog

        dlg = TimingsDialog(self)

        dlg.exec()



    def _show_calibration_overlay(self):

        """Открывает прозрачный оверлей поверх игры с кружочками всех точек."""

        if not self.sniper.calibration.points:

            self.cal_status.setText("сначала откалибруй (12 точек)")

            self.cal_status.setStyleSheet(f"color: {ERROR}; background: transparent;")

            return

        from .calibration_overlay import CalibrationOverlay

        # Сохраняем как атрибут чтобы не было garbage collected

        self._overlay = CalibrationOverlay(self.sniper.calibration)

        self._overlay.show()

        # Прячем главное окно BuyVito чтобы не загораживать игру

        try:

            main = self.window()

            main.setWindowOpacity(0.0)

            QTimer.singleShot(8200, lambda: main.setWindowOpacity(1.0))

        except Exception:

            pass



    def _diagnose(self):

        """Показывает причину почему скупка не покупает текущие лоты."""

        try:

            main = self.window()

            # �спользуем visible_lots если есть (8 на экране), иначе fallback _lots

            lots = getattr(main, '_visible_lots', None) or getattr(main, '_lots', [])

        except Exception:

            lots = []



        # ── Состояние игрока (из кеша watcher, без блокирующего скана) ──

        from core.mem_watcher import get_watcher

        from core.mem_player import MARKETPLACE_CATEGORIES

        watcher = get_watcher()

        wstate = watcher.get() if watcher else {}

        cash = wstate.get("cash")

        card = wstate.get("card")

        mstate = wstate.get("market")



        header_lines = []

        if card is not None:

            card_str = f"{card:,}".replace(",", " ")

            header_lines.append(f"💳 Карта (с неё списываются покупки 5VITO): {card_str}$")

        else:

            header_lines.append("💳 Карта: не известно (нужно проверить через ATM в игре хотя бы раз)")

        if cash is not None:

            cash_str = f"{cash:,}".replace(",", " ")

            header_lines.append(f"💵 Наличные (информативно): {cash_str}$")

        else:

            header_lines.append("💵 Наличные: не удалось прочитать")

        if mstate is not None:

            cat = MARKETPLACE_CATEGORIES.get(mstate['category_id'], f"кат.{mstate['category_id']}")

            search = mstate['search'] or '—'

            header_lines.append(f"🛒 Маркетплейс ОТКРЫТ: «{cat}», поиск: «{search}»")

        else:

            header_lines.append("🛒 Маркетплейс ЗАКРЫТ (или не загружен)")

        header_lines.append("")



        if not lots:

            self._show_diag_dialog("Нет данных", header_lines + [

                "Список лотов пуст. Это значит:",

                "  · авто-скан выключен (нажми F9)",

                "  · игра не открыта или маркетплейс не загружен",

                "",

                "Сделай разовый скан (F7) чтобы загрузить лоты.",

            ])

            return



        diagnosis = self.sniper.diagnose_lots(lots)

        if not diagnosis:

            lines = header_lines + [f"Активных правил: {len(self.sniper.rules)}",

                                     f"Лотов в списке: {len(lots)}", ""]

            lines.append("Сейчас в первых 8 лотах:")

            for i, lot in enumerate(lots[:8]):

                lines.append(f"  #{i+1}: {lot.name[:35]} · {lot.price}$ · {lot.image}")

            lines.append("")

            lines.append("Ни один лот не совпадает с правилами по имени/image.")

        else:

            lines = header_lines + [f"Лотов в списке: {len(lots)}", ""]

            lines.extend(diagnosis)

            lines.append("")

            lines.append("Первые 8 лотов:")

            for i, lot in enumerate(lots[:8]):

                lines.append(f"  #{i+1}: {lot.name[:35]} · {lot.price}$ · {lot.image[:25]}")



        self._show_diag_dialog("Диагностика скупки", lines)



    def _show_diag_dialog(self, title: str, lines: list[str]):

        from PyQt6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout as VL

        dlg = QDialog(self, Qt.WindowType.FramelessWindowHint)

        dlg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        dlg.setFixedSize(520, 380)

        center = self.mapToGlobal(self.rect().center())

        dlg.move(center.x() - 260, center.y() - 190)



        box = QFrame(dlg)

        box.setGeometry(0, 0, 520, 380)

        box.setStyleSheet(f"background: rgba(10,10,14,0.96); border-radius: 14px;")



        layout = VL(box)

        layout.setContentsMargins(20, 16, 20, 16)

        layout.setSpacing(10)



        t = QLabel(title)

        t.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.Bold))

        t.setStyleSheet(f"color: {TEXT}; background: transparent;")

        layout.addWidget(t)



        txt = QPlainTextEdit()

        txt.setReadOnly(True)

        txt.setPlainText("\n".join(lines))

        txt.setStyleSheet(f"""

            QPlainTextEdit {{

                background: rgba(255,255,255,0.03); color: {TEXT};

                border: none; border-radius: 8px; padding: 8px;

                font-family: 'Consolas', monospace; font-size: 8pt;

            }}

        """)

        layout.addWidget(txt, 1)



        close = QPushButton("Закрыть")

        close.setCursor(Qt.CursorShape.PointingHandCursor)

        close.setStyleSheet(f"""

            QPushButton {{ background: rgba(255,255,255,0.06); color: {TEXT};

                border: none; border-radius: 7px; padding: 6px 16px; }}

            QPushButton:hover {{ background: rgba(255,255,255,0.1); }}

        """)

        close.clicked.connect(dlg.accept)

        h = QHBoxLayout()

        h.addStretch()

        h.addWidget(close)

        layout.addLayout(h)



        dlg.exec()



    # ── Toggle ──

    def _toggle(self):

        self.sniper.active = not self.sniper.active

        active = self.sniper.active

        self.status_lbl.setText("активен" if active else "выкл")

        self.status_lbl.setStyleSheet(

            f"color: {SUCCESS if active else TEXT3}; background: transparent;")

        self.dot.set_color(SUCCESS if active else TEXT3)

        # ── При включении скупки — автоматически включаем сканер (F9) ──
        # Скупка без скана бесполезна — нечего проверять.
        if active:
            try:
                main = self.window()
                if hasattr(main, '_auto') and not main._auto:
                    if hasattr(main, '_toggle'):
                        main._toggle()
            except Exception:
                pass

        self._update_ready_status()

        # При включении — сразу проверяем текущий список лотов на совпадения

        if active:

            try:

                main = self.window()

                if hasattr(main, '_check_sniper'):

                    main._check_sniper()

            except Exception:

                pass



    # ── Rules list ──

    def _refresh(self):

        while self.rules_layout.count() > 1:

            it = self.rules_layout.takeAt(0)

            if it.widget():

                it.widget().deleteLater()



        if not self.sniper.rules:

            empty = QLabel("Список пуст. Добавьте товары через вкладку «База».")

            empty.setFont(QFont(FONT, F_SMALL))

            empty.setStyleSheet(f"color: {TEXT3}; background: transparent;")

            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

            self.rules_layout.insertWidget(0, empty)

            return



        for rule in self.sniper.rules:

            card = QFrame()

            card.setFixedHeight(42)

            card.setStyleSheet(f"""

                QFrame {{

                    background: rgba(255,255,255,0.03);

                    border-radius: {R_BTN}px;

                    border: none;

                }}

            """)

            cl = QHBoxLayout(card)

            cl.setContentsMargins(SP_MD, 0, SP_SM, 0)

            cl.setSpacing(SP_SM)



            # Картинка цвета/модели — чтобы видеть что именно покупаем

            img_label = QLabel()

            img_label.setFixedSize(28, 28)

            img_label.setStyleSheet("background: transparent;")

            cl.addWidget(img_label)

            if rule.image:

                from core.image_cache import download_async

                from core.mem_market import MarketLot as _ML

                # Соберём image_url через временный лот

                tmp = _ML(image=rule.image)

                url = tmp.image_url

                if url:

                    def _on_img(pil_img, lbl=img_label):

                        if pil_img and lbl:

                            from PyQt6.QtGui import QPixmap, QImage

                            from PIL.ImageQt import ImageQt

                            try:

                                qimg = ImageQt(pil_img.convert("RGBA"))

                                pixmap = QPixmap.fromImage(QImage(qimg))

                                lbl.setPixmap(pixmap.scaled(26, 26,

                                    Qt.AspectRatioMode.KeepAspectRatio,

                                    Qt.TransformationMode.SmoothTransformation))

                            except:

                                pass

                    download_async(url, _on_img, size=(32, 32))



            n = QLabel(rule.name)

            n.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))

            n.setStyleSheet(f"color: {TEXT}; background: transparent;")

            cl.addWidget(n, 1)



            if rule.size:

                sz = QLabel(rule.size)

                sz.setFont(QFont(FONT, F_TINY))

                sz.setFixedWidth(20)

                sz.setAlignment(Qt.AlignmentFlag.AlignCenter)

                sz.setStyleSheet(f"color: {TEXT2}; background: transparent;")

                cl.addWidget(sz)



            p = QLabel(f"≤ {rule.max_price:,}$".replace(",", " "))

            p.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))

            p.setStyleSheet(f"color: {SUCCESS}; background: transparent;")

            cl.addWidget(p)



            bc = QLabel(f"×{rule.bought_count}")

            bc.setFont(QFont(FONT, F_TINY))

            bc.setStyleSheet(f"color: {TEXT3}; background: transparent;")

            cl.addWidget(bc)



            d = QPushButton("✕")

            d.setFixedSize(20, 20)

            d.setCursor(Qt.CursorShape.PointingHandCursor)

            d.setStyleSheet(f"""

                QPushButton {{ background: transparent; color: {TEXT3};

                    border: none; font-size: 11px; }}

                QPushButton:hover {{ color: {ERROR}; }}

            """)

            d.clicked.connect(

                lambda _, rid=rule.id: (self.sniper.remove_rule(rid), self._refresh()))

            cl.addWidget(d)



            self.rules_layout.insertWidget(self.rules_layout.count() - 1, card)



    # ── Public refresh after add from DB ──

    def refresh(self):

        self._refresh()

        self._update_cal_status()

        self._update_ready_status()



    # ── History ──

    def _refresh_history(self):

        while self.hist_layout.count() > 1:

            it = self.hist_layout.takeAt(0)

            if it.widget():

                it.widget().deleteLater()



        items = list(reversed(self.sniper.purchases[-50:]))

        self.hist_count.setText(f"{len(self.sniper.purchases)}")



        if not items:

            empty = QLabel("Покупок ещё не было")

            empty.setFont(QFont(FONT, F_SMALL))

            empty.setStyleSheet(f"color: {TEXT3}; background: transparent;")

            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

            self.hist_layout.insertWidget(0, empty)

            return



        for p in items:

            row = QFrame()

            row.setFixedHeight(28)

            row.setStyleSheet("background: transparent;")

            rl = QHBoxLayout(row)

            rl.setContentsMargins(8, 0, 8, 0)

            rl.setSpacing(SP_SM)



            # Status indicator

            color = SUCCESS if p.status == "ok" else (WARN if "skipped" in p.status else ERROR)

            dot = QLabel("●")

            dot.setStyleSheet(f"color: {color}; background: transparent; font-size: 7px;")

            rl.addWidget(dot)



            # Time

            t = time.strftime("%H:%M:%S", time.localtime(p.timestamp))

            tl = QLabel(t)

            tl.setFont(QFont(FONT, F_TINY))

            tl.setStyleSheet(f"color: {TEXT3}; background: transparent;")

            tl.setFixedWidth(56)

            rl.addWidget(tl)



            # Name

            n = QLabel(p.name)

            n.setFont(QFont(FONT, F_SMALL))

            n.setStyleSheet(f"color: {TEXT}; background: transparent;")

            rl.addWidget(n, 1)



            # Price

            ptxt = f"{p.price:,}$".replace(",", " ") if p.price else ""

            pl = QLabel(ptxt)

            pl.setFont(QFont(FONT, F_SMALL, QFont.Weight.Bold))

            pl.setStyleSheet(f"color: {SUCCESS if p.status == 'ok' else TEXT2}; background: transparent;")

            rl.addWidget(pl)



            self.hist_layout.insertWidget(self.hist_layout.count() - 1, row)



