"""식단 기록 연결 시험 미니앱 백엔드. 가상 데이터 전용.

config.json에 적힌 서버 한 곳과만 통신한다. 연결 토큰은 DATA_DIR에 사용자별로 저장하며
화면, 응답, 로그에 내보내지 않는다.
"""
import hashlib
import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Flask, g, jsonify, request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(HERE), ".diet-test-data")
KST = timezone(timedelta(hours=9))
VERSION = "0.1.0"
os.umask(0o077)
app = Flask(__name__, root_path=HERE)


class Stop(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def server():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        url = str(json.load(f).get("server", "")).rstrip("/")
    if os.environ.get("DIET_TEST_LOCAL") == "1" and url.startswith("http://127.0.0.1:"):
        return url
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co/functions/v1/health-test/v1", url):
        raise Stop(500, "config_missing", "config.json의 프로젝트ref를 실제 값으로 바꿔 주세요.")
    return url


def db():
    if "db" not in g:
        os.makedirs(DATA_DIR, exist_ok=True)
        g.db = sqlite3.connect(os.path.join(DATA_DIR, "diet_test.db"), timeout=5)
        g.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    return g.db


@app.teardown_appcontext
def close_db(_e):
    c = g.pop("db", None)
    if c is not None:
        c.close()


def key(k):
    uid = request.headers.get("X-User", "").strip()
    if not uid:
        raise Stop(401, "no_pickle_user", "피클 사용자 정보를 받지 못했어요.")
    return hashlib.sha256(uid.encode()).hexdigest()[:32] + ":" + k


def get(k):
    row = db().execute("SELECT v FROM kv WHERE k = ?", (key(k),)).fetchone()
    return json.loads(row[0]) if row else None


def put(k, v):
    db().execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", (key(k), json.dumps(v, ensure_ascii=False)))
    db().commit()


def drop(k):
    db().execute("DELETE FROM kv WHERE k = ?", (key(k),))
    db().commit()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # 토큰이 다른 주소로 넘어가지 않게 한다
        return None


def call(method, path, data=None, headers=None, token=None):
    """우리 서버 호출. (HTTP 코드, JSON). 연결 실패는 (0, {})."""
    h = {"Content-Type": "application/json", "User-Agent": "pickle-diet-test/" + VERSION, **(headers or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(server() + path, method=method, headers=h,
                                 data=None if data is None else json.dumps(data).encode())
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=8) as r:
            status, raw = r.status, r.read(150000)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(150000)
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, {}
    try:
        out = json.loads(raw)
    except ValueError:
        out = {}
    return status, out if isinstance(out, dict) else {}


def authed(method, path, data=None, headers=None):
    t = get("token")
    if not t:
        raise Stop(409, "not_connected", "먼저 연결 코드를 입력해 주세요.")
    status, out = call(method, path, data, headers, t["token"])
    if status == 0:
        raise Stop(502, "server_unreachable", "서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.")
    if status == 401:
        drop("token")
        raise Stop(409, "not_connected", "연결이 끝났어요. 새 연결 코드가 필요해요.")
    return status, out


def body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


@app.before_request
def json_only():
    if request.method == "POST" and not (request.content_type or "").startswith("application/json"):
        raise Stop(415, "json_only", "JSON으로 보내 주세요.")


@app.errorhandler(Stop)
def on_stop(e):
    return jsonify(ok=False, code=e.code, message=e.message), e.status


@app.errorhandler(Exception)
def on_error(e):
    status = getattr(e, "code", 500)
    status = status if isinstance(status, int) else 500
    return jsonify(ok=False, code="miniapp_error", message="미니앱 오류: " + type(e).__name__), status


@app.get("/api/load")
def load():
    server()
    t = get("token")
    return jsonify(ok=True, version=VERSION, connected=bool(t), person=t["person"] if t else None,
                   expires_at=t["expires_at"] if t else None, connected_at=t["at"] if t else None,
                   data_dir_set=bool(os.environ.get("DATA_DIR")))


@app.post("/api/connect")
def connect():
    code = re.sub(r"\s", "", str(body().get("code", "")))
    if not re.fullmatch(r"\d{6}", code):
        raise Stop(422, "invalid_code", "연결 코드 6자리를 입력해 주세요.")
    status, out = call("POST", "/pair", {"code": code})
    if status == 0:
        raise Stop(502, "server_unreachable", "서버에 연결하지 못했어요.")
    if status != 201 or not out.get("token"):
        raise Stop(status if status >= 400 else 502, out.get("code", "pair_failed"), out.get("message", "연결하지 못했어요."))
    put("token", {"token": out["token"], "person": out["person"], "expires_at": out["expires_at"],
                  "at": datetime.now(KST).isoformat(timespec="seconds")})
    return jsonify(ok=True, person=out["person"])


@app.post("/api/disconnect")
def disconnect():
    t = get("token")
    if t:
        status, _ = call("POST", "/unpair", token=t["token"])
        if status not in (200, 401):
            raise Stop(502, "server_unreachable", "서버의 연결을 끊지 못했어요. 다시 시도해 주세요.")
        drop("token")
    return jsonify(ok=True)


@app.get("/api/brief")
def brief():
    status, out = authed("GET", "/brief")
    return jsonify(ok=status == 200, **{k: out.get(k) for k in ("text", "local_date", "as_of")}), 200 if status == 200 else 502


@app.post("/api/record")
def record():
    b = body()
    path = {"meal": "/meals", "supplement": "/supplement-logs"}.get(b.get("kind"))
    data = b.get("data")
    if not path or not isinstance(data, dict):
        raise Stop(422, "invalid_input", "kind는 meal 또는 supplement, data는 객체여야 합니다.")
    ext = data.get("external_id")
    if not isinstance(ext, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", ext):
        raise Stop(422, "invalid_input", "data.external_id는 영문, 숫자, . _ - 로 80자 이내여야 합니다.")
    status, out = authed("POST", path, data, {"Idempotency-Key": ext})
    return jsonify(ok=status in (200, 201), http=status, result=out), status


@app.post("/api/test")
def test():
    """화면의 시험 버튼. 한 단계씩 부른다(미니앱 요청 제한 시간 때문)."""
    step, now = body().get("step"), datetime.now(KST)
    if step == 1:
        mark = now.strftime("%Y%m%d-%H%M%S")
        dose = {"external_id": "mini-" + mark, "local_date": now.date().isoformat(), "occurred_at": None,
                "product_id": "demo-drink", "slot": "mini-" + mark, "quantity": 3, "unit": "병", "status": "taken"}
        status, out = authed("POST", "/supplement-logs", dose, {"Idempotency-Key": dose["external_id"]})
        good = status == 201 and out.get("version") == 1
        if good:
            put("test", {"dose": dose, "id": out["id"]})
        return jsonify(ok=good, http=status)
    t = get("test")
    if not t:
        raise Stop(409, "start_over", "1단계부터 다시 시작해 주세요.")
    if step == 2:
        status, out = authed("POST", "/supplement-logs", t["dose"], {"Idempotency-Key": t["dose"]["external_id"]})
        return jsonify(ok=status == 200 and out.get("replayed") is True and out.get("id") == t["id"], http=status)
    if step == 3:
        status, out = authed("PATCH", "/entries/" + t["id"], {"quantity": 2}, {"If-Match": "1"})
        return jsonify(ok=status == 200 and out.get("version") == 2, http=status)
    if step == 4:
        status, out = authed("GET", "/entries/" + t["id"])
        return jsonify(ok=status == 200 and out.get("data", {}).get("quantity") == 2, http=status)
    raise Stop(422, "invalid_step", "단계는 1~4입니다.")


@app.get("/api/guide")
def guide():
    with open(os.path.join(HERE, "guide.md"), encoding="utf-8") as f:
        return jsonify(ok=True, version=VERSION, guide=f.read())
