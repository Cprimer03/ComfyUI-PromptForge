"""提示词导演：把一句中文/英文需求或一张参考图的 tag，翻译成每套工作流各自吃的写法。

输出不是一段通用提示词，而是按工作流方言分别生成的「提示词包」：
  · 单段模式：八段式 tag 串 + 权重
  · 分段选择器：只改需要改的那几段，其余保留作者原设定
  · 参考图模式：只写场景/动作/镜头，明确不写角色 tag
  · Krea2：自然语言长句
  · MOSS：流畅英文段落（介质→主体→服装→场景→笔触→光→色调→构图）
"""

import re
from dataclasses import dataclass, field
from . import config as C
from . import lexicon as L

# 角色锚点全部来自项目根的可选 character.json（本仓库不附带）。
# 没有这个文件 → 这些列表都是空 → 不会往提示词里塞任何固定角色设定。
PROFILE = C.CHARACTER or {}
CANON_ANCHOR = PROFILE.get("anchor", "")
CANON_APPEARANCE = list(PROFILE.get("appearance") or [])
CANON_CLOTHING = list(PROFILE.get("clothing") or [])
CANON_POSE = list(PROFILE.get("pose") or [])
CHAR_NEGATIVE = list(PROFILE.get("negative") or [])
CANON_PALETTE = PROFILE.get("palette", "")
HAS_CHARACTER = bool(CANON_ANCHOR or CANON_APPEARANCE or CANON_CLOTHING)
QUALITY_BASE = ("masterpiece, best quality, very aesthetic, highres, newest, "
                "anime coloring, soft shading, delicate lines")
CONSISTENCY = ("same character design, same face, same hairstyle, same outfit, "
               "(preserve outfit details, preserve patterns:1.2), crisp details, clean lineart")
CONSISTENCY_NSFW = ("same character design, same face, same hairstyle, "
                    "crisp details, clean lineart, natural skin texture")
FACE_DETAIL = "detailed face, detailed eyes, detailed iris, eye highlight, eyelashes, soft skin, subtle blush"
SCENE_BOOST = "scenery, detailed background, one person, coherent perspective"
SUPPRESS_BG = {"empty background", "blank background", "white background",
               "simple background", "out of focus background", "plain background",
               "white space", "white margin"}


@dataclass
class Request:
    raw: str = ""
    char_mode: str = "canon"          # canon / ref / custom / none
    char_explicit: bool = False       # 用户明确选了角色模式（不是默认推出的）
    canon_char: bool = False          # 只对注册表里的「固定角色」套注入外观/服装
    appearance: list = field(default_factory=list)
    clothing: list = field(default_factory=list)
    pose: list = field(default_factory=list)
    camera: list = field(default_factory=list)
    light: list = field(default_factory=list)
    props: list = field(default_factory=list)
    style: list = field(default_factory=list)
    artist: list = field(default_factory=list)
    extras: list = field(default_factory=list)
    sentences: list = field(default_factory=list)
    negative: list = field(default_factory=list)
    scenes: list = field(default_factory=list)
    raw_scene: list = field(default_factory=list)
    unknown_zh: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    ref_appearance: list = field(default_factory=list)
    ref_clothing: list = field(default_factory=list)
    ref_pose: list = field(default_factory=list)
    ref_scene: list = field(default_factory=list)
    ref_light: list = field(default_factory=list)
    ref_negative: list = field(default_factory=list)
    character: list = field(default_factory=list)   # 角色 token（asuka langley sohryu…）
    nsfw: list = field(default_factory=list)         # 正向里的成人向词（nude / nipples …）
    nsfw_wanted: bool = False                        # 真的要求裸露（会清掉工作流自带的 nsfw 负面）
    raw_unknown: list = field(default_factory=list)  # 没翻出来的原句（MOSS/Krea2 直接吃中文）
    negative_unknown: list = field(default_factory=list)

    @property
    def has_scene(self):
        return bool(self.scenes or self.raw_scene or self.ref_scene)


def _dedupe(items):
    seen, out = set(), []
    for it in items:
        for part in L.split_top(it):
            p = part.strip().strip(".")
            if not p:
                continue
            k = p.lower()
            if k in seen:
                continue
            seen.add(k)
            out.append(p)
    return out


