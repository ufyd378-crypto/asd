"""
CEF Finder — ищет Chromium Embedded Framework процессы RAGE:MP / FiveM / alt:V
и определяет remote debugging port.

Стратегии поиска:
1. Сканируем процессы по имени (cef.exe, renderer.exe, RageMP browser и т.п.)
2. Ищем --remote-debugging-port=XXXX в аргументах командной строки
3. Если порт не найден — сканируем типичные порты (9222-9229, 13172, и т.п.)
4. Проверяем доступность через HTTP GET http://localhost:PORT/json
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import Optional

import httpx
import psutil


# Типичные имена процессов CEF в GTA 5 RP клиентах
CEF_PROCESS_NAMES = [
    "cef.exe",
    "cef_browser.exe",
    "ragemp_cef.exe",
    "rage_cef.exe",
    "gta_cef.exe",
    "renderer.exe",
    "cefsharp.browsersubprocess.exe",
    "chromium.exe",
]

# Имена родительских процессов (лаунчеры)
LAUNCHER_NAMES = [
    "ragemp_v.exe",
    "rage-mp.exe",
    "ragemp.exe",
    "gta5.exe",
    "gtav.exe",
    "fivem.exe",
    "fivem_b2699_gta5.exe",
    "altv.exe",
]

# Типичные порты remote debugging
COMMON_DEBUG_PORTS = [
    9222, 9223, 9224, 9225, 9226, 9227, 9228, 9229,
    13172, 13173, 2020, 2021, 2022,
]


@dataclass
class CefTarget:
    """Найденный CEF-процесс с debug-портом."""
    pid: int
    name: str
    port: int
    cmdline: str = ""


@dataclass
class CefPage:
    """Вкладка/страница внутри CEF."""
    id: str
    title: str
    url: str
    ws_url: str  # WebSocket debugger URL
    type: str = "page"


def find_cef_processes() -> list[CefTarget]:
    """Ищет CEF-процессы с remote debugging port."""
    targets: list[CefTarget] = []
    seen_ports: set[int] = set()

    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            pname = (proc.info["name"] or "").lower()
            cmdline_parts = proc.info["cmdline"] or []
            cmdline = " ".join(cmdline_parts)

            # Проверяем имя процесса
            is_cef = any(n in pname for n in CEF_PROCESS_NAMES)
            # Или если в cmdline есть --type=renderer / --type=gpu / CEF-маркеры
            has_cef_flag = ("--type=" in cmdline or "--cef" in cmdline.lower()
                           or "chromium" in cmdline.lower())

            if not (is_cef or has_cef_flag):
                continue

            # Ищем --remote-debugging-port=XXXX
            port = _extract_debug_port(cmdline)
            if port and port not in seen_ports:
                seen_ports.add(port)
                targets.append(CefTarget(
                    pid=proc.info["pid"],
                    name=proc.info["name"] or "?",
                    port=port,
                    cmdline=cmdline[:300],
                ))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    return targets


def find_debug_port_by_scan() -> Optional[int]:
    """Сканирует типичные порты — проверяет /json endpoint."""
    for port in COMMON_DEBUG_PORTS:
        if check_debug_port(port):
            return port
    return None


def check_debug_port(port: int, timeout: float = 0.5) -> bool:
    """Проверяет доступен ли CDP на данном порту."""
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/json", timeout=timeout)
        return r.status_code == 200 and isinstance(r.json(), list)
    except Exception:
        return False


def get_pages(port: int, timeout: float = 2.0) -> list[CefPage]:
    """Получает список вкладок/страниц через CDP."""
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/json", timeout=timeout)
        if r.status_code != 200:
            return []
        data = r.json()
        pages = []
        for item in data:
            if not isinstance(item, dict):
                continue
            ws = item.get("webSocketDebuggerUrl", "")
            pages.append(CefPage(
                id=item.get("id", ""),
                title=item.get("title", ""),
                url=item.get("url", ""),
                ws_url=ws,
                type=item.get("type", "page"),
            ))
        return pages
    except Exception:
        return []


def find_5vito_page(port: int) -> Optional[CefPage]:
    """Ищет страницу 5VITO среди вкладок CEF."""
    pages = get_pages(port)
    for page in pages:
        url_lower = page.url.lower()
        title_lower = page.title.lower()
        if ("5vito" in url_lower or "5vito" in title_lower
                or "vito" in url_lower or "market" in title_lower):
            return page
    # Если не нашли по имени — вернём первую page-типа
    for page in pages:
        if page.type == "page" and page.ws_url:
            return page
    return None


def _extract_debug_port(cmdline: str) -> Optional[int]:
    """Извлекает порт из --remote-debugging-port=XXXX."""
    m = re.search(r"--remote-debugging-port=(\d+)", cmdline)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return None


def find_rage_processes() -> list[dict]:
    """Ищет процессы RAGE:MP / FiveM / alt:V для информации."""
    results = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            pname = (proc.info["name"] or "").lower()
            if any(n in pname for n in LAUNCHER_NAMES):
                results.append({
                    "pid": proc.info["pid"],
                    "name": proc.info["name"],
                    "cmdline": " ".join(proc.info["cmdline"] or [])[:200],
                })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return results


# ============================================================
# Альтернативный метод: через WMIC (если psutil не видит cmdline)
# ============================================================
def find_debug_port_wmic() -> Optional[int]:
    """Ищет debug port через wmic (видит полную командную строку)."""
    try:
        result = subprocess.run(
            ["wmic", "process", "get", "processid,commandline", "/format:csv"],
            capture_output=True, text=True, timeout=10,
        )
        for line in result.stdout.splitlines():
            if "--remote-debugging-port=" in line:
                port = _extract_debug_port(line)
                if port and check_debug_port(port):
                    return port
    except Exception:
        pass
    return None
