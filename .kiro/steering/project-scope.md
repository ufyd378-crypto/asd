---
inclusion: always
---

# BuyVito — правила работы с проектом

## Что НЕ читать без явной просьбы

Эти пути большие и почти никогда не нужны для понимания кода. Не открывать их и не сканировать массово, даже при запросе "изучи проект":

- `cache/` — кэш изображений (1500+ png). Только если задача про кэш напрямую.
- `cache/images/` — то же самое, никогда не листать целиком.
- `logs/*.json` — рантайм-дампы. Особенно тяжёлые:
  - `logs/lots_database.json`
  - `logs/deep_scan.json`
  - `logs/memory_scan.json`
  - `logs/marketplace_response.json`
  - `logs/market_lots.json`
  - `logs/json_bodies.json`
  - `logs/sniff_explore.json`
  - `logs/sniff_mem.json`
- `**/__pycache__/` — байткод.
- `*.ttf`, `*.jpg`, `*.png` в корне (`Bounded-Regular.ttf`, `092196e66dca0be8abce3d41612a01f9.jpg`, `image.png`, `assets/bg.jpg`) — не текст.
- Одноразовые скрипты-разведчики, если задача не про них:
  `analyze_gvito.py`, `bench.py`, `bench2.py`, `bruteforce_api.py`,
  `check2.py`, `check3.py`, `check_imgs.py`, `debug_speed.py`,
  `decompile_gvito.py`, `detect_gvito.py`, `extract_rsrc.py`,
  `find_region.py`, `find_vehicle_imgs.py`, `scan_body.py`,
  `scan_deep.py`, `scan_response.py`, `test_parse.py`.

## Что читать в первую очередь

Основная логика проекта живёт здесь:

- `main.py`, `app.py` — точки входа.
- `core/` — бизнес-логика (память, рынок, снайпер, БД, кэш, звук).
- `ui/` — окна и виджеты PyQt.
- `requirements.txt` — зависимости.
- `GAME_INTERNALS.md` — описание игровых внутренностей.
- `logs/sniper_config.json`, `logs/autoscan_config.json`, `logs/sniper_calibration.json`, `logs/sniper_timings.json` — это конфиги, читать можно, они маленькие.

## Стиль исследования

- При запросе "изучи проект" / "разберись в коде" сначала делегировать `context-gatherer`, а не читать файлы напрямую в основном чате — иначе раздувается контекст и срабатывает rate limit провайдера.
- Точечные вопросы — точечное чтение. Не читать соседние файлы "на всякий случай".
- Поиск по коду — через `grep_search` / `file_search`, а не массовым чтением.
- Большие файлы открывать с `start_line`/`end_line`, а не целиком.

## Платформа

- Windows + cmd. Команды писать под cmd (разделитель `&`, `dir`, `type`, `del`, `rmdir /s /q`).
- Питон-проект, окружение пользователя локальное.