def _take(req, bucket, value, source):
    if bucket == "character":
        if value not in req.character:
            req.character.append(value)
        return
    if bucket == "nsfw":
        # 写在正向段 = 要；写在反向段 = 不要
        if source == "negative":
            req.negative.append(value)
        else:
            if value not in req.nsfw:
                req.nsfw.append(value)
            if value in ("nude", "topless", "nipples", "nsfw"):
                req.nsfw_wanted = True
        return
    if bucket == "extra":
        # 中文里单独出现的颜色词（"红"/"蓝"）落到 extra，不能当未知桶炸掉
        if source != "ref":
            req.extras.append(value)
        return
    if bucket == "scene":
        (req.ref_scene if source == "ref" else req.scenes).append(value)
    elif bucket == "negative":
        req.negative.append(value)
    else:
        attr_map = {"appearance": "appearance", "clothing": "clothing", "pose": "pose",
                    "camera": "camera", "light": "light", "prop": "props",
                    "style": "style", "artist": "artist"}
        if bucket not in attr_map:
            if source != "ref":
                req.extras.append(value)
            return
        attr = attr_map[bucket]
        if source == "ref":
            m = {"appearance": "ref_appearance", "clothing": "ref_clothing",
                 "pose": "ref_pose", "light": "ref_light"}
            req_ref = getattr(req, m.get(attr, ""), None)
            if req_ref is not None:
                req_ref.append(value)
                return
        getattr(req, attr).append(value)


def _absorb_chunk(req, chunk, source):
    chunk = chunk.strip()
    if not chunk:
        return
    if any("\u4e00" <= ch <= "\u9fff" for ch in chunk):
        hits, leftover = L.match_zh(chunk)
        for bucket, val in hits:
            _take(req, bucket, val, source)
        if leftover and source != "ref":
            req.unknown_zh.append(leftover)
            # 中文对 SDXL 无效，但对 MOSS / Krea2 的 Qwen 文本编码器是有效的：
            # 原句留着，别静默丢弃，否则用户会觉得「完全没按提示词」
            if source in ("user", "negative"):
                req.raw_unknown.append(chunk)
        return

    # 英文：按顶层逗号拆；长句保留给 MOSS/Krea2，同时抽关键词进各桶
    tokens = L.split_top(chunk)
    for tok in tokens:
        for bucket, val in L.classify_tag(tok):
            if bucket in (None, "meta"):
                continue
            if bucket == "extra" and source == "ref":
                continue          # 参考图里认不出的多是画质/一致性套话，丢掉
            if bucket == "scene":
                (req.ref_scene if source == "ref" else req.raw_scene).append(val)
            elif bucket == "extra":
                req.extras.append(val)
            else:
                _take(req, bucket, val, source)
        if len(tok.split()) >= 8:
            req.sentences.append(tok)


NEG_HEAD = re.compile(
    r"(反向提示词|负面提示词|负向提示词|反向\s*prompt|negative\s*prompt|负向|负面|反向)\s*[:：]?",
    re.I)
POS_HEAD = re.compile(
    r"(正向提示词|正面提示词|正向\s*prompt|positive\s*prompt|正向|正面)\s*[:：]?",
    re.I)


def _split_polarity(text):
    """把「正向提示词：… 反向提示词：…」切成 (正向, 反向)。"""
    text = text or ""
    m = NEG_HEAD.search(text)
    if m:
        pos, neg = text[:m.start()], text[m.end():]
    else:
        pos, neg = text, ""
    return POS_HEAD.sub(",", pos), POS_HEAD.sub(",", neg)


def _strip_negative_headers(text):
    """单独一栏填的负面：允许还带着「反向提示词：」这种抬头。"""
    text = text or ""
    text = NEG_HEAD.sub(",", text)
    text = POS_HEAD.sub(",", text)
    return text.strip(" ,，。\n\t")


def _absorb_negative(req, text):
    """负向段：中文走词表翻成英文，英文原样收；翻不出来的记下来提示。"""
    text = (text or "").replace("；", ",").replace("。", ",").replace("，", ",")
    norm = text.replace("、", ",").replace("\n", ",")
    for chunk in L.split_top(norm):
        chunk = chunk.strip()
        if not chunk:
            continue
        if any("\u4e00" <= ch <= "\u9fff" for ch in chunk):
            hits, leftover = L.match_zh(chunk)
            for _bucket, val in hits:
                req.negative.append(val)
            if leftover:
                req.negative_unknown.append(leftover)
        else:
            req.negative.append(chunk)


