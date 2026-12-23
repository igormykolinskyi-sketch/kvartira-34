#!/usr/bin/env python3
"""Відправник push для «Квартира 34» без Cloud Functions.

Читає нові події з Firestore (kvartira34/{chat,shop,tasks}/items,
_updatedAt > watermark у kvartira34/pushState) і шле FCM HTTP v1
усім токенам з kvartira34/tokens/items, крім автора події
(_updatedBy). Watermark оновлюється після обробки — дублів немає.

Режими:
- звичайний: одна перевірка і вихід;
- PUSH_LOOP=1: постійний цикл — перевірка кожні ~10 секунд
  (PUSH_INTERVAL), робота до ~5,5 годин (PUSH_LOOP_SECONDS),
  потім чистий вихід; GitHub Actions cron перезапускає відправника,
  тож push приходить майже одразу, без затримки до 5 хвилин.

Потрібен секрет FIREBASE_SERVICE_ACCOUNT (JSON service account
проєкту kvartira-34 з ролями доступу до Firestore і FCM) у
GitHub Actions secrets. Без нього скрипт нічого не шле.
"""
import json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone

SA_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "")
LOOP = os.environ.get("PUSH_LOOP") == "1"
INTERVAL = float(os.environ.get("PUSH_INTERVAL", "10"))
LOOP_SECONDS = float(os.environ.get("PUSH_LOOP_SECONDS", str(5.5 * 3600)))
TOKEN_CACHE_SECONDS = 60
TOKEN_EMPTY_RETRY_SECONDS = 15
MAX_EVENT_AGE_MS = 24 * 3600 * 1000

creds = None
PROJECT = "kvartira-34"
FS = FCM = ""


def init_auth():
    global creds, PROJECT, FS, FCM
    if not SA_JSON:
        sys.exit("FIREBASE_SERVICE_ACCOUNT secret is not set")
    try:
        from google.oauth2 import service_account
        import google.auth.transport.requests  # noqa: F401
    except ImportError:
        sys.exit("google-auth is not installed (pip install google-auth requests)")
    sa = json.loads(SA_JSON)
    PROJECT = sa.get("project_id") or "kvartira-34"
    scopes = ["https://www.googleapis.com/auth/datastore",
              "https://www.googleapis.com/auth/firebase.messaging"]
    creds = service_account.Credentials.from_service_account_info(sa, scopes=scopes)
    FS = (f"https://firestore.googleapis.com/v1/projects/{PROJECT}"
          f"/databases/(default)/documents")
    FCM = f"https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send"
    refresh_token(force=True)


def refresh_token(force=False):
    """Оновити access token, якщо протух або ось-ось протухне."""
    import google.auth.transport.requests
    expiry = getattr(creds, "expiry", None)
    soon = expiry is not None and expiry <= datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5)
    if force or not creds.valid or soon:
        creds.refresh(google.auth.transport.requests.Request())
    return creds.token


def req(url, method="GET", body=None, retry=True):
    try:
        token = refresh_token()
    except Exception as e:  # мережа/авторизація — цикл не валимо
        print(f"token refresh failed: {e}", file=sys.stderr, flush=True)
        return None
    r = urllib.request.Request(url, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read()[:300]
        print(f"HTTP {e.code} {url}: {detail!r}", file=sys.stderr, flush=True)
        if e.code == 401 and retry:  # токен протух посеред циклу
            try:
                refresh_token(force=True)
            except Exception:
                return None
            return req(url, method, body, retry=False)
        return None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"network error {url}: {e}", file=sys.stderr, flush=True)
        return None


def fs_value(v):
    if not isinstance(v, dict):
        return v
    for k in ("stringValue", "integerValue", "doubleValue", "booleanValue"):
        if k in v:
            return int(v[k]) if k == "integerValue" else v[k]
    if "mapValue" in v:
        return {kk: fs_value(vv) for kk, vv in v["mapValue"].get("fields", {}).items()}
    if "arrayValue" in v:
        return [fs_value(x) for x in v["arrayValue"].get("values", [])]
    return None


def fs_fields(doc):
    return {k: fs_value(v) for k, v in (doc or {}).get("fields", {}).items()}


def list_docs(path):
    out, page = [], ""
    while True:
        url = f"{FS}/{path}?pageSize=300" + (f"&pageToken={page}" if page else "")
        data = req(url)
        if not data:
            return out
        out += data.get("documents", [])
        page = data.get("nextPageToken", "")
        if not page:
            return out


def query_new_docs(section, watermark):
    """Тільки нові документи секції (_updatedAt > watermark) — щоб
    цикл кожні 10 с не читав усю колекцію і не палив квоту Firestore."""
    body = {"structuredQuery": {
        "from": [{"collectionId": "items"}],
        "where": {"fieldFilter": {
            "field": {"fieldPath": "_updatedAt"},
            "op": "GREATER_THAN",
            "value": {"integerValue": str(watermark)}}},
        "orderBy": [{"field": {"fieldPath": "_updatedAt"}, "direction": "ASCENDING"}],
    }}
    data = req(f"{FS}/kvartira34/{section}:runQuery", "POST", body)
    if isinstance(data, list):
        return [row["document"] for row in data if row.get("document")]
    # fallback: повний список із фільтром на клієнті
    return [d for d in list_docs(f"kvartira34/{section}/items")
            if int(fs_fields(d).get("_updatedAt") or 0) > watermark]


