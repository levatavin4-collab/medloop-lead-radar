# Запуск MedLoop Lead Radar 4.0

Требуется только Python 3.9+ (рекомендуется 3.11+). Сторонние библиотеки не нужны.

## 1. Демо без ключей (Windows)
1. Распакуйте архив в папку, например `C:\MedLoopRadar4`.
2. Запустите `demo.bat`.
3. Откроется `http://127.0.0.1:8765` — панель с 11 публичными кейсами. Это не заявки.

## 2. Демо без ключей (macOS/Linux)
```sh
cd MedLoop_Lead_Radar_v4_Free
python3 radar.py --data preview seed
python3 webapp.py --data preview
```
Откройте `http://127.0.0.1:8765`.

## 3. Рабочий режим
```sh
cp .env.example .env      # Windows: copy .env.example .env
```
Заполните только те ключи, которые нужны. Все опциональны.
```sh
python3 radar.py seed
python3 radar.py once     # один цикл
python3 webapp.py         # панель
python3 radar.py watch    # цикл каждые 120 минут
```
Windows: `scan_once.bat`, `webapp.bat`, `start.bat`.

## 4. Входящие свои/партнёрские заявки
В `.env` задайте `INTAKE_WEBHOOK_SECRET`. Пришлите на `POST /webhook/lead` JSON с заголовками `X-MedLoop-Timestamp`, `X-MedLoop-Nonce`, `X-MedLoop-Signature` (`sha256=HMAC(secret, ts+"."+nonce+"."+body)`). Пример — в README.

## 5. Защита панели
Задайте `WEBAPP_TOKEN=...` в `.env` и открывайте `http://127.0.0.1:8765/?token=...`. Без токена изменения разрешены только с localhost.

## 6. Проверка
```sh
python3 -m unittest -v
```

## Что не собирается
Личные мобильные номера ЛПР, пациентские истории и закрытые заявки конкурентов — по определению и по ТЗ. Только публичные сигналы, корпоративные контакты с одобренных страниц и собственные/партнёрские входящие.
