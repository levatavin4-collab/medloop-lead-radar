#!/usr/bin/env python3
"""Local, dependency-free web application for MedLoop Lead Radar.

Standard library only. Binds to 127.0.0.1 by default. Read-only GET endpoints
are open on loopback; mutating POST endpoints require WEBAPP_TOKEN when set.
The webhook accepts only signed leads from your own/partner systems.
"""
import argparse, hmac, html, json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import intake
import radar

ROOT = Path(__file__).resolve().parent
STATUSES = ('Новый', 'Проверен', 'В работе', 'Не подходит', 'Закрыт')
DOWNLOADS = {'leads.csv', 'hot_leads.csv', 'qualified.csv', 'research_queue.csv',
             'organizations.csv', 'corporate_contacts.csv', 'inbox_leads.csv',
             'sources_report.csv'}
SCAN_LOCK = threading.Lock()


def esc(value):
    return html.escape(str(value or ''), quote=True)


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False).encode('utf-8')


def db_open(data):
    return radar.db_open(Path(data) / 'radar.sqlite3')


def query_rows(db, params):
    where, args = [], []
    q = (params.get('q', [''])[0] or '').strip()
    status = (params.get('status', [''])[0] or '').strip()
    source = (params.get('source', [''])[0] or '').strip()
    try:
        min_score = int(params.get('min_score', ['55'])[0])
    except ValueError:
        min_score = 55
    if q:
        where.append('(company LIKE ? OR title LIKE ? OR text LIKE ? OR reason LIKE ?)')
        args.extend(['%' + q + '%'] * 4)
    if status in STATUSES:
        where.append('status=?'); args.append(status)
    if source:
        where.append('source=?'); args.append(source)
    where.append('score>=?'); args.append(min_score)
    sql = 'SELECT * FROM leads WHERE ' + ' AND '.join(where) + ' ORDER BY score DESC,last_seen DESC LIMIT 500'
    return db.execute(sql, args).fetchall()


