"""Shared TLS context so HTTPS works on clean macOS/Windows Python installs.

No hard dependency: uses certifi if available, then common OS CA bundles, and
falls back to Python defaults. This does not disable certificate verification.
"""
import os, ssl
from pathlib import Path

_CANDIDATES = ('/etc/ssl/cert.pem', '/etc/ssl/certs/ca-certificates.crt',
               '/etc/pki/tls/certs/ca-bundle.crt')


def ssl_context():
    paths = []
    env = os.getenv('SSL_CERT_FILE')
    if env:
        paths.append(env)
    try:
        import certifi
        paths.append(certifi.where())
    except Exception:
        pass
    paths.extend(_CANDIDATES)
    for path in paths:
        try:
            if path and Path(path).is_file():
                return ssl.create_default_context(cafile=path)
        except Exception:
            continue
    return ssl.create_default_context()
