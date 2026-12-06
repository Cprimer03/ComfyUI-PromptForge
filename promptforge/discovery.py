"""自动发现工作流：扫描项目目录 + ComfyUI 工作流目录，识别提示词/画布/采样/保存槽位。

设计原则：
  · 手写注册表（promptforge/registry.builtin.json）里的套数不用扫，这里只管「多出来的」；
  · 其余工作流一律用启发式识别，识别结果写进 registry.generated.json，
    不改 config.py，随时可以重扫覆盖；
  · 能直转 API 的自动排队跑；转不了的（SetNode/动态子图等）标成 manual，
    仍然生成「改好提示词的工作流 JSON」，你打开 GUI 点 Queue 就行。
"""

import hashlib
import json
import pathlib
import re
from datetime import datetime

from . import config, patch
from .comfy import Comfy, ComfyError, ui_to_api, widget_names

NEG_HINTS = (
    "worst quality", "low quality", "bad anatomy", "bad hands", "watermark",
    "signature", "score_1", "score_2", "score_3", "blurry", "negative",
    "jpeg artifacts", "censored", "lowres", "deformed",
)
NEG_TITLE_HINTS = ("负面", "反向", "negative")
POS_TITLE_HINTS = ("正面", "positive", "prompt")
TEXT_TYPES = ("PrimitiveStringMultiline", "PrimitiveString", "CR Prompt Text",
              "Prompt (LoraManager)", "String Literal", "Text Multiline")
SAMPLER_TYPES = ("KSampler", "KSamplerAdvanced", "SamplerCustomAdvanced",
                 "KSampler (Efficient)", "KSampler SDXL (Eff.)")

REF_LOADERS = ("LoadImage", "LoadImageMask")
# 这些节点吃到 LoadImage 才算「参考图真的参与生成」，否则只是一张没用上的输入图
REF_CONSUMERS = ("AnimaRefAdapter", "VAEEncode")
REF_CONSUMER_PREFIX = ("IPAdapter", "ControlNet", "InstantID", "Reference", "Redux")

LOADER_KEYS = {
    "UNETLoader": "unet_name",
    "CheckpointLoaderSimple": "ckpt_name",
    "CLIPLoader": "clip_name",
    "VAELoader": "vae_name",
    "LoraLoader": "lora_name",
    "LoraLoaderModelOnly": "lora_name",
    "UpscaleModelLoader": "model_name",
    "UltralyticsDetectorProvider": "model_name",
}


def _missing_models(ui, oi):
    if not oi:
        return []
    missing = []
    for n in ui.get("nodes", []):
        if n.get("mode", 0) != 0:
            continue
        key = LOADER_KEYS.get(n.get("type"))
        if not key:
            continue
        spec = ((oi.get(n["type"], {}).get("input", {}) or {}).get("required", {}) or {}).get(key)
        if not spec or not isinstance(spec[0], list):
            continue
        wv = n.get("widgets_values") or []
        val = wv[0] if wv else None
        if isinstance(val, str) and val and val not in spec[0]:
            missing.append(f"{n['type']}: {val}")
    return sorted(set(missing))


