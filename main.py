"""
BuyVito — main entry point.
Assembles UI components + scanner logic.
"""
import sys, os, time, json, threading
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFrame, QStackedWidget, QLabel
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QColor, QFontDatabase, QFont as QF

import keyboard, pyautogui

from ui.theme import *
from ui.titlebar import TitleBar
from ui.sidebar import Sidebar
from ui.scanner import ScannerPage
from ui.database import DatabasePage
from ui.sniper import SniperPage
from ui.settings import SettingsPage

from core.mem_market import (
    read_marketplace_from_memory, parse_marketplace_response,
    find_renderer_pids, MarketLot, _decode_mixed, _parse_lot_array, _region_cache,
)
from core.sniper import Sniper
from core.database import LotsDatabase

BASE_DIR = Path(__file__).parent
BG_PATH = str(BASE_DIR / "assets" / "bg.jpg").replace("\\", "/")


def parse_first_n(raw, n):
    import re
    text = _decode_mixed(raw)
    lots = []
    for m in re.finditer(r'\[(\d{7,}),', text):
        if len(lots) >= n: break
        s = m.start(); d = 0; e = s
        for i, c in enumerate(text[s:s+800]):
            if c == '[': d += 1
            elif c == ']':
                d -= 1
                if d == 0: e = s+i+1; break
        if e <= s: continue
        try:
            arr = json.loads(text[s:e])
            if isinstance(arr, list) and len(arr) >= 15:
                lot = _parse_lot_array(arr)
                if lot: lots.append(lot)
        except: continue
    return lots


