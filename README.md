# Кто ты в 2027 — запуск в Telegram

Две части:
- `web/` — мини-апп (index.html + картинки карточек `cards/c0.jpg…c9.jpg`). Хостится на GitHub Pages.
- `bot/` — бот и API (aiogram + FastAPI). Хостится на Railway.

## 1. Бот в @BotFather
1. `/newbot` → имя «Гадалка Мандаринка | Кто ты в 2027», username `gadalka_mandarinka_bot`. Аватарка: `/setuserpic` → `avatar_512.jpg`.
2. `/newapp` → выбери бота → название, описание, картинка 640×360 (`app_photo_640x360.jpg`) → ссылка на мини-апп (появится в шаге 2) → короткое имя, например `app`.
   Ссылка на мини-апп будет `https://t.me/<username>/app`.
3. `/setdescription` и `/setabouttext` — текст с ключевыми словами (предсказание, Новый год, 2027, тест).
4. Если кнопка «Поделиться» выдаёт ошибку — включи inline-режим: `/setinline`.

Токен бота никому не пересылай: он понадобится только на Railway.

## 2. Мини-апп на GitHub Pages
1. Новый репозиторий, например `tg2027`. Загрузи в корень содержимое папки `web/` (index.html и папку cards).
2. Settings → Pages → Deploy from branch → `main` / root.
3. Адрес будет вида `https://<логин>.github.io/tg2027/` — его вставь в BotFather (`/newapp` или `/myapps` → Edit Web App URL).

## 3. Бэкенд на Railway
1. Отдельный репозиторий (или папка) с содержимым `bot/`. New Project → Deploy from GitHub.
2. Variables:
   - `BOT_TOKEN` — токен из BotFather
   - `BOT_USERNAME` — `gadalka_mandarinka_bot`
   - `APP_NAME` — короткое имя из `/newapp` (например `app`)
   - `WEBAPP_URL` — адрес GitHub Pages из шага 2
   - `GIFT_PRICE` — цена подарка в звёздах (для теста поставь `1`)
   - `DB_PATH` — `/data/gifts.db`
   - `ADMIN_IDS` — твой Telegram id (узнать: команда `/myid` в боте). Только эти люди видят `/stats`.
   - `PROMO_CODES` — промокоды через запятую: `КОД=цена[:лимит на всех[:раз на человека]]`. Лимит 0 — без лимита, на человека по умолчанию 1. Пример: `MANDARIN=0:0:10,FRIENDS=25` — по MANDARIN каждый может бесплатно отправить 10 подарков, FRIENDS — подарок за 25 звёзд, один раз на человека.
3. Добавь Volume с путём `/data`, иначе база подарков сотрётся при каждом деплое.
4. Settings → Networking → Generate Domain. Получишь адрес вида `https://xxx.up.railway.app`.
5. Команда запуска уже в `Procfile`.

## 4. Связать
В `web/index.html`, строка 9: `window.API_URL = "https://xxx.up.railway.app";` — вставь адрес Railway и загрузи файл на GitHub заново.

## 5. Проверить
1. Открой бота → `/start` → «Узнать, кто я в 2027».
2. Пройди тест → «Поделиться с друзьями» → должен открыться выбор чата с карточкой.
3. «Назначить персонажа другу» при `GIFT_PRICE=1` → оплати 1 звезду → выбери чат → друг получает карточку, его кнопка открывает экран сюрприза.
4. Верни `GIFT_PRICE` к рабочей цене.

## Что важно знать
- Звёзды выводятся через Fragment в TON; первый вывод — с задержкой около 21 дня.
- Команда `/paysupport` уже есть: Telegram требует её от ботов, принимающих звёзды.
- Возврат звёзд (refund) бот отмечает в базе автоматически.
- Тексты персонажей живут в двух местах: в `web/index.html` (массив `C`) и в `bot/characters.json`. Правишь тексты — правь в обоих.
