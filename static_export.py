#!/usr/bin/env python3
"""Build a static, filterable dashboard for GitHub Pages / Vercel.

Read-only data snapshot + client-side filters and local lead statuses
(localStorage). No server, no API, no secrets.

    python3 static_export.py --data data --out docs
"""
import argparse, html, shutil
from pathlib import Path

import radar
import webapp

ROOT = Path(__file__).resolve().parent
STATUSES = webapp.STATUSES


def esc(value):
    return html.escape(str(value or ''), quote=True)


def score_class(value):
    return 'hot' if value >= 90 else ('warm' if value >= 70 else 'cat')


def build(data, out):
    db = radar.db_open(Path(data) / 'radar.sqlite3')
    rows = db.execute('SELECT * FROM leads WHERE score>0 ORDER BY score DESC,last_seen DESC LIMIT 1000').fetchall()
    total = len(rows)
    hot = sum(r['score'] >= 90 for r in rows)
    strong = sum(r['score'] >= 70 for r in rows)
    new = sum(r['status'] == 'Новый' for r in rows)
    last = db.execute('SELECT started FROM source_log ORDER BY id DESC LIMIT 1').fetchone()
    checked = db.execute("SELECT COUNT(DISTINCT source), SUM(status='успешно') FROM source_log WHERE started=?", (last[0],)).fetchone() if last else (0, 0)
    sources = db.execute('SELECT * FROM source_log WHERE started=? ORDER BY id', (last[0],)).fetchall() if last else []
    source_names = sorted({r['source'] for r in rows})
    db.close()

    cards = []
    for r in rows:
        company = esc(r['company'] or 'Организация не определена')
        contact = f'<a class="mini" href="{esc(r["contact_search"])}" target="_blank" rel="noopener">Найти официальный контакт</a>' if r['contact_search'] else ''
        options = ''.join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in STATUSES)
        cards.append(
            f'<tr class="lead" data-id="{esc(r["id"])}" data-source="{esc(r["source"])}" data-score="{r["score"]}" data-status="{esc(r["status"])}">'
            f'<td class="c-score"><span class="score {score_class(r["score"])}">{r["score"]}</span></td>'
            f'<td class="c-org"><span class="org">{company}</span>'
            f'<div class="meta"><span class="chip">{esc(r["source"])}</span><span>{esc(r["published"] or "дата неизвестна")}</span></div>{contact}</td>'
            f'<td class="c-signal"><div class="reason">{esc(r["reason"])}</div>'
            f'<div class="meta">{esc(r["services"]) or "—"}{(" · " + esc(r["topics"])) if r["topics"] else ""}</div>'
            f'<a class="title" href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a>'
            f'<p class="snippet">{esc(r["text"][:300])}</p></td>'
            f'<td class="c-status"><select class="status">{options}</select>'
            f'<input class="note" placeholder="заметка…" autocomplete="off"></td></tr>')
    if not cards:
        cards.append('<tr><td colspan="4" class="empty">Нет данных. Сначала выполните python3 radar.py once.</td></tr>')

    src_rows = ''.join(
        f'<tr><td class="meta">{esc((s["started"] or "")[11:19])}</td><td class="src">{esc(s["source"])}</td>'
        f'<td><span class="pill {esc(s["status"])}">{esc(s["status"])}</span></td><td>{esc(s["reason"])}</td><td class="num">{s["found"]}</td></tr>'
        for s in sources)

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    downloads = []
    for name in sorted(webapp.DOWNLOADS):
        src = Path(data) / name
        if src.exists():
            shutil.copyfile(src, out / name)
            downloads.append(f'<a class="dl" href="{esc(name)}">{esc(name)}</a>')
    downloads_html = ''.join(downloads) or '<span class="meta">CSV ещё не сформированы</span>'
    source_opts = ''.join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in source_names)
    status_opts = ''.join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in STATUSES)

    page = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>medloop · lead radar</title><link rel="icon" href="data:,">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Inter+Tight:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{{--bg:#fafaf9;--ink:#0c0a09;--muted:#78716c;--line:#e7e5e4;--soft:#f5f5f4;--blue:#3ba6f1;--blue-deep:#2377b0;--blue-soft:#e9f4fd;--green:#2f8f5b;--green-soft:#e2efe8;--amber:#b45309;--amber-soft:#fef3c7;--red:#b91c1c;--red-soft:#fee2e2}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}}
a{{color:var(--blue-deep);text-decoration:none}}a:hover{{text-decoration:underline}}
.shell{{max-width:1280px;margin:0 auto;padding:0 24px 64px}}
.nav{{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 0;flex-wrap:wrap;border-bottom:1px solid var(--line);margin-bottom:34px}}
.brand{{display:flex;align-items:center;gap:10px;font-weight:600;font-size:17px;letter-spacing:-.2px}}
.logo{{width:30px;height:30px;border-radius:999px;background:var(--ink);color:#fff;display:grid;place-items:center;font-size:13px;font-weight:700}}
.navlinks{{display:flex;gap:6px;flex-wrap:wrap;align-items:center}}
.navlinks a,.navtag{{padding:8px 14px;border-radius:999px;font-size:13px;font-weight:500;color:var(--muted)}}.navlinks a:hover{{background:var(--soft);text-decoration:none;color:var(--ink)}}
.navtag{{background:var(--green-soft);color:#266e46;font-weight:600}}
.hero{{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;flex-wrap:wrap;margin-bottom:26px}}
.hero h1{{font-family:"Inter Tight",Inter,sans-serif;font-size:44px;line-height:1.05;font-weight:500;letter-spacing:-1.4px;margin:0 0 10px}}
.hero p{{margin:0;color:var(--muted);max-width:640px}}
.hero-badge{{background:var(--blue-soft);color:var(--blue-deep);border-radius:12px;padding:6px 12px;font-size:12px;font-weight:600;letter-spacing:.02em}}
.kpis{{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:22px}}
.kpi{{background:#fff;border:1px solid var(--line);border-radius:20px;padding:18px 20px}}
.kpi .label{{font-size:12px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted);font-weight:600}}
.kpi .value{{font-family:"Inter Tight",Inter,sans-serif;font-size:34px;line-height:1;font-weight:500;letter-spacing:-1px;margin:10px 0 4px}}
.kpi .hint{{font-size:12px;color:var(--muted)}}
.kpi.accent{{background:var(--blue-soft);border-color:#cfe7fa}}.kpi.accent .label{{color:var(--blue-deep)}}.kpi.accent .value{{color:var(--blue-deep)}}
.kpi.dark{{background:#1c1917;border-color:#1c1917;color:#fff}}.kpi.dark .label,.kpi.dark .hint{{color:#a8a29e}}.kpi.dark .value{{color:#fff}}
.panel{{background:#fff;border:1px solid var(--line);border-radius:20px;margin-bottom:22px;overflow:hidden}}
.panel-head{{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:18px 20px;border-bottom:1px solid var(--line);flex-wrap:wrap}}
.panel-head h2{{font-family:"Inter Tight",Inter,sans-serif;font-size:20px;font-weight:500;letter-spacing:-.3px;margin:0}}
.sub{{color:var(--muted);font-size:13px}}
.filters{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:14px 20px;border-bottom:1px solid var(--line);background:#fcfcfb}}
input,select{{font:inherit;font-size:14px;color:var(--ink);background:#fff;border:1px solid var(--line);border-radius:999px;padding:9px 14px;outline:none}}
input:focus,select:focus{{border-color:var(--blue);box-shadow:0 0 0 3px rgba(59,166,241,.16)}}
input[type=search]{{min-width:260px}}select{{cursor:pointer}}
.chk{{display:inline-flex;align-items:center;gap:7px;font-size:13px;color:var(--muted);padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:#fff;cursor:pointer}}
.btn{{display:inline-flex;align-items:center;gap:7px;padding:9px 16px;border-radius:999px;border:0;background:var(--blue);color:#fff;font:inherit;font-size:13px;font-weight:600;cursor:pointer}}
.btn:hover{{background:var(--blue-deep)}}.btn.dark{{background:#1c1917}}.btn.dark:hover{{background:#000}}.btn.ghost{{background:#fff;color:var(--muted);border:1px solid var(--line)}}
.tablewrap{{overflow:auto}}table{{width:100%;border-collapse:collapse;min-width:900px}}
th{{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);text-align:left;background:#fcfcfb;padding:11px 20px;border-bottom:1px solid var(--line);white-space:nowrap}}
td{{padding:16px 20px;border-bottom:1px solid #f1efee;vertical-align:top}}tr:last-child td{{border-bottom:0}}tbody tr:hover{{background:#fcfcfb}}
tr.done{{opacity:.55}}tr.done .org,tr.done .title{{text-decoration:line-through}}
.score{{display:inline-flex;min-width:42px;height:42px;align-items:center;justify-content:center;border-radius:14px;font-weight:700;font-size:16px;font-variant-numeric:tabular-nums}}
.score.hot{{background:var(--green-soft);color:#266e46}}.score.warm{{background:var(--blue-soft);color:var(--blue-deep)}}.score.cat{{background:var(--soft);color:var(--muted)}}
.org{{font-weight:600;font-size:15px}}
.meta{{display:flex;gap:7px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:6px}}
.chip{{display:inline-flex;align-items:center;padding:2px 9px;border-radius:999px;background:var(--soft);color:var(--muted);font-size:11px;font-weight:600}}
.pill{{display:inline-flex;padding:3px 10px;border-radius:999px;font-size:11px;font-weight:600;background:var(--soft);color:var(--muted)}}
.pill.успешно{{background:var(--green-soft);color:#266e46}}.pill.частично{{background:var(--amber-soft);color:var(--amber)}}.pill.недоступно{{background:var(--red-soft);color:var(--red)}}
.reason{{font-weight:600}}.title{{font-weight:500}}.snippet{{color:var(--muted);font-size:13px;margin:7px 0 0;max-width:600px}}
.mini{{font-size:12px;display:inline-block;margin-top:6px}}
.c-status select{{min-width:150px;padding:7px 12px;font-size:13px}}
.note{{display:block;margin-top:8px;width:100%;min-width:150px;font-size:12px;border-radius:10px;padding:7px 10px}}
.c-score{{width:64px}}.c-org{{min-width:190px}}.c-signal{{min-width:340px}}
.empty{{text-align:center;color:var(--muted);padding:36px}}
.src{{font-weight:600;white-space:nowrap}}.num{{font-weight:700;font-variant-numeric:tabular-nums}}
.dls{{display:flex;gap:8px;flex-wrap:wrap;padding:16px 20px;align-items:center}}
.dl{{padding:7px 12px;border:1px solid var(--line);border-radius:999px;background:#fff;font-size:12px;font-weight:600;color:var(--blue-deep)}}
.dl:hover{{background:var(--blue-soft);text-decoration:none}}
footer{{color:var(--muted);font-size:12px;text-align:center;margin-top:30px;line-height:1.7}}
.toast{{position:fixed;right:22px;bottom:22px;background:#1c1917;color:#fff;padding:12px 16px;border-radius:12px;font-size:13px;opacity:0;transform:translateY(8px);transition:.22s;pointer-events:none}}.toast.show{{opacity:1;transform:none}}
@media(max-width:1000px){{.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}@media(max-width:560px){{.hero h1{{font-size:33px}}.kpis{{grid-template-columns:1fr}}input[type=search]{{min-width:100%}}.shell{{padding:0 14px 44px}}}}
</style></head><body><div class="shell">
<div class="nav"><div class="brand"><span class="logo">m</span>medloop · lead radar</div>
<div class="navlinks"><a href="#leads">Лиды</a><a href="#sources">Источники</a><a href="#downloads">Выгрузки</a><span class="navtag">снимок · {esc((last[0] or "")[:10]) if last else "—"}</span></div></div>

<div class="hero"><div><span class="hero-badge">Публичные сигналы · ручная квалификация</span><h1>Лиды клиник<br>в одном экране</h1><p>Вакансии, публичные кейсы и каталог. Отмечайте статус и заметки — сохраняются в этом браузере.</p></div></div>

<div class="kpis">
<div class="kpi accent"><div class="label">Всего сигналов</div><div class="value">{total}</div><div class="hint">в снимке</div></div>
<div class="kpi dark"><div class="label">Сильные ≥ 70</div><div class="value">{strong}</div><div class="hint">приоритет</div></div>
<div class="kpi"><div class="label">Явный спрос ≥ 90</div><div class="value">{hot}</div><div class="hint">горячие</div></div>
<div class="kpi"><div class="label">Новые</div><div class="value">{new}</div><div class="hint">ждут проверки</div></div>
<div class="kpi"><div class="label">Сделано</div><div class="value" id="doneCount">0</div><div class="hint">в этом браузере</div></div>
</div>

<div class="panel" id="leads"><div class="panel-head"><h2>Лиды</h2><span class="sub"><span id="visibleCount">{total}</span> из {total} · <span id="checkedInfo">{checked[0] or 0}</span> источников, успешно {checked[1] or 0}</span></div>
<div class="filters">
<input type="search" id="q" placeholder="Поиск: клиника, город, текст…">
<select id="fSource"><option value="">Все источники</option>{source_opts}</select>
<select id="fScore"><option value="0">Любой балл</option><option value="70">≥ 70</option><option value="78">≥ 78</option><option value="90">≥ 90</option></select>
<select id="fStatus"><option value="">Все статусы</option>{status_opts}</select>
<label class="chk"><input type="checkbox" id="hideDone"> скрыть сделанные</label>
<button class="btn ghost" id="reset" type="button">Сброс</button>
<button class="btn dark" id="export" type="button">Выгрузить статусы</button>
</div>
<div class="tablewrap"><table><thead><tr><th>Балл</th><th>Организация</th><th>Сигнал и источник</th><th>Статус / заметка</th></tr></thead><tbody>{"".join(cards)}</tbody></table></div></div>

<div class="panel" id="sources"><div class="panel-head"><h2>Отчёт по источникам</h2><span class="sub">последний запуск</span></div>
<div class="tablewrap"><table><thead><tr><th>Время</th><th>Источник</th><th>Статус</th><th>Причина</th><th>Новых</th></tr></thead><tbody>{src_rows}</tbody></table></div></div>

<div class="panel" id="downloads"><div class="panel-head"><h2>Выгрузки</h2><span class="sub">CSV снимка</span></div>
<div class="dls">{downloads_html}</div></div>

<footer>Статический снимок. Статусы и заметки хранятся только в этом браузере (localStorage).<br>Личные номера и закрытые заявки конкурентов не собираются. Проверяйте первоисточник.</footer>
<div class="toast" id="toast"></div>
</div>
<script>
const KEY='medloop_lead_state_v1';
let saved={{}};try{{saved=JSON.parse(localStorage.getItem(KEY)||'{{}}')||{{}};}}catch(e){{saved={{}};}}
const rows=[...document.querySelectorAll('tr.lead')];
const doneCount=document.getElementById('doneCount');
function toast(m){{const t=document.getElementById('toast');t.textContent=m;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2200);}}
function save(){{localStorage.setItem(KEY,JSON.stringify(saved));}}
function apply(){{for(const r of rows){{const id=r.dataset.id;const s=saved[id]||{{}};const sel=r.querySelector('select.status');const note=r.querySelector('input.note');if(s.status){{sel.value=s.status;r.dataset.status=s.status;}}if(s.note){{note.value=s.note;}}r.classList.toggle('done',r.dataset.status==='Закрыт');}}updateCounts();}}
function updateCounts(){{let done=0;for(const r of rows){{if(r.dataset.status==='Закрыт')done++;}}doneCount.textContent=done;}}
function filter(){{const q=document.getElementById('q').value.trim().toLowerCase();const src=document.getElementById('fSource').value;const min=parseInt(document.getElementById('fScore').value||'0',10);const st=document.getElementById('fStatus').value;const hide=document.getElementById('hideDone').checked;let shown=0;for(const r of rows){{const okQ=!q||r.textContent.toLowerCase().includes(q);const okS=!src||r.dataset.source===src;const okScore=parseInt(r.dataset.score,10)>=min;const okSt=!st||r.dataset.status===st;const okHide=!(hide&&r.dataset.status==='Закрыт');const show=okQ&&okS&&okScore&&okSt&&okHide;r.hidden=!show;if(show)shown++;}}document.getElementById('visibleCount').textContent=shown;}}
for(const r of rows){{const sel=r.querySelector('select.status');const note=r.querySelector('input.note');sel.addEventListener('change',()=>{{const id=r.dataset.id;saved[id]=saved[id]||{{}};saved[id].status=sel.value;r.dataset.status=sel.value;save();apply();filter();toast('Статус сохранён');}});note.addEventListener('input',()=>{{const id=r.dataset.id;saved[id]=saved[id]||{{}};saved[id].note=note.value;save();}});}}
for(const id of ['q','fSource','fScore','fStatus','hideDone'])document.getElementById(id).addEventListener('input',filter);
document.getElementById('reset').addEventListener('click',()=>{{document.getElementById('q').value='';document.getElementById('fSource').value='';document.getElementById('fScore').value='0';document.getElementById('fStatus').value='';document.getElementById('hideDone').checked=false;filter();}});
document.getElementById('export').addEventListener('click',()=>{{const lines=['id;company;status;note;score;source;url'];for(const r of rows){{const id=r.dataset.id;const s=saved[id]||{{}};const status=s.status||r.dataset.status;const note=(s.note||'').replace(/;/g,' ').replace(/\\n/g,' ');const company=(r.querySelector('.org')?.textContent||'').replace(/;/g,' ');const url=r.querySelector('a.title')?.href||'';lines.push([id,company,status,note,r.dataset.score,r.dataset.source,url].join(';'));}}const blob=new Blob(['\\ufeff'+lines.join('\\n')],{{type:'text/csv;charset=utf-8'}});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='lead_statuses.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);toast('Статусы выгружены');}});
apply();filter();
</script></body></html>'''
    (out / 'index.html').write_text(page, encoding='utf-8')
    return out / 'index.html'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data', type=Path, default=ROOT / 'data')
    p.add_argument('--out', type=Path, default=ROOT / 'docs')
    args = p.parse_args()
    path = build(args.data, args.out)
    print('Static snapshot:', path)
    print('Deploy: npx vercel deploy', args.out, '--prod')


if __name__ == '__main__':
    main()
