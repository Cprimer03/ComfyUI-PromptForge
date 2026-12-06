"""执行器：规划 → 改写工作流 → 排队 → 收图 → 出清单 / 联系表。"""

import json
import pathlib
import random
import re
import shutil
import time
from datetime import datetime

from . import config, patch, planner
from .comfy import Comfy, ComfyError, ui_to_api
from . import tagger


def _now_slug():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


GARMENT_WORDS = {
    "jacket", "coat", "dress", "skirt", "shirt", "socks", "shoes", "hoodie",
    "sweater", "kimono", "uniform", "loafers", "boots", "pantyhose", "thighhighs",
    "hood", "sleeve", "suit", "collar",
}

QUALITY_EXTRA = {
    "year 2023", "year 2024", "year 2025", "8k", "4k", "sharp focus",
    "ultra-detailed", "ultra detailed", "high contrast", "detailed eyes",
    "beautiful", "perfect eyes", "anime coloring", "anime screencap",
    "source_anime", "newest", "absurdres", "highres", "masterpiece",
    "best quality", "very aesthetic", "official art", "high quality",
    "detailed background", "cinematic lighting", "lifelike", "matte skin",
    "anime face", "tiny nose", "dark", "depth_of_field", "depth of field",
}


def _style_prefix(text, limit=18):
    """从外部工作流的原正面里抽取画师/画质前缀，重写时保留风格。"""
    from .lexicon import QUALITY_TAGS, split_top
    out = []
    for tag in split_top(text or ""):
        low = tag.lower()
        if ("artist" in low or low in QUALITY_TAGS or low in QUALITY_EXTRA
                or low.startswith("score_")):
            out.append(tag)
        else:
            break
        if len(out) >= limit:
            break
    return out


def build_plans(entries, text, ref_tags=None, char_mode=None, aspect=None, passthrough=False,
                negative=""):
    req = planner.parse(text, ref_tags=ref_tags, char_mode=char_mode, negative=negative)
    if passthrough:
        pos, neg = planner._split_polarity(text)
        pos = pos.strip(" ,，。")
        neg = neg.strip(" ,，。")
        extra_neg = planner._strip_negative_headers(negative)
        if extra_neg:
            neg = f"{neg}, {extra_neg}".strip(" ,") if neg else extra_neg
        plans = {}
        NSFW_HINT = re.compile(
            r"(nsfw|nude|naked|topless|nipples?|explicit|裸露|裸体|全裸|半裸|露胸|露点|色情)", re.I)
        for e in entries:
            notes = ["直通模式：你的原文直接写进工作流，不翻译、不重排、不补固定角色"]
            if e.get("mode") == "segments" and e.get("targets"):
                plan = {"segments": {"character": pos} if pos else {},
                        "notes": notes + ["分段工作流：原文进 character 段，其余段保留作者设定"]}
            else:
                plan = {"prompt": pos, "notes": notes}
            if NSFW_HINT.search(pos or ""):
                plan["nsfw"] = True
                plan["notes"].append("原文里有裸露/成人向词：已清掉工作流自带的 nsfw 负面")
            if neg:
                plan["negative"] = {"mode": "append", "text": neg}
            plans[e["id"]] = plan
        return req, plans
    plans = {e["id"]: planner.plan(e, req, aspect) for e in entries}
    return req, plans


