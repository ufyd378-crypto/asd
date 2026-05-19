"""
Memory Reader — читает память CEF-процесса для извлечения токенов.
RAGE:MP использует CEF в off-the-record режиме (cookies только в RAM).

Стратегия:
1. Находим процесс network.mojom.NetworkService (там живут cookies)
2. Сканируем его память на паттерны: JWT, session tokens, cookie strings
3. Также сканируем renderer-процессы на localStorage данные
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import re
import struct
from dataclasses import dataclass, field
from typing import Optional

import psutil

# Windows API constants
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
PAGE_READONLY = 0x02
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40

READABLE_PAGES = (PAGE_READWRITE, PAGE_READONLY,
                  PAGE_EXECUTE_READ, PAGE_EXECUTE_READWRITE)


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


kernel32 = ctypes.windll.kernel32
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.ReadProcessMemory.restype = wt.BOOL
kernel32.ReadProcessMemory.argtypes = [
    wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t
kernel32.VirtualQueryEx.argtypes = [
    wt.HANDLE, ctypes.c_void_p,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t
]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.CloseHandle.argtypes = [wt.HANDLE]


@dataclass
class MemoryToken:
    """Найденный токен в памяти."""
    value: str
    token_type: str  # "jwt", "cookie", "session", "bearer", "custom"
    source_pid: int = 0
    context: str = ""  # окружающий текст для контекста


@dataclass
class MemoryScanResult:
    """Результат сканирования памяти."""
    tokens: list[MemoryToken] = field(default_factory=list)
    cookies_raw: list[str] = field(default_factory=list)
    urls_found: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# Паттерны для поиска
PATTERNS = {
    # JWT токены (eyJ...)
    "jwt": re.compile(rb"(eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,})"),
    # Cookie строки (key=value; key2=value2)
    "cookie_header": re.compile(rb"[Cc]ookie:\s*([^\r\n]{10,500})"),
    # Set-Cookie
    "set_cookie": re.compile(rb"[Ss]et-[Cc]ookie:\s*([^\r\n]{10,500})"),
    # Authorization: Bearer ...
    "bearer": re.compile(rb"[Aa]uthorization:\s*[Bb]earer\s+([A-Za-z0-9._~+/=-]{20,500})"),
    # token= в URL или body
    "token_param": re.compile(rb"token[=:]\s*([A-Za-z0-9._~+/=-]{16,300})"),
    # session_id / sessionId
    "session": re.compile(rb"session[_-]?[Ii]d[=:]\s*([A-Za-z0-9._~+/=-]{16,200})"),
    # x-token header
    "x_token": re.compile(rb"[Xx]-[Tt]oken:\s*([A-Za-z0-9._~+/=-]{10,300})"),
    # 5vito / vito в URL
    "vito_url": re.compile(rb"(https?://[^\s\"'<>]{5,200}(?:5vito|vito|market)[^\s\"'<>]{0,200})"),
    # Любой HTTP URL с интересными путями
    "api_url": re.compile(rb"(https?://[^\s\"'<>]{10,300}(?:api|market|item|buy|lot|product|auth)[^\s\"'<>]{0,100})"),
}


def find_network_service_pid() -> Optional[int]:
    """Находит PID процесса network.mojom.NetworkService."""
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info["name"] or "").lower()
            if "ragemp_game_ui" not in name:
                continue
            cmdline = " ".join(proc.info["cmdline"] or [])
            if "network.mojom.NetworkService" in cmdline:
                return proc.info["pid"]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def find_renderer_pids() -> list[int]:
    """Находит PID renderer-процессов."""
    pids = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info["name"] or "").lower()
            if "ragemp_game_ui" not in name:
                continue
            cmdline = " ".join(proc.info["cmdline"] or [])
            if "--type=renderer" in cmdline:
                pids.append(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def scan_process_memory(pid: int, max_regions: int = 2000,
                        max_region_size: int = 50 * 1024 * 1024
                        ) -> MemoryScanResult:
    """Сканирует память процесса на токены."""
    result = MemoryScanResult()

    handle = kernel32.OpenProcess(
        PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        result.errors.append(f"Не удалось открыть процесс {pid} "
                             f"(ошибка {ctypes.get_last_error()})")
        return result

    try:
        address = 0
        mbi = MEMORY_BASIC_INFORMATION()
        regions_scanned = 0

        while regions_scanned < max_regions:
            ret = kernel32.VirtualQueryEx(
                handle, ctypes.c_void_p(address),
                ctypes.byref(mbi), ctypes.sizeof(mbi))
            if ret == 0:
                break

            # Только committed, readable регионы
            if (mbi.State == MEM_COMMIT
                    and mbi.Protect in READABLE_PAGES
                    and mbi.RegionSize <= max_region_size
                    and mbi.RegionSize > 0):

                data = _read_region(handle, mbi.BaseAddress, mbi.RegionSize)
                if data:
                    _scan_data(data, pid, result)
                    regions_scanned += 1

            # Следующий регион
            next_addr = (mbi.BaseAddress or 0) + mbi.RegionSize
            if next_addr <= address:
                break
            address = next_addr

    finally:
        kernel32.CloseHandle(handle)

    # Дедупликация
    _deduplicate(result)
    return result


def _read_region(handle, base_address, size: int) -> Optional[bytes]:
    """Читает регион памяти."""
    buf = ctypes.create_string_buffer(size)
    bytes_read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(
        handle, ctypes.c_void_p(base_address),
        buf, size, ctypes.byref(bytes_read))
    if ok and bytes_read.value > 0:
        return buf.raw[:bytes_read.value]
    return None


def _scan_data(data: bytes, pid: int, result: MemoryScanResult):
    """Ищет паттерны в блоке данных."""
    for pat_name, pattern in PATTERNS.items():
        for match in pattern.finditer(data):
            value = match.group(1) if match.lastindex else match.group(0)
            try:
                text = value.decode("utf-8", errors="ignore")
            except Exception:
                continue

            if not text or len(text) < 8:
                continue

            # Определяем тип
            if pat_name == "jwt":
                result.tokens.append(MemoryToken(
                    value=text, token_type="jwt", source_pid=pid))
            elif pat_name in ("cookie_header", "set_cookie"):
                result.cookies_raw.append(text)
                result.tokens.append(MemoryToken(
                    value=text, token_type="cookie", source_pid=pid))
            elif pat_name == "bearer":
                result.tokens.append(MemoryToken(
                    value=text, token_type="bearer", source_pid=pid))
            elif pat_name in ("token_param", "session", "x_token"):
                result.tokens.append(MemoryToken(
                    value=text, token_type=pat_name, source_pid=pid))
            elif pat_name in ("vito_url", "api_url"):
                result.urls_found.append(text)


def _deduplicate(result: MemoryScanResult):
    """Убирает дубли."""
    seen_tokens = set()
    unique_tokens = []
    for t in result.tokens:
        key = (t.token_type, t.value[:100])
        if key not in seen_tokens:
            seen_tokens.add(key)
            unique_tokens.append(t)
    result.tokens = unique_tokens

    result.cookies_raw = list(set(result.cookies_raw))
    result.urls_found = list(set(result.urls_found))


def full_scan() -> MemoryScanResult:
    """Полное сканирование: network service + все renderers."""
    combined = MemoryScanResult()

    # Network service (cookies живут тут)
    net_pid = find_network_service_pid()
    if net_pid:
        r = scan_process_memory(net_pid)
        combined.tokens.extend(r.tokens)
        combined.cookies_raw.extend(r.cookies_raw)
        combined.urls_found.extend(r.urls_found)
        combined.errors.extend(r.errors)
    else:
        combined.errors.append("Network service процесс не найден")

    # Renderers (localStorage, JS-переменные)
    renderer_pids = find_renderer_pids()
    for pid in renderer_pids[:3]:  # макс 3 рендерера
        r = scan_process_memory(pid)
        combined.tokens.extend(r.tokens)
        combined.cookies_raw.extend(r.cookies_raw)
        combined.urls_found.extend(r.urls_found)
        combined.errors.extend(r.errors)

    _deduplicate(combined)
    return combined
