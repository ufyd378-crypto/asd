"""
Sniper (Скупка) — автоматическая покупка товаров по заданным критериям.
Работает в фоновом потоке, проверяет каждый новый лот.
"""
from __future__ import annotations
import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import pyautogui

from .mem_market import MarketLot
from .mem_player import read_player_cash, read_marketplace_state
from .sniper_calibration import SniperCalibration


SNIPER_CONFIG_PATH = "logs/sniper_config.json"
PURCHASES_PATH = "logs/purchases.json"

# ── Таймауты покупки ──
# Эти значения настраиваются в logs/sniper_timings.json
# Подобраны под "быстрый" сценарий — большинство шагов с адаптивным
# ожиданием. Если у тебя медленный пинг — подними через UI настройки.
DEFAULT_TIMINGS = {
    "after_lot_click": 0.55,        # макс. ожидание — сократит сам себя если данные пришли
    "after_scroll": 0.15,           # клик по скроллбару — короткий sleep
    "after_buy_click": 0.30,        # макс. ожидание модалки — сам сократится при готовности
    "after_confirm_click": 0.30,    # после "Подтвердить" — серверный ответ приходит быстро
    "after_back_click": 0.15,       # после "Назад"
}

TIMINGS_PATH = "logs/sniper_timings.json"


