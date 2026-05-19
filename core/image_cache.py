"""
Image Cache — скачивает и кеширует картинки товаров.
Возвращает CTkImage для отображения в GUI.
"""
from __future__ import annotations

import hashlib
import os
import threading
from typing import Callable, Optional

import httpx
from PIL import Image

CACHE_DIR = "cache/images"
os.makedirs(CACHE_DIR, exist_ok=True)

# Негативный кеш — URL которые вернули 404
_failed_urls: set[str] = set()

# Размер превью в GUI
THUMB_SIZE = (48, 48)


def get_cache_path(url: str) -> str:
    """Путь к кешированному файлу."""
    h = hashlib.md5(url.encode()).hexdigest()
    ext = ".png"
    if ".jpg" in url or ".jpeg" in url:
        ext = ".jpg"
    return os.path.join(CACHE_DIR, h + ext)


def load_cached(url: str, size: tuple = THUMB_SIZE) -> Optional[Image.Image]:
    """Загружает из кеша если есть."""
    path = get_cache_path(url)
    if os.path.exists(path):
        try:
            img = Image.open(path)
            img.thumbnail(size, Image.LANCZOS)
            return img
        except Exception:
            pass
    return None


def download_image(url: str, size: tuple = THUMB_SIZE) -> Optional[Image.Image]:
    """Скачивает картинку, кеширует, возвращает PIL Image."""
    if not url:
        return None
    if url in _failed_urls:
        return None
    # PIL не умеет SVG — пропускаем
    if url.endswith(".svg"):
        _failed_urls.add(url)
        return None

    # Сначала проверяем кеш
    cached = load_cached(url, size)
    if cached:
        return cached

    # Скачиваем
    try:
        r = httpx.get(url, timeout=5, follow_redirects=True, verify=False,
                      headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200 or len(r.content) < 100:
            _failed_urls.add(url)
            return None

        # Проверяем что это реально картинка
        ct = r.headers.get("content-type", "")
        if "image" not in ct and "octet" not in ct:
            _failed_urls.add(url)
            return None

        # Сохраняем в кеш
        path = get_cache_path(url)
        with open(path, "wb") as f:
            f.write(r.content)

        # Открываем и ресайзим
        img = Image.open(path)
        img.thumbnail(size, Image.LANCZOS)
        return img
    except Exception:
        _failed_urls.add(url)
        return None


def _get_alt_urls(url: str) -> list[str]:
    """Генерирует альтернативные URL для картинки."""
    alts = []
    if "/Vehicles/" in url:
        name = url.split("/Vehicles/")[-1].replace(".png", "")
        alts.extend([
            f"https://files.gta5rp.com/VehiclesSmall/{name}.png",
            f"https://files.gta5rp.com/Vehicles/{name}.jpg",
            f"https://files.gta5rp.com/VehiclesFull/{name}.png",
        ])
    elif "/Clothes512/" in url:
        name = url.split("/Clothes512/")[-1]
        alts.append(f"https://files.gta5rp.com/Clothes/{name}")
    return alts


def download_async(url: str, callback: Callable[[Optional[Image.Image]], None],
                   size: tuple = THUMB_SIZE):
    """Скачивает в фоне, вызывает callback с результатом."""
    def worker():
        img = download_image(url, size)
        callback(img)
    threading.Thread(target=worker, daemon=True).start()
