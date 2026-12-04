#!/usr/bin/env python3
import argparse, csv, datetime as dt, hashlib, html, json, os, re, sqlite3, sys, time
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from qualification import evaluate, contact_search, age_days
ROOT = Path(__file__).resolve().parent

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def clean(x): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', str(x or '')))).strip()
def canonical(url):
    try:
        p = urlsplit(url.strip())
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password: return ''
        q = urlencode(sorted((k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in ('gclid','fbclid','yclid','amp')))
        return urlunsplit(('https',p.netloc.lower(),p.path.rstrip('/') or '/',q,''))
    except (ValueError, AttributeError): return ''
def env_load():
    f=ROOT/'.env'
    if f.exists():
        for line in f.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k,v=line.split('=',1); os.environ.setdefault(k.strip(),v.strip().strip('"\''))
def request_json(url, params=None, headers=None, body=None):
    if params: url += '?' + urlencode(params)
    h={'Accept':'application/json','User-Agent':'MedLoopRadar/2.0'}; h.update(headers or {})
    data=None
    if body is not None: data=json.dumps(body).encode(); h['Content-Type']='application/json'
    for i in range(3):
        try:
            with urlopen(Request(url,data=data,headers=h),timeout=15) as r: return json.load(r)
        except HTTPError as e:
            if e.code not in (429,500,502,503,504) or i==2 or body is not None: raise RuntimeError(f'HTTP {e.code}') from None
            delay=e.headers.get('Retry-After',''); time.sleep(min(60,int(delay)) if delay.isdigit() else 2**i)
        except (URLError,TimeoutError) as e:
            if i==2 or body is not None: raise RuntimeError('Сетевая ошибка') from None
            time.sleep(2**i)

def classify(title,text,source,company=''):
    r=evaluate(clean(title),clean(text),source,clean(company)); return r['score'],r['reason'],r['action']

def candidate(source,title,text,url,company='',published='',query='',company_url=''):
    url=canonical(url); title=clean(title); text=clean(text); company=clean(company)
    if not url or not title: return None
    published=clean(published)
    if published and 'ago' in published.lower():
        days=age_days(published)
        if days is not None: published=(dt.datetime.now(dt.timezone.utc).date()-dt.timedelta(days=days)).isoformat()
    r=evaluate(title,text,source,company,url,published,company_url)
    # Several distinct organizations can be cited on the same public case page.
    identity=url+'|'+r['company'].casefold() if r['company'] else url
    return dict(id=hashlib.sha256(identity.encode()).hexdigest()[:32],source=source,title=title,text=text[:3000],url=url,company=r['company'],company_url=canonical(company_url),published=clean(published),query=query,score=r['score'],reason=r['reason'],action=r['action'],services=r['services'],topics=r['topics'],contact_search=contact_search(r['company']))

def db_open(path):
    db=sqlite3.connect(path,timeout=20); db.row_factory=sqlite3.Row
    db.executescript('''CREATE TABLE IF NOT EXISTS leads(id TEXT PRIMARY KEY, source TEXT,title TEXT,text TEXT,url TEXT,company TEXT,company_url TEXT,published TEXT,query TEXT,score INTEGER,reason TEXT,action TEXT,first_seen TEXT,last_seen TEXT,notified INTEGER DEFAULT 0,status TEXT DEFAULT 'Новый'); CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS inbox_leads(id TEXT PRIMARY KEY,source TEXT,external_id TEXT,company TEXT,contact_role TEXT,corporate_phone TEXT,corporate_email TEXT,city TEXT,message TEXT,consent_ref TEXT,received_at TEXT,last_seen TEXT,status TEXT DEFAULT 'Новый');
    CREATE TABLE IF NOT EXISTS replay_nonces(nonce TEXT PRIMARY KEY,ts INTEGER,seen_at TEXT);
    CREATE TABLE IF NOT EXISTS source_log(id INTEGER PRIMARY KEY AUTOINCREMENT,started TEXT,source TEXT,status TEXT,reason TEXT,found INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS hh_details(url TEXT PRIMARY KEY,text TEXT,fetched_at TEXT);''')
    cols={r[1] for r in db.execute("PRAGMA table_info(leads)")}
    for col in ("services","topics","contact_search"):
        if col not in cols: db.execute(f"ALTER TABLE leads ADD COLUMN {col} TEXT DEFAULT ''")
    db.commit()
    return db

def save(db,c,min_score):
    if not c: return False
    if c['score']<min_score:
        db.execute("UPDATE leads SET score=0,reason=?,action='',status='Не подходит',text='' WHERE id=? AND source<>'SEED'",(c['reason'],c['id'])); db.commit(); return False
    existing=db.execute('SELECT id FROM leads WHERE id=?',(c['id'],)).fetchone()
    if not existing:
        # Upgrade legacy URL-only rows, without merging distinct named clinics.
        existing=db.execute("SELECT id FROM leads WHERE url=? AND (company=? OR company='') AND source=? LIMIT 1",(c['url'],c['company'],c['source'])).fetchone()
    if existing:
        old=db.execute('SELECT source,published,company_url FROM leads WHERE id=?',(existing['id'],)).fetchone()
        if old['source']=='SEED' and c['source']!='SEED': return False
        if not c['published'] and old['published']: c['published']=old['published']
        if not c['company_url'] and old['company_url']: c['company_url']=old['company_url']
        fields=['source','title','text','url','company','company_url','published','query','score','reason','action','services','topics','contact_search']
        db.execute('UPDATE leads SET '+','.join(k+'=?' for k in fields)+',last_seen=? WHERE id=?',tuple(c[k] for k in fields)+(now(),existing['id']))
    else:
        c=dict(c,first_seen=now(),last_seen=now()); keys=list(c)
        db.execute(f'INSERT INTO leads({",".join(keys)}) VALUES({",".join("?" for _ in keys)})',tuple(c.values()))
    db.commit(); return not existing

def load_seeds(db,cfg):
    count=0
    path=ROOT/'public_cases.csv'
    if not path.exists(): return 0
    with path.open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f,delimiter=';'):
            count+=save(db,candidate('SEED',r['title'],r['text'],r['url'],r['company'],r.get('published',''),company_url=r.get('company_url','')),cfg['min_score'])
    return count