def parse(text="", ref_tags=None, char_mode=None, negative=""):
    """text = 正向提示词（单独一栏时不再需要「正向提示词：」抬头）；
    negative = 负面提示词（网页/命令行的独立输入框，直接进负面节点，不参与正向解析）。"""
    req = Request(raw=text or "")
    ref_tags = [t for t in (ref_tags or []) if t]

    if ref_tags:
        for tag in ref_tags:
            _absorb_chunk(req, tag, "ref")

    pos_text, neg_text = _split_polarity(text)
    extra_neg = _strip_negative_headers(negative)
    if extra_neg:
        neg_text = f"{neg_text},{extra_neg}" if neg_text.strip(" ,，。\n\t") else extra_neg
    norm = (pos_text.replace("；", ",").replace("。", ",").replace("，", ",")
            .replace("、", ",").replace("\n", ","))
    for chunk in L.split_top(norm):
        _absorb_chunk(req, chunk, "user")
    if neg_text.strip():
        _absorb_negative(req, neg_text)

    if char_mode:
        req.char_mode = char_mode
        req.char_explicit = True
    elif ref_tags and not char_mode:
        req.char_mode = "ref"

    if req.unknown_zh:
        req.notes.append("没翻成英文的中文片段（已原样保留给 MOSS/Krea2，SDXL 系会忽略）："
                         + " / ".join(req.unknown_zh[:8]))
    if req.negative_unknown:
        req.notes.append("负面里没认出的中文：" + " / ".join(req.negative_unknown[:8]))
    return req


def _conflict_clean(base, overrides):
    """用户给的长发/黑发/gold 优先：把默认里冲突的 tag 删掉，override 一律保留。"""
    base = _dedupe(base)
    over = _dedupe(overrides)
    over_low = {t.lower() for t in over}
    drop = set()
    for t in over:
        drop |= {c.lower() for c in L.CONFLICTS.get(t.lower(), set())}
    kept = [t for t in base if t.lower() not in drop and t.lower() not in over_low]
    return _dedupe(kept + over)


def _drop_subsumed(tags):
    """「black one-piece swimsuit」+「black swimsuit」这种同义叠加只留长的：
    短 tag 的每个词都被长 tag 包含时丢掉，省 token 也避免权重打架。"""
    tags = _dedupe(tags)
    toks = {t: {w for w in re.split(r"[^a-z0-9:()\-]+", t.lower()) if w} for t in tags}
    keep = []
    for t in tags:
        drop = False
        for o in tags:
            if o is t:
                continue
            if toks[t] and toks[t] < toks[o] or (toks[t] == toks[o] and len(o) > len(t)):
                drop = True
                break
        if not drop:
            keep.append(t)
    return keep


def resolved_appearance(req):
    if req.char_mode == "none":
        return []
    if req.char_mode == "ref":
        # 参考图就是唯一的外观来源：图里没识别出来的部分不许用固定角色外观去补，
        # 否则参考图里的发色会被角色设定顶掉、定脸直接跑偏
        return _drop_subsumed(_conflict_clean(req.ref_appearance, req.appearance)
                              if req.ref_appearance else req.appearance)
    # 用户自己写了外观就整段让位：固定角色的外观/瞳色不再掺进来，
    # 否则两套外观同时存在，出图既不像角色也不像用户要的人
    if req.appearance:
        return _drop_subsumed(req.appearance)
    base = [] if not req.canon_char or req.char_mode == "custom" else CANON_APPEARANCE
    return _drop_subsumed(base)


def is_canon_locked(req):
    """固定角色锚点（character.json 里的 anchor + LoRA 外观）只在用户没写外观时使用。"""
    return bool(req.canon_char and req.char_mode in ("canon", "ref") and not req.appearance
                and not req.ref_appearance)


def character_block(req):
    return ", ".join(req.character)


