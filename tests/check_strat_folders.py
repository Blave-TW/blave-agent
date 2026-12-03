"""lib/strat_folders.py:agent 讀寫側欄策略資料夾(spec output/specs/agent-strat-folders-2026-12-03.md §4.1、§4.5)。
只連 127.0.0.1 上這支自己起的 HTTP server。

  ① 走哪條路:BLAVE_AGENT_LOCAL=1 → 外殼(就算有機器 token);機器 token → api;帳號 token(acct-)或沒有 → NO_TOKEN,不發請求
  ② 外殼網址必須完全是 http://127.0.0.1:<port>/chat-image,不然不送(token 不送到別處)、回 WRITE_FAILED;不經系統 proxy
  ③ HTTP 對照:只有 404 是 API_TOO_OLD／SHELL_TOO_OLD;401、403、429、5xx、逾時、連不上、3xx 都是 WRITE_FAILED;不跟轉址
  ④ busy／conflict 隔一下自動重送一次,再失敗才回 WRITE_FAILED
  ⑤ api 這條:資料夾名、檔名、STRATEGY_NAME 都轉成鍵;對不到的列 unknown、不送;known = 掃到的全部鍵
  ⑥ 掃描規則跟 runtime/strategy_reporter._scan_sources 對同一組 fixture 出同一組鍵與顯示名
  ⑦ CLI 一律印一行 JSON;失敗 exit 1
  ⑧ AGENTS.md 有那條規則、references/lib.md 有這支的節

Run: cd blave-agent && .venv/bin/python tests/check_strat_folders.py
"""
import contextlib
import http.server
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="stratfolders-")
WS = os.path.join(TMP, "workspace")
SD = os.path.join(WS, "strategies")
os.makedirs(SD)
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_PROXY_TOKEN", "BLAVE_WEB_REPORT_URL", "BLAVE_WEB_REPORT_TOKEN", "BLAVE_WEB_SESSION"):
    os.environ.pop(k, None)

fails = 0


def check(cond, msg, got=None):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + ("" if cond or got is None else f"  → {got!r}"))
    fails += (not cond)


def serve(handler):
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def _any(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            hits.append({"method": self.command, "path": self.path, "key": self.headers.get("x-api-key"), "body": body})
            status, payload, extra = handler(len(hits), body)
            data = json.dumps(payload).encode() if payload is not None else b""
            try:
                self.send_response(status)
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):  # the timeout case: the client already left
                pass
        do_GET = do_POST = _any

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, hits


ANSWER = {"fn": lambda n, body: (200, {}, None)}
api_srv, API_HITS = serve(lambda n, body: ANSWER["fn"](n, body))
shell_srv, SHELL_HITS = serve(lambda n, body: ANSWER["fn"](n, body))
redir_srv, REDIR_HITS = serve(lambda n, body: (200, {"strat_groups": {}}, None))
API_PORT, SHELL_PORT, REDIR_PORT = api_srv.server_address[1], shell_srv.server_address[1], redir_srv.server_address[1]
os.environ["BLAVE_API_BASE"] = f"http://127.0.0.1:{API_PORT}"

sys.path.insert(0, ROOT)
import lib.strat_folders as SF  # noqa: E402

SF.RETRY_DELAY_S = 0.01