def _load_timings() -> dict:
    """Загружает кастомные тайминги из файла, иначе дефолты."""
    if not os.path.exists(TIMINGS_PATH):
        return dict(DEFAULT_TIMINGS)
    try:
        with open(TIMINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(DEFAULT_TIMINGS)
        for k, v in data.items():
            if k in DEFAULT_TIMINGS and isinstance(v, (int, float)):
                merged[k] = float(v)
        return merged
    except Exception:
        return dict(DEFAULT_TIMINGS)


# ── Чтение пикселя через PIL ImageGrab (надёжно с DWM/композицией) ──
try:
    from PIL import ImageGrab
except ImportError:
    ImageGrab = None


def _get_pixel(x: int, y: int) -> tuple[int, int, int]:
    """Цвет пикселя (RGB) — через ImageGrab.

    GDI GetPixel может возвращать чёрный/мусор когда содержимое окна
    отрисовано через DirectX или находится в DWM-композиции.
    ImageGrab делает screenshot финального буфера экрана — всегда корректно.
    Усреднение 3×3 защищает от шумов/пиксельных артефактов.
    """
    if ImageGrab is None:
        return (0, 0, 0)
    try:
        # Берём область 3×3 вокруг точки и усредняем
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


def _color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Евклидово расстояние между RGB-цветами."""
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


@dataclass
class SniperRule:
    """Правило скупки."""
    id: int
    name: str              # название товара (точное или частичное совпадение)
    max_price: int         # максимальная цена (включительно)
    color: str = ""        # цвет (пустой = любой)
    size: str = ""         # размер М/Ж (пустой = любой)
    image: str = ""        # точный код картинки/модели — главный идентификатор цвета
    item_hash: str = ""    # itemHash вида "WIN25_M_4_CRP_1" — самый точный идентификатор
    enabled: bool = True
    bought_count: int = 0  # сколько раз купили
    max_buys: int = 0      # лимит покупок (0 = без лимита)

    def matches(self, lot: MarketLot) -> bool:
        """Проверяет подходит ли лот под правило.

        Приоритет идентификации (от самого строгого к самому свободному):
          1. item_hash — точное совпадение уникального серверного hash
             (гарантия что это ровно та модель и цвет что ты выбрал)
          2. image — совпадение пути к картинке
             (тоже точно идентифицирует модель+цвет одежды)
          3. name — частичное совпадение по имени
             (любой товар с таким именем независимо от цвета)
        """
        if not self.enabled:
            return False
        if self.max_buys > 0 and self.bought_count >= self.max_buys:
            return False

        # 1. ItemHash — самый строгий идентификатор
        # Но если у лота hash отсутствует (vehicle/house), пробуем по image.
        if self.item_hash:
            lot_hash = getattr(lot, 'item_hash', '')
            if lot_hash:
                if lot_hash != self.item_hash:
                    return False
            elif self.image and lot.image:
                # Fallback: hash недоступен, сравним image
                if lot.image != self.image:
                    return False
            else:
                # Нет ни hash в лоте ни image — fallback на имя
                if self.name.lower() not in lot.name.lower():
                    return False
        # 2. Image — следующий по точности
        elif self.image:
            if lot.image != self.image:
                return False
        # 3. Имя — нестрогое совпадение
        else:
            if self.name.lower() not in lot.name.lower():
                return False

        # Цена
        if lot.price <= 0 or lot.price > self.max_price:
            return False
        # Цвет (опционально)
        if self.color and self.color.lower() != lot.color.lower():
            return False
        # Размер
        if self.size and self.size != lot.size:
            return False
        return True

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "max_price": self.max_price,
            "color": self.color, "size": self.size, "image": self.image,
            "item_hash": self.item_hash,
            "enabled": self.enabled,
            "bought_count": self.bought_count, "max_buys": self.max_buys,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "SniperRule":
        return cls(
            id=d.get("id", 0), name=d.get("name", ""),
            max_price=d.get("max_price", 0), color=d.get("color", ""),
            size=d.get("size", ""), image=d.get("image", ""),
            item_hash=d.get("item_hash", ""),
            enabled=d.get("enabled", True),
            bought_count=d.get("bought_count", 0), max_buys=d.get("max_buys", 0),
        )


@dataclass
class Purchase:
    """Запись о покупке."""
    lot_id: int
    name: str
    price: int
    rule_name: str
    timestamp: float
    status: str = "ok"  # ok, failed, skipped

    def to_dict(self):
        return {
            "lot_id": self.lot_id, "name": self.name, "price": self.price,
            "rule_name": self.rule_name, "timestamp": self.timestamp, "status": self.status,
        }


class Sniper:
    """Система скупки."""

    def __init__(self):
        self.rules: list[SniperRule] = []
        self.active = False
        self.is_buying = False  # флаг "идёт покупка" — для паузы автоскана
        self.calibration = SniperCalibration.load()
        self.cooldown_sec = 3.0
        self._last_buy_ts = 0.0
        self._recent_buys: dict[int, float] = {}  # lot_id -> ts (защита от двойной покупки)
        self.purchases: list[Purchase] = []
        self.on_buy: Callable[[MarketLot, SniperRule], None] = lambda lot, rule: None
        self.on_log: Callable[[str], None] = lambda msg: None
        self.on_purchase_logged: Callable[[Purchase], None] = lambda p: None
        # Опциональная функция возвращает СВЕЖИЙ список лотов для проверки.
        # Используется чтобы перед кликом убедиться что в позиции тот же лот.
        self.get_current_lots: Callable[[], list[MarketLot]] = lambda: []
        # ВАЖНО: эта функция должна СЕЙЧАС читать память и возвращать
        # самый свежий снимок видимых лотов (не кеш!). Это критично для
        # последней проверки перед кликом — за миллисекунды список мог
        # сдвинуться (новый лот сверху → все сдвинулись на позицию вниз).
        self.read_fresh_lots: Callable[[], list[MarketLot]] = lambda: []
        # Хелперы спрятать/показать окно BuyVito — чтобы ImageGrab захватывал
        # игру под нашим окном, а не само окно.
        self.hide_window_for_pixel: Callable[[], None] = lambda: None
        self.show_window_after_pixel: Callable[[], None] = lambda: None
        self._next_id = 1
        self.load()
        self._load_purchases()

    def add_rule(self, name: str, max_price: int, color: str = "",
                 size: str = "", max_buys: int = 0, image: str = "",
                 item_hash: str = "") -> SniperRule:
        rule = SniperRule(
            id=self._next_id, name=name, max_price=max_price,
            color=color, size=size, image=image, item_hash=item_hash,
            max_buys=max_buys,
        )
        self._next_id += 1
        self.rules.append(rule)
        self.save()
        return rule

    def remove_rule(self, rule_id: int):
        self.rules = [r for r in self.rules if r.id != rule_id]
        self.save()

    def check_lots(self, lots: list[MarketLot]) -> Optional[tuple[MarketLot, SniperRule, int]]:
        """Возвращает (lot, rule, index) первого совпадения, либо None."""
        if not self.active:
            return None
        # Cooldown между покупками
        now = time.time()
        if now - self._last_buy_ts < self.cooldown_sec:
            return None
        # Чистим старые записи в _recent_buys (>60 сек)
        self._recent_buys = {lid: ts for lid, ts in self._recent_buys.items() if now - ts < 60}

        # ── DEBUG: периодически логируем что мы видим vs что ищем ──
        # Но не на каждой проверке (это десятки раз/сек), а раз в 5 сек,
        # чтобы лог не пух.
        if not hasattr(self, '_last_debug_ts'):
            self._last_debug_ts = 0.0
        debug_now = (now - self._last_debug_ts) > 5.0
        if debug_now and self.rules and lots:
            self._last_debug_ts = now
            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"\n[check {time.strftime('%H:%M:%S')}] "
                            f"rules={len(self.rules)} lots={len(lots)}\n")
                    for r in self.rules[:3]:
                        f.write(f"  rule: name='{r.name[:30]}' "
                                f"max_price={r.max_price} "
                                f"item_hash='{r.item_hash[:25]}' "
                                f"image='{r.image[:25]}'\n")
                    for i, lot in enumerate(lots[:5]):
                        lh = getattr(lot, 'item_hash', '')
                        f.write(f"  lot#{i}: name='{lot.name[:30]}' "
                                f"price={lot.price} "
                                f"item_hash='{lh[:25]}' "
                                f"image='{lot.image[:25]}'\n")
            except Exception:
                pass

        for idx, lot in enumerate(lots):
            # Уже покупали недавно
            if lot.id in self._recent_buys:
                continue
            for rule in self.rules:
                if rule.matches(lot):
                    return (lot, rule, idx)
        return None

    def diagnose_lots(self, lots: list[MarketLot]) -> list[str]:
        """Объясняет для каждого правила почему оно НЕ матчится с лотами.
        Используется для отладки — показывает что мешает покупке."""
        result = []
        if not self.active:
            result.append("[!] скупка ВЫКЛЮЧЕНА (тоггл вкл/выкл)")
        if not self.rules:
            result.append("[!] нет правил (добавь товары через База)")
            return result

        now = time.time()
        cd_remaining = self.cooldown_sec - (now - self._last_buy_ts)
        if cd_remaining > 0:
            result.append(f"[~] cooldown ещё {cd_remaining:.1f}с")

        for rule in self.rules:
            if not rule.enabled:
                result.append(f"  «{rule.name}»: правило ВЫКЛ")
                continue
            if rule.max_buys > 0 and rule.bought_count >= rule.max_buys:
                result.append(f"  «{rule.name}»: достигнут лимит ({rule.bought_count}/{rule.max_buys})")
                continue

            # Ищем потенциально подходящие лоты
            seen_match = False
            for idx, lot in enumerate(lots[:8]):
                # Проверяем имя/image
                if rule.image:
                    if lot.image != rule.image:
                        continue
                else:
                    if rule.name.lower() not in lot.name.lower():
                        continue
                seen_match = True
                # Имя/image совпадает — почему не матчится?
                if lot.id in self._recent_buys:
                    result.append(f"  «{rule.name}» #{idx}: id={lot.id} уже куплен недавно")
                elif lot.price <= 0:
                    result.append(f"  «{rule.name}» #{idx}: цена=0 (некорректный лот)")
                elif lot.price > rule.max_price:
                    result.append(f"  «{rule.name}» #{idx}: цена {lot.price}$ > лимита {rule.max_price}$")
                elif rule.size and rule.size != lot.size:
                    result.append(f"  «{rule.name}» #{idx}: размер {lot.size} != {rule.size}")
                else:
                    result.append(f"  «{rule.name}» #{idx}: ✓ должен сматчиться (что-то странное)")

            if not seen_match:
                if rule.image:
                    result.append(f"  «{rule.name}»: image «{rule.image}» не найден в первых 8 лотах")
                else:
                    result.append(f"  «{rule.name}»: имя не найдено в первых 8 лотах")
        return result

    def execute_buy(self, lot: MarketLot, rule: SniperRule, lot_index: int) -> bool:
        """Выполняет покупку с умной детекцией кнопок.

        Алгоритм:
          1. Клик по лоту → ждём окно открытия.
          2. Smart-pick: используем НАДЁЖНУЮ логику из исходников Vue:
             если lot.needs_count_input — кнопка внизу (buy_alt),
             иначе — кнопка вверху (buy).
          3. Клик "Подтвердить" в модалке.
          4. Клик "Назад" (возврат к списку лотов).
          5. Возвращаем мышь в исходную позицию.
        """
        if not self.calibration.is_complete:
            self._log_purchase(lot, rule, "failed: not calibrated")
            self.on_log("[!] Скупка не откалибрована (F10 в Скупке)")
            return False

        # ── Проверка: маркетплейс действительно открыт у игрока? ──
        # Если в памяти нет JSON-запроса лотов — значит маркетплейс закрыт
        # и кликать в пустоту не надо.
        try:
            mstate = read_marketplace_state()
        except Exception:
            mstate = None
        if mstate is None:
            self._log_purchase(lot, rule, "skipped: marketplace closed")
            self.on_log(f"[~] {lot.name}: маркетплейс закрыт у игрока, отмена")
            return False

        cal = self.calibration
        lot_pos = cal.lot_position(lot_index)
        confirm_pos = cal.confirm_button()
        back_pos = cal.back_button()
        if not (lot_pos and confirm_pos):
            self._log_purchase(lot, rule, "failed: incomplete calibration")
            return False

        try:
            orig = pyautogui.position()
        except Exception:
            orig = None

        # is_buying уже выставлен синхронно в main-thread (если вызвано через
        # _check_sniper). Если кто-то вызвал напрямую — поднимем здесь.
        self.is_buying = True
        try:
            import random
            timings = _load_timings()
            try:
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"[timings] {timings}\n")
            except Exception:
                pass

            # Короткая пауза чтобы автоскан гарантированно остановился
            time.sleep(0.10)

            # ── КРИТИЧЕСКАЯ проверка: ЧИТАЕМ ПАМЯТЬ ПРЯМО СЕЙЧАС ──
            try:
                fresh = self.read_fresh_lots()
            except Exception:
                fresh = []
            if not fresh:
                try:
                    fresh = self.get_current_lots()
                except Exception:
                    fresh = []

            actual_idx = None
            for i, fl in enumerate(fresh[:8]):
                if fl.id == lot.id:
                    actual_idx = i
                    break

            # ── ДОПОЛНИТЕЛЬНАЯ сверка через marketBuy.list ──
            # Это РЕАЛЬНЫЙ список который видит игрок в открытом 5VITO.
            # Сервер делает покупку по индексу в этом списке, поэтому
            # если он доступен — он наш source of truth.
            mb_idx = None
            try:
                from core.mem_watcher import get_watcher
                watcher = get_watcher()
                mb_state = watcher.get() if watcher else {}
                mb_list = mb_state.get("marketbuy_list") or []
                if mb_list:
                    # Ищем в порядке точности: по item_hash, по name+price, по name
                    target_hash = getattr(rule, "item_hash", "") or lot.item_hash
                    target_name = lot.name
                    target_price = lot.price
                    if target_hash:
                        for i, it in enumerate(mb_list[:8]):
                            if it.get("itemId", "") == target_hash:
                                mb_idx = i
                                break
                    if mb_idx is None and target_name:
                        nl = target_name.lower().strip()
                        for i, it in enumerate(mb_list[:8]):
                            if (it.get("name", "").lower().strip() == nl
                                    and (target_price <= 0
                                         or it.get("price") == target_price)):
                                mb_idx = i
                                break
            except Exception:
                mb_idx = None

            # ── DEBUG LOG ──
            try:
                os.makedirs("logs", exist_ok=True)
                import time as _t
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"\n=== {_t.strftime('%H:%M:%S')} BUY START ===\n")
                    f.write(f"  target lot: id={lot.id} name={lot.name} type={lot.type} "
                            f"qty={lot.quantity} price={lot.price}\n")
                    f.write(f"  initial idx: {lot_index} pos={lot_pos}\n")
                    f.write(f"  fresh lots ({len(fresh)} found):\n")
                    for i, fl in enumerate(fresh[:8]):
                        marker = " <-- TARGET" if fl.id == lot.id else ""
                        f.write(f"    #{i}: id={fl.id} name={fl.name[:30]}{marker}\n")
                    f.write(f"  actual_idx (HTTP): {actual_idx}\n")
                    f.write(f"  mb_idx (marketBuy.list): {mb_idx}\n")
            except Exception:
                pass

            # ── Решение какой индекс использовать ──
            # marketBuy.list — приоритет если доступен и совпадает с HTTP,
            # потому что это РЕАЛЬНЫЙ порядок который видит игра.
            if mb_idx is not None and actual_idx is not None:
                if mb_idx != actual_idx:
                    self.on_log(
                        f"[~] {lot.name}: HTTP idx={actual_idx} ≠ "
                        f"5VITO idx={mb_idx}, использую 5VITO")
                    try:
                        with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                            f.write(f"  USING mb_idx={mb_idx} (HTTP differs)\n")
                    except Exception:
                        pass
                actual_idx = mb_idx
            elif mb_idx is not None and actual_idx is None:
                # HTTP лот пропал но в открытом 5VITO он есть — берём оттуда
                actual_idx = mb_idx
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  USING mb_idx={mb_idx} (HTTP lost but in 5VITO)\n")
                except Exception:
                    pass

            if actual_idx is None:
                self._log_purchase(lot, rule, "skipped: lot disappeared")
                self.on_log(f"[~] {lot.name}: лот исчез, отмена")
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  RESULT: ABORT — lot not found in fresh lots\n")
                except Exception:
                    pass
                return False

            if actual_idx != lot_index:
                new_pos = cal.lot_position(actual_idx)
                if not new_pos:
                    self._log_purchase(lot, rule, "skipped: no calibration for new pos")
                    return False
                self.on_log(f"[~] {lot.name}: сдвинулся {lot_index}→{actual_idx}")
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  SHIFTED: idx {lot_index} → {actual_idx}, "
                                f"new pos {new_pos}\n")
                except Exception:
                    pass
                lot_pos = new_pos
                lot_index = actual_idx

            # 1. Клик по лоту
            click_x = lot_pos[0] + random.randint(-2, 2)
            click_y = lot_pos[1] + random.randint(-2, 2)
            try:
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  STEP 1: click LOT at ({click_x}, {click_y})\n")
            except Exception:
                pass
            pyautogui.click(click_x, click_y)
            # Ждём пока сервер вернёт ответ s:marketplace:lot и окно откроется
            self._wait_lot_loaded(timings["after_lot_click"])

            # ── Re-check: открылся ли НАШ лот? ──
            # ДО скролла проверяем что окно лота открылось у ПРАВИЛЬНОГО товара.
            # Если target всё ещё в списке видимых — клик промахнулся и
            # лот не открылся (открытый лот пропадает из списка маркетплейса).
            try:
                fresh_now = self.read_fresh_lots()
                if fresh_now:
                    target_in_visible = any(fl.id == lot.id for fl in fresh_now[:8])
                    if target_in_visible:
                        try:
                            with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                                f.write(
                                    f"  ABORT: target id={lot.id} still in visible "
                                    f"BEFORE scroll → click missed (lot not opened)\n"
                                )
                        except Exception:
                            pass
                        self._log_purchase(lot, rule, "skipped: lot click missed")
                        self.on_log(
                            f"[~] {lot.name}: окно лота не открылось, отмена"
                        )
                        return False
            except Exception as e:
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  [recheck before scroll] {e}\n")
                except Exception:
                    pass

            # ── СКРОЛЛ кликом по скроллбару В ОТКРЫТОМ ЛОТЕ ──
            # Это скроллбар ВНУТРИ окна лота, а не главного списка.
            # Клик ЛКМ сдвигает контент на одну страницу вниз.
            sc = cal.scroll_click()
            if sc:
                try:
                    pyautogui.click(sc[0], sc[1])
                    time.sleep(timings.get("after_scroll", 0.30))
                    try:
                        with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                            f.write(f"  SCROLL: click {sc}\n")
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                            f.write(f"  [scroll error] {e}\n")
                    except Exception:
                        pass

            # ── Re-check #2 (после клика по лоту и скролла, перед клик-Купить): ──
            # Самая важная проверка: лот всё ещё на той же позиции?
            # Если за время settle+click+scroll список сдвинулся, значит мы
            # сейчас открыли НЕ тот лот. Лучше отменить чем купить чужое.
            try:
                # Берём свежий снимок памяти ПРЯМО СЕЙЧАС
                fresh_now = self.read_fresh_lots()
                # Логика: лот может быть либо открыт (тогда его нет в первых 8),
                # либо если клик промахнулся — он всё ещё на позиции lot_index.
                # Если на позиции lot_index НОВЫЙ лот (id отличается от target),
                # но при этом старый target есть где-то ниже — значит он сдвинулся,
                # значит мы открыли НЕ его, нужна отмена.
                if fresh_now:
                    target_in_visible = any(fl.id == lot.id for fl in fresh_now[:8])
                    if target_in_visible:
                        # Лот всё ещё в видимых позициях — значит мы открыли
                        # ДРУГОЙ лот (target не открыт, так как он остался виден)
                        try:
                            with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                                f.write(
                                    f"  ABORT: target id={lot.id} still in visible lots "
                                    f"→ wrong lot opened\n"
                                )
                        except Exception:
                            pass
                        self._log_purchase(lot, rule, "skipped: wrong lot opened")
                        self.on_log(f"[~] {lot.name}: открылся другой лот, отмена")
                        if back_pos:
                            pyautogui.click(back_pos[0], back_pos[1])
                            time.sleep(timings.get("after_back_click", 0.30))
                        return False
                    # else: target пропал из видимых = он открыт у нас. ОК.
            except Exception as e:
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  [recheck error] {e}\n")
                except Exception:
                    pass

            # 2. Кнопка "Купить" (после скролла на фиксированной позиции)
            buy_pos = self._pick_buy_button(lot)
            if not buy_pos:
                self.on_log(f"[X] Не нашёл кнопку Купить для {lot.name}")
                self._log_purchase(lot, rule, "failed: buy not detected")
                if back_pos:
                    pyautogui.click(back_pos[0], back_pos[1])
                    time.sleep(timings.get("after_back_click", 0.30))
                return False

            buy_click_x = buy_pos[0] + random.randint(-2, 2)
            buy_click_y = buy_pos[1] + random.randint(-2, 2)
            try:
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  STEP 2: click BUY at ({buy_click_x}, {buy_click_y}) "
                            f"[needs_input={lot.needs_count_input}]\n")
            except Exception:
                pass
            pyautogui.click(buy_click_x, buy_click_y)
            time.sleep(timings["after_buy_click"])

            # 3. Клик "Подтвердить"
            confirm_x = confirm_pos[0] + random.randint(-2, 2)
            confirm_y = confirm_pos[1] + random.randint(-2, 2)
            try:
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  STEP 3: click CONFIRM at ({confirm_x}, {confirm_y})\n")
            except Exception:
                pass
            pyautogui.click(confirm_x, confirm_y)
            time.sleep(timings["after_confirm_click"])

            # 4. Клик "Назад"
            if back_pos:
                try:
                    with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                        f.write(f"  STEP 4: click BACK at {back_pos}\n")
                        f.write(f"  RESULT: OK\n")
                except Exception:
                    pass
                pyautogui.click(back_pos[0], back_pos[1])
                time.sleep(timings["after_back_click"])

            if orig:
                pyautogui.moveTo(orig.x, orig.y)

        except Exception as e:
            self.is_buying = False
            self._log_purchase(lot, rule, f"failed: {e}")
            self.on_log(f"[X] Ошибка покупки {lot.name}: {e}")
            return False
        finally:
            self.is_buying = False

        self._last_buy_ts = time.time()
        self._recent_buys[lot.id] = self._last_buy_ts
        rule.bought_count += 1
        self.save()
        self._log_purchase(lot, rule, "ok")
        self.on_buy(lot, rule)
        self.on_log(f"[$] КУПИЛ: {lot.name} за {lot.price}$ (правило: {rule.name})")
        return True

    def _pick_buy_button(self, lot: MarketLot = None) -> Optional[tuple[int, int]]:
        """Возвращает позицию кнопки «Купить».

        После того как мы делаем СКРОЛЛ ВНИЗ один раз после открытия лота,
        кнопка купить оказывается в одной и той же позиции для всех типов
        лотов (одежда, транспорт, дом, аренда). Поэтому возвращаем фиксированную
        точку `buy` из калибровки.
        """
        cal = self.calibration
        buy_pos = cal.buy_button()
        try:
            os.makedirs("logs", exist_ok=True)
            with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                import time as _t
                f.write(
                    f"{_t.strftime('%H:%M:%S')} BUY_POS (after scroll) => {buy_pos}\n"
                )
        except Exception:
            pass
        return buy_pos

    def _find_buy_button_by_screenshot(
            self, buy_pos: tuple[int, int],
            alt_pos: tuple[int, int]) -> Optional[tuple[int, int]]:
        """Ищет кнопку «Купить» через скриншот области между buy и buy_alt.

        Идея: между двумя точками калибровки находится область где кнопка
        точно есть. Делаем скриншот этой области (с запасом ±50px по бокам),
        ищем самый яркий «активный» пиксельный кластер. Это и есть кнопка.

        Возвращает None если ничего разумного не нашлось.
        """
        try:
            from PIL import ImageGrab
            import numpy as np
        except ImportError:
            return None

        try:
            x_center = (buy_pos[0] + alt_pos[0]) // 2
            x_min = max(0, x_center - 120)
            x_max = x_center + 120
            y_min = min(buy_pos[1], alt_pos[1]) - 25
            y_max = max(buy_pos[1], alt_pos[1]) + 25

            if x_max - x_min < 50 or y_max - y_min < 30:
                return None

            # Прячем окно BuyVito чтобы не попало в скриншот
            try:
                self.hide_window_for_pixel()
            except Exception:
                pass
            time.sleep(0.18)

            try:
                img = ImageGrab.grab(bbox=(x_min, y_min, x_max, y_max), all_screens=True)
            finally:
                try:
                    self.show_window_after_pixel()
                except Exception:
                    pass

            arr = np.array(img.convert("RGB"))
            h, w = arr.shape[:2]
            r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

            # ── Маска активной кнопки 5VITO ──
            # Кнопка имеет тёмный фон с яркой буквой «Купить за X$».
            # Текст белый или светло-серый, фон — тёмно-серый/чёрный.
            # Ищем СВЕТЛЫЕ пиксели (текст) и затем смотрим где их больше.
            # Текст кнопки — компактная горизонтальная полоска ~30-40px высотой.

            # Маска для светлого текста (текст внутри кнопки)
            mask_text = (r >= 200) & (g >= 200) & (b >= 200)

            # Маска для тёмного фона кнопки (rgb около (32-80, 32-80, 32-80))
            mask_button_bg = (
                (r >= 25) & (r <= 90) &
                (g >= 25) & (g <= 90) &
                (b >= 25) & (b <= 90) &
                (abs(r.astype(int) - g.astype(int)) <= 20) &
                (abs(g.astype(int) - b.astype(int)) <= 20)
            )

            # Складываем маски — ищем кластеры где рядом тёмный фон + светлый текст
            # (это и есть кнопка)
            mask = mask_button_bg | mask_text

            # Проектируем по Y — где пиков больше всего
            row_counts = mask.sum(axis=1)
            if row_counts.max() < 30:
                return None

            # Ищем самую плотную горизонтальную полоску
            # (центр кластера со счётчиком >= 70% максимума)
            threshold = row_counts.max() * 0.5
            heavy_rows = np.where(row_counts >= threshold)[0]
            if len(heavy_rows) == 0:
                return None

            # Центр Y — медиана плотных строк
            y_center_local = int(np.median(heavy_rows))

            # Центр X — среднее по тёмному фону на этой строке
            row_mask = mask_button_bg[y_center_local]
            xs = np.where(row_mask)[0]
            if len(xs) == 0:
                # Попробуем по text
                row_mask_text = mask_text[y_center_local]
                xs = np.where(row_mask_text)[0]
            if len(xs) == 0:
                return None

            x_center_local = int(np.median(xs))
            screen_x = x_min + x_center_local
            screen_y = y_min + y_center_local

            # Лог для дебага
            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    import time as _t
                    f.write(
                        f"  [screenshot pick] bbox=({x_min},{y_min},{x_max},{y_max}) "
                        f"button_bg={int(mask_button_bg.sum())} "
                        f"text={int(mask_text.sum())} "
                        f"=> ({screen_x},{screen_y})\n"
                    )
            except Exception:
                pass

            return (screen_x, screen_y)
        except Exception as e:
            try:
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  [screenshot pick error] {e}\n")
            except Exception:
                pass
            return None

    def _find_purple_button(self, buy_pos: tuple[int, int],
                            alt_pos: tuple[int, int]) -> Optional[tuple[int, int]]:
        """Делает скриншот области где может быть кнопка Купить и ищет
        её фиолетовый цвет.

        Возвращает (x, y) центра найденной кнопки или None если не найдено.
        """
        try:
            from PIL import ImageGrab
            import numpy as np
        except ImportError:
            return None

        try:
            # Bbox: 200px вокруг линии между buy и buy_alt
            x1 = min(buy_pos[0], alt_pos[0]) - 100
            x2 = max(buy_pos[0], alt_pos[0]) + 100
            y1 = min(buy_pos[1], alt_pos[1]) - 30
            y2 = max(buy_pos[1], alt_pos[1]) + 30

            if x2 - x1 < 50 or y2 - y1 < 20:
                return None

            # Прячем окно BuyVito
            try:
                self.hide_window_for_pixel()
            except Exception:
                pass
            time.sleep(0.18)

            try:
                img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
            finally:
                try:
                    self.show_window_after_pixel()
                except Exception:
                    pass

            arr = np.array(img.convert("RGB"))

            # ── Цветовая маска: фиолетово-синий цвет кнопки 5VITO ──
            # Опытным путём: кнопка имеет цвет в диапазоне:
            # R: 60-130, G: 30-90, B: 130-220
            # Hover увеличивает яркость на ~15-25
            r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
            mask = (
                (r >= 50) & (r <= 160) &
                (g >= 20) & (g <= 110) &
                (b >= 120) & (b <= 240) &
                (b > r + 30) & (b > g + 50)  # B > R и B > G — фиолетовый/синий
            )

            # Альтернативная маска для светлой версии (hover)
            mask_alt = (
                (r >= 130) & (r <= 200) &
                (g >= 80) & (g <= 160) &
                (b >= 200) & (b <= 255) &
                (b > r) & (b > g)
            )
            mask = mask | mask_alt

            count = int(mask.sum())

            # Лог
            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    import time as _t
                    f.write(f"{_t.strftime('%H:%M:%S')} bbox=({x1},{y1},{x2},{y2}) "
                            f"size={arr.shape} purple_pixels={count}\n")
            except Exception:
                pass

            if count < 100:
                return None  # слишком мало — кнопки нет

            # Найдём центр масс маски — это будет центр кнопки
            ys, xs = np.where(mask)
            if len(xs) == 0:
                return None
            cx = int(xs.mean()) + x1
            cy = int(ys.mean()) + y1

            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  → click at ({cx}, {cy})\n")
            except Exception:
                pass

            return (cx, cy)
        except Exception as e:
            try:
                os.makedirs("logs", exist_ok=True)
                with open("logs/buy_pick.log", "a", encoding="utf-8") as f:
                    f.write(f"  [find_purple_button error] {e}\n")
            except Exception:
                pass
            return None

    def _wait_lot_loaded(self, max_wait: float = 0.55):
        """Адаптивное ожидание открытия окна лота.

        После клика серверу нужно ~150-300мс чтобы вернуть данные лота.
        Мы делаем минимальную паузу 0.18с (клик регистрируется) и затем
        ждём появления признаков открытого лота в памяти.
        """
        import time as _t
        start = _t.time()
        # Минимум — клик должен успеть зарегистрироваться сервером
        _t.sleep(min(0.18, max_wait * 0.5))
        # Спим оставшееся время — нет смысла читать память на каждом шаге
        # (это сам себя замедлит на скан 50MB регионов)
        elapsed = _t.time() - start
        if elapsed < max_wait:
            _t.sleep(max_wait - elapsed)

    def _read_pixel_no_hover(self, pos: tuple[int, int]) -> tuple[int, int, int]:
        """Читает пиксель в idle-состоянии — отводит курсор далеко, ждёт, читает.

        Скрывает окно BuyVito на момент захвата чтобы ImageGrab захватывал
        ИГРУ под нашим окном, а не само окно (всё что под нашим UI было бы
        нашим UI).
        """
        try:
            x, y = pos
            park_x = max(10, x - 250)
            park_y = max(10, y - 200)
            try:
                pyautogui.moveTo(park_x, park_y)
            except Exception:
                pass

            # Прячем окно BuyVito (через сигнал в Qt-thread)
            try:
                self.hide_window_for_pixel()
            except Exception:
                pass
            # Даём время Qt применить opacity и UI убрать hover
            time.sleep(0.18)

            try:
                color = _get_pixel(x, y)
            finally:
                # Возвращаем окно
                try:
                    self.show_window_after_pixel()
                except Exception:
                    pass

            return color
        except Exception:
            return _get_pixel(pos[0], pos[1])

    # ── Persistence: правила ──
    def save(self):
        os.makedirs("logs", exist_ok=True)
        data = {
            "rules": [r.to_dict() for r in self.rules],
            "next_id": self._next_id,
        }
        with open(SNIPER_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load(self):
        if not os.path.exists(SNIPER_CONFIG_PATH):
            return
        try:
            with open(SNIPER_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.rules = [SniperRule.from_dict(d) for d in data.get("rules", [])]
            self._next_id = data.get("next_id", len(self.rules) + 1)
        except Exception:
            pass

    # ── Persistence: история покупок ──
    def _log_purchase(self, lot: MarketLot, rule: SniperRule, status: str):
        p = Purchase(
            lot_id=lot.id, name=lot.name, price=lot.price,
            rule_name=rule.name, timestamp=time.time(), status=status,
        )
        self.purchases.append(p)
        # Храним последние 500 записей
        if len(self.purchases) > 500:
            self.purchases = self.purchases[-500:]
        try:
            os.makedirs("logs", exist_ok=True)
            with open(PURCHASES_PATH, "w", encoding="utf-8") as f:
                json.dump([x.to_dict() for x in self.purchases],
                          f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        self.on_purchase_logged(p)

    def _load_purchases(self):
        if not os.path.exists(PURCHASES_PATH):
            return
        try:
            with open(PURCHASES_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.purchases = [
                Purchase(
                    lot_id=d.get("lot_id", 0), name=d.get("name", ""),
                    price=d.get("price", 0), rule_name=d.get("rule_name", ""),
                    timestamp=d.get("timestamp", 0.0), status=d.get("status", "ok"),
                ) for d in data
            ]
        except Exception:
            pass
