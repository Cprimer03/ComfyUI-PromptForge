#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""PromptForge CLI —— 一次输入，按顺序跑完所有工作流。

  python pf.py list                        # 有哪些工作流、按什么顺序跑
  python pf.py check                       # 验证工作流能否转成 API 图
  python pf.py scan --write                # 扫描 ComfyUI 里的工作流并写进注册表
  python pf.py plan "雨夜霓虹街，撑伞回眸"      # 只看每套工作流会收到的提示词
  python pf.py plan --ref refs/sample.png          # 只用参考图反推
  python pf.py run "雨夜霓虹街，撑伞回眸" -n "低质量, 水印"
  python pf.py run "…" --only w1,w2             # 只跑这几套
  python pf.py tag --ref refs/sample.png        # 参考图反推 tag
  python pf.py open                             # 打开 ComfyUI 出图目录
  python pf.py open --runs                      # 打开本项目 out/runs
  python pf.py serve --port 8199                # 网页控制台
  python pf.py doctor                           # 自检：路径 / ComfyUI / 工作流 / 模型
  python pf.py setup --comfy-root "D:\\ComfyUI"   # 绑定 ComfyUI 目录
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from promptforge import config, planner, patch  # noqa: E402
from promptforge.comfy import Comfy, ui_to_api  # noqa: E402
from promptforge import runner, tagger  # noqa: E402


def cmd_list(args):
    ws = config.run_order("fast", getattr(args, "only", None))
    print(f"{'顺序':<4}{'代码':<5}{'名称':<30}{'来源':<5}{'家族':<7}{'方式':<5}{'耗时':>5}  NSFW  说明")
    for i, w in enumerate(ws, 1):
        src = "外部" if w.get("external") else "项目"
        mode = "手动" if w.get("run_mode") == "manual" else "自动"
        nsfw = {True: "可出", False: "不出", None: "未测"}[config.nsfw_supported(w)]
        print(f"{i:<6}{w['code']:<5}{w['label'][:28]:<28} {src:<5}{w['family']:<7}{mode:<5}"
              f"{w.get('est', 0):>4}s  {nsfw:<4}  {w.get('desc', '')}")
    extra = len(config.all_workflows(include_unusable=True)) - len(config.REGISTRY)
    print(f"\n手写注册表 {len(config.REGISTRY)} 套 + 自动识别 {max(0, extra)} 套；"
          f"自动识别部分由 `python pf.py scan --write` 维护")
    if not ws:
        print("还没有工作流：先开 ComfyUI，再跑 `python pf.py scan --write`；"
              "或照 registry.example.json 写一份 promptforge/registry.builtin.json")


def cmd_scan(args):
    from promptforge import discovery
    client = Comfy()
    res = discovery.scan(client=client)
    print(f"扫描完成：手写注册表 {res['base_count']} 套，自动识别 {len(res['detected'])} 套")
    if res["new"]:
        print("  新增：", ", ".join(res["new"]))
    if res["changed"]:
        print("  有改动：", ", ".join(res["changed"]))
    if res["missing"]:
        print("  已删除：", ", ".join(res["missing"]))
    if not (res["new"] or res["changed"] or res["missing"]):
        print("  没有变化")
    for e in res["detected"]:
        print(f"  {e['code']} {e['label']}  [{e['family']}/{e['run_mode']}] "
              f"正面 {len(e['pos_targets'])} 段 · 采样 {len(e['seeds'])} 个 · {e['est']}s")
        for n in e.get("notes") or []:
            print("      ·", n)
    if res.get("skipped"):
        for s in res["skipped"]:
            print("  跳过：", s["path"], "—", s["reason"])
    if args.write:
        done = discovery.update(client=client)
        print(f"\n已写入：{done['written']}")
        print(f"工作流目录：{done['catalog']}（共 {done['total']} 套）")
    return 0