def brave(query,key,count):
    p={'q':query['q'],'count':count,'search_lang':'ru','safesearch':'moderate'}
    if query.get('freshness'): p['freshness']=query['freshness']
    data=request_json('https://api.search.brave.com/res/v1/web/search',p,{'X-Subscription-Token':key})
    for x in data.get('web',{}).get('results',[]):
        yield candidate('WEB',x.get('title'),x.get('description'),x.get('url',''),published=x.get('page_age') or x.get('age'),query=query['q'])

def hh(query):
    headers={'HH-User-Agent':os.getenv('HH_USER_AGENT','MedLoopRadar/2.0')}
    if os.getenv('HH_TOKEN'): headers['Authorization']='Bearer '+os.environ['HH_TOKEN']
    data=request_json('https://api.hh.ru/vacancies',{'text':query,'per_page':30,'period':30,'area':113},headers)
    for x in data.get('items',[]):
        sn=x.get('snippet') or {}; employer=x.get('employer') or {}
        yield candidate('HH',x.get('name'), ' '.join(clean(sn.get(k)) for k in ('requirement','responsibility')),x.get('alternate_url',''),company=employer.get('name'),company_url=employer.get('alternate_url',''),published=x.get('published_at'),query=query)

def refresh_scores(db,cfg):
    for r in db.execute('SELECT * FROM leads WHERE score>0').fetchall():
        c=candidate(r['source'],r['title'],r['text'],r['url'],r['company'],r['published'],r['query'],r['company_url'])
        if c and c['score']>=cfg['min_score']:
            db.execute('UPDATE leads SET score=?,reason=?,action=?,services=?,topics=?,contact_search=?,company=? WHERE id=?',(c['score'],c['reason'],c['action'],c['services'],c['topics'],c['contact_search'],c['company'],r['id']))
        else:
            db.execute("UPDATE leads SET score=0, status='Не подходит', text='',reason='Повторная проверка: нецелевой сигнал' WHERE id=?",(r['id'],))
    db.commit()

