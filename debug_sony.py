"""
Standalone Sony auth diagnostic.
Run from the project root: python debug_sony.py <ip>

Prints the exact request headers sent for each auth method and the raw
camera response so you can compare against Insomnia.
"""

import sys
import requests
import requests.auth
import hashlib

ip = sys.argv[1] if len(sys.argv) > 1 else "Cat.camera.ukfly02.nepgroup.io"

# ── load credentials from DB ──────────────────────────────────────────────────
from sqlmodel import Session, select
from app.db import engine
from app.db_models import Camera

with Session(engine) as s:
    cam = s.exec(select(Camera).where(Camera.ip == ip)).first()
    if not cam:
        all_cams = s.exec(select(Camera)).all()
        cam = next((c for c in all_cams if c.ip.lower() == ip.lower()), None)
        if cam:
            ip = cam.ip

if not cam:
    print(f"Camera {ip!r} not found in DB")
    sys.exit(1)

user = cam.username or ""
pwd  = cam.password or ""
print(f"DB credentials: username={user!r} password={pwd!r}")
print(f"ip from DB: {ip!r}  (lowercase: {ip.lower()!r})\n")

url_orig  = f"http://{ip}/command/inquiry.cgi?inq=system"
url_lower = f"http://{ip.lower()}/command/inquiry.cgi?inq=system"

SEPARATOR = "─" * 72


def show_request(prep: requests.PreparedRequest) -> None:
    print(f"  {prep.method} {prep.url}")
    for k, v in prep.headers.items():
        print(f"  {k}: {v}")


def show_response(r: requests.Response) -> None:
    print(f"  ← HTTP {r.status_code}")
    for k, v in r.headers.items():
        print(f"  {k}: {v}")
    if r.text.strip():
        print(f"  Body: {r.text[:400]!r}")


def bare_get(label: str, url: str, extra_headers: dict = None, auth=None) -> None:
    print()
    print(SEPARATOR)
    print(label)
    print(SEPARATOR)
    s = requests.Session()
    # Strip requests defaults — send only what we explicitly add
    s.headers.clear()
    s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    s.headers["Accept"] = "*/*"
    s.headers["Connection"] = "keep-alive"
    if extra_headers:
        s.headers.update(extra_headers)
    if auth:
        s.auth = auth
    try:
        r = s.get(url, timeout=4)
        prep = r.request
        print("Request sent:")
        show_request(prep)
        print("Response:")
        show_response(r)
    except Exception as e:
        print(f"  ERROR: {type(e).__name__}: {e}")
    finally:
        s.close()


# ── TEST 1: no Referer, no auth ───────────────────────────────────────────────
bare_get("TEST 1 — No Referer, no auth", url_lower)

# ── TEST 2: with Referer (lowercase), no auth ─────────────────────────────────
bare_get("TEST 2 — Referer (lowercase hostname), no auth", url_lower,
         extra_headers={"Referer": f"http://{ip.lower()}/"})

# ── TEST 3: with Referer (original case from DB), no auth ────────────────────
bare_get("TEST 3 — Referer (DB hostname as-is), no auth", url_lower,
         extra_headers={"Referer": f"http://{ip}/"})

# ── TEST 4: no Referer, HTTPDigestAuth ────────────────────────────────────────
if user:
    bare_get("TEST 4 — No Referer, HTTPDigestAuth", url_lower,
             auth=requests.auth.HTTPDigestAuth(user, pwd))

# ── TEST 5: Referer (lowercase), HTTPDigestAuth ───────────────────────────────
if user:
    bare_get("TEST 5 — Referer (lowercase), HTTPDigestAuth", url_lower,
             extra_headers={"Referer": f"http://{ip.lower()}/"},
             auth=requests.auth.HTTPDigestAuth(user, pwd))

# ── TEST 6: Referer (DB case), HTTPDigestAuth ─────────────────────────────────
if user:
    bare_get("TEST 6 — Referer (DB hostname), HTTPDigestAuth", url_lower,
             extra_headers={"Referer": f"http://{ip}/"},
             auth=requests.auth.HTTPDigestAuth(user, pwd))

# ── TEST 7: preemptive Digest, no Referer ─────────────────────────────────────
if user:
    def _md5(x): return hashlib.md5(x.encode()).hexdigest()
    uri  = "/command/inquiry.cgi?inq=system"
    ha1  = _md5(f"{user}:Sony:{pwd}")
    ha2  = _md5(f"GET:{uri}")
    resp = _md5(f"{ha1}:0000000000000000:00000001:abcdef123456:auth:{ha2}")
    auth_hdr = (
        f'Digest username="{user}", realm="Sony", nonce="0000000000000000", '
        f'uri="{uri}", response="{resp}", qop=auth, nc=00000001, cnonce="abcdef123456"'
    )
    print()
    print(SEPARATOR)
    print('TEST 7 — Preemptive Digest (realm="Sony"), no Referer')
    print(SEPARATOR)
    print(f"  HA1 = MD5({user!r}:Sony:{pwd!r}) = {ha1}")
    s7 = requests.Session()
    s7.headers.clear()
    s7.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    s7.headers["Accept"] = "*/*"
    s7.headers["Authorization"] = auth_hdr
    try:
        r7 = s7.get(url_lower, timeout=4)
        print("Request sent:")
        show_request(r7.request)
        print("Response:")
        show_response(r7)
    except Exception as e:
        print(f"  ERROR: {type(e).__name__}: {e}")
    finally:
        s7.close()

print()
print(SEPARATOR)
print("Done.")