def resolved_clothing(req):
    if req.char_mode == "none":
        return []
    # 明确要全裸：别再补固定角色的默认服装，否则「nude」和衣服同时存在，
    # 模型会挑衣服画（长句编码器尤其明显）
    if "nude" in req.nsfw:
        return ["nude"]
    if req.clothing:
        return _drop_subsumed(req.clothing)
    if req.nsfw_wanted:
        return []          # 半裸/topless：不补固定服装
    if req.char_mode == "ref":
        return _drop_subsumed(req.ref_clothing)
    if not req.canon_char:
        return []
    return _drop_subsumed(CANON_CLOTHING)


def resolved_pose(req):
    pose = req.pose or (req.ref_pose if (req.char_mode == "ref" and req.ref_pose) else [])
    cam = req.camera
    return _dedupe(list(pose) + list(cam))


def scene_block(req):
    bg, light = [], []
    for key in req.scenes:
        sc = L.SCENES[key]
        bg.append(sc["bg"])
        light.append(sc["light"])
    # 参考图的背景只在「用户完全没写场景/光」时才用，避免白底截图把场景顶掉
    raw = list(req.raw_scene)
    if not raw and not req.scenes and not req.light:
        raw = list(req.ref_scene)
    for tag in raw:
        low = tag.lower()
        hit = None
        for alias, key in L.EN_SCENE_ALIAS.items():
            if alias in low:
                hit = key
                break
        if hit and hit not in req.scenes:
            req.scenes.append(hit)
            bg.append(L.SCENES[hit]["bg"])
            light.append(L.SCENES[hit]["light"])
        else:
            bg.append(tag)
    if not req.scenes and not req.raw_scene and not req.light:
        light.extend(req.ref_light)
    light.extend(req.light)
    return ", ".join(_dedupe(bg)), ", ".join(_dedupe(light))


def _q(*parts):
    """拼提示词：去空、去重、去多余逗号。"""
    flat = []
    for p in parts:
        if not p:
            continue
        for piece in L.split_top(p):
            piece = piece.strip()
            if piece:
                flat.append(piece)
    return ", ".join(_dedupe(flat))


def _and_list(items):
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _outfit_scale(req):
    if req.char_mode == "none" or not req.canon_char:
        return None
    if req.nsfw_wanted:
        # 要裸时角色 LoRA 会把默认服装一起画回去，权重必须压下来
        return 0.5
    if req.clothing:
        return 0.7        # 明确换装：LoRA 权重压到 0.7，否则服装被 LoRA 锁死
    if req.char_mode == "ref" and req.ref_clothing:
        return 0.85
    return None


def _anima_negative(req, scene=False, base=None):
    base = list(base or [
        "worst quality", "low quality", "lowres", "blurry", "bad anatomy", "bad hands",
        "extra fingers", "watermark", "signature", "text", "logo", "username",
        "multiple views", "jpeg artifacts", "deformed",
    ] + CHAR_NEGATIVE)
    tags = [t.strip() for t in base]
    low = {t.lower() for t in tags}
    if any("long hair" in a for a in resolved_appearance(req)):
        low.discard("long hair")
    if any("barefoot" in a for a in resolved_clothing(req)):
        low.discard("barefoot")
        low.discard("bare feet")
    tags = [t for t in tags if t.lower() in low]
    if scene:
        tags += ["empty background", "blank background", "simple background",
                 "out of focus background"]
    tags += req.negative
    return _q(*tags)


# ---------------------------------------------------------------- 各工作流方言
def _default_pose(req):
    """参考图模式不塞默认姿势：姿势由图里决定，写 standing 会把坐姿顶掉。"""
    if req.char_mode == "ref":
        return []
    return list(CANON_POSE)


def _anima_full(req):
    app = resolved_appearance(req)
    clo = resolved_clothing(req)
    pose = resolved_pose(req) or _default_pose(req)
    bg, light = scene_block(req)
    anchor = CANON_ANCHOR if is_canon_locked(req) else ""
    palette = CANON_PALETTE
    parts = [
        QUALITY_BASE,
        "1girl, solo",
        character_block(req),
        anchor,
        ", ".join(app),
        ", ".join(clo),
        ", ".join(req.extras + req.props),
        palette if not light else "",
        ", ".join(pose),
        FACE_DETAIL,
        CONSISTENCY_NSFW if req.nsfw_wanted else CONSISTENCY,
    ]
    if bg:
        parts += [bg, light, SCENE_BOOST]
    else:
        parts.append("white background, simple background, high key, backlighting, bloom, soft lighting")
    prompt = _q(*parts)
    return dict(prompt=prompt,
                negative=_anima_negative(req, scene=bool(bg)),
                lora_scale=_outfit_scale(req),
                notes=["单段模式：整段重写，八段式顺序 = 注意力顺序"
                       + ("；你写了外观，固定角色的外观已让位" if req.appearance else "")])