def notify(db,cfg):
    token=os.getenv('TELEGRAM_BOT_TOKEN'); chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat: return 0
    rows=db.execute("SELECT * FROM leads WHERE notified=0 AND score>=? AND status=? AND company<>'' AND source NOT IN ('SEED','HH') ORDER BY score DESC,first_seen DESC LIMIT 20",(max(90,cfg['notify_score']),'Новый')).fetchall(); sent=0
    for x in rows:
        msg=f"MedLoop Radar | {x['score']}/100\n{x['reason']}\n{x['company'] or x['title']}\n{x['text'][:600]}\n{x['url']}\n{x['action']}\nПубличный сигнал, не подтверждённая заявка. Дата поискового индекса требует проверки."
        try:
            r=request_json(f'https://api.telegram.org/bot{token}/sendMessage',body={'chat_id':chat,'text':msg,'disable_web_page_preview':True})
            if not r.get('ok'): raise RuntimeError('Telegram отклонил сообщение')
            db.execute('UPDATE leads SET notified=1 WHERE id=?',(x['id'],)); db.commit(); sent+=1
        except Exception as e: print(f'Telegram: {type(e).__name__}; уведомление оставлено в очереди',flush=True); break
    return sent

FIELDS=['score','status','company','company_url','contact_search','services','topics','reason','title','text','url','source','published','first_seen','last_seen','action','id']
LABELS=['Балл','Статус','Клиника / организация','Страница организации','Поиск официального контакта (не проверен)','Сервисы','Потребности','Сигнал','Заголовок','Фрагмент','Источник (URL)','Канал','Дата источника (по данным поиска)','Обнаружен','Последняя проверка','Следующий шаг','ID']
def safe_csv(v):
    s=str(v or ''); return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s

def export(db,out):
    out.mkdir(parents=True,exist_ok=True); rows=db.execute('SELECT * FROM leads WHERE score>0 ORDER BY score DESC,first_seen DESC').fetchall()
    f=out/'leads.csv'; tmp=f.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as h:
        w=csv.writer(h,delimiter=';'); w.writerow(LABELS); w.writerows([[safe_csv(r[k]) for k in FIELDS] for r in rows])
    tmp.replace(f)
    for filename, subset in [('hot_leads.csv',[r for r in rows if r['score']>=90 and r['company'] and r['status']!='Не подходит']),('qualified.csv',[r for r in rows if r['company'] and r['status']!='Не подходит']),('research_queue.csv',[r for r in rows if not r['company'] and r['status']!='Не подходит'])]:
        tmp=out/(filename+'.tmp')
        with tmp.open('w',encoding='utf-8-sig',newline='') as h:
            w=csv.writer(h,delimiter=';'); w.writerow(LABELS); w.writerows([[safe_csv(r[k]) for k in FIELDS] for r in subset])
        tmp.replace(out/filename)
    groups={}
    for r in rows:
        if not r['company'] or r['status']=='Не подходит': continue
        key=r['company_url'] or r['company'].casefold().strip()
        groups.setdefault(key,[]).append(r)
    with (out/'organizations.csv.tmp').open('w',encoding='utf-8-sig',newline='') as h:
        w=csv.writer(h,delimiter=';'); w.writerow(['Балл','Организация (группа для проверки)','Сервис','Сигналов','Источники','Поиск контакта'])
        for group in groups.values():
            w.writerow([safe_csv(v) for v in (group[0]['score'],group[0]['company'],', '.join(sorted({x['services'] for x in group if x['services']})),len(group),' | '.join(dict.fromkeys(x['url'] for x in group)),group[0]['contact_search'])])
    (out/'organizations.csv.tmp').replace(out/'organizations.csv')
    esc=lambda x:html.escape(str(x or ''),quote=True)
    cards=[]
    for r in rows:
        company=f'<a href="{esc(r["company_url"])}" target="_blank" rel="noopener">{esc(r["company"])}</a>' if r['company_url'] else esc(r['company'] or 'Организация не определена')
        contact=f'<small><a href="{esc(r["contact_search"])}" target="_blank" rel="noopener">Найти корпоративный контакт</a></small>' if r['contact_search'] else ''
        cards.append(f'<tr><td class="score">{r["score"]}</td><td>{company}{contact}<small>{esc(r["source"])} · {esc(r["published"] or "Дата источника (по данным поиска) неизвестна")}</small></td><td><strong>{esc(r["reason"])}</strong><small>{esc(r["services"])} · {esc(r["topics"])}</small><br><a href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a><small>{esc(r["text"][:450])}</small></td><td>{esc(r["action"])}<small>{esc(r["status"])}</small></td></tr>')
    page='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MedLoop Lead Radar</title><style>body{font:15px system-ui;background:#f2f6f7;color:#17333c;margin:0;padding:24px}main{max-width:1250px;margin:auto}h1{font-size:30px} .kpi{display:flex;gap:12px;flex-wrap:wrap}.kpi div,table{background:white;border-radius:12px;padding:18px}.kpi b{display:block;font-size:30px;color:#087e76}input{margin:18px 0;padding:12px;width:min(90%,400px);border:1px solid #b9c9cd;border-radius:8px}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:14px;border-bottom:1px solid #e0eaeb;vertical-align:top}small{display:block;color:#56727a;margin-top:8px}.score{font-weight:bold;color:#087e76;font-size:22px}a{color:#087e76}footer{margin-top:20px;color:#56727a}.wrap{overflow:auto}</style><main><h1>MedLoop / Lead Radar</h1><p>Публичные сигналы спроса · требуют ручной квалификации</p>'''
    page+=f'<div class="kpi"><div>Всего сигналов<b>{len(rows)}</b></div><div>Приоритетные запросы ≥ 90<b>{sum(r["score"]>=90 for r in rows)}</b></div><div>Новые<b>{sum(r["status"]=="Новый" for r in rows)}</b></div></div><input id="filter" placeholder="Поиск по базе…"><div class="wrap"><table><thead><tr><th>Балл</th><th>Организация</th><th>Сигнал и источник</th><th>Действие</th></tr></thead><tbody>{"".join(cards)}</tbody></table></div><footer>Обновлено: {esc(now())} · Баллы эвристические, не вероятности покупки.</footer><script>document.getElementById("filter").addEventListener("input",e=>{{for(const r of document.querySelectorAll("tbody tr"))r.hidden=!r.textContent.toLowerCase().includes(e.target.value.toLowerCase())}})</script></main></html>'
    tmp=out/'dashboard.tmp'; tmp.write_text(page,encoding='utf-8'); tmp.replace(out/'dashboard.html')