class MainWindow(QMainWindow):
    sig_update = pyqtSignal()
    sig_hotkey = pyqtSignal(str)   # ретрансляция глобальных хоткеев в Qt thread
    sig_status = pyqtSignal(str, bool)  # ретрансляция статуса в titlebar из любого потока
    sig_set_opacity = pyqtSignal(float)  # установка прозрачности окна из любого потока

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(920, 660)
        self.setMinimumSize(780, 520)
        self.move(480, 80)

        # ── State ──
        self.sniper = Sniper()
        self.sniper.active = False
        # Загружаем конфиг звука
        try:
            from core.sound import set_enabled as _set_sound
            cfg = json.load(open("logs/autoscan_config.json"))
            _set_sound(bool(cfg.get("sound_enabled", True)))
        except Exception:
            pass
        # Sniper callbacks
        self.sniper.get_current_lots = lambda: self._visible_lots if self._visible_lots else self._lots[:8]
        self.sniper.read_fresh_lots = self._read_fresh_lots_now
        self.sniper.on_log = lambda msg: self._sniper_log(msg)
        self.sniper.on_buy = lambda lot, rule: self._on_sniper_buy(lot, rule)
        self.db = LotsDatabase()
        self._lots = []
        self._visible_lots = []  # снимок 8 лотов которые сейчас на экране
        self._ids = set()
        self._top = ""
        self._auto = False
        self._refresh_running = False  # фоновый клик по кнопке обновления
        self._last = ""
        self._stale = 0
        self._rx = 878
        self._ry = 75
        try:
            c = json.load(open("logs/autoscan_config.json"))
            self._rx = c.get("refresh_btn_x", 878)
            self._ry = c.get("refresh_btn_y", 75)
        except:
            pass

        # ── Build UI ──
        central = QWidget()
        central.setStyleSheet("background: transparent;")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Background — image + dark overlay with rounded corners
        container = QFrame()
        container.setObjectName("mainFrame")
        container.setStyleSheet("""
            #mainFrame {
                background: #0a0a0e;
                border-radius: 16px;
                border: 1px solid rgba(255,255,255,0.06);
            }
        """)
        root.addWidget(container)

        # Background image as QLabel
        from PyQt6.QtGui import QPixmap
        bg_label = QLabel(container)
        pixmap = QPixmap(BG_PATH)
        if not pixmap.isNull():
            bg_label.setPixmap(pixmap.scaled(
                920, 660, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation))
        bg_label.setScaledContents(True)
        bg_label.setGeometry(0, 0, 920, 660)
        bg_label.lower()

        # Dark overlay on top of image
        overlay_label = QLabel(container)
        overlay_label.setStyleSheet("background: rgba(6,6,10,0.80);")
        overlay_label.setGeometry(0, 0, 920, 660)

        # Store refs for resize
        self._bg_label = bg_label
        self._overlay_label = overlay_label

        # Content directly in container
        content = QVBoxLayout(container)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)

        # Titlebar
        self.titlebar = TitleBar(self)
        content.addWidget(self.titlebar)

        # Body
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # Sidebar
        self.sidebar = Sidebar()
        self.sidebar.page_changed.connect(self._nav)
        body.addWidget(self.sidebar)

        # Pages
        self.pages = QStackedWidget()
        self.pages.setStyleSheet("background: transparent;")

        self.pg_scanner = ScannerPage()
        self.pg_database = DatabasePage(self.db)
        self.pg_sniper = SniperPage(self.sniper)
        self.pg_settings = SettingsPage()

        # ── Game HUD (поверх игры) ──
        self._game_hud = None
        try:
            with open("logs/autoscan_config.json") as _f:
                _cfg = json.load(_f)
            if _cfg.get("hud_enabled", False):
                from ui.game_hud import GameHud
                self._game_hud = GameHud(self)
                self._game_hud.show()
        except Exception:
            pass

        self.pages.addWidget(self.pg_scanner)
        self.pages.addWidget(self.pg_database)
        self.pages.addWidget(self.pg_sniper)
        self.pages.addWidget(self.pg_settings)

        body.addWidget(self.pages)
        content.addLayout(body)

        # Init nav
        self.sidebar.set_active("scanner")

        # Signals
        self.sig_update.connect(self._on_update_throttled)
        self.sig_hotkey.connect(self._on_hotkey)
        self.sig_status.connect(self._on_status)
        self.sig_set_opacity.connect(self.setWindowOpacity)

        # Дроссель UI обновлений — рендер не чаще 5 раз/сек чтобы Qt не тормозил
        self._ui_dirty = False
        self._ui_throttle_timer = QTimer(self)
        self._ui_throttle_timer.setInterval(200)  # 200мс = 5 fps максимум
        self._ui_throttle_timer.timeout.connect(self._on_update_apply)
        self._ui_throttle_timer.start()

        # Отложенная запись БД на диск — каждые 2 сек если есть dirty
        self._db_flush_timer = QTimer(self)
        self._db_flush_timer.setInterval(2000)
        self._db_flush_timer.timeout.connect(lambda: self.db.flush())
        self._db_flush_timer.start()

        # Прокидываем функцию "временно спрятать окно" в sniper —
        # нужно чтобы ImageGrab не захватывал наше окно поверх игры.
        self.sniper.hide_window_for_pixel = lambda: self.sig_set_opacity.emit(0.0)
        self.sniper.show_window_after_pixel = lambda: self.sig_set_opacity.emit(1.0)

        # Hotkeys — все колбэки ТОЛЬКО emit сигнал.
        # Qt-логика выполняется в main thread через _on_hotkey.
        def _hk(key):
            print(f"[hotkey] {key} pressed", flush=True)
            self.sig_hotkey.emit(key)
        keyboard.on_press_key("f7",  lambda _: _hk("f7"))
        keyboard.on_press_key("f8",  lambda _: _hk("f8"))
        keyboard.on_press_key("f9",  lambda _: _hk("f9"))
        keyboard.on_press_key("f10", lambda _: _hk("f10"))

    # ── Navigation ──
    def _nav(self, key):
        idx = {"scanner": 0, "database": 1, "sniper": 2, "settings": 3}.get(key, 0)
        self.pages.setCurrentIndex(idx)
        if key == "database":
            self.pg_database.refresh()
        elif key == "sniper":
            self.pg_sniper.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        if hasattr(self, '_bg_label'):
            self._bg_label.setGeometry(0, 0, w, h)
            self._overlay_label.setGeometry(0, 0, w, h)


    # ── UI Update ──
    def _on_update_throttled(self):
        """Помечает UI как dirty — рендер пройдёт через _on_update_apply (5fps)."""
        self._ui_dirty = True

    def _on_update_apply(self):
        """Применяет UI обновление если есть изменения. Вызывается 5 раз/сек."""
        if not self._ui_dirty:
            return
        self._ui_dirty = False
        try:
            self.pg_scanner.update_feed(self._lots)
        except Exception:
            pass

    def _on_update(self):
        # Legacy метод — оставлен для совместимости
        self._on_update_throttled()

    def _on_hotkey(self, key: str):
        """Безопасный обработчик хоткеев в Qt thread."""
        try:
            if key == "f7":
                threading.Thread(target=self._scan, daemon=True).start()
            elif key == "f8":
                self._cal()
            elif key == "f9":
                self._toggle()
            elif key == "f10":
                self._open_sniper_calibration()
        except Exception as e:
            try:
                with open("logs/main_errors.log", "a", encoding="utf-8") as f:
                    import traceback
                    f.write(f"\n--- hotkey {key} ---\n{traceback.format_exc()}\n")
            except Exception:
                pass

    def _on_status(self, text: str, active: bool):
        """Thread-safe обновление titlebar."""
        try:
            self.titlebar.set_status(text, active)
        except Exception:
            pass

    def _filter_for_db(self, lots):
        """Применяет фильтры сканера. Используется и для UI, и для базы —
        чтобы было синхронно: то что видишь в сканере, то и попадает в базу."""
        return self.pg_scanner._apply_filters(lots)

    # ── Scanner Logic ──
    def _scan(self):
        """Разовый скан — F7. Сначала пробуем HTTP API, потом fallback на память."""
        # 1. HTTP — быстрый и точный путь
        try:
            from core.http_market import fetch_marketplace
            lots = fetch_marketplace(category_id=0)
            if lots:
                self._proc_lots(lots)
                return
        except Exception:
            pass
        # 2. Fallback — память
        pids = find_renderer_pids()
        if not pids:
            return
        raw = read_marketplace_from_memory(pids)
        if not raw:
            return
        self._proc(raw)

    def _read_fresh_lots_now(self):
        """ЧИТАЕТ свежий снимок видимых лотов.
        Используется в Sniper.execute_buy для последней проверки перед кликом."""
        # 1. HTTP — основной путь
        try:
            from core.http_market import fetch_marketplace
            lots = fetch_marketplace(category_id=0)
            if lots:
                fresh = lots[:8]
                self._visible_lots = fresh
                return fresh
        except Exception:
            pass
        # 2. Fallback — память
        try:
            pids = find_renderer_pids()
            if not pids:
                return self._visible_lots
            _region_cache.pop("fast", None)
            raw = read_marketplace_from_memory(pids)
            if not raw:
                return self._visible_lots
            fresh = parse_first_n(raw, 8)
            if fresh:
                self._visible_lots = fresh
                return fresh
        except Exception:
            pass
        return self._visible_lots

    def _proc(self, raw):
        """Обработка raw bytes (legacy путь — память)."""
        if not raw:
            return
        if not self._lots:
            lots = parse_marketplace_response(raw)
        else:
            lots = parse_first_n(raw, 8)
        if lots:
            self._proc_lots(lots)

    def _proc_lots(self, lots: list):
        """Обработка готового списка лотов (используется и для memory и для HTTP)."""
        if not lots:
            return

        if not self._lots:
            # Первый скан — добавляем всё
            self._lots = lots
            self._visible_lots = lots[:8]
            self._ids = {str(l.id) for l in lots}
            self._top = str(lots[0].id)
            self.db.add_many(self._filter_for_db(lots))
            self.sig_update.emit()
            self._check_sniper()
            return

        # Обновляем «видимый снимок» — что сейчас на экране игры
        self._visible_lots = lots[:8]

        ct = str(lots[0].id)
        if ct == self._top:
            self._check_sniper()
            return

        # Ищем новые лоты (id которых ещё не видели)
        nl = []
        for l in lots:
            if str(l.id) == self._top:
                break
            if str(l.id) not in self._ids:
                nl.append(l)

        if nl:
            self._ids.update(str(l.id) for l in nl)
            self._top = ct
            filtered_nl = self._filter_for_db(nl)
            self._lots = nl + self._lots
            if filtered_nl:
                self.db.add_many(filtered_nl)
            self.sig_update.emit()
            self._check_sniper()
        else:
            self._top = ct
            self._check_sniper()

    def _check_sniper(self):
        """Проверяет совпадения по правилам и запускает покупку в фоне."""
        # Скупка работает ТОЛЬКО когда включён автоскан (F9).
        # Это защита от случайных покупок при включении тоггла «вкл/выкл»
        # когда _lots уже накоплены от ручных сканов.
        if not self._auto:
            return
        if not self.sniper.active or not self.sniper.rules:
            return
        # ── Дневной лимит трат ──
        try:
            from core.session_stats import get_stats
            if get_stats().is_limit_reached():
                self.sniper.active = False
                self._auto = False
                try:
                    self.sig_status.emit("лимит дня достигнут — стоп", False)
                except Exception:
                    pass
                return
        except Exception:
            pass
        if not self.sniper.calibration.is_complete:
            self.sig_status.emit("скупка: нет калибровки (F10)", False)
            return
        # Если уже идёт покупка — не запускаем вторую
        if self.sniper.is_buying:
            return
        # Скупка ВСЕГДА проверяет видимый снимок (то что сейчас на экране игры)
        # — иначе lot_index будет указывать на лот которого уже нет в позиции.
        check_against = self._visible_lots if self._visible_lots else self._lots[:8]
        res = self.sniper.check_lots(check_against)
        if res:
            lot, rule, idx = res
            # КРИТИЧНО: ставим флаг СИНХРОННО прямо здесь.
            # Это сразу останавливает _loop (он проверяет is_buying каждые 15мс).
            self.sniper.is_buying = True
            self.sig_status.emit(f"→ покупка #{idx+1}: {lot.name[:25]}", True)
            threading.Thread(
                target=self.sniper.execute_buy,
                args=(lot, rule, idx),
                daemon=True,
            ).start()

    def _toggle(self):
        try:
            if self._auto:
                self._auto = False
                self._refresh_running = False
                self.pg_scanner.status_label.setText("авто: выкл")
                self.titlebar.set_status(f"{len(self._lots)} лотов", False)
                print("[F9] auto-scan OFF", flush=True)
            else:
                self._auto = True
                self.pg_scanner.status_label.setText("авто: вкл")
                self.titlebar.set_status(f"{len(self._lots)} лотов", True)
                threading.Thread(target=self._loop, daemon=True).start()
                # Кликер обновления стартует сразу но КЛИКАЕТ только когда
                # sniper.active. До этого крутится в idle-режиме.
                self._refresh_running = True
                threading.Thread(target=self._refresh_clicker_loop,
                                 daemon=True).start()
                print("[F9] auto-scan ON", flush=True)
        except Exception as e:
            print(f"[F9] toggle error: {e}", flush=True)
            try:
                with open("logs/main_errors.log", "a", encoding="utf-8") as f:
                    import traceback
                    f.write(f"\n--- toggle ---\n{traceback.format_exc()}\n")
            except Exception:
                pass

    def _refresh_clicker_loop(self):
        """Фоновый поток: физически кликает по кнопке «обновить» в 5VITO.

        КЛИКАЕТ ТОЛЬКО когда sniper.active. Если только сканер включён —
        не трогает мышь, просто HTTP-скан крутится в фоне.

        Останавливается на время покупки (sniper.is_buying), чтобы курсор
        не уехал во время клика по лоту.
        """
        import time as _t
        import pyautogui
        try:
            while self._auto and self._refresh_running:
                # Скупка не активна — спим и не трогаем мышь
                if not self.sniper.active:
                    _t.sleep(0.2)
                    continue
                # Идёт покупка — пауза
                if self.sniper.is_buying:
                    _t.sleep(0.1)
                    continue
                # Читаем актуальный интервал
                try:
                    cfg = json.load(open("logs/autoscan_config.json"))
                    interval = cfg.get("click_interval_ms", 33) / 1000.0
                    rx = cfg.get("refresh_btn_x", self._rx)
                    ry = cfg.get("refresh_btn_y", self._ry)
                except Exception:
                    interval = 0.033
                    rx, ry = self._rx, self._ry

                # Если кнопка не откалибрована — ничего не делаем
                if rx <= 0 or ry <= 0:
                    _t.sleep(0.5)
                    continue

                try:
                    # Запоминаем текущую позицию мыши, кликаем, возвращаем
                    orig = pyautogui.position()
                    pyautogui.click(rx, ry)
                    # Возвращаем мышь чтобы юзер мог играть
                    try:
                        pyautogui.moveTo(orig.x, orig.y, _pause=False)
                    except Exception:
                        pass
                except Exception:
                    pass

                _t.sleep(max(0.005, interval))
        except Exception as e:
            print(f"[refresh-clicker] error: {e}", flush=True)
        finally:
            self._refresh_running = False
            print("[refresh-clicker] stopped", flush=True)

    def closeEvent(self, e):
        # Останавливаем фон-цикл и снимаем keyboard hooks чтобы не было
        # callback'ов в уже уничтоженный Qt объект.
        try:
            self._auto = False
        except Exception:
            pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        # Финальный flush БД
        try:
            self.db.flush()
        except Exception:
            pass
        super().closeEvent(e)

    def _loop(self):
        import traceback
        try:
            print("[loop] start", flush=True)
            pids = find_renderer_pids()
            if not pids:
                print("[loop] no renderer pids", flush=True)
                self._auto = False
                try:
                    self.pg_scanner.status_label.setText("игра не найдена")
                    self.titlebar.set_status("игра не найдена", False)
                except Exception:
                    pass
                return

            from core.http_market import (
                AsyncFetcher, get_credentials, fetch_marketplace,
            )

            # Прогреваем токен и HTTP клиент с ретраями.
            # 5VITO кладёт токен в память когда отправляет /list запрос.
            # Если игрок только что открыл 5VITO — нужно подождать пока придут
            # первые лоты. Пробуем 8 раз с интервалом 0.5с (~4 секунды на старт).
            creds = None
            test_lots = None
            for attempt in range(8):
                if not self._auto:
                    return  # пользователь успел отключить
                try:
                    creds = get_credentials(force_refresh=True)
                    if creds:
                        test_lots = fetch_marketplace(category_id=0, timeout=2.0)
                        if test_lots:
                            break
                except Exception as e:
                    print(f"[loop] warm attempt {attempt} error: {e}", flush=True)
                # Не нашли — ждём и пробуем снова
                try:
                    self.sig_status.emit("открой 5VITO в игре…", False)
                    self.pg_scanner.status_label.setText("открой 5VITO в игре…")
                except Exception:
                    pass
                time.sleep(0.5)

            if not creds or not test_lots:
                print("[loop] failed to get token after 8 attempts", flush=True)
                self._auto = False
                try:
                    self.sig_status.emit("открой 5VITO и попробуй снова", False)
                    self.pg_scanner.status_label.setText("открой 5VITO и попробуй снова")
                except Exception:
                    pass
                return

            print(f"[loop] creds OK, warm fetch: {len(test_lots)} лотов", flush=True)
            try:
                self._proc_lots(test_lots)
            except Exception:
                pass

            # Загружаем интервал (для UI и rate limit между volnami)
            click_interval = 0.033
            max_concurrent = 16
            try:
                c = json.load(open("logs/autoscan_config.json"))
                click_interval = c.get("click_interval_ms", 33) / 1000.0
                max_concurrent = int(c.get("max_concurrent", 16))
                max_concurrent = max(1, min(32, max_concurrent))
            except Exception:
                pass

            # ── AsyncFetcher: max_concurrent параллельных in-flight запросов ──
            # 6 коннектов через HTTP/2 multiplex даёт ~25-35 req/s при том что
            # 3 коннекта без HTTP/2 давали ~12. Можно крутить через настройки.
            fetcher = AsyncFetcher(max_concurrent=max_concurrent)

            def _on_lots_from_async(lots):
                # Складываем в очередь — main thread обработает батчем
                try:
                    self._async_lots_queue.append(lots)
                except Exception:
                    pass

            # Если очереди ещё нет — создаём
            if not hasattr(self, '_async_lots_queue'):
                self._async_lots_queue = []

            self._async_lots_queue.clear()
            fetcher.start(_on_lots_from_async)

            # Цикл обработки очереди + статистика
            cfg_check_ts = 0.0
            sniper_check_ts = 0.0
            last_top_id = ""
            rps_window: list = []  # скользящее окно rps за последние 10 сек

            while self._auto:
                try:
                    if self.sniper.is_buying:
                        time.sleep(0.05)
                        continue

                    now = time.time()

                    # Перечитываем конфиг каждую секунду
                    if now - cfg_check_ts >= 1.0:
                        cfg_check_ts = now
                        try:
                            c = json.load(open("logs/autoscan_config.json"))
                            new_int = c.get("click_interval_ms", 33) / 1000.0
                            if new_int != click_interval:
                                click_interval = new_int
                            new_conc = int(c.get("max_concurrent", 16))
                            new_conc = max(1, min(32, new_conc))
                            if new_conc != max_concurrent:
                                # Перезапускаем fetcher с новой параллельностью
                                max_concurrent = new_conc
                                try:
                                    fetcher.stop()
                                except Exception:
                                    pass
                                fetcher = AsyncFetcher(max_concurrent=max_concurrent)
                                fetcher.start(_on_lots_from_async)
                                rps_window.clear()
                                print(f"[loop] concurrency → {max_concurrent}", flush=True)
                        except Exception:
                            pass

                        # UI status: показываем rps, всего лотов, интервал
                        stats = fetcher.get_stats()
                        # Скользящее среднее rps за 10 секунд
                        rps_window.append(stats['rps'])
                        if len(rps_window) > 10:
                            rps_window.pop(0)
                        avg_rps = sum(rps_window) / len(rps_window) if rps_window else 0
                        try:
                            self.sig_status.emit(
                                f"{len(self._lots)} лотов · {avg_rps:.0f} req/s · {int(click_interval*1000)}ms",
                                self._auto,
                            )
                        except Exception:
                            pass
                        # Лог: текущий rps, среднее за 10с
                        print(f"[loop] rps={stats['rps']:.1f} avg10s={avg_rps:.1f} "
                              f"total={stats['total']} errors={stats['errors']} "
                              f"queue={len(self._async_lots_queue)} lots={len(self._lots)}",
                              flush=True)

                        # ── Авто-перезапуск при истёкшем токене ──
                        # Если запросы стабильно фейлят больше 3 секунд подряд,
                        # пытаемся обновить токен и перезапустить fetcher.
                        if stats['errors'] >= 5 and stats['total'] < 3:
                            print("[loop] suspicious errors → refreshing token", flush=True)
                            try:
                                from core.http_market import get_credentials
                                fresh = get_credentials(force_refresh=True)
                                if fresh:
                                    fetcher.stop()
                                    fetcher = AsyncFetcher(max_concurrent=max_concurrent)
                                    fetcher.start(_on_lots_from_async)
                                    print("[loop] token refreshed, fetcher restarted", flush=True)
                                else:
                                    print("[loop] still no token — wait", flush=True)
                            except Exception as e:
                                print(f"[loop] token refresh failed: {e}", flush=True)

                        # Сбрасываем счётчик каждую секунду
                        fetcher.reset_stats()

                    # Обрабатываем очередь
                    if self._async_lots_queue:
                        # Берём САМЫЙ свежий ответ — старые игнорируем (они устарели)
                        latest = self._async_lots_queue[-1]
                        self._async_lots_queue.clear()

                        if latest:
                            top_id = str(latest[0].id)
                            if top_id != last_top_id:
                                last_top_id = top_id
                                try:
                                    self._proc_lots(latest)
                                except Exception:
                                    pass
                    else:
                        # Очередь пуста — ждём чуть-чуть
                        time.sleep(0.005)

                    # Sniper check каждые 1.5 сек
                    if not self.sniper.is_buying and now - sniper_check_ts >= 1.5:
                        sniper_check_ts = now
                        try:
                            self._check_sniper()
                        except Exception:
                            pass

                except Exception:
                    time.sleep(0.05)

            # Останавливаем fetcher при выходе
            try:
                fetcher.stop()
            except Exception:
                pass
        except Exception:
            try:
                with open("logs/main_errors.log", "a", encoding="utf-8") as f:
                    f.write(f"\n--- loop fatal ---\n{traceback.format_exc()}\n")
            except Exception:
                pass
            self._auto = False

    def _cal(self):
        x, y = pyautogui.position()
        self._rx, self._ry = x, y
        os.makedirs("logs", exist_ok=True)
        cfg = {}
        try:
            with open("logs/autoscan_config.json") as f:
                cfg = json.load(f)
        except Exception:
            pass
        cfg["refresh_btn_x"] = x
        cfg["refresh_btn_y"] = y
        with open("logs/autoscan_config.json", "w") as f:
            json.dump(cfg, f)
        self.titlebar.set_status(f"кнопка обновления: ({x},{y})", False)
        print(f"[F8] refresh button calibrated: ({x},{y})", flush=True)

    # ── Sniper helpers ──
    def _open_sniper_calibration(self):
        """F10 — открыть калибровку скупки."""
        # Делегируем странице скупки (она уже умеет открывать диалог)
        self.pages.setCurrentIndex(2)
        self.sidebar.set_active("sniper")
        QTimer.singleShot(50, self.pg_sniper._open_calibration)

    def _sniper_log(self, msg: str):
        """Лог скупки в titlebar (thread-safe через сигнал)."""
        try:
            self.sig_status.emit(msg[:60], self._auto)
        except Exception:
            pass

    def _on_sniper_buy(self, lot, rule):
        """Реакция на удачную покупку — обновляем UI через сигнал.
        Этот метод вызывается из потока покупки, поэтому нельзя
        напрямую трогать виджеты."""
        # Учитываем покупку в дневной статистике
        try:
            from core.session_stats import get_stats
            stats = get_stats()
            stats.record_purchase(lot.price if lot else 0)
            # Если упёрлись в дневной лимит — выключаем авто-скан и sniper
            if stats.is_limit_reached():
                self._auto = False
                self.sniper.active = False
                try:
                    from core.sound import play_session_stop
                    play_session_stop()
                except Exception:
                    pass
                try:
                    self.sig_status.emit(
                        f"лимит {stats.daily_limit:,}$ достигнут — стоп".replace(",", " "),
                        False)
                except Exception:
                    pass
        except Exception:
            pass
        # Звук покупки
        try:
            from core.sound import play_purchase
            play_purchase()
        except Exception:
            pass
        try:
            self.pg_sniper.sig_refresh_rules.emit()
        except Exception:
            pass
        # Обновим статистику в settings если страница открыта
        try:
            if hasattr(self, 'pg_settings'):
                self.pg_settings.refresh_stats()
        except Exception:
            pass


