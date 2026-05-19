"""
Memory Marketplace Reader — читает ответ маркетплейса из RAM CEF-процесса.
Данные хранятся в UTF-16LE. Парсим массив товаров.

Формат лота (массив):
[0]  ID (int)
[1]  TYPE ("ITEM", "HOUSE_RENT", "VEHICLE_RENT")
[2]  NAME (string)
[3]  QUANTITY (int) или DESCRIPTION (string)
[4]  DESCRIPTION (string)
[5]  IMAGE (string) — "{C}m_4_273_1.png" или "chiron" или "ea920d84..."
[6]  COLOR (string, обычно пустой)
[7]  ? (0)
[8]  PRICE (int)
[9]  HOURS/DAYS (int) — срок аренды или кол-во
[10] ? (0)
[11] ? (0)
[12] PRIORITY/LEVEL (int)
[13] ? (0)
[14] ? (0)
[15] DATE_FROM ("14/05 15:29")
[16] DATE_TO ("15/05 15:29")
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import psutil

# Windows API
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
PAGE_READONLY = 0x02
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
READABLE = (PAGE_READWRITE, PAGE_READONLY, PAGE_EXECUTE_READ, PAGE_EXECUTE_READWRITE)


class MEMORY_BASIC_INFO(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


k32 = ctypes.windll.kernel32
k32.OpenProcess.restype = wt.HANDLE
k32.ReadProcessMemory.restype = wt.BOOL
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
k32.CloseHandle.restype = wt.BOOL


# ============================================================
# DATA MODEL
# ============================================================
@dataclass
class MarketLot:
    id: int = 0
    type: str = ""          # ITEM, HOUSE_RENT, VEHICLE_RENT
    name: str = ""
    quantity: int = 1
    description: str = ""
    image: str = ""
    color: str = ""
    price: int = 0
    duration: int = 0       # часы аренды
    priority: int = 0
    date_from: str = ""
    date_to: str = ""
    size: str = ""          # М/Ж — извлекаем из description
    item_hash: str = ""     # itemHash вида "WIN25_M_4_CRP_1" (для одежды)
                            # — соответствует search="HASH:..."

    @property
    def is_rent(self) -> bool:
        """Аренда (дом/транспорт/квартира) — для них показывается input часов."""
        return self.type in ("HOUSE_RENT", "VEHICLE_RENT", "APT_RENT")

    @property
    def is_auction(self) -> bool:
        """Аукцион — для него показывается input ставки."""
        # Признак аукциона из памяти не виден, оставляем False по умолчанию.
        # В будущем можно детектировать по полю в массиве лота.
        return False

    @property
    def needs_count_input(self) -> bool:
        """Показывает ли UI поле ввода количества/часов/ставки.

        Из исходников Vue-компонента маркетплейса:
          v-if="currentLot.isAuction || currentLot.count > 1 || lotIsRent(currentLot)"

        Этот input ВЫШЕ кнопки купить → если он есть, кнопка ВНИЗУ (buy_alt).
        Если input'а нет — кнопка СВЕРХУ (buy).

        ВАЖНО: помимо input'а кнопку вниз сдвигает также блок характеристик
        (для VEHICLE, HOUSE, BIZ). Поэтому действительное правило проще:

          ВВЕРХУ только для обычной одежды (ITEM с count=1).
          ВО ВСЕХ ОСТАЛЬНЫХ случаях — ВНИЗУ.
        """
        # Простой ITEM (одежда, единичный товар) → кнопка ВВЕРХУ
        if self.type == "ITEM" and self.quantity == 1:
            return False
        # Всё остальное (VEHICLE/HOUSE/BIZ/RENT/штучные ITEM, аукционы) → ВНИЗУ
        return True

    @property
    def image_url(self) -> str:
        """Формирует полный URL картинки."""
        img = self.image
        if not img:
            return ""
        # Одежда: {C}m_4_273_1.png
        if img.startswith("{C}"):
            return f"https://files.gta5rp.com/Clothes512/{img[3:]}"
        # Транспорт с префиксом: {COM}int9900i
        if img.startswith("{COM}"):
            return f"https://files.gta5rp.com/Roulette/{img[5:]}.png"
        # SVG/PNG предметы (skill-up.svg, 4-plate.png) — внутренние,
        # пробуем через Roulette или Items
        if img.endswith(".svg") or img.endswith(".png"):
            if "/" not in img:
                return f"https://files.gta5rp.com/Roulette/{img}"
            return ""
        # Координаты (дома) — нет картинки
        if re.match(r'^-?\d+\.\d+_', img):
            return ""
        # Короткое имя транспорта (ducativ4s, bmw730, chaser81)
        if img and (img.isalnum() or all(c.isalnum() or c in "-_" for c in img)):
            return f"https://files.gta5rp.com/Roulette/{img}.png"
        return ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "quantity": self.quantity,
            "description": self.description,
            "image": self.image,
            "image_url": self.image_url,
            "color": self.color,
            "price": self.price,
            "duration": self.duration,
            "priority": self.priority,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "size": self.size,
            "item_hash": self.item_hash,
        }


# ============================================================
# MEMORY SCANNER
# ============================================================
# Маркер ответа маркетплейса: {"s":true,"d":[true,[[
# В UTF-16LE и ASCII
MARKER_ASCII = b'{"s":true,"d":[true,[['
MARKER_UTF16 = '{"s":true,"d":[true,[['.encode("utf-16-le")


def find_renderer_pids() -> list[int]:
    pids = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if "ragemp_game_ui" in (p.info["name"] or "").lower():
                cmd = " ".join(p.info["cmdline"] or [])
                if "--type=renderer" in cmd:
                    pids.append(p.info["pid"])
        except Exception:
            pass
    return pids


def read_marketplace_from_memory(pids: list[int] = None) -> Optional[bytes]:
    """Reads marketplace data. Uses cache, falls back to full scan."""
    if pids is None:
        pids = find_renderer_pids()

    # Fast path: cached region
    cached = _region_cache.get("fast")
    if cached:
        pid, base, size = cached
        handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if handle:
            result = _check_region(handle, base, min(size, 300_000))
            k32.CloseHandle(handle)
            if result:
                return result
        _region_cache.pop("fast", None)

    # Full scan — find ALL regions with marker, return the one
    # whose first 200 bytes differ from last known
    for pid in pids:
        data = _scan_pid_for_marker(pid)
        if data:
            return data
    return None


def _scan_pid_for_marker(pid: int) -> Optional[bytes]:
    """Ищет ВСЕ регионы с маркером, берёт тот где макс первый ID."""
    handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        return None

    address = 0
    mbi = MEMORY_BASIC_INFO()
    probe_buf = ctypes.create_string_buffer(256)
    candidates = []  # (first_id, raw_data)

    while True:
        ret = k32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                 ctypes.byref(mbi), ctypes.sizeof(MEMORY_BASIC_INFO))
        if ret == 0:
            break

        if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                and 0 < mbi.RegionSize <= 50_000_000):
            # Быстрая проверка первых 256 байт
            read_bytes = ctypes.c_size_t(0)
            ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(mbi.BaseAddress),
                                       probe_buf, 256, ctypes.byref(read_bytes))
            if ok and read_bytes.value > 50:
                probe = probe_buf.raw[:read_bytes.value]
                has_marker = any(m in probe for m in (MARKER_UTF16, MARKER_ASCII))

                if has_marker:
                    # Маркер в начале — читаем полностью
                    result = _check_region(handle, mbi.BaseAddress or 0,
                                           min(mbi.RegionSize, 300_000))
                    if result:
                        fid = _extract_first_id(result)
                        candidates.append((fid, result, mbi.BaseAddress or 0, mbi.RegionSize))

        next_addr = (mbi.BaseAddress or 0) + mbi.RegionSize
        if next_addr <= address:
            break
        address = next_addr

    k32.CloseHandle(handle)

    if not candidates:
        return None
    # Take max first ID (most recent lots)
    candidates.sort(key=lambda x: x[0], reverse=True)
    best = candidates[0]
    if best[2] and best[3]:
        _region_cache["fast"] = (pid, best[2], best[3])
    return best[1]


def _extract_first_id(raw: bytes) -> int:
    """Быстро извлекает первый ID из raw данных."""
    # Ищем первое число после маркера
    text = raw[:200].replace(b'\x00', b'').decode('utf-8', errors='ignore')
    import re
    m = re.search(r'\[(\d{7,}),', text)
    if m:
        return int(m.group(1))
    return 0


def _check_region(handle, base_addr: int, region_size: int) -> Optional[bytes]:
    """Читает регион и ищет маркер."""
    buf = ctypes.create_string_buffer(region_size)
    read_bytes = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(base_addr),
                               buf, region_size, ctypes.byref(read_bytes))
    if not ok or read_bytes.value == 0:
        return None
    data = buf.raw[:read_bytes.value]
    for marker in (MARKER_UTF16, MARKER_ASCII):
        idx = data.find(marker)
        if idx != -1:
            return data[idx:idx + 300 * 1024]
    return None


# Кеш регионов памяти (PID → список (base, size))
_region_cache: dict[int, list[tuple[int, int]]] = {}


# ============================================================
# PARSER
# ============================================================
def parse_marketplace_response(raw: bytes) -> list[MarketLot]:
    """Парсит raw bytes ответа маркетплейса."""
    try:
        text = _decode_mixed(raw)
        lots = _parse_json_lots(text)
        return lots
    except Exception as e:
        print(f"Parse error: {e}")
        return []


def _decode_mixed(data: bytes) -> str:
    """Декодирует блок из памяти CEF."""
    # Проверяем: UTF-16LE?
    # Если первые байты = 0x7B 0x00 ('{' в UTF-16LE)
    if len(data) > 1 and data[1:2] == b'\x00':
        try:
            return data.decode("utf-16-le", errors="ignore")
        except Exception:
            pass

    # ASCII маркер — после него может быть UTF-16LE или ASCII
    marker_a = b'{"s":true,"d":[true,[['
    if data.startswith(marker_a):
        rest = data[len(marker_a):]
        # Проверяем кодировку rest
        if len(rest) > 1 and rest[1:2] == b'\x00':
            prefix = '{"s":true,"d":[true,[['
            try:
                return prefix + rest.decode("utf-16-le", errors="ignore")
            except Exception:
                pass
        # Много нулей — strip
        null_count = rest[:200].count(0)
        if null_count > 50:
            prefix = '{"s":true,"d":[true,[['
            return prefix + rest.replace(b'\x00', b'').decode("utf-8", errors="ignore")
        # Чистый ASCII
        return data.decode("utf-8", errors="ignore")

    # Грубый strip нулей
    return data.replace(b'\x00', b'').decode("utf-8", errors="ignore")


def _parse_json_lots(text: str) -> list[MarketLot]:
    """Парсит текст JSON-ответа в список лотов."""
    lots = []

    # Стратегия 1: json.loads всего блока
    try:
        end_idx = text.rfind("]]}") 
        if end_idx > 0:
            json_text = text[:end_idx + 3]
            data = json.loads(json_text)
            if isinstance(data, dict) and data.get("s") is True:
                d = data.get("d", [])
                if isinstance(d, list) and len(d) >= 2 and isinstance(d[1], list):
                    for item in d[1]:
                        if isinstance(item, list) and len(item) >= 15:
                            lot = _parse_lot_array(item)
                            if lot:
                                lots.append(lot)
            if lots:
                return lots
    except json.JSONDecodeError:
        pass

    # Стратегия 2: ищем каждый лот как отдельный JSON-массив
    # Паттерн: [число_7+_цифр, "TYPE", ...] 
    import re
    for m in re.finditer(r'\[(\d{7,}),', text):
        start = m.start()
        # Ищем конец массива
        depth = 0
        end = start
        for i, c in enumerate(text[start:start + 800]):
            if c == '[':
                depth += 1
            elif c == ']':
                depth -= 1
                if depth == 0:
                    end = start + i + 1
                    break
        if end <= start:
            continue
        lot_str = text[start:end]
        try:
            arr = json.loads(lot_str)
            if isinstance(arr, list) and len(arr) >= 15:
                lot = _parse_lot_array(arr)
                if lot:
                    lots.append(lot)
        except json.JSONDecodeError:
            continue

    return lots


def _parse_lot_array(arr: list) -> Optional[MarketLot]:
    """Парсит один лот из массива.
    Формат (17 элементов):
      [0]  ID
      [1]  TYPE ("ITEM", "VEHICLE_RENT", "HOUSE_RENT", "VEHICLE", "OTHER")
      [2]  NAME
      [3]  QUANTITY / HOURS (int или str)
      [4]  DESCRIPTION (с размером в скобках)
      [5]  IMAGE ("{C}m_4_273_1.png", "{COM}chiron", "hash.jpg", "skill-up.svg")
      [6]  COLOR (обычно "")
      [7]  ? (0)
      [8]  PRICE
      [9]  ? (1 для ITEM, часы для RENT)
      [10] ? (0)
      [11] ? (0)
      [12] PRIORITY/LEVEL
      [13] ? (0)
      [14] ? (0)
      [15] DATE_FROM
      [16] DATE_TO
    """
    try:
        lot_type = str(arr[1]) if len(arr) > 1 else ""
        price = int(arr[8]) if len(arr) > 8 and arr[8] else 0

        # Для аренды: [3] = часы, [8] = цена за час
        # Для ITEM: [3] = тип (2=М?), [8] = полная цена
        duration = 0
        quantity = 1
        if len(arr) > 3:
            val3 = arr[3]
            if lot_type in ("VEHICLE_RENT", "HOUSE_RENT"):
                if isinstance(val3, int):
                    duration = val3
                elif isinstance(val3, str) and val3.isdigit():
                    duration = int(val3)
            else:
                if isinstance(val3, int):
                    quantity = val3

        # Image
        image = str(arr[5]) if len(arr) > 5 and arr[5] else ""

        lot = MarketLot(
            id=int(arr[0]) if arr[0] else 0,
            type=lot_type,
            name=str(arr[2]) if len(arr) > 2 else "",
            quantity=quantity,
            description=str(arr[4]) if len(arr) > 4 and arr[4] else "",
            image=image,
            color=str(arr[6]) if len(arr) > 6 and arr[6] else "",
            price=price,
            duration=duration,
            priority=int(arr[12]) if len(arr) > 12 and arr[12] else 0,
            date_from=str(arr[15]) if len(arr) > 15 and arr[15] else "",
            date_to=str(arr[16]) if len(arr) > 16 and arr[16] else "",
            item_hash=str(arr[22]) if len(arr) > 22 and arr[22] and isinstance(arr[22], str) else "",
        )

        lot.size = _extract_size(lot.description or lot.name)
        return lot
    except Exception:
        return None


def _extract_size(text: str) -> str:
    """Извлекает размер (М/Ж) из описания."""
    m = re.search(r'\(([МЖ])\)', text)
    if m:
        return m.group(1)
    m = re.search(r'\((\u041c)\)', text)  # М unicode
    if m:
        return "М"
    m = re.search(r'\((\u0416)\)', text)  # Ж unicode
    if m:
        return "Ж"
    return ""


# ============================================================
# LIVE SCANNER (фоновый поток)
# ============================================================
class MarketScanner:
    """Периодически сканирует память и отдаёт обновления."""

    def __init__(self):
        self.running = False
        self.lots: list[MarketLot] = []
        self.scan_count = 0
        self.last_ids: set[int] = set()

        # callbacks
        self.on_update: Callable[[list[MarketLot]], None] = lambda lots: None
        self.on_new_lots: Callable[[list[MarketLot]], None] = lambda lots: None
        self.on_log: Callable[[str, str], None] = lambda msg, color: None
        self.on_error: Callable[[str], None] = lambda msg: None

        self._interval = 1.0  # секунды между сканами

    def start(self, interval: float = 1.0):
        if self.running:
            return
        self.running = True
        self._interval = interval
        self.last_ids.clear()
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.running = False

    def scan_once(self) -> list[MarketLot]:
        """Одиночный скан — возвращает список лотов."""
        pids = find_renderer_pids()
        if not pids:
            self.on_error("CEF renderer не найден")
            return []

        raw = read_marketplace_from_memory(pids)
        if not raw:
            self.on_error("Ответ маркетплейса не найден в памяти")
            return []

        lots = parse_marketplace_response(raw)
        self.lots = lots
        self.scan_count += 1
        return lots

    def _loop(self):
        while self.running:
            try:
                lots = self.scan_once()
                if lots:
                    self.on_update(lots)

                    # Новые лоты
                    current_ids = {lot.id for lot in lots}
                    new_ids = current_ids - self.last_ids
                    if new_ids and self.last_ids:  # не первый скан
                        new_lots = [l for l in lots if l.id in new_ids]
                        if new_lots:
                            self.on_new_lots(new_lots)
                    self.last_ids = current_ids

            except Exception as e:
                self.on_error(str(e))

            time.sleep(self._interval)
