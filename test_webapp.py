import json, os, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import intake, radar, webapp

TODAY = radar.dt.date.today().isoformat()


class WebAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name)
        db = radar.db_open(cls.data / 'radar.sqlite3')
        cls.lead = radar.candidate('WEB', 'Стоматология «Альфа» ищет сервис', 'Ищем напоминания пациентам', 'https://example.org/post/1', published=TODAY)
        radar.save(db, cls.lead, 55)
        radar.export(db, cls.data)
        intake.store(db, json.dumps({'source': 'own-crm', 'external_id': 'A-1', 'company': 'Клиника «Альфа»', 'message': 'Запрос'}).encode())
        db.close()
        cls.cfg = json.loads((radar.ROOT / 'config.json').read_text(encoding='utf-8-sig'))
        cls.handler = webapp.make_handler(cls.data, radar.ROOT / 'config.json', cls.cfg)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.env = patch.dict(os.environ, {'WEBAPP_TOKEN': '', 'INTAKE_WEBHOOK_SECRET': ''}, clear=False)
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.httpd.shutdown(); cls.httpd.server_close(); cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def call(self, path, data=None, headers=None, method=None):
        req = Request(f'http://127.0.0.1:{self.port}{path}', data=data, headers=headers or {}, method=method)
        try:
            with urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except HTTPError as e:
            return e.code, e.read()

    def test_health(self):
        status, body = self.call('/health')
        self.assertEqual(status, 200); self.assertTrue(json.loads(body)['ok'])

    def test_dashboard(self):
        status, body = self.call('/')
        self.assertEqual(status, 200); self.assertIn('Lead Radar', body.decode()); self.assertIn('Альфа', body.decode())

    def test_leads_api(self):
        status, body = self.call('/api/leads?min_score=55')
        self.assertEqual(status, 200); self.assertGreaterEqual(len(json.loads(body)['items']), 1)

    def test_stats(self):
        status, body = self.call('/api/stats')
        data = json.loads(body); self.assertEqual(status, 200); self.assertGreaterEqual(data['inbox'], 1)

    def test_status_update(self):
        db = radar.db_open(self.data / 'radar.sqlite3'); lead_id = db.execute('SELECT id FROM leads').fetchone()[0]; db.close()
        payload = json.dumps({'id': lead_id, 'status': 'В работе'}).encode()
        status, _ = self.call('/api/status', payload, {'Content-Type': 'application/json'})
        self.assertEqual(status, 200)
        db = radar.db_open(self.data / 'radar.sqlite3')
        self.assertEqual(db.execute('SELECT status FROM leads WHERE id=?', (lead_id,)).fetchone()[0], 'В работе'); db.close()

    def test_status_requires_token(self):
        with patch.dict(os.environ, {'WEBAPP_TOKEN': 'secret'}, clear=False):
            db = radar.db_open(self.data / 'radar.sqlite3'); lead_id = db.execute('SELECT id FROM leads').fetchone()[0]; db.close()
            payload = json.dumps({'id': lead_id, 'status': 'Проверен'}).encode()
            status, _ = self.call('/api/status', payload, {'Content-Type': 'application/json'})
            self.assertEqual(status, 401)
            status, _ = self.call('/api/status', payload, {'Content-Type': 'application/json', 'X-Radar-Token': 'secret'})
            self.assertEqual(status, 200)

    def test_download(self):
        status, body = self.call('/download/leads.csv')
        self.assertEqual(status, 200); self.assertIn('Балл', body.decode('utf-8-sig'))
        self.assertEqual(self.call('/download/../radar.py')[0], 404)

    def test_webhook_replay(self):
        secret = 'hooksecret'; body = json.dumps({'source': 'partner', 'external_id': 'P-9', 'company': 'Клиника «Гамма»', 'message': 'Нужна запись'}).encode()
        ts = int(time.time()); nonce = 'nonce-1'; sig = intake.sign(secret, ts, nonce, body)
        headers = {'Content-Type': 'application/json', 'X-MedLoop-Timestamp': str(ts), 'X-MedLoop-Nonce': nonce, 'X-MedLoop-Signature': 'sha256=' + sig}
        with patch.dict(os.environ, {'INTAKE_WEBHOOK_SECRET': secret}, clear=False):
            status, resp = self.call('/webhook/lead', body, headers)
            self.assertEqual(status, 201); self.assertEqual(json.loads(resp)['result'], 'created')
            status, resp = self.call('/webhook/lead', body, headers)
            self.assertEqual(status, 401); self.assertEqual(json.loads(resp)['result'], 'replayed')

    def test_webhook_disabled(self):
        with patch.dict(os.environ, {'INTAKE_WEBHOOK_SECRET': ''}, clear=False):
            status, _ = self.call('/webhook/lead', b'{}', {'Content-Type': 'application/json'})
            self.assertEqual(status, 503)


if __name__ == '__main__':
    unittest.main()
