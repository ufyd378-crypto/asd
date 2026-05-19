"""
Чтение marketBuy.list — что игрок реально видит в открытом 5VITO.

Когда игрок открывает 5VITO в магазине, исходник Vue-компонента делает:
    this.list = a.list.map(a => ({
        name: a[0], itemId: a[1], ico: a[2]/<url>,
        price: a[3], count: a[4], countForBuy: 1
    }))

Этот массив объектов лежит в куче V8 пока 5VITO открыт. Если читать его —
получаем точный порядок и состав того что покажет игроку игра. Этот порядок
может отличаться от HTTP /marketplace/list (другой sort/cache), и именно по
нему сервер делает покупку через индекс `i` в server_market_buy.

Использование:
    from core.mem_marketbuy import read_marketbuy_list
    items = read_marketbuy_list()
    if items:
        for i, it in enumerate(items):
            print(f"#{i}: {it['name']}  {it['price']}$  x{it['count']}")
"""
from __future__ import annotations

import ctypes
import re
from typing import Optional

from .mem_market import find_renderer_pids
from .mem_player import (
    PROCESS_VM_READ, PROCESS_QUERY_INFORMATION,
    MEM_COMMIT, READABLE,
    MEMORY_BASIC_INFO, k32,
)


# Объект в памяти: {name:"...",itemId:"...",ico:"...",price:N,count:N,countForBuy:1}
# Минимальная сигнатура — три поля подряд: itemId, ico, price.
# Ловим именно их чтобы не путаться с другими itemId-структурами (cooking и т.п.).
_OBJ_PATTERN = re.compile(
    rb'\{[^{}]{0,200}'
    rb'name:"([^"]{1,80})",'
    rb'itemId:"([^"]{1,80})",'
    rb'ico:"([^"]{1,200})",'
    rb'price:(\d+),'
    rb'count:(\d+),'
    rb'countForBuy:\d+'
    rb'[^{}]{0,50}\}'
)

# Кеш регионов — переиспользуем для скорости
_region_cache: dict[int, tuple[int, int]] = {}


def _scan_region(handle, base: int, size: int) -> Optional[list]:
    """Сканирует один регион и возвращает список найденных объектов."""
    if size <= 0 or size > 50_000_000:
        return None
    buf = ctypes.create_string_buffer(size)
    nr = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(
        handle, ctypes.c_void_p(base), buf, size, ctypes.byref(nr))
    if not ok or nr.value == 0:
        return None
    raw = buf.raw[:nr.value]
    items: list[dict] = []
    seen: set[tuple] = set()
    for m in _OBJ_PATTERN.finditer(raw):
        try:
            name = m.group(1).decode("utf-8", errors="ignore")
            item_id = m.group(2).decode("utf-8", errors="ignore")
            ico = m.group(3).decode("utf-8", errors="ignore")
            price = int(m.group(4))
            count = int(m.group(5))
        except Exception:
            continue
        # Дедуп — может быть несколько копий (Vue clone)
        key = (name, item_id, price, count)
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "name": name,
            "itemId": item_id,
            "ico": ico,
            "price": price,
            "count": count,
        })
    return items if items else None


def read_marketbuy_list() -> Optional[list[dict]]:
    """Возвращает список лотов из открытого 5VITO в порядке как у игрока на экране.

    Возвращает None если 5VITO не открыт или список пустой.
    Каждый элемент: {name, itemId, ico, price, count}.
    """
    pids = find_renderer_pids()
    for pid in pids:
        h = k32.OpenProcess(
            PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not h:
            continue
        try:
            # Сначала пробуем кеш
            cached = _region_cache.get(pid)
            if cached:
                items = _scan_region(h, cached[0], cached[1])
                if items:
                    return items
                # Кеш протух
                _region_cache.pop(pid, None)

            # Полный скан
            addr = 0
            mbi = MEMORY_BASIC_INFO()
            while True:
                ret = k32.VirtualQueryEx(
                    h, ctypes.c_void_p(addr),
                    ctypes.byref(mbi), ctypes.sizeof(MEMORY_BASIC_INFO))
                if ret == 0:
                    break
                if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                        and 0 < mbi.RegionSize <= 50_000_000):
                    items = _scan_region(
                        h, mbi.BaseAddress or 0, mbi.RegionSize)
                    if items:
                        _region_cache[pid] = (mbi.BaseAddress or 0, mbi.RegionSize)
                        return items
                nxt = (mbi.BaseAddress or 0) + mbi.RegionSize
                if nxt <= addr:
                    break
                addr = nxt
        finally:
            k32.CloseHandle(h)
    return None


def find_lot_index_by_match(items: list[dict], name: str = "",
                             price: int = 0,
                             item_hash: str = "") -> Optional[int]:
    """Ищет в списке открытого 5VITO индекс лота, который точнее всего
    соответствует переданному имени/цене/хешу.

    Возвращает индекс (0-based) или None.
    """
    if not items:
        return None
    # 1. По хешу (точное совпадение itemId)
    if item_hash:
        for i, it in enumerate(items):
            if it.get("itemId", "") == item_hash:
                return i
    # 2. По имени + цене
    if name:
        name_l = name.lower().strip()
        for i, it in enumerate(items):
            it_name = (it.get("name") or "").lower().strip()
            if it_name == name_l and (price <= 0 or it.get("price") == price):
                return i
        # 3. По имени без цены
        for i, it in enumerate(items):
            it_name = (it.get("name") or "").lower().strip()
            if it_name == name_l:
                return i
    return None