def put(rel, src):
    p = os.path.join(SD, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(src)


# ⑥ 的 fixture,⑤ 也用
put("btc_trend.py", 'STRATEGY_NAME = "btc_trend_v2"\nDISPLAY_NAME = "BTC 趨勢"\n')
put("tw_vam/strategy.py", 'DISPLAY_NAME = "台股動能"\n')
put("TEMPLATE_A.py", 'STRATEGY_NAME = "tpl"\n')
put(".hidden/strategy.py", 'STRATEGY_NAME = "hidden"\n')
put("__pycache__/strategy.py", 'STRATEGY_NAME = "pyc"\n')
put("eth/stats.json", "{}")                       # 回測輸出資料夾(沒有 strategy.py)
put("eth.py", 'DISPLAY_NAME = "ETH"\n')
put("dup_a.py", 'STRATEGY_NAME = "dup"\nDISPLAY_NAME = "草稿"\n')
put("dup_b/strategy.py", 'STRATEGY_NAME = "dup"\nDISPLAY_NAME = "上線那支"\nMODE = "live"\n')
put("broken.py", 'STRATEGY_NAME = "broken_name"\nDISPLAY_NAME = "壞掉"\ndef (:\n')
put("empty_name.py", 'STRATEGY_NAME = ""\n')
put("_private/strategy.py", 'DISPLAY_NAME = "底線開頭"\n')
put("quote.py", 'DISPLAY_NAME = "Bob\'s BTC"\n')
put("notes.txt", "x")

ENV_KEYS = ("BLAVE_AGENT_LOCAL", "BLAVE_PROXY_TOKEN", "BLAVE_WEB_REPORT_URL", "BLAVE_WEB_REPORT_TOKEN", "BLAVE_WEB_SESSION")


def env(**kv):
    for k in ENV_KEYS:
        os.environ.pop(k, None)
    os.environ.update({k: v for k, v in kv.items() if v is not None})


def reset(fn):
    ANSWER["fn"] = fn
    del API_HITS[:], SHELL_HITS[:], REDIR_HITS[:]


SHELL_URL = f"http://127.0.0.1:{SHELL_PORT}/chat-image"
GROUPS = {"v": 1, "folders": [{"id": "faaaaaaa1", "name": "台股", "emoji": None}], "map": {"tw_vam": "faaaaaaa1"}}

# ── ① 走哪條路 ──
env(BLAVE_PROXY_TOKEN="acct-abc")
reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r == {**r, "ok": False, "code": "NO_TOKEN"} and r.get("say") and not API_HITS and not SHELL_HITS,
      "① 帳號 token → NO_TOKEN,一個請求都不發", r)
env()
r = SF.show()
check(r.get("code") == "NO_TOKEN" and not API_HITS and not SHELL_HITS, "① 沒有 token → NO_TOKEN", r)
env(BLAVE_AGENT_LOCAL="1", BLAVE_PROXY_TOKEN="machine", BLAVE_WEB_REPORT_URL=SHELL_URL, BLAVE_WEB_REPORT_TOKEN="stok",
    BLAVE_WEB_SESSION="desktop-abcd1234")
reset(lambda n, b: (200, {"ok": True, "view": "local", "strat_groups": GROUPS, "unknown": []}, None))
r = SF.apply([{"op": "assign", "folder": "台股", "strategies": ["ETH"]}])
check(SHELL_HITS and not API_HITS, "① 電腦版(LOCAL=1)就算有機器 token 也走外殼", (SHELL_HITS, API_HITS))
h = SHELL_HITS[0] if SHELL_HITS else {}
check(h.get("method") == "POST" and h.get("path") == "/strat-groups" and h.get("key") == "proxy-stok",
      "① 外殼:POST /strat-groups、x-api-key proxy-<token>", h)
check(h.get("body") == {"session_id": "desktop-abcd1234", "action": "apply",
                        "ops": [{"op": "assign", "folder": "台股", "strategies": ["ETH"]}]},
      "① 外殼這條原樣轉送動作(lib 不掃、不轉鍵)", h.get("body"))
check(r.get("ok") is True and r.get("view") == "local" and r.get("where") and r.get("strat_groups") == GROUPS,
      "① 外殼回 200 → ok,補上 where", r)
reset(lambda n, b: (200, {"ok": True, "view": "cloud", "strat_groups": GROUPS, "unknown": ["x"]}, None))
r2 = SF.apply([{"op": "unassign", "strategies": ["x"]}])
check(r2.get("view") == "cloud" and r2.get("unknown") == ["x"] and r2.get("where") and r2["where"] != r["where"],
      "① 外殼回雲端視角 → where 換成雲端那句,unknown 照轉", r2)
reset(lambda n, b: (200, {"ok": True, "view": "local", "strat_groups": GROUPS,
                          "strategies": [{"key": "eth", "display_name": "ETH"}]}, None))
