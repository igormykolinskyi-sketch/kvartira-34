#!/usr/bin/env python3
"""Відправник push для «Квартира 34» без Cloud Functions.

GitHub Actions кожні 5 хв: читає нові події з Firestore
(kvartira34/{chat,shop,tasks}/items, _updatedAt > watermark у
kvartira34/pushState) і шле FCM HTTP v1 усім токенам з
kvartira34/tokens/items, крім автора події (_updatedBy).
Watermark оновлюється після обробки — дублів немає.

Потрібен секрет FIREBASE_SERVICE_ACCOUNT (JSON service account
проєкту kvartira-34 з ролями доступу до Firestore і FCM) у
GitHub Actions secrets. Без нього скрипт нічого не шле.
"""
import json, os, sys, time, urllib.request, urllib.error

SA_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "")
if not SA_JSON:
    sys.exit("FIREBASE_SERVICE_ACCOUNT secret is not set")

try:
    from google.oauth2 import service_account
    import google.auth.transport.requests
except ImportError:
    sys.exit("google-auth is not installed (pip install google-auth)")

SA = json.loads(SA_JSON)
PROJECT = SA.get("project_id") or "kvartira-34"
SCOPES = ["https://www.googleapis.com/auth/datastore",
          "https://www.googleapis.com/auth/firebase.messaging"]
creds = service_account.Credentials.from_service_account_info(SA, scopes=SCOPES)
creds.refresh(google.auth.transport.requests.Request())
TOKEN = creds.token
FS = f"https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents"
FCM = f"https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send"


def req(url, method="GET", body=None):
    r = urllib.request.Request(url, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} {url}: {e.read()[:300]!r}", file=sys.stderr)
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


def doc_id(doc):
    return doc.get("name", "").rsplit("/", 1)[-1]


# --- watermark
state = req(f"{FS}/kvartira34/pushState")
watermark = fs_fields(state).get("watermark") if state else None
now_ms = int(time.time() * 1000)
if watermark is None:
    # перший запуск: не спамимо старими подіями
    req(f"{FS}/kvartira34/pushState?updateMask.fieldPaths=watermark",
        "PATCH", {"fields": {"watermark": {"integerValue": str(now_ms)}}})
    print("watermark initialized; no pushes on first run")
    sys.exit(0)
watermark = int(watermark)

# --- tokens: uid -> token
tokens = {}
for doc in list_docs("kvartira34/tokens/items"):
    f = fs_fields(doc)
    if f.get("token"):
        tokens[doc_id(doc)] = f["token"]
if not tokens:
    print("no FCM tokens registered yet")

# --- events
SECTIONS = {
    "chat": ("Нове повідомлення", lambda f: f"{f.get('author') or 'Хтось'}: {f.get('text') or ''}"),
    "shop": ("Покупки", lambda f: f"Додано: {f.get('name') or f.get('title') or 'товар'}"),
    "tasks": ("Завдання", lambda f: f"Нове завдання: {f.get('title') or f.get('name') or ''}"),
}
events = []
for section, (title, body_fn) in SECTIONS.items():
    for doc in list_docs(f"kvartira34/{section}/items"):
        f = fs_fields(doc)
        ts = f.get("_updatedAt")
        if ts is None or int(ts) <= watermark:
            continue
        events.append((int(ts), section, title, body_fn(f)[:180], f.get("_updatedBy")))
events.sort()
print(f"{len(events)} new events since {watermark}")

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
                        "notification": {"channel_id": "kvartira34_events",
                                         "sound": "default",
                                         "default_vibrate_timings": True}},
        }}
        if req(FCM, "POST", msg):
            sent += 1
print(f"sent {sent} pushes")

# --- advance watermark only after processing
new_wm = max([watermark] + [e[0] for e in events])
if new_wm > watermark:
    req(f"{FS}/kvartira34/pushState?updateMask.fieldPaths=watermark",
        "PATCH", {"fields": {"watermark": {"integerValue": str(new_wm)}}})
    print(f"watermark -> {new_wm}")