def cmd_check(args):
    client = Comfy()
    if not client.online():
        print("!! ComfyUI 未启动：", config.HOST)
        return 1
    oi = client.object_info(refresh=args.refresh)
    bad = 0
    for w in config.all_workflows(include_unusable=True):
        if not w.get("usable", True):
            print(f"SKIP {w['code']} {w['label']:<22} 未识别到提示词节点")
            continue
        try:
            ui = patch.load_ui(w)
            api = ui_to_api(ui, oi)
            tag = "手动" if w.get("run_mode") == "manual" else "OK "
            print(f"{tag} {w['code']} {w['label']:<22} 节点 {len(api):>2} 个")
            if args.verbose:
                for nid, n in sorted(api.items(), key=lambda x: int(x[0])):
                    print("    ", nid, n["class_type"], json.dumps(n["inputs"], ensure_ascii=False)[:150])
        except Exception as exc:
            if w.get("run_mode") == "manual":
                print(f"MANUAL {w['code']} {w['label']:<22} 需手动 Queue（{str(exc)[:80]}）")
            else:
                bad += 1
                print(f"ERR {w['code']} {w['label']:<22} {exc}")
    print("—— 全部通过" if not bad else f"—— {bad} 套有问题")
    return 0 if not bad else 2


def _plans_for(args):
    entries = config.run_order("fast", args.only) if args.only else config.run_order("fast")
    ref_tags, source = None, None
    if args.ref:
        client = Comfy()
        try:
            ref_tags, source, meta = tagger.from_reference(args.ref, client, allow_tagger=not args.no_tagger)
            print(f"[参考图] {args.ref}  来源={source}  tag={len(ref_tags or [])} 个")
            if meta:
                print("[原图自带提示词]", meta[:400])
        except Exception as exc:
            print(f"[参考图] 取 tag 失败：{exc}")
    req, plans = runner.build_plans(entries, args.text or "", ref_tags=ref_tags,
                                    char_mode=args.char_mode, aspect=args.aspect,
                                    passthrough=getattr(args, "passthrough", False),
                                    negative=getattr(args, "negative", "") or "")
    if args.negative:
        print("[负面提示词]", args.negative)
    if req.unknown_zh:
        print("[注意] 未识别中文：", " / ".join(req.unknown_zh))
    return entries, req, plans, ref_tags


def cmd_plan(args):
    entries, req, plans, _ = _plans_for(args)
    for e in entries:
        p = plans[e["id"]]
        print("\n" + "=" * 92)
        print(f"{e['code']} {e['label']}  · {e['desc']}")
        if p.get("prompt"):
            print("正面:", p["prompt"])
        for name, text in (p.get("segments") or {}).items():
            print(f"  正面·{name}: {text}")
        if p.get("negative"):
            neg = p["negative"]
            if isinstance(neg, dict):
                if neg.get("mode") == "clean":
                    extra = f"；追加 {neg['text']}" if neg.get("text") else ""
                    print("负面: 保留工作流原负面，只清掉压背景词" + extra)
                else:
                    print(f"负面({neg.get('mode')}):", neg.get("text"))
            else:
                print("负面:", neg)
        if p.get("lora_scale"):
            print("角色 LoRA 降到:", p["lora_scale"])
        for note in p.get("notes") or []:
            print("注:", note)
    return 0


def cmd_tag(args):
    client = Comfy()
    if args.meta_only:
        print(tagger.metadata_prompt(args.ref) or "（这张图里没有 ComfyUI 元数据）")
        return 0
    tags, source, meta = tagger.from_reference(args.ref, client, allow_tagger=True)
    print("来源:", source)
    if meta:
        print("元数据提示词:", meta)
    print("tags:", ", ".join(tags))
    return 0


