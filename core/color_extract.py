"""
Извлечение доминирующего цвета из картинки товара + парсинг hash.

Логика:
  1. Из item_hash (например WIN25_M_4_CRP_1) последняя цифра — индекс цвета.
     Это самая надёжная информация — берётся напрямую из памяти игры.
  2. Дополнительно анализируем картинку чтобы дать читаемое имя цвета.
  3. Кеш `hash → название цвета` накапливается локально и используется
     для всех будущих лотов с тем же hash.

Возвращаем (rgb_hex, name).
"""
from __future__ import annotations
import json
import os
import re
from typing import Optional

from PIL import Image

from .image_cache import get_cache_path


# Кеш маппинга hash → название цвета (локально, накапливается)
HASH_COLORS_PATH = "logs/hash_colors.json"
_hash_colors_cache: Optional[dict] = None


def _load_hash_cache() -> dict:
    """Загружает локальный кеш hash → имя цвета."""
    global _hash_colors_cache
    if _hash_colors_cache is not None:
        return _hash_colors_cache
    if not os.path.exists(HASH_COLORS_PATH):
        _hash_colors_cache = {}
        return _hash_colors_cache
    try:
        with open(HASH_COLORS_PATH, "r", encoding="utf-8") as f:
            _hash_colors_cache = json.load(f)
    except Exception:
        _hash_colors_cache = {}
    return _hash_colors_cache


def _save_hash_cache():
    """Сохраняет кеш на диск."""
    if _hash_colors_cache is None:
        return
    try:
        os.makedirs("logs", exist_ok=True)
        with open(HASH_COLORS_PATH, "w", encoding="utf-8") as f:
            json.dump(_hash_colors_cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def parse_hash_variant(item_hash: str) -> Optional[int]:
    """Извлекает индекс цвета из item_hash.

    Примеры:
      WIN25_M_4_CRP_1 → 1
      CCL_6_M_106_NH_1 → 1
      WIN25_M_4_SZN_0 → 0

    Возвращает None если последний сегмент не число.
    """
    if not item_hash:
        return None
    # Последний сегмент после _
    parts = item_hash.rsplit("_", 1)
    if len(parts) != 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def hash_family(item_hash: str) -> str:
    """Возвращает «семью» hash без последнего индекса цвета.

    WIN25_M_4_CRP_1 → WIN25_M_4_CRP
    CCL_6_M_106_NH_1 → CCL_6_M_106_NH

    Используется чтобы группировать варианты одной модели.
    """
    if not item_hash:
        return ""
    parts = item_hash.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0]
    return item_hash


# Палитра — простые имена для общения с пользователем
# (название → RGB)
NAMED_COLORS = {
    "Чёрный":      (15, 15, 15),
    "Белый":       (245, 245, 245),
    "Серый":       (140, 140, 140),
    "Тёмно-серый": (60, 60, 60),
    "Светло-серый": (200, 200, 200),
    "Красный":     (200, 40, 40),
    "Бордовый":    (110, 30, 40),
    "Розовый":     (240, 130, 170),
    "Оранжевый":   (240, 140, 40),
    "Жёлтый":      (240, 220, 40),
    "Бежевый":     (210, 190, 150),
    "Коричневый":  (110, 70, 40),
    "Зелёный":     (60, 180, 70),
    "Тёмно-зелёный": (30, 90, 40),
    "Хаки":        (130, 140, 80),
    "Голубой":     (90, 180, 230),
    "Синий":       (40, 80, 200),
    "Тёмно-синий": (20, 30, 90),
    "Бирюзовый":   (60, 200, 200),
    "Фиолетовый":  (130, 70, 200),
    "Пурпурный":   (180, 40, 180),
}


# Какие цвета считать "ахроматическими" (оттенки серого) —
# при принятии решения о доминирующем цвете они уступают цветным
ACHROMATIC_COLORS = {"Чёрный", "Белый", "Серый", "Тёмно-серый", "Светло-серый"}


def _color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


def name_for_rgb(rgb: tuple[int, int, int]) -> str:
    """Возвращает имя ближайшего цвета из палитры."""
    if not rgb:
        return ""
    best_name = ""
    best_dist = 1e9
    for name, ref in NAMED_COLORS.items():
        d = _color_distance(rgb, ref)
        if d < best_dist:
            best_dist = d
            best_name = name
    return best_name