def render_dashboard(db, params):
    rows = query_rows(db, params)
    inbox = db.execute('SELECT * FROM inbox_leads ORDER BY received_at DESC LIMIT 100').fetchall()
    sources = db.execute('SELECT * FROM source_log ORDER BY id DESC LIMIT 60').fetchall()
    total = db.execute('SELECT COUNT(*) FROM leads WHERE score>0').fetchone()[0]
    hot = db.execute('SELECT COUNT(*) FROM leads WHERE score>=90').fetchone()[0]
    new = db.execute("SELECT COUNT(*) FROM leads WHERE status='Новый' AND score>0").fetchone()[0]
    last = db.execute('SELECT started FROM source_log ORDER BY id DESC LIMIT 1').fetchone()
    checked, checked_ok = (db.execute("SELECT COUNT(DISTINCT source), SUM(status='успешно') FROM source_log WHERE started=?", (last[0],)).fetchone() if last else (0, 0))
    statuses_opt = ''.join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in STATUSES)
    cur_status = params.get('status', [''])[0]
    cur_source = params.get('source', [''])[0]
    status_filter = '<option value="">Любой статус</option>' + ''.join(
        f'<option value="{esc(s)}"{" selected" if s == cur_status else ""}>{esc(s)}</option>' for s in STATUSES)
    source_list = sorted({r['source'] for r in db.execute('SELECT DISTINCT source FROM leads WHERE score>0')})
    source_filter = '<option value="">Любой источник</option>' + ''.join(
        f'<option value="{esc(s)}"{" selected" if s == cur_source else ""}>{esc(s)}</option>' for s in source_list)
    token = (params.get('token', [''])[0] or '')

    def score_badge(value):
        cls = 'hot' if value >= 90 else ('warm' if value >= 65 else 'cat')
        return f'<span class="score {cls}">{int(value)}</span>'

    def source_pill(value):
        return f'<span class="chip">{esc(value)}</span>'

    def status_pill(value):
        cls = {'успешно': 'ok', 'частично': 'warn', 'недоступно': 'bad', 'пропущено': 'muted'}.get(value, 'muted')
        return f'<span class="pill {cls}">{esc(value)}</span>'

    cards = []
    for r in rows:
        company = f'<a class="org" href="{esc(r["company_url"])}" target="_blank" rel="noopener">{esc(r["company"])}</a>' if r['company_url'] else f'<span class="org">{esc(r["company"] or "Организация не определена")}</span>'
        contact = f'<a class="mini" href="{esc(r["contact_search"])}" target="_blank" rel="noopener">Найти официальный контакт</a>' if r['contact_search'] else ''
        cards.append(
            f'<tr>'
            f'<td class="c-score">{score_badge(r["score"])}</td>'
            f'<td class="c-org">{company}<div class="meta">{source_pill(r["source"])}<span>{esc(r["published"] or "дата неизвестна")}</span></div>{contact}</td>'
            f'<td class="c-signal"><div class="reason">{esc(r["reason"])}</div><div class="meta">{esc(r["services"]) or "—"}{(" · " + esc(r["topics"])) if r["topics"] else ""}</div>'
            f'<a class="title" href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a><p class="snippet">{esc(r["text"][:360])}</p></td>'
            f'<td class="c-status"><select class="status" data-id="{esc(r["id"])}" data-current="{esc(r["status"])}">{statuses_opt}</select><div class="meta action">{esc(r["action"])}</div></td>'
            f'</tr>')
    if not cards:
        cards.append('<tr><td colspan="4" class="empty">Ничего не найдено. Измените фильтры или запустите обход.</td></tr>')

    inbox_cards = []
    for r in inbox:
        inbox_cards.append(
            f'<tr><td class="meta">{esc(r["received_at"])}</td><td>{source_pill(r["source"])}<div class="meta">{esc(r["external_id"])}</div></td>'
            f'<td><span class="org">{esc(r["company"])}</span><div class="meta">{esc(r["city"])}{(" · " + esc(r["contact_role"])) if r["contact_role"] else ""}{(" · " + esc(r["corporate_phone"])) if r["corporate_phone"] else ""}</div></td>'
            f'<td>{esc(r["message"][:260])}</td>'
            f'<td><select class="istatus" data-id="{esc(r["id"])}" data-current="{esc(r["status"])}">{statuses_opt}</select></td></tr>')
    if not inbox_cards:
        inbox_cards.append('<tr><td colspan="5" class="empty">Входящих пока нет. Подключите свой/партнёрский вебхук.</td></tr>')

    src_cards = ''.join(
        f'<tr><td class="meta">{esc(s["started"][11:19] if s["started"] else "")}</td><td class="src">{esc(s["source"])}</td><td>{status_pill(s["status"])}</td><td>{esc(s["reason"])}</td><td class="num">{s["found"]}</td></tr>'
        for s in sources)
    downloads = ''.join(f'<a class="dl" href="/download/{esc(name)}?token={esc(token)}">{esc(name)}</a>' for name in sorted(DOWNLOADS))

    template = '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MedLoop Lead Radar</title><link rel="icon" href="data:,"><style>