def _anima_turbo(req):
    app = resolved_appearance(req)
    clo = resolved_clothing(req)
    pose = resolved_pose(req) or _default_pose(req)
    bg, light = scene_block(req)
    anchor = CANON_ANCHOR if is_canon_locked(req) else ""
    parts = [
        "masterpiece, best quality, very aesthetic, highres, anime coloring, soft shading",
        "1girl, solo", character_block(req), anchor, ", ".join(app), ", ".join(clo),
        ", ".join(req.extras + req.props),
        ", ".join(pose),
    ]
    if bg:
        parts += [bg, light, "detailed background"]
    else:
        parts += [light, "white background, simple background, soft lighting"]
    return dict(prompt=_q(*parts),
                negative=_anima_negative(req, scene=bool(bg)),
                lora_scale=_outfit_scale(req),
                notes=["Turbo 8 步：词量压到 40 个 tag 以内，避免蒸馏压掉细节"])


def _anima_segments(req):
    """只生成「有意见」的段落，其余段保留工作流作者原设定。"""
    seg = {}
    app = resolved_appearance(req)
    appearance_override = bool(req.appearance) or req.char_mode in ("ref", "custom", "none")
    if appearance_override:
        anchor = CANON_ANCHOR if is_canon_locked(req) else ""
        seg["character"] = _q("(1girl:1.2), (solo:1.3)", character_block(req), anchor, ", ".join(app))
    if req.clothing or (req.char_mode == "ref" and req.ref_clothing) or req.nsfw_wanted:
        seg["clothing"] = _q(", ".join(resolved_clothing(req)))
    pose = resolved_pose(req)
    if pose:
        seg["pose"] = _q(", ".join(pose))
    bg, light = scene_block(req)
    if bg:
        seg["background"] = bg
    if light:
        seg["light"] = light
    if req.style or req.artist:
        seg["quality"] = _q("masterpiece, very aesthetic, best quality, highres, absurdres, "
                            "anime illustration, official art, crisp details",
                            ", ".join(req.style), ", ".join(req.artist))
    if req.artist and "quality" not in seg:
        seg["artist"] = _q(", ".join(req.artist))
    if req.nsfw_wanted:
        # 一致性段里的 same outfit / preserve patterns 会把衣服按回身上
        seg["consistency"] = CONSISTENCY_NSFW

    neg = None
    if req.negative or bg:
        neg = dict(mode="clean" if bg else "append", text=_q(*req.negative))
    return dict(segments=seg, negative=neg,
                lora_scale=_outfit_scale(req),
                notes=["分段工作流：只改选择器里对应那几段，作者原参数与一致性段保留"])


def _anima_scene_ref(req):
    bg, light = scene_block(req)
    # 参考图已经决定姿势/景别：用户没写就别塞 standing，否则会跟参考图打架
    pose = resolved_pose(req)
    style = "anime coloring, soft cel shading, skin shading, natural pose, natural proportions"
    parts = [
        "masterpiece, very aesthetic, best quality, highres, absurdres, " + style,
        character_block(req),
        ", ".join(req.extras + req.props),
        ", ".join(pose),
        bg or ("" if req.char_mode == "ref" else "white background, simple background, studio lighting"),
        light,
        "detailed background, scenery" if bg else "",
    ]
    return dict(prompt=_q(*parts),
                negative=dict(mode="append", text=_q(*req.negative)) if req.negative else None,
                lora_scale=None,
                notes=["参考图模式：只写场景/动作/镜头，身份由参考图提供，写角色 tag 会跟参考图打架"])