def _patches_for(entry, plan, ui, *, seed, size, ref_name, batch, ref_denoise=None):
    patches = []
    patch_mode = plan.get("patch_mode") or "replace"
    pos_targets = entry.get("pos_targets") or ([entry["pos"]] if entry.get("pos") else [])
    if plan.get("nsfw"):
        seen = set()
        touched = list(pos_targets) + [t for slots in (entry.get("targets") or {}).values()
                                       for t in [(n, i) for n, i, _m in slots]]
        for nid, idx in touched:
            if (nid, idx) in seen:
                continue
            seen.add((nid, idx))
            cur = patch.get_widget(ui, nid, idx)
            if isinstance(cur, str):
                cleaned = patch.strip_outfit_lock(cur)
                if cleaned != cur:
                    patches.append((nid, idx, cleaned, "replace"))
    if plan.get("prompt"):
        for nid, idx in pos_targets:
            if patch_mode in ("append", "insert"):
                # 先砍掉作者/自己留在节点里的第二段无关提示词（另一个角色 + 另一套场景），
                # 否则追加后两套词叠加：画两个人、凭空多一棵树
                cur = patch.get_widget(ui, nid, idx) or ""
                head = patch.first_paragraph(cur)
                if head != cur:
                    patches.append((nid, idx, head, "replace"))
            if patch_mode == "insert":
                patches.append((nid, idx, plan["prompt"], "insert", plan.get("insert_at", 30)))
            elif patch_mode == "replace_ext":
                cur = patch.get_widget(ui, nid, idx) or ""
                merged = ", ".join(_style_prefix(cur) + [plan["prompt"]])
                patches.append((nid, idx, merged, "replace"))
            else:
                patches.append((nid, idx, plan["prompt"], patch_mode))

    for name, text in (plan.get("segments") or {}).items():
        for nid, idx, mode in entry.get("targets", {}).get(name, []):
            if mode == "outfit_clean":
                if plan.get("nsfw"):
                    # 要裸时配件（手套/戒指/蕾丝/金属饰边）也得清掉，
                    # 否则主服装清干净了，模型照样给你画回一套白色蕾丝
                    patches.append((nid, idx, "", "replace"))
                    continue
                cur = patch.get_widget(ui, nid, idx) or ""
                kept = [t.strip() for t in str(cur).split(",")
                        if t.strip() and not any(w in t.lower() for w in GARMENT_WORDS)]
                patches.append((nid, idx, ", ".join(kept), "replace"))
            elif text:
                patches.append((nid, idx, text, mode))

    neg = plan.get("negative")
    if isinstance(neg, str):
        neg = {"mode": "replace", "text": neg}
    neg_targets = entry.get("neg_targets") or ([entry["neg"]] if entry.get("neg") else [])
    if plan.get("nsfw"):
        for nid, idx in neg_targets:
            cur = patch.get_widget(ui, nid, idx) or ""
            cleaned = patch.strip_nsfw_negatives(cur)
            if cleaned != cur:
                patches.append((nid, idx, cleaned, "replace"))
    if neg:
        text = neg.get("text") or ""
        for nid, idx in neg_targets:
            if neg.get("mode") == "append":
                if text:
                    patches.append((nid, idx, text, "append"))
            elif neg.get("mode") == "clean":
                cur = patch.get_widget(ui, nid, idx) or ""
                if plan.get("nsfw"):
                    cur = patch.strip_nsfw_negatives(cur)
                cleaned = patch.clean_background_terms(cur)
                patches.append((nid, idx, f"{cleaned}, {text}".strip(", "), "replace"))
            elif text:
                patches.append((nid, idx, text, "replace"))

    if plan.get("lora_scale") and entry.get("lora"):
        for nid in entry["lora"]:
            patches.append((nid, 1, plan["lora_scale"], "replace"))
            patches.append((nid, 2, plan["lora_scale"], "replace"))
    if plan.get("nsfw") and not entry.get("lora"):
        # 没在注册表里声明 LoRA 的工作流：
        # 画师 LoRA 的样本几乎都穿衣，会把衣服按回来，要裸时统一减半
        for n in ui.get("nodes", []):
            if not str(n.get("type", "")).startswith("LoraLoader"):
                continue
            wv = n.get("widgets_values") or []
            if len(wv) > 1 and isinstance(wv[1], (int, float)) and wv[1] > 0.2:
                patches.append((n["id"], 1, round(float(wv[1]) * 0.5, 2), "replace"))
                if len(wv) > 2 and isinstance(wv[2], (int, float)):
                    patches.append((n["id"], 2, round(float(wv[2]) * 0.5, 2), "replace"))
        plan.setdefault("notes", []).append("要裸：画风 LoRA 权重已减半，避免衣服被 LoRA 拉回来")

    if size and entry.get("latent"):
        patches.append((entry["latent"], 0, int(size[0]), "replace"))
        patches.append((entry["latent"], 1, int(size[1]), "replace"))
    if size and entry.get("scale_node"):
        patches.append((entry["scale_node"], 1, int(size[0]), "replace"))
        patches.append((entry["scale_node"], 2, int(size[1]), "replace"))

    if batch and batch > 1 and entry.get("latent"):
        patches.append((entry["latent"], 2, int(batch), "replace"))

    for sid in entry.get("seeds", []):
        patches.append((sid, 0, int(seed), "replace"))
        patches.append((sid, 1, "fixed", "replace"))

    if plan.get("nsfw") and entry.get("family") == "krea2":
        # 实测：Krea2 turbo 是 CFG1 蒸馏，CFG 1.8 就开始噪点、2.5 直接崩，
        # 所以只提示、不改采样参数 —— 这套本来就不适合出 NSFW
        plan.setdefault("notes", []).append(
            "这套是 Krea2 turbo（CFG1 蒸馏）+ 多个画师 LoRA，对裸露响应很弱；"
            "要这类画面请换非蒸馏 / 未叠画师 LoRA 的那几套")

    ref_targets = entry.get("ref_targets") or ([entry["ref"]] if entry.get("ref") else [])
    if ref_targets:
        if ref_name:
            for nid in ref_targets:
                patches.append((nid, 0, ref_name, "replace"))
        else:
            keep = patch.get_widget(ui, ref_targets[0], 0) or "（空）"
            plan.setdefault("notes", []).append(
                f"没上传参考图：这套沿用工作流自带的 {keep}")
    if ref_denoise and ref_targets and entry.get("denoise"):
        dn_id, dn_idx = entry["denoise"]
        patches.append((dn_id, dn_idx, float(ref_denoise), "replace"))
        plan.setdefault("notes", []).append(
            f"denoise 覆盖为 {ref_denoise}（越低越贴参考图，越高越重画）")

    # 外部工作流的保存前缀可能带 %date:...% / 中文分隔等，Windows 下会建目录失败
    for sid in entry.get("saves", []):
        cur = patch.get_widget(ui, sid, 0) or ""
        if any(ch in str(cur) for ch in ':*?"<>|%'):
            patches.append((sid, 0, f"promptforge/{entry['id']}", "replace"))
    return patches


