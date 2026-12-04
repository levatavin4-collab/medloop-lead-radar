import json, tempfile, time, unittest
from pathlib import Path
import intake, radar


def body(payload):
    return json.dumps(payload).encode('utf-8')


BASE = {'source': 'own-crm', 'external_id': 'A-1', 'company': 'Клиника «Альфа»',
        'contact_role': 'Администратор', 'corporate_phone': '+74951234567',
        'message': 'Просили перезвонить по поводу напоминаний', 'consent_ref': 'contract-42',
        'patient_name': 'Иван', 'personal_mobile': '+79991234567'}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.db = radar.db_open(Path(self.tmp.name) / 'db.sqlite3')
        self.secret = 'topsecret'; self.nonce = 'n-1'; self.ts = int(time.time()); self.raw = body(BASE)
        self.sig = intake.sign(self.secret, self.ts, self.nonce, self.raw)

    def tearDown(self): self.db.close(); self.tmp.cleanup()

    def test_sign_verify(self):
        self.assertTrue(intake.verify(self.secret, self.ts, self.nonce, self.raw, self.sig))
        self.assertTrue(intake.verify(self.secret, self.ts, self.nonce, self.raw, 'sha256=' + self.sig))
        self.assertFalse(intake.verify(self.secret, self.ts, self.nonce, self.raw + b'x', self.sig))

    def test_skew(self):
        old = int(time.time()) - 10000
        sig = intake.sign(self.secret, old, self.nonce, self.raw)
        self.assertFalse(intake.verify(self.secret, old, self.nonce, self.raw, sig))

    def test_created_and_updated(self):
        ok, code = intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, self.sig)
        self.assertTrue(ok); self.assertEqual(code, 'created')
        self.nonce = 'n-2'; self.ts = int(time.time()); self.sig = intake.sign(self.secret, self.ts, self.nonce, self.raw)
        ok, code = intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, self.sig)
        self.assertTrue(ok); self.assertEqual(code, 'updated')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM inbox_leads').fetchone()[0], 1)

    def test_replay(self):
        intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, self.sig)
        ok, code = intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, self.sig)
        self.assertFalse(ok); self.assertEqual(code, 'replayed')

    def test_bad_signature(self):
        ok, code = intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, 'deadbeef')
        self.assertFalse(ok); self.assertEqual(code, 'bad_signature')

    def test_minimization(self):
        intake.store(self.db, self.raw, self.secret, self.ts, self.nonce, self.sig)
        cols = [r[1] for r in self.db.execute('PRAGMA table_info(inbox_leads)')]
        self.assertNotIn('patient_name', cols); self.assertNotIn('personal_mobile', cols)
        row = self.db.execute('SELECT * FROM inbox_leads').fetchone()
        self.assertNotIn('79991234567', json.dumps(dict(row), ensure_ascii=False))

    def test_missing_fields(self):
        payload = {'source': 'own-crm', 'company': 'X'}
        raw = body(payload)
        ok, code = intake.store(self.db, raw)
        self.assertFalse(ok); self.assertEqual(code, 'missing_fields')

    def test_no_secret_path(self):
        ok, code = intake.store(self.db, body(BASE))
        self.assertTrue(ok); self.assertEqual(code, 'created')

    def test_bad_json(self):
        ok, code = intake.store(self.db, b'not-json')
        self.assertFalse(ok); self.assertEqual(code, 'bad_json')


if __name__ == '__main__':
    unittest.main()
