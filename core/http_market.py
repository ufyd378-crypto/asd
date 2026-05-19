"""
HTTP API клиент для 5VITO маркетплейса.

Извлекает токен сессии из памяти CEF (httpUrl + httpPlayerId + httpPlayerToken)
и делает прямые HTTP запросы к серверу 5VITO. Это быстрее чем сканирование памяти,
даёт чистый JSON, и через keep-alive — повторные запросы ~30мс.

Также экспортирует AsyncFetcher — пайплайн параллельных запросов через httpx.AsyncClient.
"""
from __future__ import annotations
import asyncio
import ctypes
import ctypes.wintypes as wt
import json
import re
import threading
import time
from typing import Optional

import httpx

# orjson — быстрый JSON парсер (5-10x vs stdlib). Опционально.
try:
    import orjson
    def _fast_loads(b):
        return orjson.loads(b)
    def _fast_dumps(obj) -> bytes:
        return orjson.dumps(obj)
except ImportError:
    def _fast_loads(b):
        if isinstance(b, (bytes, bytearray)):
            b = b.decode("utf-8")
        return json.loads(b)
    def _fast_dumps(obj) -> bytes:
        return json.dumps(obj, separators=(',', ':')).encode("utf-8")

from .mem_market import find_renderer_pids, MarketLot, _parse_lot_array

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

_creds_cache: dict = {"url": None, "pid": None, "token": None, "ts": 0}
_CACHE_TTL = 60.0

_http_client: Optional[httpx.Client] = None


def _get_client() -> httpx.Client:
    """Sync HTTP клиент с keep-alive."""
    global _http_client
    if _http_client is None:
        _http_client = httpx.Client(
            timeout=httpx.Timeout(connect=1.0, read=1.5, write=1.0, pool=1.0),
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
            http2=False,
            verify=True,
        )
    return _http_client


_QUERY_PAT = re.compile(
    rb'\{"id":-1,"offset":\d+,"categoryId":\d+,"sort":\d+,"sortType":\d+,'
    rb'"name":"[^"]*","filterIsBuy":"[^"]*","filterIsAuction":"[^"]*",'
    rb'"filterPriceMin":"[^"]*","filterPriceMax":"[^"]*",'
    rb'"filter1":\d+,"filter2":\d+,"filter3":\d+,"_i":(\d+),"_t":"([^"]+)"\}'
)
_URL_PAT = re.compile(rb'https?://murrieta[^/\s]*\.gta5rp\.com(?::\d+)?')


def _scan_memory_for_creds() -> Optional[tuple[str, int, str]]:
    pids = find_renderer_pids()
    for pid in pids:
        handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not handle:
            continue
        address = 0
        mbi = MEMORY_BASIC_INFO()
        token_val = None
        url_val = None
        while True:
            ret = k32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                     ctypes.byref(mbi), ctypes.sizeof(MEMORY_BASIC_INFO))
            if ret == 0:
                break
            if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                    and 0 < mbi.RegionSize <= 50_000_000):
                buf = ctypes.create_string_buffer(mbi.RegionSize)
                read_bytes = ctypes.c_size_t(0)
                ok = k32.ReadProcessMemory(handle, ctypes.c_void_p(mbi.BaseAddress or 0),
                                           buf, mbi.RegionSize, ctypes.byref(read_bytes))
                if ok and read_bytes.value > 0:
                    clean = buf.raw[:read_bytes.value].replace(b'\x00', b'')
                    if not token_val:
                        m = _QUERY_PAT.search(clean)
                        if m:
                            token_val = (int(m.group(1)), m.group(2).decode("utf-8", errors="ignore"))
                    if not url_val:
                        m = _URL_PAT.search(clean)
                        if m:
                            url_val = m.group(0).decode("utf-8", errors="ignore")
                    if token_val and url_val:
                        break
            next_addr = (mbi.BaseAddress or 0) + mbi.RegionSize
            if next_addr <= address:
                break
            address = next_addr
        k32.CloseHandle(handle)
        if token_val and url_val:
            return url_val, token_val[0], token_val[1]
    return None


def get_credentials(force_refresh: bool = False) -> Optional[tuple[str, int, str]]:
    now = time.time()
    if not force_refresh and _creds_cache["url"] and (now - _creds_cache["ts"]) < _CACHE_TTL:
        return _creds_cache["url"], _creds_cache["pid"], _creds_cache["token"]
    creds = _scan_memory_for_creds()
    if creds:
        _creds_cache["url"], _creds_cache["pid"], _creds_cache["token"] = creds
        _creds_cache["ts"] = now
        return creds
    return None


def _build_body(category_id: int, offset: int, name: str, price_min: str, price_max: str,
                sort: int, sort_type: int, pid: int, token: str) -> dict:
    return {
        "id": -1, "offset": offset, "categoryId": category_id,
        "sort": sort, "sortType": sort_type, "name": name,
        "filterIsBuy": "", "filterIsAuction": "",
        "filterPriceMin": price_min, "filterPriceMax": price_max,
        "filter1": 0, "filter2": 0, "filter3": 0,
        "_i": pid, "_t": token,
    }


def _parse_response(data) -> Optional[list[MarketLot]]:
    if not isinstance(data, dict) or not data.get("s"):
        return None
    d = data.get("d", [])
    if not isinstance(d, list) or len(d) < 2:
        return []
    raw_lots = d[1] if isinstance(d[1], list) else []
    lots: list[MarketLot] = []
    for arr in raw_lots:
        if isinstance(arr, list) and len(arr) >= 15:
            lot = _parse_lot_array(arr)
            if lot:
                lots.append(lot)
    return lots


