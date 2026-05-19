"""
Settings page.
"""
import os
import json
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from .theme import *
from core.session_stats import get_stats
from core.sound import set_enabled as set_sound_enabled, is_enabled as is_sound_enabled


# Файлы которые сбрасываются по кнопке "Сбросить всё"
_RESET_FILES = [
    "logs/purchases.json",       # история покупок
    "logs/sniper_config.json",   # правила скупки
    "logs/lots_database.json",   # база лотов
    "logs/buy_pick.log",         # лог покупки
    "logs/main_errors.log",      # лог ошибок
    "logs/api_sniff.json",       # снифер
    "logs/hash_colors.json",     # кеш цветов
    "logs/sniper_timings.json",  # тайминги (вернутся к дефолтам)
]


class SettingsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(SP_XL, SP_LG, SP_XL, SP_LG)
        lay.setSpacing(SP_MD)

        title = QLabel("Настройки")
        title.setFont(QFont(FONT, F_TITLE, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(title)

        # ── Scan interval ──
        row = QFrame()
        row.setFixedHeight(50)
        row.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(14, 0, 14, 0)
        info = QVBoxLayout()
        info.setSpacing(0)
        lbl = QLabel("Интервал клика (мс)")
        lbl.setFont(QFont(FONT, F_BODY))
        lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info.addWidget(lbl)
        h = QLabel("Как часто кликать по кнопке обновления в 5VITO")
        h.setFont(QFont(FONT, F_TINY))
        h.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        info.addWidget(h)
        rl.addLayout(info, 1)
        self.interval_input = QLineEdit("33")
        self.interval_input.setFixedSize(60, 28)
        try:
            with open("logs/autoscan_config.json") as _f:
                _cfg = json.load(_f)
            _saved = _cfg.get("click_interval_ms")
            if isinstance(_saved, (int, float)):
                self.interval_input.setText(str(int(_saved)))
        except Exception:
            pass
        self.interval_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.interval_input.setStyleSheet(f"""
            background: rgba(255,255,255,0.04); border: none;
            border-radius: 6px; color: {TEXT}; font-size: 8pt;
        """)
        self.interval_input.editingFinished.connect(self._apply)
        rl.addWidget(self.interval_input)
        lay.addWidget(row)

        # ── Параллельность HTTP ──
        row2 = QFrame()
        row2.setFixedHeight(50)
        row2.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rl2 = QHBoxLayout(row2)
        rl2.setContentsMargins(14, 0, 14, 0)
        info2 = QVBoxLayout()
        info2.setSpacing(0)
        lbl2 = QLabel("Параллельных запросов")
        lbl2.setFont(QFont(FONT, F_BODY))
        lbl2.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info2.addWidget(lbl2)
        h2 = QLabel("сколько HTTP-запросов одновременно. больше = быстрее, но риск 429")
        h2.setFont(QFont(FONT, F_TINY))
        h2.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        info2.addWidget(h2)
        rl2.addLayout(info2, 1)
        self.concurrent_input = QLineEdit("16")
        self.concurrent_input.setFixedSize(60, 28)
        try:
            with open("logs/autoscan_config.json") as _f:
                _cfg = json.load(_f)
            _saved = _cfg.get("max_concurrent")
            if isinstance(_saved, (int, float)):
                self.concurrent_input.setText(str(int(_saved)))
        except Exception:
            pass
        self.concurrent_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.concurrent_input.setStyleSheet(f"""
            background: rgba(255,255,255,0.04); border: none;
            border-radius: 6px; color: {TEXT}; font-size: 8pt;
        """)
        self.concurrent_input.editingFinished.connect(self._apply)
        rl2.addWidget(self.concurrent_input)
        lay.addWidget(row2)

        # ── Лимит трат за день ──
        lay.addSpacing(SP_SM)
        stats = get_stats()
        spent_today = stats.today().spent
        bought_today = stats.today().bought

        row3 = QFrame()
        row3.setFixedHeight(54)
        row3.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rl3 = QHBoxLayout(row3)
        rl3.setContentsMargins(14, 0, 14, 0)
        info3 = QVBoxLayout()
        info3.setSpacing(0)
        lbl3 = QLabel("Лимит за день ($)")
        lbl3.setFont(QFont(FONT, F_BODY))
        lbl3.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info3.addWidget(lbl3)
        spent_str = f"{spent_today:,}".replace(",", " ")
        self.stats_today_lbl = QLabel(
            f"сегодня: {bought_today} лотов на {spent_str}$ · 0 = без лимита")
        self.stats_today_lbl.setFont(QFont(FONT, F_TINY))
        self.stats_today_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        info3.addWidget(self.stats_today_lbl)
        rl3.addLayout(info3, 1)
        self.limit_input = QLineEdit(str(stats.daily_limit))
        self.limit_input.setFixedSize(110, 28)
        self.limit_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.limit_input.setStyleSheet(f"""
            background: rgba(255,255,255,0.04); border: none;
            border-radius: 6px; color: {TEXT}; font-size: 8pt;
        """)
        self.limit_input.editingFinished.connect(self._apply_limit)
        rl3.addWidget(self.limit_input)
        lay.addWidget(row3)

        # ── Звук ──
        row4 = QFrame()
        row4.setFixedHeight(46)
        row4.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rl4 = QHBoxLayout(row4)
        rl4.setContentsMargins(14, 0, 14, 0)
        info4 = QVBoxLayout()
        info4.setSpacing(0)
        lbl4 = QLabel("Звук покупки")
        lbl4.setFont(QFont(FONT, F_BODY))
        lbl4.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info4.addWidget(lbl4)
        h4 = QLabel("короткий мажорный аккорд при удачной скупке")
        h4.setFont(QFont(FONT, F_TINY))
        h4.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        info4.addWidget(h4)
        rl4.addLayout(info4, 1)
        self.sound_chk = QCheckBox("вкл")
        self.sound_chk.setChecked(self._read_sound_enabled())
        self.sound_chk.setStyleSheet(f"""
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
        self.sound_chk.stateChanged.connect(self._apply_sound)
        rl4.addWidget(self.sound_chk)
        lay.addWidget(row4)

        # ── HUD над игрой ──
        row5 = QFrame()
        row5.setFixedHeight(46)
        row5.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rl5 = QHBoxLayout(row5)
        rl5.setContentsMargins(14, 0, 14, 0)
        info5 = QVBoxLayout()
        info5.setSpacing(0)
        lbl5 = QLabel("HUD над игрой")
        lbl5.setFont(QFont(FONT, F_BODY))
        lbl5.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info5.addWidget(lbl5)
        h5 = QLabel("маленький индикатор статуса поверх игры (можно перетаскивать)")
        h5.setFont(QFont(FONT, F_TINY))
        h5.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        info5.addWidget(h5)
        rl5.addLayout(info5, 1)
        self.hud_chk = QCheckBox("вкл")
        self.hud_chk.setChecked(self._read_hud_enabled())
        self.hud_chk.setStyleSheet(f"""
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
        self.hud_chk.stateChanged.connect(self._apply_hud)
        rl5.addWidget(self.hud_chk)
        lay.addWidget(row5)

        # ── Hotkeys ──
        lay.addSpacing(SP_SM)
        hk_title = QLabel("Горячие клавиши")
        hk_title.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.DemiBold))
        hk_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(hk_title)

        for key, desc in [("F7", "Разовый скан"),
                          ("F8", "Калибровка кнопки обновления"),
                          ("F9", "Авто-скан вкл/выкл"),
                          ("F10", "Калибровка скупки")]:
            r = QHBoxLayout()
            k = QLabel(key)
            k.setFont(QFont(FONT, F_BODY, QFont.Weight.Bold))
            k.setStyleSheet(f"color: {ACCENT}; background: transparent;")
            k.setFixedWidth(30)
            r.addWidget(k)
            d = QLabel(desc)
            d.setFont(QFont(FONT, F_BODY))
            d.setStyleSheet(f"color: {TEXT2}; background: transparent;")
            r.addWidget(d)
            r.addStretch()
            lay.addLayout(r)

        # ── Сброс всего ──
        lay.addSpacing(SP_LG)
        reset_title = QLabel("Сброс данных")
        reset_title.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.DemiBold))
        reset_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(reset_title)

        reset_row = QFrame()
        reset_row.setFixedHeight(54)
        reset_row.setStyleSheet(
            f"background: rgba(255,255,255,0.03); border-radius: {R_CARD}px; border: none;")
        rrl = QHBoxLayout(reset_row)
        rrl.setContentsMargins(14, 0, 10, 0)

        rinfo = QVBoxLayout()
        rinfo.setSpacing(0)
        rl_lbl = QLabel("Сбросить всё")
        rl_lbl.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        rl_lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        rinfo.addWidget(rl_lbl)
        rh = QLabel("история покупок, правила скупки, база лотов, логи и тайминги")
        rh.setFont(QFont(FONT, F_TINY))
        rh.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        rinfo.addWidget(rh)
        rrl.addLayout(rinfo, 1)

        reset_btn = QPushButton("Сбросить")
        reset_btn.setFixedHeight(30)
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(231,80,90,0.12);
                color: {ERROR};
                border: none;
                border-radius: 8px;
                padding: 0 16px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: rgba(231,80,90,0.20);
            }}
        """)
        reset_btn.clicked.connect(self._reset_all)
        rrl.addWidget(reset_btn)
        lay.addWidget(reset_row)

        lay.addStretch()

        # ── Apply button bottom-right ──
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        apply_btn = QPushButton("Применить")
        apply_btn.setFixedHeight(30)
        apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_btn.setStyleSheet(f"""
            QPushButton {{ background: rgba(255,255,255,0.05); color: {TEXT2};
                border: none; border-radius: 8px; padding: 0 16px; }}
            QPushButton:hover {{ background: rgba(255,255,255,0.08); color: {TEXT}; }}
        """)
        apply_btn.clicked.connect(self._apply)
        btn_row.addWidget(apply_btn)
        lay.addLayout(btn_row)

    def _read_sound_enabled(self) -> bool:
        try:
            with open("logs/autoscan_config.json") as f:
                cfg = json.load(f)
            return bool(cfg.get("sound_enabled", True))
        except Exception:
            return True

    def _read_hud_enabled(self) -> bool:
        try:
            with open("logs/autoscan_config.json") as f:
                cfg = json.load(f)
            return bool(cfg.get("hud_enabled", False))
        except Exception:
            return False

    def _apply_hud(self):
        val = bool(self.hud_chk.isChecked())
        try:
            os.makedirs("logs", exist_ok=True)
            cfg = {}
            try:
                cfg = json.load(open("logs/autoscan_config.json"))
            except Exception:
                pass
            cfg["hud_enabled"] = val
            with open("logs/autoscan_config.json", "w") as f:
                json.dump(cfg, f)
        except Exception:
            pass
        # Включаем/выключаем HUD у главного окна
        try:
            main = self.window()
            if val:
                if not hasattr(main, "_game_hud") or main._game_hud is None:
                    from .game_hud import GameHud
                    main._game_hud = GameHud(main)
                main._game_hud.show()
            else:
                if hasattr(main, "_game_hud") and main._game_hud is not None:
                    main._game_hud.hide()
        except Exception:
            pass

    def _apply_sound(self):
        val = bool(self.sound_chk.isChecked())
        set_sound_enabled(val)
        try:
            os.makedirs("logs", exist_ok=True)
            cfg = {}
            try:
                cfg = json.load(open("logs/autoscan_config.json"))
            except Exception:
                pass
            cfg["sound_enabled"] = val
            with open("logs/autoscan_config.json", "w") as f:
                json.dump(cfg, f)
        except Exception:
            pass

    def _apply_limit(self):
        try:
            txt = self.limit_input.text().replace(" ", "").replace(",", "")
            val = int(txt) if txt else 0
            val = max(0, min(1_000_000_000, val))
            self.limit_input.setText(str(val))
            stats = get_stats()
            stats.set_limit(val)
            # Обновляем подпись
            spent = stats.today().spent
            bought = stats.today().bought
            spent_str = f"{spent:,}".replace(",", " ")
            self.stats_today_lbl.setText(
                f"сегодня: {bought} лотов на {spent_str}$ · 0 = без лимита")
        except Exception:
            self.limit_input.setText(str(get_stats().daily_limit))

    def refresh_stats(self):
        """Вызывается извне когда сделана покупка — обновить ярлыки."""
        try:
            stats = get_stats()
            spent = stats.today().spent
            bought = stats.today().bought
            spent_str = f"{spent:,}".replace(",", " ")
            self.stats_today_lbl.setText(
                f"сегодня: {bought} лотов на {spent_str}$ · 0 = без лимита")
        except Exception:
            pass

    def _apply(self):
        try:
            val = int(self.interval_input.text())
            val = max(5, min(5000, val))
            self.interval_input.setText(str(val))
        except ValueError:
            val = 33
            self.interval_input.setText("33")
        try:
            cval = int(self.concurrent_input.text())
            cval = max(1, min(32, cval))
            self.concurrent_input.setText(str(cval))
        except ValueError:
            cval = 16
            self.concurrent_input.setText("16")
        try:
            os.makedirs("logs", exist_ok=True)
            cfg = {}
            try:
                cfg = json.load(open("logs/autoscan_config.json"))
            except Exception:
                pass
            cfg["click_interval_ms"] = val
            cfg["max_concurrent"] = cval
            with open("logs/autoscan_config.json", "w") as f:
                json.dump(cfg, f)
        except Exception:
            pass

    # ── Reset all ──
    def _reset_all(self):
        msg = QMessageBox(self)
        msg.setWindowTitle("Сброс всех данных")
        msg.setText("Сбросить ВСЁ?")
        msg.setInformativeText(
            "Будут удалены:\n"
            " · история покупок\n"
            " · правила скупки\n"
            " · база лотов\n"
            " · логи покупок и ошибок\n"
            " · тайминги вернутся к дефолтам\n\n"
            "Калибровка скупки сохранится. Это действие нельзя отменить."
        )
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
        if msg.exec() != QMessageBox.StandardButton.Yes:
            return

        # 1. Удаляем файлы на диске
        for path in _RESET_FILES:
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

        # 2. Сбрасываем состояние в памяти у уже созданных объектов
        try:
            main = self.window()
        except Exception:
            main = None

        if main is not None:
            # Sniper: правила, история, флаги
            sniper = getattr(main, "sniper", None)
            if sniper is not None:
                try:
                    sniper.active = False
                    sniper.is_buying = False
                    sniper.rules = []
                    sniper.purchases = []
                    sniper._next_id = 1
                    sniper._recent_buys = {}
                    sniper._last_buy_ts = 0.0
                    # Перечитываем тайминги (файл удалили — будут дефолты)
                    try:
                        from core.sniper import _load_timings
                        sniper._timings = _load_timings()
                    except Exception:
                        pass
                except Exception:
                    pass

            # БД лотов
            db = getattr(main, "db", None)
            if db is not None:
                try:
                    db.lots.clear()
                    if hasattr(db, "_dirty"):
                        db._dirty = False
                    if hasattr(db, "save"):
                        db.save()
                except Exception:
                    pass

            # Память сканера в main
            try:
                main._lots = []
                main._visible_lots = []
                main._ids = set()
                main._top = ""
            except Exception:
                pass

            # Обновляем UI скупки и базы
            try:
                if hasattr(main, "pg_sniper"):
                    main.pg_sniper.sig_refresh_rules.emit()
                    main.pg_sniper.sig_refresh_history.emit()
                    main.pg_sniper._update_cal_status()
            except Exception:
                pass
            try:
                if hasattr(main, "pg_database"):
                    main.pg_database._last_render_key = None
                    main.pg_database.refresh()
            except Exception:
                pass
            try:
                main.sig_update.emit()
            except Exception:
                pass

        # 3. Подтверждение
        ok = QMessageBox(self)
        ok.setWindowTitle("Готово")
        ok.setText("Все данные сброшены.")
        ok.setStandardButtons(QMessageBox.StandardButton.Ok)
        ok.setStyleSheet(f"""
            QMessageBox {{ background: rgba(12,12,16,0.97); color: {TEXT}; }}
            QLabel {{ color: {TEXT}; background: transparent; }}
            QPushButton {{
                background: rgba(255,255,255,0.06); color: {TEXT};
                border: none; border-radius: 8px; padding: 8px 20px; min-width: 70px;
            }}
            QPushButton:hover {{ background: rgba(255,255,255,0.1); }}
        """)
        ok.exec()