def cmd_run(args):
    only = None
    if args.only:
        only = [x.strip() for x in args.only.split(",") if x.strip()]
    try:
        res = runner.run(
            args.text or "", ref_path=args.ref, only=only, order=args.order,
            seed=args.seed, aspect=args.aspect, batch=args.batch,
            char_mode=args.char_mode, timeout_scale=args.timeout_scale,
            ref_denoise=getattr(args, "ref_denoise", None),
            passthrough=getattr(args, "passthrough", False),
            negative=getattr(args, "negative", "") or "",
            on_event=_cli_event,
        )
    except Exception as exc:
        print("!!", exc)
        return 1
    m = res["manifest"]
    print("\n" + "=" * 92)
    print(f"完成：{m['run_id']}  用时 {m['total_seconds']:.0f}s  →  {res['dir']}")
    for w in m["workflows"]:
        flag = {"done": "✓", "error": "✗", "no-image": "?", "manual": "▤"}.get(w["status"], "·")
        print(f"  {flag} {w['code']} {w['label']:<18} {w['seconds']:>6.1f}s  "
              f"{len(w['images'])} 张  {(w.get('error') or '')[:60]}")
    print("清单：", pathlib.Path(res["dir"]) / "index.html")
    return 0


def _cli_event(ev):
    t = ev.get("type")
    if t == "workflow_start":
        print(f"\n[{ev['index']}/{ev['total']}] {ev['code']} {ev['label']} …", flush=True)
    elif t == "workflow_done":
        mark = {"done": "✓", "error": "✗", "no-image": "?"}.get(ev["status"], "·")
        print(f"    {mark} {ev['code']} {ev['seconds']}s {ev.get('error','') or ''}", flush=True)
    elif t == "ref":
        print(f"[参考图] tags 来源={ev.get('source')} 数量={len(ev.get('tags') or [])}")


def cmd_open(args):
    """在资源管理器里打开出图目录（默认 ComfyUI 的 output）。"""
    target = pathlib.Path(args.path) if args.path else (
        config.RUNS_DIR if args.runs else config.COMFY_OUTPUT)
    target.mkdir(parents=True, exist_ok=True) if not target.exists() else None
    print("打开：", target)
    if os.name == "nt":
        os.startfile(str(target))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return 0


def cmd_serve(args):
    from promptforge.server import serve
    ovr = config.OVERRIDES if isinstance(config.OVERRIDES, dict) else {}
    host = args.host or ovr.get("server_host") or "127.0.0.1"
    port = args.port or int(ovr.get("server_port") or 8199)
    token = (args.token or os.environ.get("PF_TOKEN") or ovr.get("token") or "").strip()
    serve(host=host, port=port, open_browser=not args.no_browser,
          token=token, local_bypass=not args.no_local_bypass)
    return 0


MODEL_HINTS = (
    ("checkpoints", ("CheckpointLoader",)),
    ("loras", ("LoraLoader", "LoraLoaderModelOnly")),
    ("diffusion_models", ("UNETLoader",)),
    ("text_encoders", ("CLIPLoader",)),
    ("vae", ("VAELoader",)),
)

# ComfyUI 新旧目录名并存（unet = diffusion_models，clip = text_encoders）
MODEL_DIRS = {
    "checkpoints": ("checkpoints",),
    "loras": ("loras",),
    "diffusion_models": ("diffusion_models", "unet"),
    "text_encoders": ("text_encoders", "clip"),
    "vae": ("vae",),
}
MODEL_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".sft", ".gguf", ".bin")


def _model_index():
    """ComfyUI/models 下实际有哪些模型文件（按目录名分组的小写集合）。"""
    index = {k: set() for k, _ in MODEL_HINTS}
    index["_any"] = set()
    for key, dirs in MODEL_DIRS.items():
        for d in dirs:
            base = config.COMFY_ROOT / "models" / d
            if not base.is_dir():
                continue
            for p in base.rglob("*"):
                if p.is_file() and p.suffix.lower() in MODEL_EXTS:
                    index[key].add(p.name.lower())
                    index["_any"].add(p.name.lower())
    return index


def _needed_models(path, index):
    """从 UI 工作流里抽出它要的模型文件，返回缺失清单。"""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    missing = []
    for node in data.get("nodes") or []:
        ctype = str(node.get("type") or "")
        for key, prefixes in MODEL_HINTS:
            if not any(ctype.startswith(pref) for pref in prefixes):
                continue
            for value in node.get("widgets_values") or []:
                if not isinstance(value, str) or "." not in value:
                    continue
                name = value.replace("\\", "/").split("/")[-1].lower()
                if name and name != "none" and name not in index[key] and name not in index["_any"]:
                    missing.append((key, value))
                break
    return missing


