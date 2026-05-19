"""
Чтение состояния игрока из памяти CEF.

Что доступно:
  - playerCash (баланс наличных) — формат: 'mainHud.playerCash = 9368766;'
  - characterId
  - открыт ли маркетплейс (по наличию JSON-запроса лотов)
"""
from __future__ import annotations
import ctypes
import ctypes.wintypes as wt
import re
from typing import Optional

from .mem_market import find_renderer_pids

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

# Кеш регионов где находили нужные данные (PID → base, size)
_cash_region_cache: dict[int, tuple[int, int]] = {}
_market_region_cache: dict[int, tuple[int, int]] = {}


def _scan_for_pattern(pid: int, pattern: re.Pattern, region_cache: dict,
                      max_region: int = 50_000_000) -> Optional[bytes]:
    """Сканирует все регионы памяти процесса в поисках паттерна.
    Возвращает первое совпадение."""
    handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        return None

    # Сначала пробуем кешированный регион
    cached = region_cache.get(pid)
    if cached:
        base, size = cached
        try:
            buf = ctypes.create_string_buffer(size)
            read_bytes = ctypes.c_size_t(0)
            ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(base),
                                       buf, size, ctypes.byref(read_bytes))
            if ok and read_bytes.value > 0:
                data = buf.raw[:read_bytes.value]
                m = pattern.search(data)
                if m:
                    k32.CloseHandle(handle)
                    return m.group(0)
        except Exception:
            pass
        # Кеш протух
        region_cache.pop(pid, None)

    # Полный скан
    address = 0
    mbi = MEMORY_BASIC_INFO()
    while True:
        ret = k32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                 ctypes.byref(mbi), ctypes.sizeof(MEMORY_BASIC_INFO))
        if ret == 0:
            break
        if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                and 0 < mbi.RegionSize <= max_region):
            buf = ctypes.create_string_buffer(mbi.RegionSize)
            read_bytes = ctypes.c_size_t(0)
            ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(mbi.BaseAddress or 0),
                                       buf, mbi.RegionSize, ctypes.byref(read_bytes))
            if ok and read_bytes.value > 0:
                data = buf.raw[:read_bytes.value]
                m = pattern.search(data)
                if m:
                    region_cache[pid] = (mbi.BaseAddress or 0, mbi.RegionSize)
                    k32.CloseHandle(handle)
                    return m.group(0)

        next_addr = (mbi.BaseAddress or 0) + mbi.RegionSize
        if next_addr <= address:
            break
        address = next_addr

    k32.CloseHandle(handle)
    return None


# ── Player Cash ──
# В памяти есть строка вида: 'mainHud.playerCash = 9368766;'
# Это присваивание в JS через CEF DevTools eval — отражает текущий баланс.
_CASH_PATTERN = re.compile(rb'mainHud\.playerCash\s*=\s*(\d+)')


def read_player_cash() -> Optional[int]:
    """Читает текущий баланс НАЛИЧНЫХ из памяти CEF.

    Внимание: 5VITO маркетплейс списывает с КАРТЫ, а не с наличных.
    Это значение информативное.
    """
    pids = find_renderer_pids()
    for pid in pids:
        match = _scan_for_pattern(pid, _CASH_PATTERN, _cash_region_cache)
        if match:
            try:
                m = re.search(rb'(\d+)', match)
                if m:
                    return int(m.group(1))
            except Exception:
                pass
    return None


# ── Card Balance ──
# В памяти Vue-ATM компонента есть поле bankMoney — оно хранит
# отформатированную строку баланса карты ПОСЛЕ того как юзер
# нажал "Проверить баланс" в ATM. До этого поле пустое.
# Формат: "1 234 567" (с пробелами как разделитель тысяч).
# Регекс ловит присваивание в JS.
_CARD_PATTERNS = [
    # Формат: bankMoney:"1 234 567"  или  bankMoney = "1 234 567"
    re.compile(rb'bankMoney["\']?\s*[:=]\s*["\']([\d\s]+)["\']'),
    # Формат: this.bankMoney = "1 234 567"
    re.compile(rb'this\.bankMoney\s*=\s*["\']([\d\s]+)["\']'),
]
_card_region_cache: dict[int, tuple[int, int]] = {}


def read_card_balance() -> Optional[int]:
    """Читает последний известный баланс БАНКОВСКОЙ КАРТЫ.

    Возвращает значение из памяти ATM-компонента — оно обновляется когда
    игрок нажимает "Проверить баланс" в ATM. Если игрок ни разу не проверял
    после захода — будет None.

    Карта используется на 5VITO для покупок (в отличие от наличных).
    """
    pids = find_renderer_pids()
    for pid in pids:
        for pattern in _CARD_PATTERNS:
            match = _scan_for_pattern(pid, pattern, _card_region_cache)
            if match:
                m = pattern.search(match)
                if m:
                    try:
                        # Удаляем все пробелы и парсим
                        digits = re.sub(rb'\s', b'', m.group(1))
                        return int(digits)
                    except Exception:
                        pass
    return None


# ── Marketplace open state ──
# Когда маркетплейс открыт, в памяти есть JSON запроса лотов:
#   {"id":-1,"offset":0,"categoryId":N,"sort":...,"name":"..."}
# Категория и поисковый текст показывают что юзер видит.
_MARKET_PATTERN = re.compile(
    rb'\{"id":-1,"offset":\d+,"categoryId":(\d+),"sort":\d+,"sortType":\d+,"name":"([^"]*)"'
)


def read_marketplace_state() -> Optional[dict]:
    """Читает состояние открытого маркетплейса.

    Возвращает {'category_id': int, 'search': str} если маркетплейс открыт,
    или None если закрыт / не найдено в памяти.
    """
    pids = find_renderer_pids()
    for pid in pids:
        match = _scan_for_pattern(pid, _MARKET_PATTERN, _market_region_cache)
        if match:
            m = _MARKET_PATTERN.search(match)
            if m:
                return {
                    "category_id": int(m.group(1)),
                    "search": m.group(2).decode("utf-8", errors="ignore"),
                }
    return None


# ── Открытый сейчас лот ──
# Когда юзер кликает на лот, в маркетплейсе делается запрос вида:
#   "name":"HASH:WIN25_M_4_500_0"
# где WIN25_M_4_500_0 — itemHash (уникальный код модели/цвета).
# По этому коду можем определить ЧТО ИМЕННО юзер сейчас рассматривает.
_HASH_PATTERN = re.compile(rb'"name":"HASH:([A-Za-z0-9_]+)"')


def read_open_lot() -> Optional[dict]:
    """Возвращает {'hash': str} если юзер открыл/ищет конкретный лот по hash.

    Возвращает None если юзер просто листает каталог.
    """
    pids = find_renderer_pids()
    for pid in pids:
        match = _scan_for_pattern(pid, _HASH_PATTERN, _open_lot_region_cache)
        if match:
            m = _HASH_PATTERN.search(match)
            if m:
                return {"hash": m.group(1).decode("utf-8", errors="ignore")}
    return None


_open_lot_region_cache: dict[int, tuple[int, int]] = {}


# ── Категории маркетплейса (из исходников) ──
MARKETPLACE_CATEGORIES = {
    0: "Все",
    1: "Предметы",
    2: "Одежда и аксессуары",
    3: "Сумки и рюкзаки",
    4: "Транспорт",
    5: "Квартиры",
    6: "Дома",
    7: "Бизнесы",
    8: "Услуги",
    9: "DASH",
    100: "Новое объявление",
}
