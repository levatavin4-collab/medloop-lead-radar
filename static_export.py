#!/usr/bin/env python3
"""Build a read-only static dashboard for Vercel/GitHub Pages.

Writes index.html + CSV snapshots into an output folder. No server, no API,
no secrets. Run locally after scanning:

    python3 static_export.py --data data --out vercel_static

Then deploy the folder:

    npx vercel deploy vercel_static --prod
"""
import argparse, csv, html, shutil
from pathlib import Path

import radar
import webapp

ROOT = Path(__file__).resolve().parent
STATUSES = webapp.STATUSES


def esc(value):
    return html.escape(str(value or ''), quote=True)


def score_class(value):
    return 'hot' if value >= 90 else ('warm' if value >= 65 else 'cat')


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
    db.close()

    cards = []
    for r in rows:
        company = esc(r['company'] or 'Организация не определена')
        contact = f'<a class="mini" href="{esc(r["contact_search"])}" target="_blank" rel="noopener">Найти официальный контакт</a>' if r['contact_search'] else ''
        cards.append(
            f'<tr><td><span class="score {score_class(r["score"])}">{r["score"]}</span></td>'
            f'<td><span class="org">{company}</span><div class="meta"><span class="chip">{esc(r["source"])}</span><span>{esc(r["published"] or "дата неизвестна")}</span></div>{contact}</td>'
            f'<td><div class="reason">{esc(r["reason"])}</div><div class="meta">{esc(r["services"]) or "—"}{(" · " + esc(r["topics"])) if r["topics"] else ""}</div>'
            f'<a class="title" href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a><p class="snippet">{esc(r["text"][:320])}</p></td>'
            f'<td><span class="pill muted">{esc(r["status"])}</span></td></tr>')
    if not cards:
        cards.append('<tr><td colspan="4" class="empty">Нет данных. Сначала выполните python3 radar.py once.</td></tr>')

    src_rows = ''.join(
        f'<tr><td class="meta">{esc((s["started"] or "")[11:19])}</td><td class="src">{esc(s["source"])}</td><td>{esc(s["status"])}</td><td>{esc(s["reason"])}</td><td class="num">{s["found"]}</td></tr>'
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

    page = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MedLoop Lead Radar — snapshot</title><link rel="icon" href="data:,"><style>
:root{{--bg:#eef3f4;--card:#fff;--ink:#122a33;--muted:#5b7480;--line:#dce7e9;--accent:#0f766e}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(1200px 600px at 10% -10%,#d9f0ee 0,transparent 55%),var(--bg);color:var(--ink);font:15px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}}
a{{color:var(--accent);text-decoration:none}}a:hover{{text-decoration:underline}}.shell{{max-width:1320px;margin:0 auto;padding:26px 22px 60px}}
.top{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:18px}}.brand h1{{font-size:27px;letter-spacing:-.4px;margin:0 0 4px}}.brand p{{margin:0;color:var(--muted);font-size:14px}}
.live{{display:inline-flex;gap:7px;align-items:center;background:#fff;border:1px solid var(--line);padding:8px 12px;border-radius:999px;color:var(--muted);font-size:13px}}.dot{{width:8px;height:8px;border-radius:50%;background:#16a34a}}
.kpis{{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:18px}}.kpi{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px}}.kpi .label{{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}}.kpi .value{{font-size:30px;font-weight:750;margin-top:4px}}.kpi.accent{{background:linear-gradient(160deg,#0f766e,#0b5f59);color:#fff}}.kpi.accent .label,.kpi.accent .hint{{color:#bff0eb}}.kpi.accent .value{{color:#fff}}.kpi .hint{{font-size:12px;color:var(--muted);margin-top:2px}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:16px;margin-bottom:20px;overflow:hidden}}.panel-head{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:16px 18px;border-bottom:1px solid var(--line);flex-wrap:wrap}}.panel-head h2{{font-size:17px;margin:0}}.sub{{color:var(--muted);font-size:13px}}
.tablewrap{{overflow:auto}}table{{width:100%;border-collapse:collapse;min-width:860px}}th{{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);text-align:left;background:#f8fbfb;padding:11px 16px;border-bottom:1px solid var(--line);white-space:nowrap}}td{{padding:14px 16px;border-bottom:1px solid #edf3f4;vertical-align:top}}tr:last-child td{{border-bottom:0}}tbody tr:hover{{background:#fafdfd}}
.score{{display:inline-flex;min-width:40px;height:40px;align-items:center;justify-content:center;border-radius:12px;font-weight:800;font-size:17px}}.score.hot{{background:#fee2e2;color:#b91c1c}}.score.warm{{background:#fef3c7;color:#92400e}}.score.cat{{background:#e2e8f0;color:#475569}}
.org{{font-weight:700}}.meta{{display:flex;gap:7px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:5px}}.chip{{display:inline-flex;padding:2px 8px;border-radius:999px;background:#e8f4f3;color:#0b5f59;font-size:11px;font-weight:700}}
.pill{{display:inline-flex;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:700}}.pill.muted{{background:#eef2f4;color:#64748b}}.reason{{font-weight:700}}.title{{font-weight:600}}.snippet{{color:var(--muted);font-size:13px;margin:6px 0 0;max-width:620px}}.mini{{font-size:12px;display:inline-block;margin-top:6px}}
.empty{{text-align:center;color:var(--muted);padding:30px}}.src{{font-weight:600;white-space:nowrap}}.num{{font-weight:700}}.dls{{display:flex;gap:8px;flex-wrap:wrap;padding:14px 18px}}.dl{{padding:7px 11px;border:1px solid var(--line);border-radius:999px;background:#f8fbfb;font-size:12px;font-weight:600;color:#0b5f59}}
footer{{color:var(--muted);font-size:12px;text-align:center;margin-top:26px;line-height:1.7}}
@media(max-width:960px){{.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}@media(max-width:560px){{.kpis{{grid-template-columns:1fr}}}}
</style></head><body><div class="shell">
<div class="top"><div class="brand"><h1>MedLoop · Lead Radar</h1><p>Публичные сигналы спроса · статический снимок</p></div>
<span class="live"><span class="dot"></span>снимок · {esc((last[0] or "")[:16].replace("T", " ")) if last else "—"}</span></div>
<div class="kpis"><div class="kpi accent"><div class="label">Всего сигналов</div><div class="value">{total}</div><div class="hint">в снимке</div></div>
<div class="kpi"><div class="label">≥ 90</div><div class="value">{hot}</div><div class="hint">явный спрос</div></div>
<div class="kpi"><div class="label">≥ 70</div><div class="value">{strong}</div><div class="hint">сильные сигналы</div></div>
<div class="kpi"><div class="label">Новые</div><div class="value">{new}</div><div class="hint">ждут проверки</div></div>
<div class="kpi"><div class="label">Источников</div><div class="value">{checked[0] or 0}</div><div class="hint">успешно {checked[1] or 0}</div></div></div>
<div class="panel"><div class="panel-head"><h2>Сигналы</h2><span class="sub">read-only · обновляется локальным сканером</span></div>
<div class="tablewrap"><table><thead><tr><th>Балл</th><th>Организация</th><th>Сигнал и источник</th><th>Статус</th></tr></thead><tbody>{"".join(cards)}</tbody></table></div></div>
<div class="panel"><div class="panel-head"><h2>Отчёт по источникам</h2><span class="sub">последний запуск</span></div>
<div class="tablewrap"><table><thead><tr><th>Время</th><th>Источник</th><th>Статус</th><th>Причина</th><th>Новых</th></tr></thead><tbody>{src_rows}</tbody></table></div>
<div class="dls">{downloads_html}</div></div>
<footer>Снимок базы. Личные номера и закрытые заявки конкурентов не собираются.<br>Баллы эвристические; проверяйте первоисточник.</footer>
</div></body></html>'''
    (out / 'index.html').write_text(page, encoding='utf-8')
    return out / 'index.html'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data', type=Path, default=ROOT / 'data')
    p.add_argument('--out', type=Path, default=ROOT / 'vercel_static')
    args = p.parse_args()
    path = build(args.data, args.out)
    print('Static snapshot:', path)
    print('Deploy: npx vercel deploy', args.out, '--prod')


if __name__ == '__main__':
    main()
