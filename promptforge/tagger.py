"""参考图 → 提示词：先读 PNG 里自带的 ComfyUI 元数据，读不到再走 WD14 反推。"""

import json
import pathlib
import struct

from .comfy import ComfyError
from .lexicon import split_top

POS_HINTS = ("masterpiece", "best quality", "1girl", "score_9", "anime")
NEG_HINTS = ("worst quality", "low quality", "bad anatomy", "watermark", "bad hands")


def _png_text_chunks(path):
    data = pathlib.Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return {}
    out, i = {}, 8
    while i < len(data) - 8:
        length = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8].decode("latin1")
        payload = data[i + 8:i + 8 + length]
        if typ == "tEXt":
            key, _, val = payload.partition(b"\x00")
            out[key.decode("latin1")] = val.decode("utf-8", "replace")
        elif typ == "iTXt":
            key, _, rest = payload.partition(b"\x00")
            # iTXt: key\0 compflag compmethod lang\0 translated\0 text
            try:
                _, _, rest = rest.partition(b"\x00")
                _, _, rest = rest.partition(b"\x00")
                _, _, text = rest.partition(b"\x00")
                out[key.decode("latin1")] = text.decode("utf-8", "replace")
            except Exception:
                pass
        i += 12 + length
        if typ == "IEND":
            break
    return out


def metadata_prompt(path):
    """从 ComfyUI 生成的 PNG 里取回原始正面提示词。"""
    try:
        chunks = _png_text_chunks(path)
    except Exception:
        return None
    raw = chunks.get("prompt") or chunks.get("workflow")
    if not raw:
        return None
    try:
        graph = json.loads(raw)
    except Exception:
        return None
    texts = []
    if isinstance(graph, dict) and "nodes" in graph:  # UI 格式
        for n in graph["nodes"]:
            if n.get("type") == "CLIPTextEncode":
                vals = n.get("widgets_values") or []
                if vals and isinstance(vals[0], str):
                    texts.append(vals[0])
    elif isinstance(graph, dict):                    # API 格式
        for n in graph.values():
            if isinstance(n, dict) and n.get("class_type") == "CLIPTextEncode":
                t = (n.get("inputs") or {}).get("text")
                if isinstance(t, str):
                    texts.append(t)
    if not texts:
        return None
    positives = [t for t in texts if not any(h in t.lower() for h in NEG_HINTS)]
    pool = positives or texts
    best = max(pool, key=len)
    return best.strip() or None


def tag_image(path, comfy, model="wd-v1-4-moat-tagger-v2", threshold=0.35,
              character_threshold=0.85):
    name = comfy.upload_image(path)
    graph = {
        "1": {"class_type": "LoadImage",
              "inputs": {"image": name}},
        "2": {"class_type": "WD14Tagger|pysssss",
              "inputs": {"image": ["1", 0], "model": model, "threshold": threshold,
                         "character_threshold": character_threshold,
                         "replace_underscore": True, "trailing_comma": False,
                         "exclude_tags": ""}},
        "3": {"class_type": "ShowText|pysssss", "inputs": {"text": ["2", 0]}},
    }
    pid = comfy.submit(graph, client_id="promptforge-tagger")
    entry = comfy.wait(pid, timeout=600, poll=1.5)
    outputs = entry.get("outputs", {}) or {}
    tags = outputs.get("2", {}).get("tags") or outputs.get("3", {}).get("text")
    if not tags:
        raise ComfyError("反推节点没有返回 tag")
    if isinstance(tags, list):
        tags = ", ".join(str(t) for t in tags)
    return [t.strip() for t in split_top(str(tags)) if t.strip()], name


def from_reference(path, comfy=None, allow_tagger=True):
    """返回 (tags, source, meta_prompt)。"""
    meta = metadata_prompt(path)
    if meta:
        tags = [t.strip(" .") for t in split_top(meta) if t.strip(" .")]
        return tags, "png-metadata", meta
    if allow_tagger and comfy is not None:
        if comfy.busy():
            return [], "skipped: ComfyUI 正在跑别的任务，本次不排队反推", None
        try:
            tags, _ = tag_image(path, comfy)
            return tags, "wd14", None
        except Exception as exc:
            return [], f"tagger-failed: {exc}", None
    return [], "none", None