def fetch_marketplace(category_id: int = 0, offset: int = 0,
                      name: str = "", price_min: str = "", price_max: str = "",
                      sort: int = 0, sort_type: int = 0,
                      timeout: float = 1.5) -> Optional[list[MarketLot]]:
    """Sync HTTP запрос к /marketplace/list."""
    creds = get_credentials()
    if not creds:
        return None
    url, pid, token = creds
    body = _build_body(category_id, offset, name, price_min, price_max, sort, sort_type, pid, token)
    try:
        client = _get_client()
        if timeout != 1.5:
            r = client.post(f"{url}/marketplace/list", json=body, timeout=timeout)
        else:
            r = client.post(f"{url}/marketplace/list", json=body)
        if r.status_code != 200:
            return None
        return _parse_response(r.json())
    except Exception:
        return None


# ============================================================
# AsyncFetcher — пайплайн параллельных запросов
# ============================================================
class AsyncFetcher:
    """Запускает фоновый поток с asyncio loop, в котором параллельно
    выкачиваются HTTP-ответы маркетплейса. Поддерживает до N
    одновременных in-flight запросов, что даёт максимальный rps.
    """

    def __init__(self, max_concurrent: int = 3):
        self.max_concurrent = max_concurrent
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Optional[httpx.AsyncClient] = None
        self._on_lots = lambda lots: None
        self._req_count = 0
        self._error_count = 0
        self._req_window_start = time.time()

    def start(self, on_lots):
        if self._running:
            return
        self._running = True
        self._on_lots = on_lots
        self._req_count = 0
        self._error_count = 0
        self._req_window_start = time.time()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        # Шедулим закрытие клиента
        if self._loop and self._client:
            try:
                asyncio.run_coroutine_threadsafe(self._client.aclose(), self._loop)
            except Exception:
                pass

    def get_stats(self) -> dict:
        elapsed = time.time() - self._req_window_start
        rps = self._req_count / max(elapsed, 0.001)
        return {
            "rps": rps,
            "total": self._req_count,
            "errors": self._error_count,
            "elapsed": elapsed,
        }

    def reset_stats(self):
        self._req_count = 0
        self._error_count = 0
        self._req_window_start = time.time()

    def _run_loop(self):
        try:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._loop.run_until_complete(self._main())
        except Exception:
            pass

    async def _main(self):
        # ── Async HTTP клиент: HTTP/2 + увеличенный пул ──
        # HTTP/2 даёт настоящий multiplex: много запросов в одном TCP-соединении
        # без гонки за слот и без TLS handshake на каждый запрос.
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=1.0, read=1.5, write=0.5, pool=0.5),
            limits=httpx.Limits(
                max_keepalive_connections=max(self.max_concurrent, 8),
                max_connections=self.max_concurrent + 8,
            ),
            http2=True,
            verify=True,
        )

        # Прогреваем токен
        creds = get_credentials()
        if not creds:
            await asyncio.sleep(0.5)
            creds = get_credentials(force_refresh=True)
            if not creds:
                self._running = False
                return

        url, pid, token = creds
        endpoint = f"{url}/marketplace/list"

        # ── Pre-built тело запроса ──
        # Все наши запросы идентичны (всегда categoryId=0, offset=0, ...).
        # Сериализуем JSON один раз и переиспользуем как байты —
        # экономит пару миллисекунд на каждом запросе.
        body_bytes = _fast_dumps(
            _build_body(0, 0, "", "", "", 0, 0, pid, token)
        )
        headers = {"content-type": "application/json"}

        # ── Кеш последнего ответа: пропускаем парсинг если байты не менялись ──
        # Сервер кеширует /marketplace/list на стороне сервера, и часто отдаёт
        # одинаковый ответ N раз подряд. Сравнение длины + первых 200 байт
        # отсеивает ~70% дубликатов до полного JSON-парсинга.
        last_resp_sig = [None]  # (length, first_bytes)

        # Семафор ограничивает количество одновременных запросов
        sem = asyncio.Semaphore(self.max_concurrent)

        async def one_request():
            async with sem:
                try:
                    r = await self._client.post(
                        endpoint, content=body_bytes, headers=headers,
                    )
                    if r.status_code != 200:
                        self._error_count += 1
                        return
                    self._req_count += 1
                    raw = r.content
                    # Дедуп: если ответ тот же — не тратим CPU на JSON
                    sig = (len(raw), raw[:200])
                    if sig == last_resp_sig[0]:
                        return
                    last_resp_sig[0] = sig
                    try:
                        data = _fast_loads(raw)
                    except Exception:
                        return
                    lots = _parse_response(data)
                    if lots:
                        try:
                            self._on_lots(lots)
                        except Exception:
                            pass
                except Exception:
                    self._error_count += 1

        # Главный цикл: непрерывно создаём задачи
        tasks = set()
        try:
            while self._running:
                # Поддерживаем количество in-flight = max_concurrent
                while len(tasks) < self.max_concurrent and self._running:
                    t = asyncio.create_task(one_request())
                    tasks.add(t)
                    t.add_done_callback(tasks.discard)
                # Ждём чтобы освободилась хоть одна задача
                if tasks:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                else:
                    await asyncio.sleep(0.01)
        finally:
            # Завершаем все задачи
            for t in tasks:
                t.cancel()
            try:
                await self._client.aclose()
            except Exception:
                pass
