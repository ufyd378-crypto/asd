# GTA5RP / 5VITO — внутренности

Что найдено копаясь в памяти `ragemp_game_ui.exe` (CEF renderer).

## ⭐ Что можно прочитать из памяти живой игры

### 1. Список лотов маркетплейса
Полный JSON-ответ сервера лежит в нескольких регионах памяти. Берём тот где
первый ID максимальный (самый свежий).

→ Реализовано в `core/mem_market.py`

### 2. Баланс игрока (наличные)
В памяти есть строка вида: `mainHud.playerCash = 9368766;`
Обновляется в реальном времени когда баланс меняется.

→ Реализовано в `core/mem_player.read_player_cash()`

### 3. Состояние открытого маркетплейса
Когда юзер открыл маркет, в памяти лежит JSON последнего запроса:
```json
{"id":-1,"offset":0,"categoryId":2,"sort":0,"sortType":0,"name":"700","filterIsBuy":"","filterIsAuction":"","filterPriceMin":"","filterPriceMax":"","filter1":0,"filter2":0,"filter3":0,"_i":353,"_t":"ua8ZneTKm"}
```

Откуда узнаём:
- Маркетплейс **открыт** — иначе JSON не было бы
- На какой **категории** (`categoryId`)
- Что юзер **ищет** (поле `name`)

→ Реализовано в `core/mem_player.read_marketplace_state()`

### 4. Поле `currentLot` (открытый лот)
Хранится в V8 heap как Vue reactive объект. Поля:
```
id, isOwner, isAuction, isEnableStats, typeId, count, input,
ownerCharId, ownerCharName, ownerCharNumber,
isCanBet, itemHash, isLike, mapPoint, mapPointName,
bagInvCount, viewData, auctionTaxPer, countMax, countMin,
imageModalIndex, statsType, isStatsFail
```

В виде plain JSON их прочитать нельзя (V8 HiddenClass формат).

## ⭐ Положение кнопки «Купить»

Из исходников Vue:
```html
<!-- Input для количества/часов/ставки появляется ТОЛЬКО когда: -->
<div v-if="currentLot.isAuction || currentLot.count > 1 || lotIsRent(currentLot)">
  <the-mask v-model="currentLot.input" />
</div>
<button @click="lotGetBtnBuyText() && (modalConfirmBuy = true)">Купить</button>
```

**Логика:**
| Тип лота          | count | input | Положение кнопки |
|-------------------|-------|-------|------------------|
| ITEM              | 1     | нет   | **ВВЕРХУ**       |
| ITEM              | >1    | есть  | **ВНИЗУ**        |
| HOUSE_RENT/RENT   | —     | есть  | **ВНИЗУ**        |
| VEHICLE (продажа) | —     | нет   | **ВВЕРХУ**       |
| Аукцион           | —     | есть  | **ВНИЗУ**        |

→ Реализовано в `MarketLot.needs_count_input` и `Sniper._pick_buy_button(lot)`

## RPC-команды

| JS-метод       | Серверная команда           | Описание                  |
|----------------|------------------------------|---------------------------|
| `lotBuy(id)`   | `s:marketplace:buy`          | покупка лота              |
| `lotReport`    | `s:marketplace:report`       | пожаловаться              |
| `lotDelete`    | `s:marketplace:delete`       | удалить свой лот          |
| `lotEditPrice` | `s:marketplace:edit:price`   | изменить цену             |
| `lotLike`      | `s:marketplace:like`         | лайкнуть                  |

Уведомления (можно теоретически ловить):
- `clientFunc_notifyError` — сообщения об ошибках
- `clientFunc_notifySuccess` — успешные действия
- `clientFunc_notifyInfo` — инфо

## Категории маркетплейса

```
0   - Все
1   - Предметы
2   - Одежда и аксессуары
3   - Сумки и рюкзаки
4   - Транспорт
5   - Квартиры
6   - Дома
7   - Бизнесы
8   - Услуги
9   - DASH
100 - Новое объявление
```

→ В `core/mem_player.MARKETPLACE_CATEGORIES`

## Что НЕ удалось

- **CDP (DevTools)** — RAGE.MP стартует CEF без `--remote-debugging-port`, закрыто
- **Прямой вызов RPC извне** — нужен инжект в renderer = риск бана
- **Чтение `currentLot` как JSON** — V8 пакует в HiddenClass

## Реализованные фичи

✅ Чтение списка лотов из памяти CEF (полный JSON ответ маркетплейса)
✅ Дедупликация в БД по `(name, image, type)` — каждый цвет/модель отдельная запись
✅ Скупка по `image` — точное совпадение цвета/модели
✅ **Детерминистичный выбор кнопки купить через `MarketLot.needs_count_input`**
✅ **Чтение баланса игрока — не покупаем если денег не хватает**
✅ **Детект открыт ли маркетплейс — не кликаем впустую если он закрыт**
✅ **Re-check ID лота прямо перед кликом** через свежий read памяти
✅ Калибровка через ImageGrab + opacity=0
✅ Cooldown между покупками 3 сек, защита от двойной покупки одного ID 60 сек
✅ История покупок с timestamp и статусом
✅ Кнопка «Диагностика» — показывает баланс, состояние маркетплейса,
   первые 8 лотов и причины почему правило не сработало
✅ Чеклист готовности с балансом и категорией маркетплейса (обновляется каждые 3 сек)