def _krea2(req):
    app = resolved_appearance(req)
    clo = resolved_clothing(req)
    nude_mode = "nude" in clo
    pose = resolved_pose(req) or ([] if req.char_mode == "ref" else ["standing", "looking at viewer"])
    bg, light = scene_block(req)
    scene_sentence = bg if bg else "plain studio backdrop"
    parts = [
        "1girl, solo",
        character_block(req),
        ("a young woman with " + _and_list(app)) if app else "a young woman",
        ("completely nude, no clothes, bare skin, bare legs, nipples, navel, (nude:1.3)"
         if nude_mode else ("wearing " + _and_list(clo) if clo else "")),
        ", ".join(pose),
        scene_sentence,
        light,
        ", ".join(req.extras + req.props),
        " ".join(req.sentences),
        " ".join(req.raw_unknown),
        "cinematic semi-realistic anime illustration, detailed shading, crisp linework, "
        "volumetric light, shallow depth of field",
    ]
    return dict(prompt=_q(*parts), negative=None, lora_scale=None,
                notes=["Krea2 负向是 ConditioningZeroOut（CFG 1 不参与），所以不写负面"])


def _moss(req, img2img=False):
    app = resolved_appearance(req)
    clo = resolved_clothing(req)
    # 图生图时人物外观/姿势都写在参考图里了，提示词只描述“要变成什么样”
    pose = resolved_pose(req) if img2img else (resolved_pose(req) or ["standing", "looking at viewer"])
    bg, light = scene_block(req)
    subject = ("Anime-style semi-realistic digital illustration of a young woman"
               + (" (" + ", ".join(req.character) + ")" if req.character else "")
               + (" with " + _and_list(app) if app else ""))
    nude_mode = "nude" in clo
    body = subject + ("" if nude_mode or not clo else " wearing " + _and_list(clo))
    if nude_mode:
        body += ", nude"
    if pose:
        body += ", " + ", ".join(pose)
    body += "."
    if bg:
        body += f" The setting is {bg}."
    if light:
        body += f" The scene is lit by {light}."
    if req.extras or req.props:
        body += " Details: " + ", ".join(req.extras + req.props) + "."
    if req.sentences:
        body += " " + " ".join(req.sentences)
    if req.raw_unknown:
        # Qwen 文本编码器吃中文：没翻出来的原句直接给模型，比自己瞎猜 token 强
        body += " 画面要求：" + "；".join(dict.fromkeys(req.raw_unknown)) + "。"
    body += (" The palette stays cool and restrained with pale values. "
             "Delicate linework, glassy highlights, soft bloom, crisp details, "
             "cinematic composition, shallow depth of field.")
    if img2img:
        body += " Keep the reference composition and lighting; restyle surfaces only."
    notes = ["MOSS 不吃 tag 堆：按 介质→主体→服装→场景→光→色调→构图 写长句"]
    if img2img:
        notes.append("图生图：上传的参考图会写进 LoadImage 节点，denoise 决定改多少"
                     "（0.35 很像原图 / 0.55 默认 / 0.7 大改）")
    return dict(prompt=body, negative=dict(mode="append", text=_q(*req.negative)) if req.negative else None,
                lora_scale=None, notes=notes)


def _tag_append(req):
    """外部工作流：只追加场景/动作/服装/光影，保留对方原有的角色与画师 tag。"""
    app = resolved_appearance(req)
    clo = resolved_clothing(req)
    pose = resolved_pose(req)
    bg, light = scene_block(req)
    prompt = _q(
        character_block(req),
        ", ".join(req.extras + req.props),
        ", ".join(pose),
        ", ".join(clo),
        ", ".join(app),
        bg,
        light,
        SCENE_BOOST if bg else "",
    )
    notes = ["外部工作流：只把场景/动作/服装/光影追加到原有正面提示词末尾，"
             "你的角色 tag、画师 tag、LoRA 全部保留"]
    if not prompt:
        notes.append("这次没有可追加的词（提示词里没识别出这些维度）")
    return dict(prompt=prompt, patch_mode="append",
                negative=dict(mode="append", text=_q(*req.negative)) if req.negative else None,
                lora_scale=None, notes=notes)