def cmd_doctor(args):
    """换机器 / 给别人用之前先跑这个：路径、ComfyUI、模型缺不缺。"""
    info = config.env_summary()
    print("== 运行环境 ==")
    print(f"  Python        : {info['python']}  ({sys.executable})")
    print(f"  项目目录      : {info['project_root']}")
    print(f"  配置文件      : {info['local_config'] or '（还没建；用 python pf.py setup --comfy-root 路径 生成）'}")
    print(f"  ComfyUI 目录  : {info['comfy_root']}  [{'存在' if info['comfy_root_exists'] else '不存在'}]"
          f"{'' if info['comfy_root_explicit'] else '（自动探测）'}")
    print(f"  出图目录      : {info['comfy_output']}  [{'存在' if info['comfy_output_exists'] else '不存在'}]")
    print(f"  ComfyUI 地址  : {info['comfy_host']}")

    client = Comfy()
    online = client.online()
    print(f"\n== ComfyUI ==\n  连接: {'在线' if online else '离线（先启动绘世/ComfyUI，再跑 doctor）'}")
    if online:
        try:
            st = client.get("/system_stats")
            for dev in st.get("devices") or []:
                print(f"  显卡: {dev.get('name')}  VRAM {round((dev.get('vram_total') or 0) / 1024 ** 3, 1)} GB")
            print(f"  ComfyUI 版本: {(st.get('system') or {}).get('comfyui_version')}")
        except Exception as exc:
            print("  system_stats 读取失败：", exc)

    print("\n== 工作流 ==")
    missing_files = []
    for w in config.all_workflows(include_unusable=True):
        f = w.get("file")
        if not f:
            continue
        path = config.WORKFLOW_DIR / f
        if not path.exists():
            path = config.COMFY_ROOT / "user" / "default" / "workflows" / f
        ok = path.exists()
        if not ok:
            missing_files.append(f)
        print(f"  {'OK  ' if ok else 'MISS'} {w.get('code', w['id']):<4}{w.get('label', ''):<34}{f}")
    if missing_files:
        print(f"  缺 {len(missing_files)} 个工作流文件（同步：复制 workflows\\*.json 到 "
              f"ComfyUI\\user\\default\\workflows\\）")

    print("\n== 模型 ==")
    if not config.COMFY_ROOT.is_dir():
        print("  ComfyUI 目录不对，先 python pf.py setup --comfy-root D:\\你的\\ComfyUI")
    else:
        index = _model_index()
        for key, files in index.items():
            if key == "_any":
                continue
            print(f"  {key:<17}{len(files)} 个")
        if index["_any"]:
            total = 0
            for w in config.all_workflows(include_unusable=True):
                f = w.get("file")
                if not f:
                    continue
                path = config.WORKFLOW_DIR / f
                if not path.exists():
                    path = config.COMFY_ROOT / "user" / "default" / "workflows" / f
                if not path.exists():
                    continue
                miss = _needed_models(path, index)
                if miss:
                    total += len(miss)
                    print(f"  {w.get('code', w['id'])} 缺: " + ", ".join(f"{k}/{v}" for k, v in miss))
            if not total:
                print("  工作流要的模型都在")
    print("\n== 依赖 ==")
    print("  纯标准库，无 pip 依赖；只要 Python 3.9+（实测 3.13）")
    return 0