r = SF.show()
check(SHELL_HITS and SHELL_HITS[0]["body"] == {"session_id": "desktop-abcd1234", "action": "show"}
      and r.get("strategies") == [{"key": "eth", "display_name": "ETH"}], "① show 經外殼:action=show,策略清單照轉", (SHELL_HITS, r))

# ── ② 外殼網址 ──
for label, url in (("別的主機", f"http://evil.example:{SHELL_PORT}/chat-image"), ("localhost", f"http://localhost:{SHELL_PORT}/chat-image"),
                   ("https", f"https://127.0.0.1:{SHELL_PORT}/chat-image"), ("別的路徑", f"http://127.0.0.1:{SHELL_PORT}/other"),
                   ("後面多東西", SHELL_URL + "?x=1"), ("帳密夾在前面", f"http://u@127.0.0.1:{SHELL_PORT}/chat-image"),
                   ("雲端的 api 網址", "https://api.blave.org/openclaw/chat/report")):
    env(BLAVE_AGENT_LOCAL="1", BLAVE_WEB_REPORT_URL=url, BLAVE_WEB_REPORT_TOKEN="stok", BLAVE_WEB_SESSION="desktop-abcd1234")
    reset(lambda n, b: (200, {"ok": True, "view": "local", "strat_groups": GROUPS}, None))
    r = SF.apply([{"op": "create", "name": "a"}])
    check(r.get("code") == "WRITE_FAILED" and not SHELL_HITS and not API_HITS, f"② 外殼網址{label} → 不送、WRITE_FAILED", r)