def write_source_report(db,out,rows):
    import csv
    out.mkdir(parents=True,exist_ok=True); started=now()
    safe_src=lambda v: str(v or '').replace('\n',' ')
    for src,status,reason,found in rows:
        db.execute('INSERT INTO source_log(started,source,status,reason,found) VALUES(?,?,?,?,?)',(started,safe_src(src),status,safe_src(reason),int(found or 0)))
    db.commit()
    path=out/'sources_report.csv'; tmp=path.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';'); w.writerow(['Время','Источник','Статус','Причина','Новых записей'])
        for src,status,reason,found in rows: w.writerow([started,src,status,reason,found])
    tmp.replace(path); return path

def export_inbox(db,out):
    import csv
    out.mkdir(parents=True,exist_ok=True)
    rows=db.execute('SELECT * FROM inbox_leads ORDER BY received_at DESC').fetchall()
    cols=['received_at','source','company','contact_role','corporate_phone','corporate_email','city','message','consent_ref','status','external_id']
    path=out/'inbox_leads.csv'; tmp=path.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';'); w.writerow(['Получено','Источник','Организация','Роль контакта','Корпоративный телефон','Корпоративный email','Город','Сообщение','Согласие/договор','Статус','ID источника'])
        w.writerows([[safe_csv(r[k]) for k in cols] for r in rows])
    tmp.replace(path); return len(rows)