def dominant_color(image_url: str) -> Optional[tuple[int, int, int]]:
    """Возвращает доминирующий RGB цвет картинки лота.

    Алгоритм:
      1. Уменьшаем до 32×32, выкидываем прозрачные пиксели
      2. Определяем хроматические vs ахроматические пиксели через насыщенность
      3. Если >25% пикселей хроматические — доминирующим будет ХРОМАТИЧЕСКИЙ
         (даже если ахроматических больше, типа белого фона)
      4. Иначе доминирует ахроматический (Чёрный/Белый/Серый/Тёмно-серый/Светло-серый)
    """
    if not image_url:
        return None
    path = get_cache_path(image_url)
    if not os.path.exists(path):
        return None
    try:
        img = Image.open(path).convert("RGBA")
        img.thumbnail((32, 32), Image.LANCZOS)
        pixels = list(img.getdata())
        if not pixels:
            return None

        chromatic_counter: dict[str, int] = {}
        achromatic_counter: dict[str, int] = {}

        for px in pixels:
            r, g, b, a = px
            if a < 128:
                continue

            # Saturation эвристика: разница между max и min RGB
            mx = max(r, g, b)
            mn = min(r, g, b)
            saturation = mx - mn

            # Ближайший цвет в палитре
            best_name = ""
            best_dist = 1e9
            for nm, ref in NAMED_COLORS.items():
                d = (r - ref[0]) ** 2 + (g - ref[1]) ** 2 + (b - ref[2]) ** 2
                if d < best_dist:
                    best_dist = d
                    best_name = nm

            # Классификация: хроматический если saturation >= 35
            # И при этом ближайший цвет НЕ ахроматический
            if saturation >= 35 and best_name not in ACHROMATIC_COLORS:
                chromatic_counter[best_name] = chromatic_counter.get(best_name, 0) + 1
            else:
                # Это ахроматический пиксель — определим точнее по яркости
                # (mn+mx)/2 — псевдо-яркость
                lum = (mn + mx) / 2
                if lum < 35:
                    nm = "Чёрный"
                elif lum < 90:
                    nm = "Тёмно-серый"
                elif lum < 170:
                    nm = "Серый"
                elif lum < 220:
                    nm = "Светло-серый"
                else:
                    nm = "Белый"
                achromatic_counter[nm] = achromatic_counter.get(nm, 0) + 1

        total = len(chromatic_counter.values()) + len(achromatic_counter.values())
        chromatic_total = sum(chromatic_counter.values())
        achromatic_total = sum(achromatic_counter.values())
        all_total = chromatic_total + achromatic_total
        if all_total == 0:
            return None

        chromatic_share = chromatic_total / all_total

        # Если >= 25% пикселей цветные — доминирует САМЫЙ ЧАСТЫЙ цветной
        if chromatic_share >= 0.25 and chromatic_counter:
            top_name = max(chromatic_counter, key=chromatic_counter.get)
            return NAMED_COLORS[top_name]

        # Иначе — самый частый ахроматический
        if achromatic_counter:
            top_name = max(achromatic_counter, key=achromatic_counter.get)
            return NAMED_COLORS[top_name]

        # Fallback: cредний по chromatic
        if chromatic_counter:
            top_name = max(chromatic_counter, key=chromatic_counter.get)
            return NAMED_COLORS[top_name]

        return None
    except Exception:
        return None


def color_info(image_url: str) -> Optional[dict]:
    """Возвращает {'rgb': (r,g,b), 'hex': '#rrggbb', 'name': 'Чёрный'} или None."""
    rgb = dominant_color(image_url)
    if not rgb:
        return None
    # name_for_rgb даст ровно то же имя что выбрал dominant_color
    # (мы вернули из NAMED_COLORS точное значение)
    name = name_for_rgb(rgb)
    r, g, b = rgb
    return {
        "rgb": rgb,
        "hex": f"#{r:02x}{g:02x}{b:02x}",
        "name": name,
    }


def color_for_lot(item_hash: str = "", image_url: str = "") -> Optional[dict]:
    """Главная функция получения цвета лота.

    Стратегия (от точного к приблизительному):
      1. Если item_hash есть и в локальном кеше — берём оттуда
      2. Если есть картинка — анализируем её, кешируем для hash
      3. Возвращаем None если нет ни того ни другого

    Возвращает: {'rgb': (r,g,b), 'hex': '#rrggbb', 'name': 'Чёрный',
                 'variant': 1 (индекс цвета из hash, если есть)}
    """
    cache = _load_hash_cache()
    variant = parse_hash_variant(item_hash) if item_hash else None

    # Шаг 1: если hash в кеше — используем
    if item_hash and item_hash in cache:
        cached = cache[item_hash]
        return {
            "rgb": tuple(cached["rgb"]),
            "hex": cached["hex"],
            "name": cached["name"],
            "variant": variant,
        }

    # Шаг 2: анализируем картинку
    if image_url:
        info = color_info(image_url)
        if info:
            info["variant"] = variant
            # Кешируем результат для hash
            if item_hash:
                cache[item_hash] = {
                    "rgb": list(info["rgb"]),
                    "hex": info["hex"],
                    "name": info["name"],
                }
                _save_hash_cache()
            return info

    return None
