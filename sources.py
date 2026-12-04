"""Free, opt-in public sources: RSS/Atom feeds and approved public pages.

No API key, no paid quota, no CAPTCHA/login bypass. Each feed is fetched with a
normal User-Agent, small retry/backoff and a hard item limit. Failures are
reported per source instead of being hidden or replaced with fake rows.
"""
import datetime as dt, html, re, time, urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.robotparser import RobotFileParser

from netutil import ssl_context
import extras

UA = 'MedLoopRadar/3.0 (+local free mode)'
ATOM = '{http://www.w3.org/2005/Atom}'


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml, */*'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
                return resp.read(2_000_000)
        except HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            time.sleep(min(30, 2 ** attempt))
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def _text(node):
    return re.sub(r'\s+', ' ', html.unescape(''.join(node.itertext()))).strip() if node is not None else ''


def parse_feed(body):
    """Return a list of dict(title,text,url,published) from RSS 2.0 or Atom."""
    rich = extras.feed_entries(body)
    if rich:
        return rich
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    items = []
    for item in root.iter():
        tag = item.tag.split('}')[-1].lower()
        if tag not in ('item', 'entry'):
            continue
        title = text = link = published = ''
        for child in item:
            ctag = child.tag.split('}')[-1].lower()
            if ctag == 'title':
                title = _text(child)
            elif ctag in ('description', 'summary', 'content', 'encoded'):
                text = text or _text(child)
            elif ctag == 'group':
                text = text or _text(child)
            elif ctag == 'link':
                link = child.get('href') or _text(child)
            elif ctag in ('pubdate', 'published', 'updated', 'date'):
                published = _text(child) or published
        items.append({'title': title, 'text': text, 'url': link if link.startswith(('http://', 'https://')) else '', 'published': published})
    return items


def _iso_date(value):
    if not value:
        return ''
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat()
    except ValueError:
        return value[:10]


def _hh_company(text):
    m = re.search(r'Вакансия компании:\s*([^<\n]{2,120})', text)
    return re.sub(r'\s+', ' ', m.group(1)).strip() if m else ''


def _hh_description(page):
    if isinstance(page, bytes):
        page = page.decode('utf-8', 'replace')
    try:
        from lxml import html as lh
        doc = lh.fromstring(page)
        nodes = doc.xpath('//div[@data-qa="vacancy-description"]')
        if nodes:
            return ' '.join(nodes[0].text_content().split())[:4000]
    except Exception:
        pass
    try:
        from bs4 import BeautifulSoup
        node = BeautifulSoup(page, 'html.parser').select_one('[data-qa="vacancy-description"]')
        if node:
            return ' '.join(node.get_text(' ').split())[:4000]
    except Exception:
        pass
    m = re.search(r'data-qa="vacancy-description"[^>]*>(.*?)</div>', page, re.S)
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', m.group(1)))[:4000] if m else ''


def hh_rss(cfg, save, db, fetch=None):
    """Free HH vacancy RSS (no API token). Returns (new, ok, partial, errors, report)."""
    from radar import candidate
    fetch = fetch or _get
    queries = cfg.get('hh_rss_queries') or []
    if not cfg.get('hh_rss_enabled', True) or not queries:
        return 0, 0, 0, 0, [('HH_RSS', 'пропущено', 'hh_rss_queries не настроены', 0)]
    new = ok = partial = errors = 0
    report = []
    per_query = int(cfg.get('hh_rss_items_per_query', 20))
    detail_left = int(cfg.get('hh_detail_per_run', 80))
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    for query in queries:
        url = 'https://hh.ru/search/vacancy/rss?' + urlencode({'text': query, 'area': 113, 'search_field': 'name'})
        found = 0
        try:
            items = parse_feed(fetch(url))[:per_query]
            for item in items:
                base = _hh_company(item['text'])
                region_m = re.search(r'Регион:\s*([^<\n]+)', item['text'])
                region = re.sub(r'\s+', ' ', region_m.group(1)).strip() if region_m else ''
                company = f'{base} ({region})' if base and region and region not in base else base
                detail = ''
                try:
                    cached = db.execute('SELECT text FROM hh_details WHERE url=?', (item['url'],)).fetchone()
                except Exception:
                    cached = None
                if cached is not None:
                    detail = cached['text'] or ''
                elif detail_left > 0 and re.search(r'администратор|оператор|регистратор|координатор|менеджер', item['title'], re.I):
                    try:
                        detail = _hh_description(fetch(item['url']))
                        db.execute('INSERT OR REPLACE INTO hh_details(url,text,fetched_at) VALUES(?,?,?)', (item['url'], detail, stamp))
                        db.commit()
                        detail_left -= 1
                        time.sleep(0.35)
                    except Exception:
                        detail = ''
                text = item['text'] + ' ' + base + ' ' + region + ' ' + detail
                c = candidate('HH_RSS', item['title'], text, item['url'], company=company,
                              published=_iso_date(item['published']), query=query)
                if c:
                    found += save(db, c, cfg['min_score'])
            new += found
            ok += 1
            report.append((f'HH_RSS:{query}', 'успешно', f'вакансий {len(items)}', found))
        except HTTPError as e:
            errors += 1
            report.append((f'HH_RSS:{query}', 'недоступно', f'HTTP {e.code}', 0))
        except Exception as e:
            errors += 1
            partial += 1
            report.append((f'HH_RSS:{query}', 'частично', type(e).__name__, found))
        time.sleep(0.6)
    return new, ok, partial, errors, report


def youtube_rss(cfg, save, db, fetch=None):
    """Free YouTube channel Atom feeds (no Data API key, video metadata only)."""
    from radar import candidate
    fetch = fetch or _get
    channels = cfg.get('youtube_rss_channels') or []
    if not cfg.get('youtube_rss_enabled', True) or not channels:
        return 0, 0, 0, 0, [('YOUTUBE_RSS', 'пропущено', 'нет youtube_rss_channels', 0)]
    new = ok = errors = 0
    report = []
    limit = int(cfg.get('youtube_rss_items', 15))
    for cid in channels:
        if not re.fullmatch(r'UC[\w-]{22}', str(cid)):
            report.append((f'YOUTUBE_RSS:{cid}', 'пропущено', 'неверный channel_id', 0))
            continue
        found = 0
        try:
            items = parse_feed(fetch(f'https://www.youtube.com/feeds/videos.xml?channel_id={cid}'))[:limit]
            for item in items:
                c = candidate('YOUTUBE_RSS', item['title'], item['text'], item['url'], published=_iso_date(item['published']))
                if c:
                    found += save(db, c, cfg['min_score'])
            new += found; ok += 1
            report.append((f'YOUTUBE_RSS:{cid}', 'успешно', f'видео {len(items)}', found))
        except Exception as e:
            errors += 1
            report.append((f'YOUTUBE_RSS:{cid}', 'недоступно', type(e).__name__, 0))
        time.sleep(0.5)
    return new, ok, 0, errors, report


def _sitemap_locs(body):
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    return [el.text.strip() for el in root.iter() if el.tag.split('}')[-1].lower() == 'loc' and el.text]


def _page_meta(page):
    rich = extras.html_meta(page)
    if rich and rich[0]:
        return rich
    title = re.search(r'<title[^>]*>(.*?)</title>', page, re.S | re.I)
    desc = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']', page, re.S | re.I)
    title = re.sub(r'\s+', ' ', html.unescape(title.group(1))).strip() if title else ''
    desc = re.sub(r'\s+', ' ', html.unescape(desc.group(1))).strip() if desc else ''
    return title, desc


def catalog(cfg, save, db, fetch=None):
    """Approved public catalog pages (robots-checked, rotating, catalog queue only)."""
    from radar import candidate
    fetch = fetch or _get
    specs = cfg.get('catalog_sitemaps') or []
    if not cfg.get('catalog_enabled', True) or not specs:
        return 0, 0, 0, 0, [('CATALOG', 'пропущено', 'catalog_sitemaps не настроены', 0)]
    new = ok = errors = 0
    report = []
    for spec in specs:
        sitemap = spec.get('sitemap')
        source = spec.get('source', 'CATALOG')
        prefix = spec.get('path_prefix', '/clinics/')
        per_run = int(spec.get('per_run', 40))
        try:
            host = urlsplit(sitemap).netloc
            robots = RobotFileParser()
            robots.parse(fetch(f'https://{host}/robots.txt').decode('utf-8', 'replace').splitlines())
            locs = _sitemap_locs(fetch(sitemap))
            urls = [u for u in locs if prefix in u and '?' not in u and re.search(r'_\d+/?$', u)]
            if not urls:
                report.append((f'CATALOG:{source}', 'пропущено', 'нет карточек в sitemap', 0))
                continue
            key = 'catalog_cursor:' + source
            row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
            start = int(row[0]) if row else 0
            batch = [urls[(start + i) % len(urls)] for i in range(min(per_run, len(urls)))]
            found = 0
            for page_url in batch:
                if not robots.can_fetch(UA, page_url):
                    continue
                try:
                    title, desc = _page_meta(fetch(page_url).decode('utf-8', 'replace'))
                    m = re.match(r'(.+?)\s*\|\s*(.+?)\s*-\s*Медихост', title)
                    raw = (m.group(1) if m else title).strip()
                    name = re.sub(r'\s+-\s+\d+\s+(?:врач\w*|отзыв\w*|запис\w*).*$', '', raw, flags=re.I).strip()
                    city = (m.group(2) if m else '').strip()
                    if not name:
                        continue
                    company = f'{name} ({city})' if city and city not in name else name
                    c = candidate('CATALOG', name, desc or title, page_url, company=company, query=source)
                    if c:
                        found += save(db, c, cfg['min_score'])
                except Exception:
                    errors += 1
                time.sleep(0.4)
            new += found
            ok += 1
            nxt = (start + len(batch)) % len(urls)
            db.execute('INSERT OR REPLACE INTO state VALUES(?,?)', (key, str(nxt))); db.commit()
            report.append((f'CATALOG:{source}', 'успешно' if not errors else 'частично', f'карточек {len(batch)} из {len(urls)}', found))
        except Exception as e:
            errors += 1
            report.append((f'CATALOG:{source}', 'недоступно', type(e).__name__, 0))
    return new, ok, 0, errors, report


def run(db, cfg, save, fetcher=None):
    """Run free sources; return (new, ok, partial, errors, report rows)."""
    from radar import candidate
    fetch = fetcher or _get
    h_new, h_ok, h_part, h_err, h_rows = hh_rss(cfg, save, db, fetch)
    y_new, y_ok, y_part, y_err, y_rows = youtube_rss(cfg, save, db, fetch)
    c_new, c_ok, c_part, c_err, c_rows = catalog(cfg, save, db, fetch)
    new, ok, partial, errors = h_new + y_new + c_new, h_ok + y_ok + c_ok, h_part + y_part + c_part, h_err + y_err + c_err
    report = list(h_rows) + list(y_rows) + list(c_rows)
    feeds = cfg.get('rss_feeds') or []
    if not cfg.get('rss_enabled', True):
        report.append(('RSS', 'пропущено', 'rss_enabled=false', 0))
        return new, ok, partial, errors, report
    if not feeds:
        report.append(('RSS', 'пропущено', 'нет настроенных rss_feeds', 0))
        return new, ok, partial, errors, report
    limit = int(cfg.get('rss_items_per_feed', 40))
    for feed in feeds:
        url = (feed or {}).get('url') if isinstance(feed, dict) else str(feed)
        if not url or not url.startswith('https://'):
            report.append((f'RSS:{url or "?"}', 'пропущено', 'нужен https URL', 0))
            continue
        source = feed.get('source') if isinstance(feed, dict) else 'RSS'
        company = feed.get('company', '') if isinstance(feed, dict) else ''
        found = 0
        try:
            items = parse_feed(fetch(url))[:limit]
            for item in items:
                c = candidate('RSS', item['title'], item['text'], item['url'], company=company,
                              published=_iso_date(item['published']), query=source or '')
                if c:
                    found += save(db, c, cfg['min_score'])
            new += found
            ok += 1
            report.append((f'RSS:{source}', 'успешно', f'элементов {len(items)}', found))
        except HTTPError as e:
            errors += 1
            report.append((f'RSS:{source}', 'недоступно', f'HTTP {e.code}', 0))
        except Exception as e:
            errors += 1
            report.append((f'RSS:{source}', 'частично', type(e).__name__, found))
            partial += 1
        time.sleep(0.5)
    return new, ok, partial, errors, report