def _ext_prompt(req):
    """外部工作流：追加（默认）。整段重写会把作者自己的画师/画质/构图词冲掉，
    出图就"完全不按原来的风格"，所以改成把用户的维度插进原作者提示词里。"""
    app = resolved_appearance(req)
    clo = resolved_clothing(req) or ([] if req.char_mode == "ref" else ["clothed", "casual clothes"])
    pose = resolved_pose(req) or ([] if req.char_mode == "ref" else ["standing", "looking at viewer"])
    bg, light = scene_block(req)
    parts = [
        character_block(req),
        ", ".join(app),
        ", ".join(clo),
        ", ".join(req.extras + req.props),
        ", ".join(pose),
        bg, light,
    ]
    return dict(prompt=_q(*parts),
                patch_mode="replace" if req.nsfw_wanted else "append",
                negative=dict(mode="append", text=_q(*req.negative)) if req.negative else None,
                lora_scale=None,
                notes=["外部工作流：你的描述追加进作者原提示词（画师 tag/质量词/构图都保留）"
                       if not req.nsfw_wanted else
                       "外部工作流：你要裸露，作者的服装/场景词会跟 nude 打架，本次改成整段替换"])


DIALECTS = {
    "anima_full": _anima_full,
    "anima_turbo": _anima_turbo,
    "anima_segments": _anima_segments,
    "anima_scene_ref": _anima_scene_ref,
    "krea2": _krea2,
    "moss": _moss,
    "moss_img2img": lambda req: _moss(req, img2img=True),
    "ref_scene": _anima_scene_ref,
    "tag_append": _tag_append,
    "ext_prompt": _ext_prompt,
}


def plan(entry, req, aspect=None):
    """为一个工作流生成提示词包，并处理画幅覆盖。"""
    req.canon_char = bool(entry.get("canon_char", not entry.get("external"))) and HAS_CHARACTER
    # 参考图工作流：没写角色就不许回落成固定角色外观（固定外观会把例图的人顶掉）。
    # 只有用户明确选了角色模式（char_explicit）才保留 canon。
    force_ref = (bool(entry.get("ref_targets")) and not req.char_explicit
                 and not req.appearance and not req.ref_appearance)
    prev_mode = req.char_mode
    if force_ref:
        req.char_mode = "ref"
    try:
        out = DIALECTS[entry["dialect"]](req)
    finally:
        req.char_mode = prev_mode
    out.setdefault("notes", [])
    if req.nsfw:
        tags = ", ".join(req.nsfw)
        if out.get("segments"):
            key = "clothing" if out["segments"].get("clothing") else "character"
            out["segments"][key] = _q(out["segments"].get(key, ""), tags)
        elif out.get("prompt"):
            out["prompt"] = _q(out["prompt"], tags)
        out["nsfw"] = bool(req.nsfw_wanted)
        if req.nsfw_wanted:
            out["notes"].append(
                "检测到裸露/成人向词：已清掉工作流自带的 nsfw / censored 负面（写进反向段则表示不要）")
    if req.nsfw_wanted and entry.get("nsfw") is False:
        out["notes"].append(
            "这套工作流标记为不出这类内容（"
            + (entry.get("nsfw_note") or "模型/LoRA 结构决定")
            + "），要裸请换一套允许的")
    if req.nsfw_wanted and entry.get("nsfw") is None:
        out["notes"].append("这套是外部新工作流，NSFW 能力未测；出不来就换带 -nsfw 的套")
    if force_ref:
        out["notes"].append("参考图工作流：外观由参考图提供，本次不写角色外观 tag")
    if out.get("lora_scale"):
        out["notes"].append(
            f"角色 LoRA 权重降到 {out['lora_scale']}（换装/参考图时避免服装被 LoRA 锁死）")
    if aspect and (entry.get("latent") or entry.get("scale_node")):
        out["size"] = ASIZE.get(entry["family"], {}).get(aspect)
    if entry.get("mode") == "segments" and not out.get("segments"):
        out["notes"].append("这次没有触发任何段落改动（提示词里没识别出可改的维度）")
    if entry.get("family") == "sdxl" and out.get("patch_mode") == "append":
        out["patch_mode"] = "insert"
        out["insert_at"] = 30
        out["notes"].append("SDXL 超过 77 token 会被截断：把新场景插到第 30 个 tag 之后，保证落在有效窗口里")
    return out


# 画幅覆盖：每个家族的安全尺寸（8G 显存红线内）
ASIZE = {
    "anima": {"portrait": (832, 1216), "landscape": (1216, 832), "square": (1024, 1024)},
    "krea2": {"portrait": (896, 1344), "landscape": (1344, 896), "square": (1024, 1024)},
    "moss": {"portrait": (832, 1152), "landscape": (1152, 832), "square": (1024, 1024)},
}