:root{--bg:#fafaf9;--card:#ffffff;--ink:#0c0a09;--muted:#78716c;--line:#e7e5e4;--accent:#3ba6f1;--accent2:#3ba6f1;--hot:#2f8f5b;--warm:#2377b0;--cat:#78716c}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(1200px 600px at 10% -10%,#e9f4fd 0,transparent 55%),var(--bg);color:var(--ink);font:15px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.shell{max-width:1320px;margin:0 auto;padding:26px 22px 60px}
.top{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:20px}
.brand h1{font-size:27px;letter-spacing:-.4px;margin:0 0 4px}.brand p{margin:0;color:var(--muted);font-size:14px}
.actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.btn{display:inline-flex;align-items:center;gap:7px;padding:10px 15px;border-radius:11px;background:var(--accent);color:#fff;border:0;font:inherit;font-weight:600;cursor:pointer;box-shadow:0 4px 14px rgba(15,118,110,.22)}
.btn:hover{background:#2377b0;text-decoration:none}.btn.ghost{background:#fff;color:var(--accent);border:1px solid var(--line);box-shadow:none}.btn:disabled{opacity:.55;cursor:wait}
.live{display:inline-flex;align-items:center;gap:7px;background:#fff;border:1px solid var(--line);padding:8px 12px;border-radius:999px;color:var(--muted);font-size:13px}.dot{width:8px;height:8px;border-radius:50%;background:#16a34a;box-shadow:0 0 0 3px rgba(22,163,74,.15)}
.kpis{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:0 0 18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px;box-shadow:0 1px 2px rgba(16,40,48,.04)}
.kpi .label{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}.kpi .value{font-size:30px;font-weight:750;letter-spacing:-.5px;margin-top:4px;color:var(--ink)}.kpi .hint{font-size:12px;color:var(--muted);margin-top:2px}
.kpi.accent{background:linear-gradient(160deg,#3ba6f1,#2377b0);border-color:transparent;color:#fff}.kpi.accent .label,.kpi.accent .hint{color:#bff0eb}.kpi.accent .value{color:#fff}
.panel{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:0 1px 2px rgba(16,40,48,.04);margin-bottom:20px;overflow:hidden}
.panel-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 18px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.panel-head h2{font-size:17px;margin:0}.panel-head .sub{color:var(--muted);font-size:13px}
.filters{display:flex;gap:9px;flex-wrap:wrap;align-items:center;padding:14px 18px;border-bottom:1px solid var(--line);background:#f8fbfb}
input,select{font:inherit;color:var(--ink);background:#fff;border:1px solid #c7d6da;border-radius:10px;padding:9px 11px;outline:none}input:focus,select:focus{border-color:var(--accent2);box-shadow:0 0 0 3px rgba(14,165,164,.15)}
input[type=search]{min-width:240px}input[type=number]{width:96px}
.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:860px}th{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);text-align:left;background:#f8fbfb;padding:11px 16px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:14px 16px;border-bottom:1px solid #edf3f4;vertical-align:top}tr:last-child td{border-bottom:0}tbody tr:hover{background:#fafdfd}
.score{display:inline-flex;min-width:40px;height:40px;align-items:center;justify-content:center;border-radius:12px;font-weight:800;font-size:17px}
.score.hot{background:#e2efe8;color:#266e46}.score.warm{background:#e9f4fd;color:#2377b0}.score.cat{background:#f5f5f4;color:#78716c}
.org{font-weight:700;font-size:15px;color:var(--ink)}a.org:hover{color:var(--accent)}
.meta{display:flex;gap:7px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:5px}
.chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;background:#e8f4f3;color:#0b5f59;font-size:11px;font-weight:700;letter-spacing:.02em}
.pill{display:inline-flex;align-items:center;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:700}.pill.ok{background:#dcfce7;color:#166534}.pill.warn{background:#fef3c7;color:#92400e}.pill.bad{background:#fee2e2;color:#991b1b}.pill.muted{background:#eef2f4;color:#64748b}
.reason{font-weight:700;margin-bottom:2px}.title{font-weight:600}.snippet{color:var(--muted);font-size:13px;margin:6px 0 0;max-width:640px}
.mini{font-size:12px;margin-top:6px;display:inline-block}.action{max-width:220px}
.c-status select{min-width:140px}.c-score{width:64px}.c-org{min-width:190px}.c-signal{min-width:340px}
.empty{text-align:center;color:var(--muted);padding:36px 16px}
.src{font-weight:600;white-space:nowrap}.num{font-variant-numeric:tabular-nums;font-weight:700}
.dls{display:flex;gap:8px;flex-wrap:wrap;padding:14px 18px}.dl{display:inline-flex;align-items:center;padding:7px 11px;border:1px solid var(--line);border-radius:999px;background:#f8fbfb;font-size:12px;font-weight:600;color:#0b5f59}.dl:hover{background:#e8f4f3;text-decoration:none}
footer{color:var(--muted);font-size:12px;text-align:center;margin-top:26px;line-height:1.7}
.toast{position:fixed;right:20px;bottom:20px;background:#122a33;color:#fff;padding:12px 16px;border-radius:12px;font-size:13px;opacity:0;transform:translateY(10px);transition:.25s;pointer-events:none}.toast.show{opacity:1;transform:none}
@media(max-width:960px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.shell{padding:18px 12px 40px}}
@media(max-width:560px){.kpis{grid-template-columns:1fr}.brand h1{font-size:23px}input[type=search]{min-width:100%}}
</style></head><body><div class="shell">
<div class="top"><div class="brand"><h1>MedLoop · Lead Radar</h1><p>Публичные сигналы спроса и собственные входящие · ручная квалификация</p></div>
<div class="actions"><span class="live"><span class="dot"></span>локально · __UPDATED__</span><button class="btn" id="scan">Запустить обход</button><a class="btn ghost" href="/">Обновить</a></div></div>
<div class="kpis">
<div class="kpi accent"><div class="label">Всего сигналов</div><div class="value">__TOTAL__</div><div class="hint">в базе</div></div>
<div class="kpi"><div class="label">Приоритет ≥ 90</div><div class="value">__HOT__</div><div class="hint">горячие</div></div>
<div class="kpi"><div class="label">Новые</div><div class="value">__NEW__</div><div class="hint">ждут проверки</div></div>
<div class="kpi"><div class="label">Источников</div><div class="value">__CHECKED__</div><div class="hint">успешно __CHECKED_OK__</div></div>
<div class="kpi"><div class="label">Входящие (свои)</div><div class="value">__INBOX_COUNT__</div><div class="hint">вебхук/партнёры</div></div>
</div>
<div class="panel"><div class="panel-head"><h2>Сигналы</h2><span class="sub">Показано __ROWS__ · баллы эвристические</span></div>
<form class="filters" method="get"><input type="search" name="q" placeholder="Поиск по клинике, тексту, причине" value="__Q__">
<select name="status">__STATUS_FILTER__</select><select name="source">__SOURCE_FILTER__</select>
<input type="number" name="min_score" min="0" max="100" value="__MIN_SCORE__"><button class="btn" type="submit">Фильтр</button><a class="btn ghost" href="/">Сброс</a></form>
<div class="tablewrap"><table><thead><tr><th>Балл</th><th>Организация</th><th>Сигнал и источник</th><th>Статус</th></tr></thead><tbody>__CARDS__</tbody></table></div></div>
<div class="panel"><div class="panel-head"><h2>Входящие заявки</h2><span class="sub">только свои / партнёрские аккаунты</span></div>
<div class="tablewrap"><table><thead><tr><th>Получено</th><th>Источник</th><th>Организация</th><th>Сообщение</th><th>Статус</th></tr></thead><tbody>__INBOX_CARDS__</tbody></table></div></div>
<div class="panel"><div class="panel-head"><h2>Отчёт по источникам</h2><span class="sub">успешно / частично / недоступно / пропущено</span></div>
<div class="tablewrap"><table><thead><tr><th>Время</th><th>Источник</th><th>Статус</th><th>Причина</th><th>Новых</th></tr></thead><tbody>__SRC_CARDS__</tbody></table></div>
<div class="dls">__DOWNLOADS__</div></div>
<footer>Баллы эвристические, не вероятность покупки. Личные номера и закрытые заявки конкурентов не собираются.<br>Требуйте ручной проверки первоисточника перед контактом.</footer>
<input type="hidden" id="token" value="__TOKEN__"><div class="toast" id="toast"></div>
<script>
const token=document.getElementById('token').value;
function toast(msg){const t=document.getElementById('toast');t.textContent=msg;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2600);}
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Radar-Token':token},body:JSON.stringify(body)});return r;}
for(const s of document.querySelectorAll('select.status')){s.value=s.getAttribute('data-current')||'Новый';s.addEventListener('change',async()=>{const r=await post('/api/status',{id:s.dataset.id,status:s.value});if(r.ok){location.reload();}else{toast('Не удалось сохранить статус');}});}
for(const s of document.querySelectorAll('select.istatus')){s.value=s.getAttribute('data-current')||'Новый';s.addEventListener('change',async()=>{const r=await post('/api/inbox/status',{id:s.dataset.id,status:s.value});if(r.ok){location.reload();}else{toast('Не удалось сохранить статус');}});}
const scan=document.getElementById('scan');
scan.addEventListener('click',async()=>{scan.disabled=true;scan.textContent='Идёт обход…';toast('Запущен бесплатный обход источников');try{const r=await post('/api/scan',{});if(r.ok){location.reload();}else{scan.disabled=false;scan.textContent='Запустить обход';toast('Обход уже идёт или нет доступа');}}catch(e){scan.disabled=false;scan.textContent='Запустить обход';toast('Ошибка обхода');}});
</script></div></body></html>'''
    replacements = {
        '__UPDATED__': esc((last[0] or '')[:16].replace('T', ' ')) if last else '—',
        '__TOTAL__': str(total), '__HOT__': str(hot), '__NEW__': str(new),
        '__CHECKED__': str(checked or 0), '__CHECKED_OK__': str(checked_ok or 0),
        '__INBOX_COUNT__': str(len(inbox)), '__ROWS__': str(len(rows)),
        '__Q__': esc(params.get('q', [''])[0]),
        '__MIN_SCORE__': esc(params.get('min_score', ['55'])[0]),
        '__STATUS_FILTER__': status_filter, '__SOURCE_FILTER__': source_filter,
        '__CARDS__': ''.join(cards), '__INBOX_CARDS__': ''.join(inbox_cards),
        '__SRC_CARDS__': src_cards, '__DOWNLOADS__': downloads, '__TOKEN__': esc(token),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    return template


def make_handler(data, config, cfg):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'MedLoopRadar/3.0'

        def log_message(self, fmt, *args):
            print('WEB', self.address_string(), fmt % args, flush=True)

        def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json_bytes(obj))

        def _body(self, limit=2_000_000):
            length = int(self.headers.get('Content-Length') or 0)
            if length > limit:
                raise ValueError('too_large')
            return self.rfile.read(length) if length else b''

        def _authorized(self):
            token = os.getenv('WEBAPP_TOKEN')
            if not token:
                return self.client_address[0] in ('127.0.0.1', '::1')
            got = self.headers.get('X-Radar-Token', '')
            if not got:
                got = (parse_qs(urlsplit(self.path).query).get('token', [''])[0])
            return hmac.compare_digest(got, token)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            parts = urlsplit(self.path)
            params = parse_qs(parts.query)
            path = parts.path
            try:
                if path == '/health':
                    return self._json(200, {'ok': True, 'time': radar.now()})
                if path == '/':
                    db = db_open(data)
                    try:
                        body = render_dashboard(db, params).encode('utf-8')
                    finally:
                        db.close()
                    return self._send(200, body, 'text/html; charset=utf-8')
                if path == '/api/stats':
                    db = db_open(data)
                    try:
                        out = {'leads': db.execute('SELECT COUNT(*) FROM leads WHERE score>0').fetchone()[0],
                               'hot': db.execute('SELECT COUNT(*) FROM leads WHERE score>=90').fetchone()[0],
                               'inbox': db.execute('SELECT COUNT(*) FROM inbox_leads').fetchone()[0]}
                    finally:
                        db.close()
                    return self._json(200, out)
                if path == '/api/leads':
                    db = db_open(data)
                    try:
                        rows = [dict(r) for r in query_rows(db, params)]
                    finally:
                        db.close()
                    return self._json(200, {'items': rows})
                if path == '/api/inbox':
                    db = db_open(data)
                    try:
                        rows = [dict(r) for r in db.execute('SELECT * FROM inbox_leads ORDER BY received_at DESC LIMIT 500')]
                    finally:
                        db.close()
                    return self._json(200, {'items': rows})
                if path == '/api/sources':
                    db = db_open(data)
                    try:
                        rows = [dict(r) for r in db.execute('SELECT * FROM source_log ORDER BY id DESC LIMIT 200')]
                    finally:
                        db.close()
                    return self._json(200, {'items': rows})
                if path.startswith('/download/'):
                    name = path.rsplit('/', 1)[-1]
                    if name not in DOWNLOADS:
                        return self._json(404, {'error': 'not_found'})
                    file = (Path(data) / name).resolve()
                    if file.parent != Path(data).resolve() or not file.exists():
                        return self._json(404, {'error': 'not_found'})
                    return self._send(200, file.read_bytes(), 'text/csv; charset=utf-8', {'Content-Disposition': f'attachment; filename="{name}"'})
                return self._json(404, {'error': 'not_found'})
            except Exception as e:
                return self._json(500, {'error': type(e).__name__})

        def do_POST(self):
            path = urlsplit(self.path).path
            try:
                if path == '/webhook/lead':
                    return self._webhook()
                if not self._authorized():
                    return self._json(401, {'error': 'unauthorized'})
                if path == '/api/status':
                    return self._update_status('leads')
                if path == '/api/inbox/status':
                    return self._update_status('inbox_leads')
                if path == '/api/import':
                    return self._import()
                if path == '/api/scan':
                    if not SCAN_LOCK.acquire(blocking=False):
                        return self._json(409, {'error': 'scan_running'})
                    try:
                        db = db_open(data)
                        try:
                            code = radar.run(db, cfg, Path(data))
                        finally:
                            db.close()
                        return self._json(200, {'ok': code == 0, 'code': code})
                    finally:
                        SCAN_LOCK.release()
                return self._json(404, {'error': 'not_found'})
            except ValueError as e:
                return self._json(413 if str(e) == 'too_large' else 400, {'error': str(e)})
            except Exception as e:
                return self._json(500, {'error': type(e).__name__})

        def _webhook(self):
            secret = os.getenv('INTAKE_WEBHOOK_SECRET')
            if not secret:
                return self._json(503, {'error': 'webhook_disabled'})
            body = self._body()
            db = db_open(data)
            try:
                ok, code = intake.store(db, body, secret,
                                        self.headers.get('X-MedLoop-Timestamp'),
                                        self.headers.get('X-MedLoop-Nonce'),
                                        self.headers.get('X-MedLoop-Signature'))
            finally:
                db.close()
            status = 201 if code == 'created' else (200 if code == 'updated' else 400)
            if code in ('bad_signature', 'replayed'):
                status = 401
            return self._json(status, {'ok': ok, 'result': code})

        def _update_status(self, table):
            try:
                body = json.loads(self._body())
                status = body.get('status')
                lead_id = str(body.get('id') or '')
            except (ValueError, TypeError):
                return self._json(400, {'error': 'bad_json'})
            if status not in STATUSES or not lead_id:
                return self._json(400, {'error': 'bad_fields'})
            db = db_open(data)
            try:
                cur = db.execute(f'UPDATE {table} SET status=? WHERE id=?', (status, lead_id))
                db.commit()
            finally:
                db.close()
            if not cur.rowcount:
                return self._json(404, {'error': 'not_found'})
            return self._json(200, {'ok': True})

        def _import(self):
            body = self._body()
            text = body.decode('utf-8-sig', errors='replace')
            db = db_open(data)
            try:
                import csv, io
                sample = text[:4096]
                delim = ';' if sample.count(';') >= sample.count(',') else ','
                reader = csv.DictReader(io.StringIO(text), delimiter=delim)
                if not {'title', 'text', 'url'}.issubset(reader.fieldnames or []):
                    return self._json(400, {'error': 'csv_needs_title_text_url'})
                count = 0
                for r in reader:
                    c = radar.candidate('IMPORT', r.get('title'), r.get('text'), r.get('url', ''), r.get('company'), r.get('published'), company_url=r.get('company_url', ''))
                    count += radar.save(db, c, cfg['min_score'])
            finally:
                db.close()
            return self._json(200, {'ok': True, 'added': count})

    return Handler


def serve(data, config, host, port):
    radar.env_load()
    cfg = json.loads(Path(config).read_text(encoding='utf-8-sig'))
    Path(data).mkdir(parents=True, exist_ok=True)
    handler = make_handler(Path(data), Path(config), cfg)
    httpd = ThreadingHTTPServer((host, port), handler)
    print(f'MedLoop Radar web app: http://{host}:{port}', flush=True)
    if not os.getenv('WEBAPP_TOKEN'):
        print('WEBAPP_TOKEN не задан: POST-действия разрешены только с localhost.', flush=True)
    print('Для остановки: Ctrl+C', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', type=Path, default=ROOT / 'config.json')
    p.add_argument('--data', type=Path, default=ROOT / 'data')
    p.add_argument('--host', default=None)
    p.add_argument('--port', type=int, default=None)
    args = p.parse_args()
    radar.env_load()
    cfg = json.loads(args.config.read_text(encoding='utf-8-sig'))
    wa = cfg.get('webapp', {})
    serve(args.data, args.config, args.host or wa.get('host', '127.0.0.1'), args.port or int(wa.get('port', 8765)))


if __name__ == '__main__':
    main()