# ---------------------------------------------------------------- 文件枚举
def _hash(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _base_files():
    """手写注册表里的套数：{路径: 哈希}，用来排除「同步到 ComfyUI 的副本」。"""
    out = {}
    for w in config.REGISTRY:
        p = config.WORKFLOW_DIR / w["file"]
        if p.exists():
            out[p.resolve()] = _hash(p)
    return out


def candidate_files():
    dirs = [config.WORKFLOW_DIR, config.COMFY_ROOT / "user" / "default" / "workflows"]
    found, seen_hash = [], {}
    for d in dirs:
        if not d.exists():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                h = _hash(p)
            except OSError:
                continue
            if h in seen_hash:
                continue
            seen_hash[h] = p
            found.append(p)
    return found


def _slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if s:
        return s[:28]
    return "wf_" + hashlib.md5(text.encode("utf-8")).hexdigest()[:6]


# ---------------------------------------------------------------- 识别
def _widget_index(oi, ntype, names):
    if oi and ntype in oi:
        wnames = widget_names(oi, ntype)
        for name in names:
            if name in wnames:
                return wnames.index(name)
    return 0


def _text_value(node):
    wv = node.get("widgets_values")
    if isinstance(wv, list):
        for v in wv:
            if isinstance(v, str) and v.strip():
                return v
    return ""


def _is_negative(text, title=""):
    ti = (title or "").lower()
    if any(h in ti for h in NEG_TITLE_HINTS):
        return True
    if any(h in ti for h in POS_TITLE_HINTS):
        return False
    t = (text or "")[:600].lower()
    neg = sum(1 for h in NEG_HINTS if h in t)
    return neg >= 2


def _linked(node, name):
    for i in node.get("inputs", []) or []:
        if i.get("name") == name and i.get("link") is not None:
            return i["link"]
    return None


def _resolve_text_root(ui, node, oi, links, nodes, depth=0):
    """text 被连线时，顺着连线找到真正存文字的源头节点。"""
    link = _linked(node, "text")
    if link is None or depth > 6:
        return node["id"], _widget_index(oi, node["type"], ("text", "value"))
    l = links.get(link)
    if not l:
        return node["id"], _widget_index(oi, node["type"], ("text", "value"))
    src = nodes.get(l[1])
    if not src:
        return node["id"], _widget_index(oi, node["type"], ("text", "value"))
    if src.get("type") in TEXT_TYPES or "Primitive" in str(src.get("type")):
        return src["id"], _widget_index(oi, src.get("type"), ("value", "text"))
    return _resolve_text_root(ui, src, oi, links, nodes, depth + 1)


def _prompt_targets(ui, oi):
    nodes = {n["id"]: n for n in ui.get("nodes", [])}
    links = {l[0]: l for l in ui.get("links", [])}
    connected = {l[1] for l in ui.get("links", [])}

    pos, neg = [], []

    def add(bucket, nid, idx):
        if (nid, idx) not in bucket:
            bucket.append((nid, idx))

    # ① 编码类节点
    for n in nodes.values():
        if n.get("mode", 0) != 0:
            continue
        t = n.get("type", "")
        if "CLIPTextEncode" not in t and not (t.endswith("TextEncode") and "Text" in t):
            continue
        text = _text_value(n)
        if not text.strip():
            continue
        nid, idx = _resolve_text_root(ui, n, oi, links, nodes)
        src = nodes.get(nid) or n
        if nid not in connected and n["id"] not in connected:
            continue
        (neg if _is_negative(text, n.get("title")) else pos).append((nid, idx))

    # ② 只有文本框的（SetNode/子图型工作流）
    if not pos:
        for n in nodes.values():
            if n.get("mode", 0) != 0 or n.get("type") not in TEXT_TYPES:
                continue
            text = _text_value(n)
            if not text.strip() or n["id"] not in connected:
                continue
            idx = _widget_index(oi, n["type"], ("value", "text"))
            (neg if _is_negative(text, n.get("title")) else pos).append((n["id"], idx))

    def uniq(seq):
        out = []
        for x in seq:
            if x not in out:
                out.append(x)
        return out

    return uniq(pos), uniq(neg)


def _family(ui):
    names = []
    has_ckpt = False
    for n in ui.get("nodes", []):
        t = n.get("type")
        wv = n.get("widgets_values") or []
        if t == "UNETLoader" and wv:
            names.append(str(wv[0]).lower())
        elif t == "CLIPLoader" and len(wv) > 1:
            names.append(str(wv[1]).lower())
        elif t == "CheckpointLoaderSimple":
            has_ckpt = True
            names.append(str(wv[0] if wv else "").lower())
    joined = " ".join(names)
    if "moss" in joined:
        return "moss"
    if "krea2" in joined:
        return "krea2"
    if has_ckpt:
        return "sdxl"
    return "anima"


def _samplers(ui):
    out = []
    for n in ui.get("nodes", []):
        if n.get("mode", 0) == 0 and n.get("type") in SAMPLER_TYPES:
            out.append(n["id"])
    return out


def _ref_info(ui):
    """参考图入口：LoadImage 节点列表 + 是否真的喂进了条件注入 + 缩放节点。"""
    nodes = {n["id"]: n for n in ui.get("nodes", [])}
    ref_ids = [n["id"] for n in nodes.values()
               if n.get("mode", 0) == 0 and n.get("type") in REF_LOADERS]
    driven, scale = False, None
    for l in ui.get("links", []) or []:
        if len(l) < 6 or l[1] not in ref_ids:
            continue
        tgt = nodes.get(l[3]) or {}
        t = str(tgt.get("type", ""))
        if t in REF_CONSUMERS or t.startswith(REF_CONSUMER_PREFIX):
            driven = True
        if t == "ImageScale" and scale is None:
            scale = tgt["id"]
    return ref_ids, driven, scale


def _denoise_slot(ui):
    """latent 来自 VAEEncode 的采样器就是图生图：返回 (节点 id, denoise 下标)。"""
    nodes = {n["id"]: n for n in ui.get("nodes", [])}
    for l in ui.get("links", []) or []:
        if len(l) < 6:
            continue
        tgt = nodes.get(l[3]) or {}
        if tgt.get("type") not in SAMPLER_TYPES or l[4] != 3:
            continue
        src = nodes.get(l[1]) or {}
        if src.get("type") == "VAEEncode":
            return tgt["id"], 6
    return None


def _est(family, sampler_count, detailers):
    est = 30 + 25 * max(0, sampler_count - 1) + 20 * detailers
    if family == "moss":
        est += 25
    if family == "krea2":
        est += 10
    return est


def detect(path, oi=None, base_hashes=None):
    path = pathlib.Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if "nodes" not in raw:
        return None
    pos, neg = _prompt_targets(raw, oi)
    nodes = raw.get("nodes", [])
    family = _family(raw)
    samplers = _samplers(raw)
    detailers = sum(1 for n in nodes if n.get("type") == "FaceDetailer" and n.get("mode", 0) == 0)
    saves = [n["id"] for n in nodes
             if n.get("type") in ("SaveImage", "DatedSaveImage", "ConditionalSaveImage")
             and n.get("mode", 0) == 0]
    latent, size = None, None
    for n in nodes:
        if n.get("mode", 0) == 0 and n.get("type") in ("EmptyLatentImage", "EmptyFlux2LatentImage"):
            wv = n.get("widgets_values") or []
            if len(wv) >= 2 and isinstance(wv[0], (int, float)) and isinstance(wv[1], (int, float)):
                latent, size = n["id"], [int(wv[0]), int(wv[1])]
                break

    ref_targets, ref_driven, scale_node = _ref_info(raw)
    denoise = _denoise_slot(raw)
    node_map = {n["id"]: n for n in nodes}
    if size is None and scale_node is not None:
        wv = node_map[scale_node].get("widgets_values") or []
        if len(wv) >= 3 and isinstance(wv[1], (int, float)) and isinstance(wv[2], (int, float)):
            size = [int(wv[1]), int(wv[2])]

    # 参考图工作流不写角色 tag：身份/构图由 LoadImage 提供，提示词只管场景与镜头
    dialect = "ext_prompt"
    if ref_targets:
        if family == "moss":
            dialect = "moss_img2img"
        elif ref_driven:
            dialect = "ref_scene"

    # 中文名（如「模型-特色-nsfw」）的 ascii 骨架可能撞车（两套都叫 `nsfw`）：
    # 非 ascii 的 stem 一律带上短哈希，保证 id 唯一，否则同名的两套会互相覆盖
    slug = _slug(path.stem)
    if re.search(r"[^\x00-\x7f]", path.stem) or slug.startswith("wf_") or len(slug) < 6:
        slug = f"{slug}_{hashlib.md5(path.stem.encode('utf-8')).hexdigest()[:4]}"
    entry = {
        "id": "ext_" + slug,
        "label": path.stem,
        "file": path.name,
        "path": str(path.resolve()),
        "source": "generated",
        "external": True,
        "canon_char": False,
        "family": family,
        "dialect": dialect,
        "mode": "single",
        "pos_targets": [list(x) for x in pos],
        "neg_targets": [list(x) for x in neg],
        "pos": list(pos[0]) if pos else None,
        "neg": list(neg[0]) if neg else None,
        "latent": latent,
        "seeds": samplers,
        "saves": saves,
        "ref": ref_targets[0] if ref_targets else None,
        "ref_targets": ref_targets,
        "ref_driven": ref_driven,
        "scale_node": scale_node,
        "denoise": list(denoise) if denoise else None,
        "lora": None,
        "size": size,
        "est": _est(family, len(samplers), detailers),
        "run_mode": "api",
        "usable": bool(pos),
        # 能不能出 NSFW 按家族判定（见 config.NSFW_BY_FAMILY）；None = 没测过的家族
        "nsfw": config.nsfw_by_family(family),
        "nsfw_note": (f"{family} 家族实测可脱" if config.nsfw_by_family(family)
                      else ("krea2(CFG1 蒸馏 + 画师 LoRA)：实测不出 NSFW"
                            if config.nsfw_by_family(family) is False else "未测")),
        "notes": [],
        "mtime": path.stat().st_mtime,
        "size_bytes": path.stat().st_size,
        "detected_at": datetime.now().isoformat(timespec="seconds"),
        "desc": f"外部工作流 · {family} · 正面 {len(pos)} 段 / 采样 {len(samplers)} 个"
                + (" · 吃参考图" if ref_targets else ""),
    }
    if ref_targets:
        entry["notes"].append(
            f"参考图会写进 LoadImage 节点 {ref_targets}（原来是 "
            f"{patch.get_widget(raw, ref_targets[0], 0)}）；不传参考图就沿用这张原图")
    if denoise and ref_targets:
        entry["notes"].append(f"图生图：KSampler {denoise[0]} 的 denoise 可调（默认按工作流）")
    if not pos:
        entry["notes"].append("没找到可改的正面提示词节点，暂不能自动跑")
    if not samplers:
        entry["notes"].append("没找到 KSampler")
    entry["missing_models"] = _missing_models(raw, oi)
    if entry["missing_models"]:
        entry["notes"].append("缺少模型：" + "; ".join(entry["missing_models"][:4]))
    if oi:
        try:
            ui_to_api(raw, oi)
        except Exception as exc:
            entry["run_mode"] = "manual"
            entry["manual_reason"] = str(exc)[:200]
            entry["notes"].append("含无法直转 API 的节点，运行时只导出改好的工作流供手动 Queue")
            entry["est"] = 5
    entry["usable"] = bool(pos) and (bool(samplers) or entry["run_mode"] == "manual")
    return entry


# ---------------------------------------------------------------- 扫描 / 写入
def _load_generated_raw():
    if not config.GENERATED_PATH.exists():
        return {"generated_at": None, "workflows": []}
    try:
        data = json.loads(config.GENERATED_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"generated_at": None, "workflows": []}
    if isinstance(data, list):
        return {"generated_at": None, "workflows": data}
    return data


def scan(client=None, oi=None):
    client = client or Comfy()
    if oi is None:
        try:
            oi = client.object_info()
        except Exception:
            oi = None

    base_files = _base_files()
    base_hashes = set(base_files.values())
    base_names = {p.name for p in base_files}

    detected = []
    skipped = []
    for p in candidate_files():
        try:
            h = _hash(p)
        except OSError:
            continue
        if h in base_hashes:
            continue
        try:
            entry = detect(p, oi)
        except Exception as exc:
            skipped.append({"path": str(p), "reason": str(exc)[:160]})
            continue
        if entry:
            detected.append(entry)
        else:
            skipped.append({"path": str(p), "reason": "不是 UI 格式工作流（缺 nodes）"})

    detected.sort(key=lambda e: str(e["path"]).lower())
    for i, e in enumerate(detected, 1):
        e["code"] = f"E{i}"
        e["order"] = 100 + i
        e["desc"] = f"外部 · {e['family']} · 正面 {len(e['pos_targets'])} 段 / 采样 {len(e['seeds'])} 个"

    prev = {w.get("path"): w for w in _load_generated_raw().get("workflows", [])}
    new, changed = [], []
    for e in detected:
        old = prev.get(e["path"])
        if not old:
            new.append(e)
        elif old.get("mtime") != e["mtime"] or old.get("size_bytes") != e["size_bytes"]:
            changed.append(e)
    cur_paths = {e["path"] for e in detected}
    missing = [p for p in prev if p not in cur_paths]
    return {
        "detected": detected,
        "new": [e["id"] for e in new],
        "changed": [e["id"] for e in changed],
        "missing": missing,
        "skipped": skipped,
        "base_count": len(config.REGISTRY),
        "generated_at": _load_generated_raw().get("generated_at"),
    }


def _catalog_markdown(entries):
    lines = [
        "# 工作流目录（自动生成）",
        "",
        f"> 生成时间：{datetime.now().isoformat(timespec='seconds')} · "
        f"手写注册表 {len(config.REGISTRY)} 套 + 自动识别 {len(entries)} 套。"
        "改完工作流后运行 `python pf.py scan --write` 刷新。",
        "",
        "| 顺序 | 代码 | 名称 | 来源 | 家族 | 运行方式 | 预估 | 状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    allw = config.all_workflows(include_unusable=True)
    allw.sort(key=lambda w: (w.get("est") or 60))
    for i, w in enumerate(allw, 1):
        src = "外部" if w.get("external") else "项目"
        mode = "手动导出" if w.get("run_mode") == "manual" else "API 直跑"
        status = "可用" if w.get("usable", True) else "未识别提示词"
        if w.get("run_mode") == "manual":
            status = "可生成提示词，手动 Queue"
        lines.append(f"| {i} | {w.get('code', w['id'])} | {w.get('label', w['id'])} | {src} | "
                     f"{w.get('family', '')} | {mode} | {w.get('est', '?')}s | {status} |")
    lines += ["", "## 外部工作流识别细节", ""]
    for w in entries:
        lines.append(f"### {w['code']} {w['label']}")
        lines.append(f"- 路径：`{w['path']}`")
        lines.append(f"- 正面节点：{w['pos_targets']} · 负面：{w['neg_targets']} · "
                     f"画布：{w['latent']} · seed：{w['seeds']} · 保存：{w['saves']}")
        lines.append(f"- 方式：{w['run_mode']}"
                     + (f"（{w.get('manual_reason','')}）" if w.get("manual_reason") else ""))
        for note in w.get("notes") or []:
            lines.append(f"- {note}")
        lines.append("")
    return "\n".join(lines)


def update(client=None, oi=None):
    result = scan(client=client, oi=oi)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "workflows": result["detected"],
    }
    config.GENERATED_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    catalog = config.ROOT / "docs" / "工作流目录_自动.md"
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(_catalog_markdown(result["detected"]), encoding="utf-8")
    result["written"] = str(config.GENERATED_PATH)
    result["catalog"] = str(catalog)
    result["total"] = len(config.all_workflows(include_unusable=True))
    return result