def doc_id(doc):
    return doc.get("name", "").rsplit("/", 1)[-1]


SECTIONS = {
    "chat": ("Нове повідомлення", lambda f: f"{f.get('author') or 'Хтось'}: {f.get('text') or ''}"),
    "shop": ("Покупки", lambda f: f"Додано: {f.get('name') or f.get('title') or 'товар'}"),
    "tasks": ("Завдання", lambda f: f"Нове завдання: {f.get('title') or f.get('name') or ''}"),
}


def load_tokens():
    tokens = {}
    for doc in list_docs("kvartira34/tokens/items"):
        f = fs_fields(doc)
        if f.get("token"):
            tokens[doc_id(doc)] = f["token"]
    return tokens


def save_watermark(wm):
    req(f"{FS}/kvartira34/pushState?updateMask.fieldPaths=watermark",
        "PATCH", {"fields": {"watermark": {"integerValue": str(wm)}}})


def check_once(watermark, tokens):
    """Одна перевірка. Повертає новий watermark."""
    events = []
    for section, (title, body_fn) in SECTIONS.items():
        for doc in query_new_docs(section, watermark):
            f = fs_fields(doc)
            ts = f.get("_updatedAt")
            if ts is None or int(ts) <= watermark:
                continue
            events.append((int(ts), section, title, body_fn(f)[:180], f.get("_updatedBy")))
    events.sort()
    if not events:
        return watermark
    if not tokens:
        # Не просуваємо watermark: події дочекаються реєстрації токена.
        # Але дуже старі події не спамимо після довгої відсутності токенів.
        cutoff = int(time.time() * 1000) - MAX_EVENT_AGE_MS
        fresh = [e for e in events if e[0] > cutoff]
        if not fresh:
            new_wm = max(e[0] for e in events)
            save_watermark(new_wm)
            print(f"no tokens; dropped {len(events)} stale events, watermark -> {new_wm}", flush=True)
            return new_wm
        print(f"{len(fresh)} new events waiting for FCM tokens", flush=True)
        return min(e[0] for e in fresh) - 1
    print(f"{len(events)} new events since {watermark}", flush=True)
    sent = 0
    for ts, section, title, body, author in events:
        for uid, token in tokens.items():
            if uid == author:
                continue
            msg = {"message": {
                "token": token,
                "notification": {"title": title, "body": body},
                "data": {"title": title, "body": body, "section": section},
                "android": {"priority": "HIGH",
                            "notification": {"channel_id": "kvartira34_events_novib",
                                             "sound": "default",
                                             "default_vibrate_timings": False, "vibrate_timings": []}},
            }}
            if req(FCM, "POST", msg):
                sent += 1
    print(f"sent {sent} pushes", flush=True)
    new_wm = max([watermark] + [e[0] for e in events])
    if new_wm > watermark:
        save_watermark(new_wm)
        print(f"watermark -> {new_wm}", flush=True)
    return new_wm


def main():
    init_auth()
    state = req(f"{FS}/kvartira34/pushState")
    watermark = fs_fields(state).get("watermark") if state else None
    if watermark is None:
        # перший запуск: не спамимо старими подіями
        watermark = int(time.time() * 1000)
        save_watermark(watermark)
        print("watermark initialized; no pushes on first run", flush=True)
        if not LOOP:
            return
    watermark = int(watermark)
    tokens = load_tokens()
    if not tokens:
        print("no FCM tokens registered yet", flush=True)
    if not LOOP:
        check_once(watermark, tokens)
        return
    deadline = time.monotonic() + LOOP_SECONDS
    tokens_at = time.monotonic()
    print(f"loop mode: check every {INTERVAL:g}s for {LOOP_SECONDS / 3600:g}h", flush=True)
    while time.monotonic() < deadline:
        started = time.monotonic()
        try:
            cache_for = TOKEN_CACHE_SECONDS if tokens else TOKEN_EMPTY_RETRY_SECONDS
            if started - tokens_at >= cache_for:
                fresh = load_tokens()
                if fresh != tokens:
                    print(f"FCM tokens registered: {len(fresh)}", flush=True)
                tokens = fresh
                tokens_at = started
            watermark = check_once(watermark, tokens)
        except Exception as e:  # жодна помилка не валить цикл
            print(f"check failed: {e!r}", file=sys.stderr, flush=True)
        wait = INTERVAL - (time.monotonic() - started)
        if wait > 0:
            time.sleep(min(wait, max(0.0, deadline - time.monotonic())))
    print("loop finished cleanly; cron will restart the sender", flush=True)


if __name__ == "__main__":
    main()
