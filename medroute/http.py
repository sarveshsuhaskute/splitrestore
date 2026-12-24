"""Minimal JSON-over-HTTP client (standard library only, so the Lambda package stays tiny)."""
import http.client
import json
import threading
from urllib.parse import urlsplit

_local = threading.local()


def call(method, url, body=None, timeout=30):
    u = urlsplit(url)
    pool = _local.__dict__.setdefault("pool", {})
    data = json.dumps(body) if body is not None else None
    for attempt in (1, 2):
        conn = pool.get(u.netloc) or http.client.HTTPConnection(u.netloc, timeout=timeout)
        try:
            conn.request(method, u.path + (f"?{u.query}" if u.query else ""), data, {"Content-Type": "application/json"})
            r = conn.getresponse()
            raw = r.read()
            pool[u.netloc] = conn
            break
        except (http.client.HTTPException, OSError):
            # A kept-alive connection may have been closed by the server: retry once on a new one.
            conn.close()
            reused = pool.pop(u.netloc, None) is not None
            if attempt == 2 or not reused:
                raise
    if r.status >= 400:
        raise RuntimeError(f"{method} {url} -> {r.status}: {raw[:300].decode(errors='replace')}")
    return json.loads(raw) if raw else None
