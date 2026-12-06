"""ComfyUI 客户端 + UI 工作流 → API 图的转换（含旁路/静音/选择器处理）。"""

import json
import mimetypes
import pathlib
import re
import time
import urllib.error
import urllib.request
import uuid

from . import config

WIDGET_SCALARS = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
SKIP_TYPES = {"Note", "MarkdownNote", "Reroute", "PrimitiveNode"}
CONTROL_TOKENS = {"fixed", "randomize", "increment", "decrement"}


class ComfyError(RuntimeError):
    pass


def _ascii_name(name):
    """ComfyUI 的 input 目录与 LoadImage 下拉对中文名不稳，统一转成 ascii。"""
    name = str(name)
    if name.isascii():
        return name
    p = pathlib.Path(name)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", p.stem).strip("_-") or "ref"
    return f"{stem}{p.suffix.lower() or '.png'}"


class Comfy:
    def __init__(self, host=None, timeout=30):
        self.host = (host or config.HOST).rstrip("/")
        self.timeout = timeout
        self._oi = None

    # ---------------------------------------------------------------- http
    def get(self, path, timeout=None):
        req = urllib.request.Request(self.host + path)
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def post(self, path, payload, timeout=None):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.host + path, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise ComfyError(f"HTTP {exc.code} {path}: {body[:900]}") from None
        return json.loads(raw) if raw.strip() else {}

    # ---------------------------------------------------------------- basics
    def online(self):
        try:
            return bool(self.get("/system_stats", timeout=5))
        except Exception:
            return False

    def busy(self):
        """队列里有活时不要插反推任务：会排在采样后面等十几分钟。"""
        try:
            q = self.get("/queue", timeout=5)
        except Exception:
            return False
        return bool(q.get("queue_running") or q.get("queue_pending"))

    def object_info(self, refresh=False):
        cache = config.CACHE_DIR / "object_info.json"
        if self._oi is not None and not refresh:
            return self._oi
        if cache.exists() and not refresh:
            try:
                self._oi = json.loads(cache.read_text(encoding="utf-8"))
                return self._oi
            except Exception:
                pass
        self._oi = self.get("/object_info", timeout=180)
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(self._oi, ensure_ascii=False), encoding="utf-8")
        return self._oi

    def upload_image(self, path, name=None, subfolder="promptforge"):
        path = pathlib.Path(path)
        if not path.exists():
            raise ComfyError(f"参考图不存在: {path}")
        name = _ascii_name(name or path.name)
        boundary = uuid.uuid4().hex
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        body = b""
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
                 f"filename=\"{name}\"\r\nContent-Type: {ctype}\r\n\r\n").encode("utf-8")
        body += path.read_bytes() + b"\r\n"
        for key, val in (("overwrite", "true"), ("type", "input"), ("subfolder", subfolder)):
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                     f"{val}\r\n").encode("utf-8")
        body += f"--{boundary}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            self.host + "/upload/image", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read().decode("utf-8"))
        sub = (res.get("subfolder") or "").strip("/")
        return f"{sub}/{res['name']}" if sub else res["name"]

    def submit(self, graph, client_id="promptforge"):
        res = self.post("/prompt", {"prompt": graph, "client_id": client_id})
        node_errors = res.get("node_errors") or {}
        if node_errors:
            first = next(iter(node_errors.items()))
            nid, info = first
            errs = info.get("errors") or [{}]
            msg = errs[0].get("message") or errs[0].get("type") or "节点参数错误"
            detail = errs[0].get("details") or ""
            raise ComfyError(f"节点 {nid} 校验失败：{msg} {detail}（{info.get('class_type', '')}）")
        if "prompt_id" not in res:
            raise ComfyError(f"提交失败: {json.dumps(res, ensure_ascii=False)[:800]}")
        return res["prompt_id"]

    def wait(self, pid, timeout=1200, poll=1.5, on_tick=None):
        t0 = time.time()
        while True:
            hist = self.get(f"/history/{pid}")
            if pid in hist:
                entry = hist[pid]
                status = entry.get("status", {}) or {}
                if status.get("status_str") == "error":
                    msgs = [m for m in status.get("messages", []) if m and m[0] == "execution_error"]
                    detail = msgs[-1][1].get("exception_message") if msgs else "未知错误"
                    raise ComfyError(str(detail)[:1200])
                return entry
            if time.time() - t0 > timeout:
                raise ComfyError(f"等待超时（{timeout}s）: {pid}")
            if on_tick:
                on_tick(time.time() - t0)
            time.sleep(poll)

    def interrupt(self):
        try:
            self.post("/interrupt", {})
        except Exception:
            pass


# ---------------------------------------------------------------- UI → API
def _specs(oi, ntype):
    d = oi[ntype]["input"]
    out = []
    for group in ("required", "optional"):
        for name, spec in (d.get(group) or {}).items():
            typ = spec[0] if spec else None
            opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            out.append((name, typ, opts))
    return out