# ── Entry point ──
if __name__ == "__main__":
    # ── Подавляем шум Qt в stderr (DPI warning от RAGE:MP который уже
    # настроил DPI awareness до нас) ──
    os.environ["QT_LOGGING_RULES"] = "qt.qpa.window.warning=false"

    # Глобальный лог любых необработанных исключений
    import sys as _sys, traceback as _tb
    def _excepthook(exc_type, exc_val, exc_tb):
        try:
            os.makedirs("logs", exist_ok=True)
            with open("logs/main_errors.log", "a", encoding="utf-8") as f:
                f.write("\n--- UNHANDLED EXCEPTION ---\n")
                _tb.print_exception(exc_type, exc_val, exc_tb, file=f)
        except Exception:
            pass
        # Не вызываем стандартный excepthook чтобы не убить процесс
        # _sys.__excepthook__(exc_type, exc_val, exc_tb)
    _sys.excepthook = _excepthook

    # Также для исключений в потоках (Python 3.8+)
    if hasattr(threading, "excepthook"):
        def _thread_hook(args):
            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/main_errors.log", "a", encoding="utf-8") as f:
                    f.write(f"\n--- THREAD EXCEPTION ({args.thread.name}) ---\n")
                    _tb.print_exception(args.exc_type, args.exc_value, args.exc_traceback, file=f)
            except Exception:
                pass
        threading.excepthook = _thread_hook

    app = QApplication(sys.argv)
    # Load custom font
    font_path = str(BASE_DIR / "Bounded-Regular.ttf")
    font_id = QFontDatabase.addApplicationFont(font_path)
    font_family = "Bounded"
    if font_id >= 0:
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            font_family = families[0]
    # Apply globally to ALL widgets
    app.setFont(QF(font_family, 8))
    # Force font + remove focus rectangles everywhere
    app.setStyleSheet(f"""
        * {{ font-family: '{font_family}'; font-size: 8pt; }}
        *:focus {{ outline: none; border: none; }}
        QCheckBox:focus, QPushButton:focus, QLabel:focus {{ outline: none; }}
    """)
    import ui.theme
    ui.theme.FONT = font_family

    # Стартуем фоновый watcher памяти (читает баланс/маркет/открытый лот
    # каждые 2.5 сек НЕ из Qt-thread → нет лагов UI)
    from core.mem_watcher import start_watcher
    start_watcher(interval_sec=2.5)

    w = MainWindow()
    w.show()
    sys.exit(app.exec())
