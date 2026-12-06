"""UI 工作流的读取 / 改写（widgets_values 层），以及拼提示词用的小工具。"""

import json
import pathlib
import re

from . import config


def load_ui(entry_or_path):
    path = entry_or_path
    if isinstance(entry_or_path, dict):
        path = entry_or_path.get("path") or (config.WORKFLOW_DIR / entry_or_path["file"])
    path = pathlib.Path(path)
    return json.loads(path.read_text(encoding="utf-8"))


def node(ui, nid):
    for n in ui.get("nodes", []):
        if n.get("id") == nid:
            return n
    return None


def get_widget(ui, nid, idx):
    n = node(ui, nid)
    if not n:
        return None
    vals = n.get("widgets_values")
    if isinstance(vals, list) and 0 <= idx < len(vals):
        return vals[idx]
    if isinstance(vals, dict):
        return list(vals.values())[idx] if idx < len(vals) else None
    return None


def set_widget(ui, nid, idx, value, mode="replace", extra=None):
    n = node(ui, nid)
    if not n:
        raise KeyError(f"工作流里没有节点 {nid}")
    vals = n.get("widgets_values")
    if vals is None:
        n["widgets_values"] = vals = []
    if isinstance(vals, dict):
        keys = list(vals.keys())
        if idx >= len(keys):
            raise IndexError(f"节点 {nid} 只有 {len(keys)} 个控件")
        key = keys[idx]
        if mode == "append" and vals.get(key):
            vals[key] = f"{vals[key]}, {value}"
        elif mode == "insert":
            vals[key] = _insert_at(vals.get(key) or "", value, extra)
        else:
            vals[key] = value
        return
    while len(vals) <= idx:
        vals.append(None)
    if mode == "append" and vals[idx]:
        vals[idx] = f"{vals[idx]}, {value}"
    elif mode == "insert":
        vals[idx] = _insert_at(vals[idx] or "", value, extra)
    else:
        vals[idx] = value


def _insert_at(old, value, index=30):
    """把 value 插到 old 的第 index 个顶层 tag 之后（SDXL 77 token 窗口用）。"""
    from .lexicon import split_top
    parts = split_top(old)
    n = max(0, min(int(index or 0), len(parts)))
    return ", ".join([p for p in parts[:n]] + [value] + [p for p in parts[n:]])


def apply(ui, patches):
    for p in patches:
        nid, idx, value = p[0], p[1], p[2]
        mode = p[3] if len(p) > 3 else "replace"
        extra = p[4] if len(p) > 4 else None
        set_widget(ui, nid, idx, value, mode, extra)


def clean_background_terms(text):
    """场景图：把负面里「压背景」的词去掉，否则永远白底。"""
    if not text:
        return text
    drop = {"empty background", "blank background", "white background",
            "simple background", "out of focus background", "plain background"}
    parts = [p.strip() for p in text.split(",") if p.strip()]
    kept = [p for p in parts if p.lower() not in drop]
    return ", ".join(kept)


NSFW_SUPPRESS = {
    "wardrobe malfunction", "censor bar", "censored", "censor", "nsfw", "explicit",
    "nipples", "nipple", "topless", "nude", "naked", "cleavage", "sex", "sexual",
}


def strip_nsfw_negatives(text):
    """用户明确要裸露时，负面里的 nsfw / censored 会直接压死，先剔掉。

    按「段内词级替换」做：有些工作流的负面里把词连写了（`bad handscensored`），
    整段匹配会漏掉，所以这里对每个逗号段做子串删除，再去空段。
    """
    if not text:
        return text
    parts = re.split(r"[,，]", str(text).replace("\n", ","))
    out = []
    for seg in parts:
        for word in ("wardrobe malfunction", "censor bar", "censored", "censor", "nsfw",
                     "explicit", "nipples", "nipple", "topless", "nude", "naked",
                     "cleavage"):
            seg = re.sub(re.escape(word), "", seg, flags=re.I)
        seg = seg.strip(" ()[]{}，,")
        if seg:
            out.append(seg)
    return ", ".join(out)


_OUTFIT_LOCK = re.compile(
    r"\(?\s*(same outfit|same clothing|same clothes|preserve outfit details|preserve patterns)"
    r"[^,)]*\)?", re.I)


def strip_outfit_lock(text):
    """一致性段里的 same outfit / preserve patterns 会把衣服按回身上：
    用户要裸时先把这些短语删掉（有些工作流把它藏在画质/光影节点里）。"""
    if not text:
        return text
    s = _OUTFIT_LOCK.sub("", str(text))
    parts = [p.strip(" ,，()") for p in re.split(r"[,，]", s)]
    return ", ".join(p for p in parts if p)


def first_paragraph(text):
    """正面节点里常被塞了第二段不相干的提示词（另一个角色 + 场景），
    追加前只保留第一段，否则两套提示词叠加会画出两个人、一棵树。"""
    if not text:
        return text
    parts = [p for p in re.split(r"\n\s*\n+|\r\n\s*\r\n+", str(text)) if p.strip()]
    return parts[0].strip() if parts else text


def widget_summary(ui):
    """调试用：节点 id → title/type。"""
    return {n["id"]: f"{n.get('type')} {n.get('title','')}".strip()
            for n in ui.get("nodes", [])}
