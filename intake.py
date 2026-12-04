"""Authorized inbound-lead intake for own/partner accounts only.

This module deliberately does NOT fetch or parse competitors' closed requests.
It accepts leads that an authorized system (your own CRM/MIS/partner) pushes to
a signed webhook. Requests must carry a timestamp and a unique nonce; replayed
requests are rejected. Only a minimal whitelist of fields is stored.
"""
import datetime as dt, hashlib, hmac, json, sqlite3

MAX_SKEW_SECONDS = 300
NONCE_TTL_SECONDS = 24 * 3600
ALLOWED_FIELDS = ('source', 'external_id', 'company', 'contact_role',
                  'corporate_phone', 'corporate_email', 'city', 'message',
                  'consent_ref')
REQUIRED_FIELDS = ('source', 'external_id', 'company')
STATUSES = ('Новый', 'Проверен', 'В работе', 'Не подходит', 'Закрыт')


def _now():
    return int(dt.datetime.now(dt.timezone.utc).timestamp())


def sign(secret, timestamp, nonce, body):
    """Return hex HMAC-SHA256 over ``timestamp.nonce.body`` (bytes body)."""
    if isinstance(body, str):
        body = body.encode('utf-8')
    msg = str(timestamp).encode() + b'.' + str(nonce).encode() + b'.' + body
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def verify(secret, timestamp, nonce, body, signature):
    if not secret or not timestamp or not nonce or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs(_now() - ts) > MAX_SKEW_SECONDS:
        return False
    expected = sign(secret, timestamp, nonce, body)
    got = str(signature).strip()
    if got.startswith('sha256='):
        got = got[7:]
    return hmac.compare_digest(expected, got)


def _prune(db):
    cutoff = _now() - NONCE_TTL_SECONDS
    db.execute('DELETE FROM replay_nonces WHERE ts < ?', (cutoff,))
    db.commit()


def _clean(value, limit):
    text = ' '.join(str(value or '').split())
    return text[:limit]


def store(db, payload, secret=None, timestamp=None, nonce=None, signature=None):
    """Validate and persist one authorized inbound lead.

    Returns ``(ok, code)`` where code is a short machine-readable reason.
    """
    if secret is not None:
        if not verify(secret, timestamp, nonce, payload if isinstance(payload, (bytes, str)) else json.dumps(payload), signature):
            return False, 'bad_signature'
        nonce = _clean(nonce, 128)
        _prune(db)
        try:
            db.execute('INSERT INTO replay_nonces(nonce, ts, seen_at) VALUES(?,?,?)',
                       (nonce, _now(), dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')))
            db.commit()
        except sqlite3.IntegrityError:
            return False, 'replayed'

    try:
        data = json.loads(payload) if isinstance(payload, (bytes, str)) else dict(payload)
    except (TypeError, ValueError):
        return False, 'bad_json'
    if not isinstance(data, dict):
        return False, 'bad_json'
    if any(not _clean(data.get(k), 500) for k in REQUIRED_FIELDS):
        return False, 'missing_fields'

    row = {k: _clean(data.get(k), 4000) for k in ALLOWED_FIELDS}
    identity = f"{row['source']}|{row['external_id']}"
    lead_id = hashlib.sha256(identity.encode()).hexdigest()[:32]
    row['contact_role'] = row['contact_role'][:120]
    row['corporate_phone'] = row['corporate_phone'][:40]
    row['corporate_email'] = row['corporate_email'][:160]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    existing = db.execute('SELECT id FROM inbox_leads WHERE id=?', (lead_id,)).fetchone()
    if existing:
        keys = list(ALLOWED_FIELDS)
        db.execute('UPDATE inbox_leads SET ' + ','.join(k + '=?' for k in keys) + ',last_seen=? WHERE id=?',
                   tuple(row[k] for k in keys) + (now, lead_id))
        db.commit()
        return True, 'updated'
    db.execute('INSERT INTO inbox_leads(id,' + ','.join(ALLOWED_FIELDS) + ',received_at,last_seen,status) VALUES(' +
               ','.join('?' for _ in range(len(ALLOWED_FIELDS) + 4)) + ')',
               (lead_id,) + tuple(row[k] for k in ALLOWED_FIELDS) + (now, now, 'Новый'))
    db.commit()
    return True, 'created'