def run(db,cfg,out):
    new=load_seeds(db,cfg); errors=0; successes=0; key=os.getenv('BRAVE_API_KEY'); queries=cfg['web_queries']; report=[]
    if cfg.get('brave_enabled',False) and key and queries:
        row=db.execute("SELECT value FROM state WHERE key='cursor'").fetchone(); start=int(row[0]) if row else 0
        day=dt.datetime.now(dt.timezone.utc).date().isoformat()
        budget_key='web_attempts:'+day
        used=db.execute('SELECT value FROM state WHERE key=?',(budget_key,)).fetchone()
        used=int(used[0]) if used else 0
        n=max(0,min(len(queries),cfg['web_queries_per_run'],cfg.get('web_daily_limit',60)-used))
        if not n:
            print('WEB: дневной лимит поисковых запросов достигнут',flush=True)
            report.append(('WEB', 'пропущено', 'дневной лимит', 0))
        attempted=0
        for i in range(n):
            attempted+=1
            db.execute('INSERT OR REPLACE INTO state VALUES(?,?)',(budget_key,str(used+attempted))); db.commit()
            q=queries[(start+i)%len(queries)]
            try:
                for c in brave(q,key,cfg['web_results_per_query']): new+=save(db,c,cfg['min_score'])
                successes+=1
            except Exception as e:
                errors+=1; print('WEB:',q['q'],str(e) if isinstance(e,RuntimeError) else type(e).__name__,flush=True)
                if str(e) in ('HTTP 401','HTTP 403','HTTP 429'): break
            time.sleep(1.1)
        db.execute("INSERT OR REPLACE INTO state VALUES('cursor',?)",(str((start+attempted)%len(queries)),)); db.commit()
        if attempted: report.append(('WEB', 'успешно' if attempted==n else 'частично', f'запросов {attempted} из {n}', new))
    else:
        print('Brave отключен (бесплатный режим по умолчанию)',flush=True)
        report.append(('WEB', 'пропущено', 'brave_enabled=false или нет ключа', 0))
    hh_last=db.execute("SELECT value FROM state WHERE key='hh_last'").fetchone()
    if cfg['hh_enabled'] and (not hh_last or time.time()-float(hh_last[0])>=cfg.get('hh_interval_minutes',360)*60):
        hh_success=0
        for q in cfg['hh_queries']:
            try:
                for c in hh(q): new+=save(db,c,cfg['min_score'])
                successes+=1; hh_success+=1
            except Exception as e: errors+=1; print('HH:',str(e) if isinstance(e,RuntimeError) else type(e).__name__,flush=True)
            time.sleep(1)
        if hh_success:
            db.execute("INSERT OR REPLACE INTO state VALUES('hh_last',?)",(str(time.time()),)); db.commit()
        report.append(('HH', 'успешно' if hh_success==len(cfg['hh_queries']) else ('частично' if hh_success else 'недоступно'), f'{hh_success} из {len(cfg["hh_queries"])} запросов', 0))
    else:
        report.append(('HH', 'пропущено', 'hh_enabled=false или интервал не истёк', 0))
    import sources
    sn,so,sp,se,srows=sources.run(db,cfg,save); new+=sn; successes+=so; errors+=se; report.extend(srows)
    import social
    a,b,c=social.run(db,cfg,request_json,save); new+=a; successes+=b; errors+=c
    report.append(('SOCIAL', 'успешно' if b and not c else ('частично' if b else ('недоступно' if c else 'пропущено')), 'официальные API соцсетей', a))
    refresh_scores(db,cfg); sent=notify(db,cfg); export(db,out)
    import contacts
    contacts.run(out)
    write_source_report(db,out,report)
    export_inbox(db,out)
    print(f'{now()} | новых {new} | успешных запросов {successes} | ошибок {errors} | уведомлений {sent}',flush=True)
    return 0 if successes else 2

def main():
    env_load(); p=argparse.ArgumentParser(); p.add_argument('--config',type=Path,default=ROOT/'config.json'); p.add_argument('--data',type=Path,default=ROOT/'data'); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('seed'); sub.add_parser('once'); sub.add_parser('watch'); sub.add_parser('export'); imp=sub.add_parser('import'); imp.add_argument('file',type=Path); st=sub.add_parser('status'); st.add_argument('id'); st.add_argument('value',choices=['Новый','Проверен','В работе','Не подходит','Закрыт']); args=p.parse_args()
    cfg=json.loads(args.config.read_text(encoding='utf-8-sig')); args.data.mkdir(parents=True,exist_ok=True); db=db_open(args.data/'radar.sqlite3')
    try:
        if args.cmd=='once': return run(db,cfg,args.data)
        if args.cmd=='watch':
            while True:
                try: run(db,cfg,args.data)
                except Exception as e: print('Ошибка цикла:',type(e).__name__,flush=True)
                time.sleep(max(5,cfg['interval_minutes'])*60)
        elif args.cmd=='seed': print('Добавлено публичных кейсов:',load_seeds(db,cfg))
        elif args.cmd=='import':
            with args.file.open(encoding='utf-8-sig',newline='') as f:
                reader=csv.DictReader(f,delimiter=';'); count=0
                if not {'title','text','url'}.issubset(reader.fieldnames or []): raise ValueError('CSV должен содержать title;text;url')
                for r in reader: count+=save(db,candidate('IMPORT',r.get('title'),r.get('text'),r.get('url',''),r.get('company'),r.get('published'),company_url=r.get('company_url','')),cfg['min_score'])
            print('Импортировано:',count)
        elif args.cmd=='status':
            cur=db.execute('UPDATE leads SET status=? WHERE id=?',(args.value,args.id)); db.commit(); print('Обновлено:',cur.rowcount)
        refresh_scores(db,cfg); export(db,args.data); return 0
    except KeyboardInterrupt: return 130
    finally: db.close()
if __name__=='__main__': sys.exit(main())
