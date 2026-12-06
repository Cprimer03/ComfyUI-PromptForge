"""网页控制台：一个页面输入提示词 / 传参考图 → 预览每套工作流的提示词 → 一键顺序全跑。"""

import hmac
import json
import mimetypes
import os
import pathlib
import random
import socket
import subprocess
import sys
import threading
import traceback
import urllib.parse
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config, planner, runner, tagger
from .comfy import Comfy

WEBUI = pathlib.Path(__file__).with_name("webui.html")

STATE = {"runs": {}, "current": None, "lock": threading.Lock()}

# 分享给别人用时的门禁：token 为空 = 不校验（只在本机自己用）
AUTH = {"token": "", "local_bypass": True}

LOGIN_PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>PromptForge · 口令</title>
<style>body{font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;background:#111;color:#ddd;
display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}
form{background:#1b1b1b;padding:28px 32px;border-radius:14px;border:1px solid #2c2c2c;min-width:280px}
h1{font-size:17px;margin:0 0 16px;font-weight:600}input{width:100%;padding:9px 11px;border-radius:8px;
border:1px solid #3a3a3a;background:#0e0e0e;color:#eee;font-size:15px;box-sizing:border-box}
button{margin-top:14px;width:100%;padding:9px;border:0;border-radius:8px;background:#3b82f6;color:#fff;
font-size:15px;cursor:pointer}p{color:#888;font-size:12px;margin:12px 0 0;word-break:break-all}</style>
<form method="GET" action="/"><h1>PromptForge · 输入口令</h1>
<input name="t" type="password" autofocus placeholder="口令">
<button type="submit">进入</button><p>%%HINT%%</p></form></html>"""


def _workflow_meta():
    out = []
    for i, w in enumerate(config.run_order("fast"), 1):
        out.append({
            "id": w["id"], "code": w.get("code", w["id"]), "label": w.get("label", w["id"]),
            "desc": w.get("desc", ""), "est": w.get("est", 0), "family": w.get("family", ""),
            "order": i, "external": bool(w.get("external")),
            "run_mode": w.get("run_mode", "api"), "usable": w.get("usable", True),
            "missing_models": w.get("missing_models") or [],
            "ref": bool(w.get("ref_targets") or w.get("ref")),
            # NSFW 能力：True 能出 / False 实测不出 / None 未测
            "nsfw": config.nsfw_supported(w), "nsfw_note": w.get("nsfw_note", ""),
        })
    return out


def _paths():
    """网页端要显示的目录：ComfyUI 出图目录、本项目 runs 目录。"""
    return {"comfy_output": str(config.COMFY_OUTPUT),
            "comfy_root": str(config.COMFY_ROOT),
            "runs": str(config.RUNS_DIR),
            "root": str(config.ROOT)}


def _open_in_explorer(target):
    """在资源管理器里打开目录 / 选中文件。返回 (ok, error)。"""
    p = pathlib.Path(target)
    if not p.exists():
        return False, "路径不存在"
    try:
        if os.name == "nt":
            if p.is_dir():
                os.startfile(str(p))
            else:
                subprocess.Popen(["explorer", "/select,", str(p)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return True, None
    except Exception as exc:
        try:
            subprocess.Popen(["explorer", str(p)])
            return True, None
        except Exception:
            return False, f"{type(exc).__name__}: {exc}"



def _float_or_none(value):
    try:
        f = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return f if 0.0 < f <= 1.0 else None


def _resolve_ref(value):
    if not value:
        return None
    p = pathlib.Path(value)
    if p.is_absolute():
        return str(p) if p.exists() else None
    candidates = [
        config.UPLOAD_DIR / value,
        config.UPLOAD_DIR / pathlib.Path(value).name,
        config.REF_DIR / value,
        config.ROOT / value,
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def _plan_payload(text, negative, ref, char_mode, aspect, only, passthrough=False):
    entries = config.run_order("fast", only) if only else config.run_order("fast")
    ref_path = _resolve_ref(ref)
    ref_tags, ref_source, meta = None, None, None
    if ref_path:
        comfy = Comfy()
        ref_tags, ref_source, meta = tagger.from_reference(ref_path, comfy)
    req, plans = runner.build_plans(entries, text or "", ref_tags=ref_tags,
                                    char_mode=char_mode, aspect=aspect,
                                    passthrough=bool(passthrough), negative=negative or "")
    workflows = []
    for e in entries:
        p = plans[e["id"]]
        workflows.append({
            "id": e["id"], "code": e["code"], "label": e["label"],
            "desc": e["desc"], "est": e["est"],
            "prompt": p.get("prompt"), "segments": p.get("segments") or {},
            "negative": p.get("negative"), "notes": p.get("notes") or [],
            "size": p.get("size") or e.get("size"),
            "ref": bool(e.get("ref_targets") or e.get("ref")),
            "ref_driven": bool(e.get("ref_driven")),
            "nsfw": config.nsfw_supported(e),
        })
    return {
        "request": {"text": text, "negative": negative or "", "ref": ref_path,
                    "ref_source": ref_source,
                    "ref_tags": ref_tags or [], "meta_prompt": meta,
                    "char_mode": char_mode or req.char_mode, "aspect": aspect},
        "workflows": workflows,
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    # ---------------------------------------------------------------- 门禁
    def _client_is_local(self):
        host = (self.client_address or ("",))[0]
        return host in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")

    def _cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for chunk in raw.split(";"):
            key, _, value = chunk.strip().partition("=")
            if key == "pf_token":
                return urllib.parse.unquote(value)
        return ""

    def _token_ok(self, given):
        return bool(given) and hmac.compare_digest(str(given), str(AUTH["token"]))

    def _guard(self, qs):
        """返回 True 表示已经打回了口令页，调用方直接 return。"""
        if not AUTH["token"]:
            return False
        if AUTH["local_bypass"] and self._client_is_local():
            return False
        given = (qs.get("t") or [""])[0] or self._cookie_token()
        if self._token_ok(given):
            self._remember_token = given
            return False
        hint = "口令不对，再试一次" if given else "口令由把地址给你的人提供"
        self.close_connection = True
        self._send(200, LOGIN_PAGE.replace("%%HINT%%", hint), "text/html; charset=utf-8")
        return True

    # ---------------------------------------------------------------- helpers
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _file(self, path, extra=None):
        path = pathlib.Path(path)
        if not path.exists() or not path.is_file():
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        self._send(200, path.read_bytes(), ctype, extra=extra)

    def _run_dir(self, run_id):
        return config.RUNS_DIR / run_id

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        self._remember_token = ""
        if self._guard(qs):
            return
        if path in ("/", "/index.html"):
            extra = None
            if getattr(self, "_remember_token", ""):
                extra = {"Set-Cookie": f"pf_token={urllib.parse.quote(self._remember_token)}; "
                                       "Path=/; Max-Age=2592000; SameSite=Lax"}
            return self._file(WEBUI, extra=extra)
        if path == "/api/workflows":
            return self._send(200, {"workflows": _workflow_meta(),
                                    "comfy": Comfy().online(),
                                    "paths": _paths(),
                                    "base": len(config.REGISTRY),
                                    "total": len(config.all_workflows(include_unusable=True))})
        if path == "/api/health":
            return self._send(200, {"comfy": Comfy().online(),
                                    "version": "promptforge",
                                    "paths": _paths()})
        if path == "/api/state":
            rid = (qs.get("id") or [STATE.get("current")])[0]
            run = STATE["runs"].get(rid)
            if not run:
                return self._send(404, {"error": "no such run"})
            return self._send(200, run)
        if path.startswith("/files/"):
            rel = urllib.parse.unquote(path[len("/files/"):])
            target = (config.RUNS_DIR / rel).resolve()
            if not str(target).startswith(str(config.RUNS_DIR.resolve())):
                return self._send(403, {"error": "forbidden"})
            return self._file(target)
        if path.startswith("/refs/"):
            rel = urllib.parse.unquote(path[len("/refs/"):])
            target = (config.REF_DIR / rel).resolve()
            if not str(target).startswith(str(config.REF_DIR.resolve())):
                return self._send(403, {"error": "forbidden"})
            return self._file(target)
        return self._send(404, {"error": "not found"})

    # ---------------------------------------------------------------- POST
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if self._guard(urllib.parse.parse_qs(parsed.query)):
            return
        try:
            if path == "/api/upload":
                return self._upload()
            body = self._json_body()
            if path == "/api/plan":
                payload = _plan_payload(body.get("text", ""), body.get("negative", ""),
                                        body.get("ref"), body.get("char_mode"),
                                        body.get("aspect"), body.get("only"),
                                        body.get("passthrough"))
                return self._send(200, payload)
            if path == "/api/run":
                return self._start_run(body)
            if path == "/api/reveal":
                return self._reveal(body)
            if path == "/api/scan":
                from . import discovery
                res = discovery.scan(client=Comfy())
                slim = [{
                    "id": e["id"], "code": e["code"], "label": e["label"],
                    "family": e["family"], "run_mode": e["run_mode"],
                    "usable": e["usable"], "est": e["est"],
                    "notes": e.get("notes") or [],
                    "missing_models": e.get("missing_models") or [],
                } for e in res["detected"]]
                return self._send(200, {
                    "base_count": res["base_count"], "detected": slim,
                    "new": res["new"], "changed": res["changed"],
                    "missing": res["missing"], "skipped": res["skipped"],
                    "generated_at": res["generated_at"],
                    "total": len(config.all_workflows(include_unusable=True)),
                })
            if path == "/api/registry/update":
                from . import discovery
                done = discovery.update(client=Comfy())
                slim = [{
                    "id": e["id"], "code": e["code"], "label": e["label"],
                    "family": e["family"], "run_mode": e["run_mode"],
                    "usable": e["usable"], "est": e["est"],
                    "notes": e.get("notes") or [],
                    "missing_models": e.get("missing_models") or [],
                } for e in done["detected"]]
                return self._send(200, {
                    "written": done["written"], "catalog": done["catalog"],
                    "total": done["total"], "detected": slim,
                    "new": done["new"], "changed": done["changed"],
                    "missing": done["missing"],
                    "workflows": _workflow_meta(),
                })
            if path == "/api/stop":
                Comfy().interrupt()
                return self._send(200, {"stopped": True})
        except Exception as exc:
            traceback.print_exc()
            return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
        return self._send(404, {"error": "not found"})

    def _reveal(self, body):
        """打开出图目录 / 本次运行目录 / 运行目录总览。

        body: {kind: "comfy"|"runs"|"run", path?: 自定义目录, run_id?: 运行编号}
        默认打开 config.COMFY_OUTPUT（pf.local.json 里配的 ComfyUI/output）。
        """
        kind = (body.get("kind") or "comfy").strip()
        target = (body.get("path") or "").strip()
        custom = bool(target)
        if not target:
            if kind == "run":
                rid = body.get("run_id") or STATE.get("current")
                if not rid:
                    return self._send(400, {"error": "没有可打开的运行目录"})
                run = STATE["runs"].get(rid) or {}
                target = run.get("run_dir") or str(config.RUNS_DIR / rid)
            elif kind == "runs":
                target = str(config.RUNS_DIR)
            else:
                target = str(config.COMFY_OUTPUT)
        p = pathlib.Path(target)
        # 只有默认目录（ComfyUI output / out/runs）允许顺手创建；用户手填的路径必须已存在
        if not p.exists() and not custom and kind in ("comfy", "runs", "run"):
            try:
                p.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
        if not p.exists():
            return self._send(400, {"error": f"路径不存在：{p}", "path": str(p)})
        if not self._client_is_local():
            # 别人在你机器上点「打开文件夹」，弹的是你这边的资源管理器，对他没用——只把路径给他
            return self._send(200, {"opened": False, "remote": True, "path": str(p),
                                    "note": "这是运行 PromptForge 那台机器上的目录；图片请直接在本页看 / 下载"})
        ok, err = _open_in_explorer(p)
        if not ok:
            return self._send(400, {"error": err or "打不开", "path": str(p)})
        return self._send(200, {"opened": True, "path": str(p)})

    def _upload(self):
        ctype = self.headers.get("Content-Type", "")
        if "boundary=" not in ctype:
            return self._send(400, {"error": "need multipart"})
        boundary = ctype.split("boundary=", 1)[1].strip().strip('"')
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        parts = raw.split(("--" + boundary).encode())
        for part in parts:
            if b"filename=" not in part:
                continue
            head, _, data = part.partition(b"\r\n\r\n")
            fname = head.split(b'filename="', 1)[1].split(b'"', 1)[0].decode("utf-8", "replace")
            data = data.rstrip(b"\r\n-")
            config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            safe = f"{datetime.now():%H%M%S}_{uuid.uuid4().hex[:6]}_{pathlib.Path(fname).name}"
            target = config.UPLOAD_DIR / safe
            target.write_bytes(data)
            return self._send(200, {"name": f"uploads/{safe}", "path": str(target),
                                    "url": f"/refs/uploads/{safe}"})
        return self._send(400, {"error": "no file part"})

    def _start_run(self, body):
        with STATE["lock"]:
            cur = STATE.get("current")
            if cur and STATE["runs"].get(cur, {}).get("status") == "running":
                return self._send(409, {"error": "已有任务在跑，等它结束"})
            run_id = f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}"
            ref_path = _resolve_ref(body.get("ref"))
            ref_tags, ref_source, meta = None, None, None
            if ref_path:
                ref_tags, ref_source, meta = tagger.from_reference(ref_path, Comfy())
            entries = config.run_order(body.get("order", "fast"), body.get("only") or None)
            req, plans = runner.build_plans(entries, body.get("text", ""),
                                            ref_tags=ref_tags,
                                            char_mode=body.get("char_mode"),
                                            aspect=body.get("aspect"),
                                            passthrough=bool(body.get("passthrough")),
                                            negative=body.get("negative", "") or "")
            seed = body.get("seed")
            seed = int(seed) if str(seed or "").strip() not in ("", "None") else None
            if seed is None:
                seed = random.randint(1, 2**31 - 1)
            run = {
                "id": run_id, "status": "running", "started": datetime.now().isoformat(timespec="seconds"),
                "seed": seed, "run_dir": str(config.RUNS_DIR / run_id),
                "request": {"text": body.get("text", ""),
                            "negative": body.get("negative", "") or "",
                            "ref": ref_path,
                            "ref_tags": ref_tags or [], "ref_source": ref_source,
                            "char_mode": body.get("char_mode") or req.char_mode,
                            "aspect": body.get("aspect")},
                "workflows": [{
                    "id": e["id"], "code": e["code"], "label": e["label"],
                    "status": "pending", "seconds": 0, "images": [], "error": None,
                    "prompt": plans[e["id"]].get("prompt"),
                    "segments": plans[e["id"]].get("segments") or {},
                    "negative": plans[e["id"]].get("negative"),
                    "notes": plans[e["id"]].get("notes") or [],
                    "nsfw": config.nsfw_supported(e),
                    "uses_ref": bool(e.get("ref_targets") or e.get("ref")),
                } for e in entries],
            }
            STATE["runs"][run_id] = run
            STATE["current"] = run_id

        def worker():
            def on_event(ev):
                t = ev.get("type")
                recs = {w["id"]: w for w in run["workflows"]}
                if t == "workflow_start":
                    recs[ev["id"]]["status"] = "running"
                elif t == "workflow_done":
                    rec = recs[ev["id"]]
                    rec["status"] = ev["status"]
                    rec["seconds"] = ev["seconds"]
                    rec["error"] = ev.get("error")
                    rec["manual"] = ev.get("manual")
                    rec["images"] = [f"/files/{run_id}/images/{n}" for n in ev.get("images") or []]
                elif t == "done":
                    run["status"] = "finished"
                    run["finished"] = datetime.now().isoformat(timespec="seconds")
                    run["index_url"] = f"/files/{run_id}/index.html"
                    run["run_dir"] = ev.get("dir")
                elif t == "ref":
                    run["request"]["ref_tags"] = ev.get("tags") or []
                    run["request"]["ref_source"] = ev.get("source")

            try:
                res = runner.run(body.get("text", ""), ref_path=ref_path, ref_tags=ref_tags,
                                 only=body.get("only") or None, order=body.get("order", "fast"),
                                 seed=seed, aspect=body.get("aspect"), batch=int(body.get("batch") or 1),
                                 char_mode=body.get("char_mode"), on_event=on_event,
                                 run_id=run_id, run_root=config.RUNS_DIR / run_id,
                                 ref_denoise=_float_or_none(body.get("ref_denoise")),
                                 passthrough=bool(body.get("passthrough")),
                                 negative=body.get("negative", "") or "")
                run["seed"] = res["manifest"]["seed"]
            except Exception as exc:
                run["status"] = "error"
                run["error"] = str(exc)
                traceback.print_exc()

        threading.Thread(target=worker, daemon=True).start()
        return self._send(200, {"run_id": run_id})


def _port_busy(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex((host, port)) == 0


def _lan_ips():
    """本机在局域网里的地址（用来把网址发给别人）。"""
    ips = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127.") and not ip.startswith("169.254."):
                ips.append(ip)
    except OSError:
        pass
    return ips


def serve(host="127.0.0.1", port=8199, open_browser=True, token="", local_bypass=True):
    """host=0.0.0.0（或 "lan"）= 让同一个网络里的人直接开网页用。"""
    AUTH["token"] = (token or "").strip()
    AUTH["local_bypass"] = bool(local_bypass)
    config.ensure_dirs()

    if host in ("lan", "LAN", ""):
        host = "0.0.0.0"
    shared = host in ("0.0.0.0", "::")

    query = f"/?t={urllib.parse.quote(AUTH['token'])}" if AUTH["token"] else "/"
    local_url = f"http://127.0.0.1:{port}{query}"

    if _port_busy("127.0.0.1", port):
        print(f"端口 {port} 已被占用，说明控制台已经在跑，直接打开：{local_url}")
        if open_browser:
            webbrowser.open(local_url)
        return

    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"PromptForge 控制台：{local_url}")
    if shared:
        ips = _lan_ips()
        if ips:
            print(f"  给别人用这个地址：http://{ips[0]}:{port}{query}")
            if len(ips) > 1:
                others = "  ".join(f"http://{ip}:{port}" for ip in ips[1:])
                print(f"  （这台机器还有别的网卡，只有同网段的那个能通：{others}）")
        else:
            print("  没探到局域网 IP：看 ipconfig 里的 IPv4 地址，把 8199 换成实际端口发出去")
        if not AUTH["token"]:
            print("  ! 共享模式但没设口令：同一网络里谁拿到地址都能跑图/传图，"
                  "建议加 --token 你的口令")
        print(f"  ! Windows 首次共享要放行防火墙 {port} 端口（见 docs/share.md）")
    print(f"ComfyUI：{config.HOST}  {'在线' if Comfy().online() else '离线（先启动 ComfyUI）'}")
    print(f"ComfyUI 目录：{config.COMFY_ROOT}  {'存在' if config.COMFY_ROOT.is_dir() else '不存在'}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(local_url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