env(BLAVE_AGENT_LOCAL="1", BLAVE_WEB_REPORT_URL=SHELL_URL, BLAVE_WEB_SESSION="desktop-abcd1234")
reset(lambda n, b: (200, {"ok": True}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("code") == "WRITE_FAILED" and not SHELL_HITS, "② 外殼沒給 token → WRITE_FAILED、不送", r)
env(BLAVE_AGENT_LOCAL="1", BLAVE_WEB_REPORT_URL=SHELL_URL, BLAVE_WEB_REPORT_TOKEN="stok", BLAVE_WEB_SESSION="desktop-abcd1234")
os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = f"http://127.0.0.1:{REDIR_PORT}"
os.environ.pop("NO_PROXY"), os.environ.pop("no_proxy")
importlib.reload(SF)  # urllib reads the proxy env when the opener is built
SF.RETRY_DELAY_S = 0.01
reset(lambda n, b: (200, {"ok": True, "view": "local", "strat_groups": GROUPS}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("ok") is True and SHELL_HITS and not REDIR_HITS, "② 設了系統 proxy 也直連外殼,token 不經 proxy", (r, REDIR_HITS))
for k in ("HTTP_PROXY", "http_proxy"):
    os.environ.pop(k)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
importlib.reload(SF)
SF.RETRY_DELAY_S = 0.01

# ── ③④ 外殼的 HTTP 對照 ──
for label, ans, code in (("404(舊外殼)", (404, None, None), "SHELL_TOO_OLD"), ("403", (403, None, None), "WRITE_FAILED"),
                         ("409 NO_TURN", (409, {"ok": False, "code": "NO_TURN"}, None), "WRITE_FAILED"),
                         ("500", (500, None, None), "WRITE_FAILED"),
                         ("CLOUD_UNAVAILABLE", (200, {"ok": False, "code": "CLOUD_UNAVAILABLE"}, None), "CLOUD_UNAVAILABLE"),
                         ("API_TOO_OLD(雲端分頁、舊 api)", (200, {"ok": False, "code": "API_TOO_OLD"}, None), "API_TOO_OLD"),
                         ("FOLDERS_FULL", (400, {"ok": False, "code": "FOLDERS_FULL"}, None), "FOLDERS_FULL"),
                         ("302", (302, None, {"Location": f"http://127.0.0.1:{REDIR_PORT}/x"}), "WRITE_FAILED")):
    reset(lambda n, b, a=ans: a)
    r = SF.apply([{"op": "create", "name": "a"}])
    check(r.get("ok") is False and r.get("code") == code and r.get("say"), f"③ 外殼 {label} → {code}(附 say)", r)
check(not REDIR_HITS, "③ 外殼回 302 不跟", REDIR_HITS)
reset(lambda n, b: (200, {"ok": False, "code": "WRITE_FAILED", "reason": "conflict"}, None) if n == 1
      else (200, {"ok": True, "view": "local", "strat_groups": GROUPS}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("ok") is True and len(SHELL_HITS) == 2, "④ 外殼回 conflict → 自動重送一次,成功就 ok", (r, len(SHELL_HITS)))
reset(lambda n, b: (200, {"ok": False, "code": "WRITE_FAILED", "reason": "busy"}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("code") == "WRITE_FAILED" and r.get("reason") == "busy" and len(SHELL_HITS) == 2,
      "④ 重送一次還是 busy → WRITE_FAILED,不再重送", (r, len(SHELL_HITS)))
reset(lambda n, b: (400, {"ok": False, "code": "BAD_OPS"}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("code") == "BAD_OPS" and len(SHELL_HITS) == 1, "④ 其他錯誤不重送", (r, len(SHELL_HITS)))

# ── ③④⑤ api 這條 ──
env(BLAVE_PROXY_TOKEN="machine")
reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.show()
h = API_HITS[0] if API_HITS else {}
check(h.get("method") == "GET" and h.get("path") == "/openclaw/agent/strat_groups" and h.get("key") == "proxy-machine",
      "⑤ show:GET /openclaw/agent/strat_groups,proxy-<機器 token>", h)
check(r.get("ok") is True and r.get("view") == "cloud" and r.get("where") and r.get("strat_groups") == GROUPS,
      "⑤ show:回資料夾現況、雲端視角、where", r)
keys = {s["key"]: s["display_name"] for s in r.get("strategies", [])}
check(keys.get("btc_trend_v2") == "BTC 趨勢" and keys.get("tw_vam") == "台股動能" and keys.get("dup") == "上線那支",
      "⑤ show:策略清單是鍵＋顯示名", keys)

reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.apply([{"op": "create", "name": "加密"},
              {"op": "assign", "folder": "加密", "strategies": ["btc_trend", "btc_trend_v2", "eth", "nope", "dup_b"]},
              {"op": "unassign", "strategies": ["ghost"]}])
h = API_HITS[0] if API_HITS else {}
body = h.get("body") or {}
check(h.get("method") == "POST" and set(body) == {"ops", "known"}, "⑤ apply:POST 只帶 ops 與 known", h)
check(body.get("ops") == [{"op": "create", "name": "加密"},
                          {"op": "assign", "folder": "加密", "strategies": ["btc_trend_v2", "eth", "dup"]}],
      "⑤ 檔名、STRATEGY_NAME、資料夾名都轉成鍵(去重);對不到的不送;策略全對不到的那個動作整個拿掉", body.get("ops"))
check(r.get("unknown") == ["nope", "ghost"], "⑤ 對不到的列 unknown", r.get("unknown"))
check(sorted(body.get("known") or []) == sorted(keys), "⑤ known = 掃到的全部鍵", body.get("known"))
check(r.get("ok") is True and r.get("strat_groups") == GROUPS and r.get("view") == "cloud", "⑤ 200 → ok,回寫入後的整包", r)

reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.apply([{"op": "assign", "folder": "台股", "strategies": ["nope"]}])
check(r.get("ok") is True and r.get("unknown") == ["nope"] and API_HITS and API_HITS[0]["method"] == "GET",
      "⑤ 動作全被拿掉 → 不 POST,讀一次現況回給 agent", (r, API_HITS))

for label, ans, code in (("404(舊 api)", (404, None, None), "API_TOO_OLD"), ("401", (401, {"error_code": "UNAUTHORIZED"}, None), "WRITE_FAILED"),
                         ("429", (429, {"error_code": "RATE_LIMITED"}, None), "WRITE_FAILED"),
                         ("503 READ_FAILED", (503, {"error_code": "READ_FAILED"}, None), "WRITE_FAILED"),
                         ("500", (500, None, None), "WRITE_FAILED"),
                         ("400 FOLDERS_FULL", (400, {"error_code": "FOLDERS_FULL"}, None), "FOLDERS_FULL"),
                         ("400 MAP_FULL", (400, {"error_code": "MAP_FULL"}, None), "MAP_FULL"),
                         ("400 AMBIGUOUS_FOLDER", (400, {"error_code": "AMBIGUOUS_FOLDER"}, None), "AMBIGUOUS_FOLDER"),
                         ("400 BAD_NAME", (400, {"error_code": "BAD_NAME"}, None), "BAD_NAME"),
                         ("400 BAD_OPS", (400, {"error_code": "BAD_OPS"}, None), "BAD_OPS"),
                         ("400 沒有 error_code", (400, None, None), "WRITE_FAILED"),
                         ("302", (302, None, {"Location": f"http://127.0.0.1:{REDIR_PORT}/x"}), "WRITE_FAILED")):
    reset(lambda n, b, a=ans: a)
    r = SF.apply([{"op": "create", "name": "a"}])
    check(r.get("ok") is False and r.get("code") == code and r.get("say") and r.get("reason") is not None,
          f"③ api {label} → {code}(附 reason、say)", r)
check(not REDIR_HITS, "③ api 回 302 不跟", REDIR_HITS)
reset(lambda n, b: (409, {"error_code": "BUSY"}, None) if n == 1 else (200, {"strat_groups": GROUPS}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("ok") is True and len(API_HITS) == 2, "④ api 409 BUSY → 重送一次,成功就 ok", (r, len(API_HITS)))
reset(lambda n, b: (409, {"error_code": "BUSY"}, None))
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("code") == "WRITE_FAILED" and r.get("reason") == "busy" and len(API_HITS) == 2, "④ 兩次都 BUSY → WRITE_FAILED busy", (r, len(API_HITS)))
for ans in ((500, None, None), (503, {"error_code": "READ_FAILED"}, None), (401, None, None)):
    reset(lambda n, b, a=ans: a)
    r = SF.apply([{"op": "create", "name": "a"}])
    check(r.get("code") == "WRITE_FAILED" and len(API_HITS) == 1, f"④ api {ans[0]} 不是 busy → 不重送", (r, len(API_HITS)))
# ⑨ 非 UTF-8 檔名(雲端 Linux 的 listdir 給出孤立代理字元)與 main 的最後防線
real_extract = SF._extract
SF._extract = lambda path, fb: (dict(real_extract(path, fb), key="bad\udcff") if fb == "eth" else real_extract(path, fb))
reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.show()
ok_json = True
try:
    json.dumps(r, ensure_ascii=False).encode("utf-8")
except UnicodeEncodeError:
    ok_json = False
check(ok_json and "bad\udcff" not in [x["key"] for x in r.get("strategies", [])], "⑨ 非 UTF-8 鍵的策略不列出,show 照樣印得出來", r.get("strategies"))
reset(lambda n, b: (200, {"strat_groups": GROUPS}, None))
r = SF.apply([{"op": "assign", "folder": "台股", "strategies": ["btc_trend"]}])
check(r.get("ok") is True and API_HITS and "bad\udcff" not in (API_HITS[0]["body"] or {}).get("known", []),
      "⑨ 非 UTF-8 鍵不進 known,apply 照常送出", (r, API_HITS[:1]))
SF._extract = real_extract
real_run = SF._run


def _boom(argv):
    raise RuntimeError("x")


SF._run = _boom
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = SF.main(["show"])
lines = buf.getvalue().strip().splitlines()
check(rc == 1 and len(lines) == 1 and json.loads(lines[0]).get("code") == "WRITE_FAILED", "⑨ 底下丟例外 → 仍是一行 JSON WRITE_FAILED", lines)
SF._run = lambda argv: {"ok": True, "view": "cloud", "where": SF.WHERE["cloud"], "strat_groups": {"folders": [{"name": "台股"}]}}
raw = io.BytesIO()
out = io.TextIOWrapper(raw, encoding="ascii")
with contextlib.redirect_stdout(out):
    rc = SF.main(["show"])
out.flush()
lines = raw.getvalue().decode("ascii").strip().splitlines()
check(rc == 0 and len(lines) == 1 and json.loads(lines[0])["strat_groups"]["folders"][0]["name"] == "台股",
      "⑨ 終端機編碼印不出中文 → 同一份成功結果改用跳脫字元,不當成失敗", lines)
SF._run = real_run

# ⑩ 字句照設計師定稿
check(SF.SAY["SHELL_TOO_OLD"].endswith("Don\u2019t say updating fixes it.") and "{n}" in SF.SAY["FOLDERS_FULL"]
      and "{name}" in SF.SAY["AMBIGUOUS_FOLDER"] and set(SF.WHERE) == {"cloud", "local"},
      "⑩ SHELL_TOO_OLD 尾巴保留防守句、佔位符留給 agent 填")

reset(lambda n, b: (time.sleep(0.5), (200, {"strat_groups": GROUPS}, None))[1])
SF.API_TIMEOUT_S, saved = 0.1, SF.API_TIMEOUT_S
r = SF.apply([{"op": "create", "name": "a"}])
SF.API_TIMEOUT_S = saved
check(r.get("code") == "WRITE_FAILED", "③ api 逾時 → WRITE_FAILED(不是 NO_TOKEN)", r)
api_srv.shutdown()
api_srv.server_close()
r = SF.apply([{"op": "create", "name": "a"}])
check(r.get("code") == "WRITE_FAILED", "③ api 連不上 → WRITE_FAILED", r)
check(SF.SHELL_TIMEOUT_S >= 30 and SF.SHELL_TIMEOUT_S > 20, "③ 外殼逾時 30 秒,比主行程的 20 秒總時限長")

# ── ⑥ 掃描規則對 runtime ──
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as SR  # noqa: E402  WORKSPACE 已經指到 fixture

rt = {s["name"]: s["display_name"] for s in SR._scan_sources(include_newborn=True)}
lib = {s["key"]: s["display_name"] for s in SF.scan_strategies()}
check(set(lib) == set(rt), "⑥ 鍵跟 runtime._scan_sources 同一組", (sorted(lib), sorted(rt)))
check(lib == rt, "⑥ 顯示名跟 runtime 同(含 ast 讀不了時的退路、引號、同名留 live)", (lib, rt))
check({"TEMPLATE_A", "tpl", "hidden", "pyc", "notes"}.isdisjoint(lib) and "broken_name" in lib and "empty_name" in lib
      and "_private" in lib, "⑥ fixture 確實蓋到各條規則", sorted(lib))

# ── ⑦ CLI ──
env()
for args, code in ((["apply", "{not json"], "BAD_OPS"), (["apply", '{"op": "create"}'], "BAD_OPS"), (["nope"], "BAD_OPS"),
                   (["show"], "NO_TOKEN")):
    p = subprocess.run([sys.executable, "-m", "lib.strat_folders", *args], cwd=ROOT, capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k not in ENV_KEYS})
    lines = p.stdout.strip().splitlines()
    try:
        j = json.loads(lines[0]) if len(lines) == 1 else None
    except ValueError:
        j = None
    check(j is not None and j.get("code") == code and p.returncode == 1, f"⑦ CLI {args[0]} → 一行 JSON {code},exit 1",
          (p.returncode, p.stdout, p.stderr[-300:]))

# ── ⑧ 文件 ──
agents = open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read()
check("lib.strat_folders" in agents and "DISPLAY_NAME" in agents.split("lib.strat_folders", 1)[1][:400],
      "⑧ AGENTS.md:分類策略用 lib.strat_folders,不拿 DISPLAY_NAME 前綴代替")
libmd = open(os.path.join(ROOT, "references", "lib.md"), encoding="utf-8").read()
check("`lib/strat_folders.py`" in libmd and all(c in libmd for c in SF.SAY), "⑧ references/lib.md 有這支的節、列出每個錯誤碼")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{fails} FAIL" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
