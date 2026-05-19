"""
Sniper Calibration Wizard — overlay-диалог пошаговой калибровки.

Опрос клавиш через WinAPI GetAsyncKeyState — без потоков, без hook'ов,
без библиотеки `keyboard`. Самый стабильный способ на Windows.
"""
import ctypes
import traceback

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame, QProgressBar
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont

import pyautogui

from .theme import *
from core.sniper_calibration import SniperCalibration, CALIBRATION_STEPS


# ── WinAPI ──
_user32 = ctypes.windll.user32
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]

VK_RETURN = 0x0D
VK_BACK = 0x08
VK_ESCAPE = 0x1B


def _is_pressed(vk: int) -> bool:
    try:
        return (_user32.GetAsyncKeyState(vk) & 0x8000) != 0
    except Exception:
        return False


# ── Чтение пикселя через PIL ImageGrab (надёжно) ──
try:
    from PIL import ImageGrab
except ImportError:
    ImageGrab = None


def get_pixel_color(x: int, y: int) -> tuple[int, int, int]:
    """Цвет пикселя по экранным координатам (RGB).

    Усредняет 3×3 пикселя для устойчивости к субпиксельному рендерингу.
    """
    if ImageGrab is None:
        return (0, 0, 0)
    try:
        bbox = (x - 1, y - 1, x + 2, y + 2)
        img = ImageGrab.grab(bbox=bbox, all_screens=True)
        pixels = list(img.convert("RGB").getdata())
        if not pixels:
            return (0, 0, 0)
        r = sum(p[0] for p in pixels) // len(pixels)
        g = sum(p[1] for p in pixels) // len(pixels)
        b = sum(p[2] for p in pixels) // len(pixels)
        return (r, g, b)
    except Exception:
        return (0, 0, 0)


# ── Глобальный лог ошибок ──
def _log_err(prefix: str, e):
    try:
        import os
        os.makedirs("logs", exist_ok=True)
        with open("logs/calibration_errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n=== {prefix} ===\n")
            f.write(traceback.format_exc())
            f.write("\n")
    except Exception:
        pass