def widget_names(oi, ntype):
    names = []
    for name, typ, opts in _specs(oi, ntype):
        is_widget = isinstance(typ, list) or (typ in WIDGET_SCALARS and not opts.get("forceInput"))
        if is_widget:
            names.append(name)
            if opts.get("control_after_generate"):
                names.append("__control__")
    return names


def _accepts(typ, opts, value):
    """值类型是否对得上控件类型（用来对齐旧版工作流的 widgets_values）。"""
    options = opts.get("options") if isinstance(opts, dict) else None
    if options is None and isinstance(typ, list):
        options = typ
    if options is not None:
        # 下拉候选可能过期（刚上传的参考图还不在列表里），字符串一律接受
        return value in options or (isinstance(value, str) and value not in CONTROL_TOKENS)
    if typ == "INT":
        return isinstance(value, int) and not isinstance(value, bool)
    if typ == "FLOAT":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if typ == "BOOLEAN":
        return isinstance(value, bool)
    if typ == "STRING":
        return isinstance(value, str)
    return False


def align_widget_values(oi, ntype, values):
    """按「控件类型 + 下拉候选」对齐 widgets_values，容忍旧版工作流少/多几个控件。"""
    values = list(values or [])
    out, i = {}, 0
    control = {"fixed", "randomize", "increment", "decrement"}
    for name, typ, opts in _specs(oi, ntype):
        is_widget = isinstance(typ, list) or (typ in WIDGET_SCALARS and not opts.get("forceInput"))
        if not is_widget:
            continue
        # 旧版可能残留 control_after_generate 的值，当前控件接不住就跳过
        while (i < len(values) and isinstance(values[i], str) and values[i] in control
               and typ != "STRING" and not (isinstance(typ, list) and values[i] in typ)):
            i += 1
        if i >= len(values):
            break
        if values[i] is None:      # 前端没填的控件：占位并跳过
            i += 1
            continue
        if _accepts(typ, opts, values[i]):
            out[name] = values[i]
            i += 1
            if opts.get("control_after_generate"):
                if i < len(values) and values[i] in control:
                    out["__control__"] = values[i]
                    i += 1
        # 类型对不上：这个控件用默认值，值留给下一个控件
    return out


def ui_to_api(ui, oi):
    nodes = {n["id"]: n for n in ui.get("nodes", [])}
    links = {l[0]: l for l in ui.get("links", [])}
    bypass = {nid for nid, n in nodes.items() if n.get("mode") == 4}
    muted = {nid for nid, n in nodes.items() if n.get("mode") == 2}

    def resolve(src_id, slot):
        node = nodes[src_id]
        ntype = node.get("type")
        if ntype == "PrimitiveNode":
            return (node.get("widgets_values") or [None])[0]
        if ntype == "Reroute" or src_id in bypass:
            want = None
            if src_id in bypass and node.get("outputs"):
                try:
                    want = node["outputs"][slot]["type"]
                except (IndexError, KeyError, TypeError):
                    want = None
            candidates = []
            for inp in node.get("inputs", []):
                if inp.get("link") is None:
                    continue
                if want is None or inp.get("type") == want:
                    candidates.append(inp)
            if not candidates:
                raise ComfyError(f"旁路节点 {src_id} 没有可透传的 {want or '输入'}")
            l = links[candidates[0]["link"]]
            return resolve(l[1], l[2])
        if src_id in muted:
            raise ComfyError(f"节点 {src_id} 被静音但仍被引用")
        return [str(src_id), slot]

    api = {}
    for nid in sorted(nodes):
        n = nodes[nid]
        ntype = n.get("type")
        if ntype in SKIP_TYPES or nid in bypass or nid in muted:
            continue
        if ntype not in oi:
            raise ComfyError(f"未知节点类型: {ntype}")
        vals = n.get("widgets_values")
        if isinstance(vals, dict):
            vmap = dict(vals)
        else:
            vmap = align_widget_values(oi, ntype, vals or [])
        linked = {i["name"]: i["link"] for i in n.get("inputs", []) if i.get("link") is not None}
        inputs, missing = {}, []
        for name, typ, opts in _specs(oi, ntype):
            if name in linked:
                l = links[linked[name]]
                inputs[name] = resolve(l[1], l[2])
            elif name in vmap:
                inputs[name] = vmap[name]
            elif opts.get("forceInput") or (isinstance(typ, str) and typ.isupper()):
                missing.append(name)
            else:
                missing.append(name)
        required = {name for name, _, _ in _specs(oi, ntype)}
        hard_missing = [m for m in missing if m in required and m not in vmap
                        and not any(i["name"] == m for i in n.get("inputs", []))]
        if hard_missing and ntype not in ("KSampler",):
            # 只列出来，不让整体失败（有些节点有隐藏必填项）
            pass
        api[str(nid)] = {"class_type": ntype, "inputs": inputs}
    return api
