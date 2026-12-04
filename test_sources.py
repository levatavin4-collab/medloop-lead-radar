import datetime as dt, tempfile, unittest
from pathlib import Path
import radar, sources

TODAY = dt.date.today().isoformat()
RSS = f'''<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Стоматология «Альфа» ищет сервис</title><link>https://example.org/post/1</link>
<description>Ищем напоминания пациентам</description><pubDate>{TODAY}</pubDate></item>
</channel></rss>'''.encode()
ATOM = f'''<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Клиника «Бета» ищем альтернативу Revvy</title><link href="https://example.org/post/2"/>
<summary>Ищем напоминания пациентам</summary><updated>{TODAY}T10:00:00Z</updated></entry></feed>'''.encode()


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.db = radar.db_open(Path(self.tmp.name) / 'db.sqlite3')

    def tearDown(self): self.db.close(); self.tmp.cleanup()

    def test_parse_rss(self):
        items = sources.parse_feed(RSS)
        self.assertEqual(len(items), 1); self.assertEqual(items[0]['url'], 'https://example.org/post/1'); self.assertTrue(items[0]['published'])

    def test_parse_atom(self):
        items = sources.parse_feed(ATOM)
        self.assertEqual(len(items), 1); self.assertEqual(items[0]['url'], 'https://example.org/post/2')

    def test_run_adds_and_dedups(self):
        cfg = {'rss_enabled': True, 'rss_feeds': [{'url': 'https://feed.example/rss', 'source': 'Test'}], 'rss_items_per_feed': 10, 'min_score': 55}
        new, ok, partial, errors, report = sources.run(self.db, cfg, radar.save, fetcher=lambda u: RSS)
        self.assertEqual(new, 1); self.assertEqual(ok, 1); self.assertEqual(next(r for r in report if r[0].startswith('RSS:'))[1], 'успешно')
        new2, *_ = sources.run(self.db, cfg, radar.save, fetcher=lambda u: RSS)
        self.assertEqual(new2, 0)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM leads').fetchone()[0], 1)

    def test_run_skipped(self):
        new, ok, partial, errors, report = sources.run(self.db, {'rss_enabled': False, 'rss_feeds': [], 'min_score': 55}, radar.save)
        self.assertEqual((new, ok), (0, 0)); self.assertEqual(next(r for r in report if r[0] == 'RSS')[1], 'пропущено')

    def test_run_failure_reported(self):
        def boom(url): raise RuntimeError('offline')
        cfg = {'rss_enabled': True, 'rss_feeds': [{'url': 'https://feed.example/rss', 'source': 'Broken'}], 'min_score': 55}
        new, ok, partial, errors, report = sources.run(self.db, cfg, radar.save, fetcher=boom)
        self.assertEqual(errors, 1); self.assertEqual(next(r for r in report if r[0].startswith('RSS:'))[1], 'частично')

    def test_insecure_url_skipped(self):
        cfg = {'rss_enabled': True, 'rss_feeds': [{'url': 'http://feed.example/rss'}], 'min_score': 55}
        new, ok, partial, errors, report = sources.run(self.db, cfg, radar.save)
        self.assertEqual(next(r for r in report if r[0].startswith('RSS:'))[1], 'пропущено')

    def test_youtube_rss(self):
        cfg = {'youtube_rss_enabled': True, 'youtube_rss_channels': ['UC2_3la1d1pZqYtvASVzSV6g'], 'youtube_rss_items': 5, 'min_score': 55}
        new, ok, partial, errors, report = sources.youtube_rss(cfg, radar.save, self.db, fetch=lambda u: ATOM.replace(b'example.org', b'youtube.example'))
        self.assertEqual(new, 1); self.assertEqual(ok, 1); self.assertEqual(report[0][1], 'успешно')

    def test_catalog(self):
        def req(url):
            if url.endswith('robots.txt'):
                return b'User-agent: *\nAllow: /'
            if url.endswith('sitemap.xml'):
                return b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://medihost.ru/clinics/stomatologiya_alfa_123</loc></url></urlset>'
            return '<html><head><title>Стоматология «Альфа» | Москва - Медихост</title><meta name="description" content="Медицинский центр"></head></html>'.encode()
        cfg = {'catalog_enabled': True, 'catalog_sitemaps': [{'sitemap': 'https://medihost.ru/sitemap.xml', 'source': 'Medihost', 'path_prefix': '/clinics/', 'per_run': 5}], 'min_score': 55}
        new, ok, partial, errors, report = sources.catalog(cfg, radar.save, self.db, fetch=req)
        self.assertEqual(new, 1); self.assertEqual(report[0][1], 'успешно')
        row = self.db.execute("SELECT score,company FROM leads WHERE source='CATALOG'").fetchone()
        self.assertEqual(row[0], 55); self.assertIn('Москва', row[1])


if __name__ == '__main__':
    unittest.main()