def _copy_outputs(entry, hist, run_dir, code):
    saved = []
    out_root = config.COMFY_OUTPUT
    for node_id, out in (hist.get("outputs") or {}).items():
        for im in out.get("images", []) or []:
            src = out_root / (im.get("subfolder") or "") / im["filename"]
            if not src.exists():
                alt = config.COMFY_ROOT / "output" / (im.get("subfolder") or "") / im["filename"]
                src = alt if alt.exists() else src
            if not src.exists():
                continue
            dst = run_dir / "images" / f"{code}_{im['filename']}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            saved.append(dst.name)
    return saved


def _write_reports(run_dir, manifest):
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"# 提示词包 · {manifest['run_id']}", "",
             f"- 正面提示词：{manifest['request'].get('text') or '（仅参考图）'}",
             f"- 负面提示词：{manifest['request'].get('negative') or '（不填＝各工作流自带）'}",
             f"- 参考图：{manifest['request'].get('ref') or '无'}",
             f"- 种子：{manifest['seed']}", ""]
    for wf in manifest["workflows"]:
        lines.append(f"## {wf['code']} {wf['label']}")
        if wf.get("prompt"):
            lines.append("**正面**")
            lines.append("```")
            lines.append(wf["prompt"])
            lines.append("```")
        for name, text in (wf.get("segments") or {}).items():
            lines.append(f"- **正面·{name}**: {text}")
        if wf.get("negative"):
            lines.append(f"- **负面**：{wf['negative']}")
        for note in wf.get("notes") or []:
            lines.append(f"- 说明：{note}")
        if wf.get("manual"):
            lines.append(f"- 手动模式：打开 `{wf['manual']}` 在 ComfyUI 里 Queue")
        lines.append("")
    (run_dir / "prompts.md").write_text("\n".join(lines), encoding="utf-8")

    cards = []
    for wf in manifest["workflows"]:
        imgs = "".join(
            f"<a href='images/{n}' target='_blank'><img src='images/{n}' loading='lazy'></a>"
            for n in wf.get("images", []))
        prompt = (wf.get("prompt") or "") or " / ".join(
            f"{k}: {v}" for k, v in (wf.get("segments") or {}).items())
        status = wf.get("status")
        badge = {"done": "#3fbf7f", "error": "#e35d5d", "running": "#e0a33e",
                 "manual": "#6aa6ff", "no-image": "#777", "skipped": "#8b93a1"}.get(status, "#777")
        nsfw = wf.get("nsfw")
        nsfw_badge = ("<span class='tag'>NSFW 可出</span>" if nsfw
                      else ("<span class='tag off'>不出 NSFW</span>" if nsfw is False else ""))
        manual = (f"<pre class='manual'>手动模式：打开 ui/{wf['manual'].split('/')[-1]} "
                  f"→ Ctrl+O 载入 ComfyUI → Queue</pre>" if wf.get("manual") else "")
        cards.append(f"""
    <section class="card">
      <header><b>{wf['code']}</b> {wf['label']} {nsfw_badge}
        <span class="badge" style="background:{badge}">{status}</span>
        <span class="meta">{wf.get('seconds', 0):.1f}s · seed {wf.get('seed')} · {wf.get('size') or ''}</span>
      </header>
      <div class="imgs">{imgs or '<i>无图</i>'}</div>
      {manual}
      <div class="lbl">正面提示词</div>
      <pre class="pos">{prompt}</pre>
      <div class="lbl">负面提示词</div>
      <pre class="neg">{wf.get('negative') or ''}</pre>
      {f"<pre class='err'>{wf.get('error')}</pre>" if wf.get('error') else ""}
    </section>""")

    html = f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<title>PromptForge {manifest['run_id']}</title>