class CalibrationDialog(QDialog):
    """Пошаговая калибровка координат для скупки."""

    def __init__(self, sniper, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.sniper = sniper
        self._step = 0
        self._cal = SniperCalibration()
        self._closing = False

        # Состояние клавиш для детекта фронта (was_down → now_up → now_down)
        # Защита от auto-repeat: реагируем только на нажатие после полного отпускания
        self._enter_was = _is_pressed(VK_RETURN)   # начальное состояние
        self._back_was = _is_pressed(VK_BACK)
        self._esc_was = _is_pressed(VK_ESCAPE)

        # Дополнительная защита: cooldown между срабатываниями (в тиках)
        self._cooldown = 0

        self.setFixedSize(560, 230)
        try:
            sw, sh = pyautogui.size()
            self.move(sw // 2 - 280, 30)
        except Exception:
            self.move(200, 30)

        # ── Box ──
        box = QFrame(self)
        box.setGeometry(0, 0, 560, 230)
        box.setStyleSheet(f"""
            background: rgba(10,10,14,0.96);
            border-radius: 14px;
            border: 1px solid rgba(255,255,255,0.08);
        """)

        lay = QVBoxLayout(box)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(8)

        title = QLabel("Калибровка скупки")
        title.setFont(QFont(FONT, F_SUBTITLE, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lay.addWidget(title)

        self.step_lbl = QLabel("")
        self.step_lbl.setFont(QFont(FONT, F_TINY))
        self.step_lbl.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        lay.addWidget(self.step_lbl)

        self.instr_lbl = QLabel("")
        self.instr_lbl.setFont(QFont(FONT, F_BODY, QFont.Weight.DemiBold))
        self.instr_lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        self.instr_lbl.setWordWrap(True)
        lay.addWidget(self.instr_lbl)

        self.cursor_lbl = QLabel("курсор: 0, 0")
        self.cursor_lbl.setFont(QFont(FONT, F_SMALL))
        self.cursor_lbl.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        lay.addWidget(self.cursor_lbl)

        lay.addStretch()

        self.bar = QProgressBar()
        self.bar.setRange(0, len(CALIBRATION_STEPS))
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.setStyleSheet(f"""
            QProgressBar {{
                background: rgba(255,255,255,0.05);
                border: none; border-radius: 2px;
            }}
            QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
        """)
        lay.addWidget(self.bar)

        btns = QHBoxLayout()
        hint = QLabel("ENTER — зафиксировать  ·  BACKSPACE — назад  ·  ESC — отмена")
        hint.setFont(QFont(FONT, F_TINY))
        hint.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        btns.addWidget(hint)
        btns.addStretch()

        cancel = QPushButton("Отмена")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {TEXT2};
                border: none; border-radius: 7px; padding: 4px 12px; }}
            QPushButton:hover {{ color: {TEXT}; }}
        """)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)

        self.next_btn = QPushButton("Зафиксировать")
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.setDefault(False)
        self.next_btn.setAutoDefault(False)
        self.next_btn.setStyleSheet(f"""
            QPushButton {{ background: {ACCENT}; color: #fff;
                border: none; border-radius: 7px; padding: 5px 14px; font-weight: 600; }}
            QPushButton:hover {{ background: {ACCENT_HOVER}; }}
        """)
        self.next_btn.clicked.connect(self._capture)
        btns.addWidget(self.next_btn)

        lay.addLayout(btns)

        # ── Polling 33 Гц ──
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._safe_tick)
        self._timer.start(30)

        self._render_step()

    # ── Главный цикл с глобальной защитой от исключений ──
    def _safe_tick(self):
        if self._closing:
            return
        try:
            self._tick()
        except Exception as e:
            _log_err("tick", e)

    def _tick(self):
        # Обновим превью курсора
        try:
            p = pyautogui.position()
            self.cursor_lbl.setText(f"курсор: {p.x}, {p.y}")
        except Exception:
            pass

        if self._cooldown > 0:
            self._cooldown -= 1

        cur_enter = _is_pressed(VK_RETURN)
        cur_back = _is_pressed(VK_BACK)
        cur_esc = _is_pressed(VK_ESCAPE)

        # Детект фронта нажатия с cooldown'ом ~250мс (8 тиков по 30мс)
        if cur_esc and not self._esc_was and self._cooldown == 0:
            self._cooldown = 8
            self.reject()
            return

        if cur_enter and not self._enter_was and self._cooldown == 0:
            self._cooldown = 8
            self._capture()

        if cur_back and not self._back_was and self._cooldown == 0:
            self._cooldown = 8
            self._back()

        self._enter_was = cur_enter
        self._back_was = cur_back
        self._esc_was = cur_esc

    # ── Логика шагов ──
    def _render_step(self):
        try:
            if self._step >= len(CALIBRATION_STEPS):
                return
            key, prompt = CALIBRATION_STEPS[self._step]
            self.step_lbl.setText(f"Шаг {self._step + 1} из {len(CALIBRATION_STEPS)} · {key}")
            self.instr_lbl.setText(prompt)
            self.bar.setValue(self._step)
        except Exception as e:
            _log_err("render_step", e)

    def _capture(self):
        if self._closing:
            return
        try:
            if self._step >= len(CALIBRATION_STEPS):
                return
            p = pyautogui.position()
            key, _ = CALIBRATION_STEPS[self._step]
            self._cal.points[key] = (int(p.x), int(p.y))

            # Для кнопок buy / buy_alt сохраняем эталонный цвет пикселя
            # БЕЗ hover-эффекта — отводим курсор, ждём, читаем, возвращаем.
            if key in ("buy", "buy_alt"):
                color = self._capture_color_no_hover(int(p.x), int(p.y))
                self._cal.colors[key] = color

            self._step += 1
            if self._step >= len(CALIBRATION_STEPS):
                self.bar.setValue(len(CALIBRATION_STEPS))
                try:
                    self._cal.save()
                    self.sniper.calibration = self._cal
                except Exception as e:
                    _log_err("save", e)
                self.accept()
            else:
                self._render_step()
        except Exception as e:
            _log_err("capture", e)

    def _capture_color_no_hover(self, x: int, y: int) -> tuple[int, int, int]:
        """Захватывает цвет пикселя в idle-состоянии (без hover'а курсора)
        и БЕЗ перекрытия окна BuyVito.

        Логика: курсор сейчас на (x,y). Мы:
          1. Отводим курсор далеко в сторону (на 200px вверх)
          2. Прячем основное окно BuyVito (opacity=0)
          3. Прячем сам диалог калибровки
          4. Ждём 200мс — UI успевает перерисоваться
          5. Читаем пиксель
          6. Возвращаем диалог и окно
          7. Возвращаем курсор обратно
        """
        try:
            orig_x, orig_y = x, y
            park_x = max(10, x - 250)
            park_y = max(10, y - 200)
            try:
                pyautogui.moveTo(park_x, park_y)
            except Exception:
                pass

            # Найдём основное окно BuyVito (parent диалога) и спрячем его
            main_win = None
            try:
                p = self.parent()
                while p is not None and p.parent() is not None:
                    p = p.parent()
                main_win = p
            except Exception:
                main_win = None

            # Прячем сам диалог
            try:
                self.setWindowOpacity(0.0)
            except Exception:
                pass
            # Прячем основное окно (если нашли)
            try:
                if main_win is not None:
                    main_win.setWindowOpacity(0.0)
            except Exception:
                pass

            # Forсируем перерисовку и даём UI время
            try:
                from PyQt6.QtWidgets import QApplication
                QApplication.processEvents()
            except Exception:
                pass
            import time as _t
            _t.sleep(0.20)

            try:
                color = get_pixel_color(x, y)
            finally:
                # Возвращаем
                try:
                    if main_win is not None:
                        main_win.setWindowOpacity(1.0)
                except Exception:
                    pass
                try:
                    self.setWindowOpacity(1.0)
                except Exception:
                    pass
                try:
                    pyautogui.moveTo(orig_x, orig_y)
                except Exception:
                    pass
            return color
        except Exception:
            return get_pixel_color(x, y)

    def _back(self):
        if self._closing:
            return
        try:
            if self._step > 0:
                self._step -= 1
                self._render_step()
        except Exception as e:
            _log_err("back", e)

    # ── Cleanup ──
    def _cleanup(self):
        if self._closing:
            return
        self._closing = True
        try:
            self._timer.stop()
        except Exception:
            pass

    def accept(self):
        self._cleanup()
        try:
            super().accept()
        except Exception as e:
            _log_err("accept", e)

    def reject(self):
        self._cleanup()
        try:
            super().reject()
        except Exception as e:
            _log_err("reject", e)

    def closeEvent(self, e):
        self._cleanup()
        try:
            super().closeEvent(e)
        except Exception as ex:
            _log_err("closeEvent", ex)