def cmd_setup(args):
    """写 pf.local.json：把 ComfyUI 目录 / 地址落到配置里，换机器不用改代码。"""
    root = args.comfy_root
    if not root:
        root = str(config._probe_roots())
        print(f"没给 --comfy-root，用探测结果：{root}")
    p = pathlib.Path(root).expanduser()
    if not p.is_dir():
        print(f"!! 目录不存在：{p}（照样写进配置，装好 ComfyUI 后能直接用）")
    target = config.write_local_config(comfy_root=p, comfy_host=args.comfy_host,
                                       keep_existing=not args.reset)
    if args.host:
        data = json.loads(target.read_text(encoding="utf-8"))
        data["server_host"] = args.host
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已写入：", target)
    print(target.read_text(encoding="utf-8"))
    print("下一步：python pf.py doctor")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pf", description="一次输入，全部工作流顺序跑一遍")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("list", help="列出工作流与执行顺序")
    p.add_argument("--only", help="只看这几套，如 w1,W2")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="验证工作流能否转成 API 图")
    p.add_argument("--refresh", action="store_true", help="重新拉 /object_info")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("scan", help="检测新增/改动的工作流（--write 更新目录）")
    p.add_argument("--write", action="store_true", help="把识别结果写入 registry.generated.json + 工作流目录")
    p.set_defaults(func=cmd_scan)

    for name, fn in (("plan", cmd_plan), ("run", cmd_run)):
        p = sub.add_parser(name, help="生成提示词包" if name == "plan" else "顺序跑全部工作流")
        p.add_argument("text", nargs="?", default="", help="正面提示词：中文需求或英文提示词")
        p.add_argument("-n", "--negative", default="",
                       help="负面提示词（单独一栏，只进负面节点；留空＝用各工作流自带的负面）")
        p.add_argument("--ref", help="参考图路径（png/jpg）")
        p.add_argument("--only", help="只跑这几套，如 w1,w2")
        p.add_argument("--order", default="fast", choices=["fast", "registry"])
        p.add_argument("--seed", type=int)
        p.add_argument("--aspect", choices=["portrait", "landscape", "square"])
        p.add_argument("--batch", type=int, default=1)
        p.add_argument("--char-mode", choices=["canon", "ref", "custom", "none"])
        p.add_argument("--no-tagger", action="store_true", help="不给参考图跑 WD14")
        p.add_argument("--passthrough", action="store_true",
                       help="照抄提示词：不翻译、不重排、不补固定角色")
        if name == "run":
            p.add_argument("--timeout-scale", type=float, default=8)
            p.add_argument("--ref-denoise", type=float,
                           help="图生图 denoise 覆盖（0.35 很像参考图 / 0.55 默认 / 0.7 大改）")
        p.set_defaults(func=fn)

    p = sub.add_parser("tag", help="参考图反推 tag")
    p.add_argument("--ref", required=True)
    p.add_argument("--meta-only", action="store_true", help="只读 PNG 元数据")
    p.set_defaults(func=cmd_tag)

    p = sub.add_parser("open", help="在资源管理器打开出图目录（ComfyUI/output）")
    p.add_argument("--runs", action="store_true", help="改为打开本项目 out/runs")
    p.add_argument("--path", help="打开指定目录")
    p.set_defaults(func=cmd_open)

    p = sub.add_parser("serve", help="启动网页控制台（--host lan 可给别人用）")
    p.add_argument("--host", default=None,
                   help="127.0.0.1 = 只本机；lan / 0.0.0.0 = 同一网络的人都能开"
                        "（不给就用 pf.local.json 的 server_host）")
    p.add_argument("--port", type=int, default=None, help="默认 8199 或 pf.local.json 的 server_port")
    p.add_argument("--token", help="访问口令（也可设环境变量 PF_TOKEN 或写进 pf.local.json）")
    p.add_argument("--no-local-bypass", action="store_true",
                   help="连本机也要输口令（演示给别人看时更接近真实体验）")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("doctor", help="自检：路径 / ComfyUI / 工作流 / 模型齐不齐")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("setup", help="写 pf.local.json（ComfyUI 目录与地址）")
    p.add_argument("--comfy-root", help=r"ComfyUI 安装目录，如 D:\ComfyUI")
    p.add_argument("--comfy-host", help="ComfyUI 地址，默认 http://127.0.0.1:8188")
    p.add_argument("--host", help="顺带记住共享模式，如 lan")
    p.add_argument("--reset", action="store_true", help="清掉已有配置重写")
    p.set_defaults(func=cmd_setup)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