<style>
 body{{background:#14161a;color:#e6e8ee;font:14px/1.55 -apple-system,"Segoe UI",system-ui,sans-serif;margin:24px}}
 h1{{font-size:20px;margin:0 0 6px}} .sub{{color:#98a0ad;margin-bottom:20px}}
 .card{{background:#1b1e24;border:1px solid #262b34;border-radius:12px;padding:14px;margin:14px 0}}
 header{{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}}
 .badge{{font-size:11px;padding:2px 8px;border-radius:9px;color:#0d0f12}}
 .meta{{color:#8b93a1;font-size:12px;margin-left:auto}}
 .imgs{{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}}
 .imgs img{{max-height:360px;border-radius:8px;border:1px solid #2c323d}}
 pre{{background:#101216;border:1px solid #23272f;border-radius:8px;padding:10px;white-space:pre-wrap;font-size:12.5px;color:#cfd6e2}}
 pre.neg{{color:#8b93a1}} pre.err{{color:#ff9a9a;border-color:#5a2a2a}}
 pre.manual{{color:#9dc4ff;border-color:#2e4a6e}}
 .lbl{{color:#8b93a1;font-size:11.5px;margin-top:8px}}
 .tag{{font-size:11px;padding:1px 7px;border-radius:8px;background:#2c4a3c;color:#8fe0b6}}
 .tag.off{{background:#3a3346;color:#d7b8ff}}
</style>
<h1>PromptForge · 一次输入，全部工作流跑一遍</h1>
<div class="sub">{manifest['request'].get('text') or ''} · {len(manifest['workflows'])} 套 · {manifest['seed']}</div>
{''.join(cards)}
</html>"""
    (run_dir / "index.html").write_text(html, encoding="utf-8")


def run(text="", *, ref_path=None, ref_tags=None, only=None, order="fast", seed=None,
        aspect=None, batch=1, char_mode=None, client=None, on_event=None,
        timeout_scale=8, run_root=None, run_id=None, ref_denoise=None,
        passthrough=False, negative=""):
    config.ensure_dirs()
    client = client or Comfy()
    if not client.online():
        raise ComfyError(f"连不上 ComfyUI：{config.HOST}（先启动绘世/ComfyUI）")

    entries = config.run_order(order, only)
    if not entries:
        raise ValueError("没有选中任何工作流")

    def emit(kind, **kw):
        if on_event:
            on_event({"type": kind, **kw})

    # 参考图：先取 tag 再上传
    ref_source, ref_name, meta_prompt = None, None, None
    if ref_path:
        ref_path = str(ref_path)
        if not ref_tags:
            ref_tags, ref_source, meta_prompt = tagger.from_reference(ref_path, client)
        else:
            ref_source = "manual"
        ref_name = client.upload_image(ref_path)
        emit("ref", tags=ref_tags or [], source=ref_source, name=ref_name)

    req, plans = build_plans(entries, text, ref_tags=ref_tags, char_mode=char_mode,
                             aspect=aspect, passthrough=passthrough, negative=negative)
    emit("plan", plans=plans, request=req.raw, ref_tags=ref_tags or [])

    if seed is None:
        seed = random.randint(1, 2**31 - 1)

    run_id = run_id or f"{_now_slug()}"
    run_dir = pathlib.Path(run_root) if run_root else (config.RUNS_DIR / run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "images").mkdir(exist_ok=True)
    (run_dir / "ui").mkdir(exist_ok=True)
    (run_dir / "api").mkdir(exist_ok=True)

    manifest = {
        "run_id": run_id,
        "created": datetime.now().isoformat(timespec="seconds"),
        "request": {"text": text, "negative": negative, "ref": ref_path, "ref_tags": ref_tags or [],
                    "ref_source": ref_source, "meta_prompt": meta_prompt,
                    "char_mode": char_mode or req.char_mode, "aspect": aspect,
                    "ref_denoise": ref_denoise},
        "seed": seed,
        "order": order,
        "workflows": [],
    }

    oi = client.object_info()
    total = len(entries)
    for i, entry in enumerate(entries):
        plan = plans[entry["id"]]
        rec = {
            "id": entry["id"], "code": entry["code"], "label": entry["label"],
            "file": entry["file"], "est": entry["est"],
            "prompt": plan.get("prompt"), "segments": plan.get("segments") or {},
            "negative": (plan.get("negative") or {}).get("text") if isinstance(plan.get("negative"), dict) else plan.get("negative"),
            "notes": plan.setdefault("notes", []), "seed": seed,
            "ref_image": ref_name, "uses_ref": bool(entry.get("ref_targets") or entry.get("ref")),
            "size": plan.get("size") or entry.get("size"),
            "run_mode": entry.get("run_mode", "api"), "external": bool(entry.get("external")),
            "nsfw": config.nsfw_supported(entry),
            "status": "pending", "images": [], "seconds": 0,
        }
        manifest["workflows"].append(rec)

        emit("workflow_start", id=entry["id"], code=entry["code"], label=entry["label"],
             index=i + 1, total=total, estimate=entry["est"])

        t0 = time.time()
        rec["status"] = "running"
        try:
            if entry.get("missing_models"):
                raise ComfyError("缺少模型，先在 ComfyUI 里补上：" +
                                 "; ".join(entry["missing_models"][:4]))
            if entry.get("ref_driven") and not ref_name:
                # 没传参考图时这套只会用工作流自带的示例图，跟你的提示词无关 ——
                # 跑出来必然是「完全没按提示词」，直接跳过更诚实
                rec["status"] = "skipped"
                rec["error"] = ("这套需要参考图：不传图它只会用工作流自带的示例图，"
                                "跟你的提示词无关。要跑就上传参考图。")
                rec["seconds"] = round(time.time() - t0, 1)
                emit("workflow_done", id=entry["id"], code=entry["code"], status="skipped",
                     seconds=rec["seconds"], images=[], error=rec["error"], manual=None)
                continue
            ui = patch.load_ui(entry)
            patches = _patches_for(entry, plan, ui, seed=seed, size=plan.get("size"),
                                   ref_name=ref_name, batch=batch, ref_denoise=ref_denoise)
            patch.apply(ui, patches)
            (run_dir / "ui" / f"{entry['code']}_{pathlib.Path(entry['file']).stem}.json").write_text(
                json.dumps(ui, ensure_ascii=False), encoding="utf-8")
            rec["patches"] = [[p[0], p[1], (str(p[2])[:120] if not isinstance(p[2], (int, float)) else p[2]),
                               p[3] if len(p) > 3 else "replace"] + ([p[4]] if len(p) > 4 else [])
                              for p in patches]

            ui_rel = pathlib.Path("ui") / f"{entry['code']}_{pathlib.Path(entry['file']).stem}.json"
            if entry.get("run_mode") == "manual":
                rec["status"] = "manual"
                rec["manual"] = str(ui_rel).replace("\\", "/")
                rec["error"] = None
                rec["seconds"] = round(time.time() - t0, 1)
                emit("workflow_done", id=entry["id"], code=entry["code"], status="manual",
                     seconds=rec["seconds"], images=[], error=None,
                     manual=rec.get("manual"))
                continue

            api = ui_to_api(ui, oi)
            (run_dir / "api" / f"{entry['code']}.json").write_text(
                json.dumps(api, ensure_ascii=False, indent=1), encoding="utf-8")

            pid = client.submit(api, client_id=f"promptforge-{entry['id']}")
            rec["prompt_id"] = pid
            entry_hist = client.wait(pid, timeout=max(300, entry["est"] * timeout_scale),
                                     on_tick=None)
            rec["images"] = _copy_outputs(entry, entry_hist, run_dir, entry["code"])
            rec["status"] = "done" if rec["images"] else "no-image"
            if not rec["images"]:
                rec["error"] = "执行完成但没有图片输出"
        except Exception as exc:
            rec["status"] = "error"
            rec["error"] = str(exc)[:1500]
        rec["seconds"] = round(time.time() - t0, 1)
        emit("workflow_done", id=entry["id"], code=entry["code"], status=rec["status"],
             seconds=rec["seconds"], images=rec["images"], error=rec.get("error"),
             manual=rec.get("manual"))

    manifest["finished"] = datetime.now().isoformat(timespec="seconds")
    manifest["total_seconds"] = round(sum(w["seconds"] for w in manifest["workflows"]), 1)
    _write_reports(run_dir, manifest)
    emit("done", run_id=run_id, dir=str(run_dir), manifest=manifest)
    return {"run_id": run_id, "dir": str(run_dir), "manifest": manifest}
