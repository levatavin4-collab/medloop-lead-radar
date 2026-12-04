# Публикация: GitHub и Vercel

## 1. GitHub (5 минут)

Репозиторий создаётся **приватным**. Файл `.env` и папка `data/` в git не попадают (см. `.gitignore`) — не коммитьте ключи и базу.

Через `gh` (у вас уже выполнен вход):
```sh
cd /Users/leo/Downloads/MedLoop_Lead_Radar_v4_Free
git init
git add .
git commit -m "MedLoop Lead Radar v4 (free local radar + webapp)"
git branch -M main
gh repo create medloop-lead-radar --private --source=. --remote=origin --push
```

Без `gh`:
```sh
git init && git add . && git commit -m "MedLoop Lead Radar v4"
git branch -M main
git remote add origin git@github.com:USERNAME/medloop-lead-radar.git
git push -u origin main
```
Создайте пустой репозиторий на github.com/new (без README), затем выполните команды.

Проверка, что секреты не попали:
```sh
git status --short
git ls-files | grep -E '^\.env$|^data/' && echo "СТОП: секреты в индексе" || echo "ok"
```

## 2. Vercel — важное ограничение

Этот проект **не заведётся на Vercel как есть**. Причины:
- веб-сервер на `http.server`, а Vercel Python ждёт WSGI/ASGI (`app`) — нужен FastAPI/Flask;
- SQLite пишется на диск: на Vercel файловая система эфемерная, база не сохранится;
- `radar.py watch` и сканирование — долгие процессы, serverless их прерывает;
- локальные `127.0.0.1`, токен и файловые CSV не подходят для облака.

### Вариант A — статическая витрина (быстро, read-only)
Публикуете только панель и CSV как статический сайт (Vercel/GitHub Pages). Сканирование остаётся локальным.
- плюсы: 2 минуты, бесплатно;
- минусы: нет смены статусов, вебхука, запуска обхода, скачивание CSV нужно адаптировать.

### Вариант B — полноценный облачный вариант (рефакторинг)
Нужно:
1. Переписать панель/API на **FastAPI** (`api/index.py` с `app = FastAPI()`), сохранив фильтры, статусы и вебхук.
2. Заменить SQLite на **Postgres** (Supabase/Neon) или **Turso/libSQL**; вынести `DATABASE_URL` в env.
3. Сканирование запускать через **Vercel Cron** (`/api/scan` по расписанию), с блокировкой от параллельных запусков.
4. Секреты в Vercel → Environment Variables: `WEBAPP_TOKEN`, `INTAKE_WEBHOOK_SECRET`, `DATABASE_URL`, опционально ключи источников.
5. Файлы-выгрузки генерировать на лету (`StreamingResponse`) вместо локальных CSV.
6. Учесть лимиты бесплатного плана Vercel (проверяйте актуальные условия) и таймауты функций.

Вебхук `/webhook/lead` в serverless работает нормально (подпись + nonce в БД). Долгий `watch` — нет, только cron.

## 3. Что нельзя делать
Не публикуйте `.env`, `data/radar.sqlite3`, персональные данные и закрытые заявки. Не обещайте «бесплатный тариф навсегда» без проверки лимитов Vercel/БД.

## 4. Статический снимок для Vercel (read-only)
```sh
python3 static_export.py --data data --out vercel_static
npx vercel login
npx vercel deploy vercel_static --prod
```
`vercel_static/` — артефакт сборки, в git не входит. Панель read-only: без смены статусов, вебхука и запуска обхода.

Если `vercel login` падает с `Unexpected token '<'`, значит сеть/провайдер отдаёт 403 на `vercel.com` и `api.vercel.com`. Проверка:
```sh
curl -s -o /dev/null -w '%{http_code}\n' https://api.vercel.com
```
При 403 задеплойте с другой сети/машины или через GitHub-интеграцию: vercel.com → Add New Project → импорт `levatavin4-collab/medloop-lead-radar` (для статики укажите Output Directory = `vercel_static`).
