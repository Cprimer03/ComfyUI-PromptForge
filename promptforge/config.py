"""路径、ComfyUI 地址、工作流节点槽位注册表。

工作流来自两处，都放在 promptforge/ 下：
  registry.builtin.json    手写注册表（可选，本仓库不附带 —— 换成你自己的套数）
  registry.generated.json  `python pf.py scan --write` 自动识别出来的工作流

每个工作流条目：
  id/code/label   标识与显示名
  file            workflows/ 下的 UI JSON（找不到会去 ComfyUI/user/default/workflows 找）
  mode            single = 一个 CLIPTextEncode 吃整段提示词
                  segments = 选择器节点分段喂词
  targets         segments 模式下 {段名: [(节点id, widgets_values下标, replace|append)]}
  pos/neg         单段模式的正面 / 负面节点 (id, 下标)
  latent          画布节点 id（EmptyLatentImage / EmptyFlux2LatentImage）
  seeds           KSampler 的 seed 下标列表
  saves           启用的 SaveImage 节点 id
  ref             LoadImage 节点 id（参考图工作流）
  lora            角色 LoRA 的 LoraLoader 节点 id（换装时降权重）
  size            默认 (宽, 高)
  order_fast      先快后慢的执行位次
  dialect         提示词方言：anima_full / anima_turbo / anima_segments /
                  anima_scene_ref / krea2 / moss / moss_img2img / tag_append / ext_prompt
  family          底模家族：anima / sdxl / krea2 / moss —— 决定安全画幅与提示词写法
  nsfw            这套底模/LoRA 组合实测能不能出成人向内容；决定工作流名带不带 -nsfw
  nsfw_note       判定依据（写在预览和目录里，免得下次忘了为什么）

命名约定：
  nsfw=True   →  <使用的模型>-<特色>-nsfw
  nsfw=False  →  <使用的模型>-<特色>
"""

import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / "workflows"
OUT_DIR = ROOT / "out"
RUNS_DIR = OUT_DIR / "runs"
REF_DIR = ROOT / "refs"
UPLOAD_DIR = REF_DIR / "uploads"
CACHE_DIR = ROOT / "promptforge" / "cache"

# ---------------------------------------------------------------- 本机环境
# 换机器 / 给别人用时不用改代码：优先级 环境变量 > 项目根 pf.local.json > 自动探测 > 默认值
#   pf.local.json: {"comfy_root": "D:\\ComfyUI", "comfy_host": "http://127.0.0.1:8188"}
LOCAL_CONFIG_PATH = ROOT / "pf.local.json"

DEFAULT_COMFY_ROOT = ""       # 空 = 先按常见安装位置探测；要固定就 pf.py setup --comfy-root
DEFAULT_COMFY_HOST = "http://127.0.0.1:8188"


def local_overrides():
    """读项目根的 pf.local.json（没有/坏了就当空）。"""
    try:
        data = json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


OVERRIDES = local_overrides()


def setting(env_name, key, default):
    """环境变量 > pf.local.json > 默认值。"""
    value = os.environ.get(env_name) or OVERRIDES.get(key) or default
    return str(value)


def _probe_roots():
    """没显式配置时，按常见安装位置猜一个能用的 ComfyUI。"""
    cands = []
    if DEFAULT_COMFY_ROOT:
        cands.append(pathlib.Path(DEFAULT_COMFY_ROOT))
    cands += [
        pathlib.Path(r"D:\ComfyUI"),
        pathlib.Path(r"C:\ComfyUI"),
        pathlib.Path(r"D:\Comfyui\ComfyUI"),
        pathlib.Path.home() / "ComfyUI",
        ROOT / "ComfyUI",
        ROOT.parent / "ComfyUI",
    ]
    for p in cands:
        try:
            if (p / "main.py").is_file() or (p / "output").is_dir():
                return p
        except OSError:
            continue
    return pathlib.Path.home() / "ComfyUI"


def comfy_root_is_explicit():
    return bool(os.environ.get("PF_COMFY_ROOT") or OVERRIDES.get("comfy_root"))


COMFY_ROOT = pathlib.Path(setting("PF_COMFY_ROOT", "comfy_root", "")) if comfy_root_is_explicit() else _probe_roots()
COMFY_OUTPUT = pathlib.Path(setting("PF_COMFY_OUTPUT", "comfy_output", str(COMFY_ROOT / "output")))
COMFY_INPUT = pathlib.Path(setting("PF_COMFY_INPUT", "comfy_input", str(COMFY_ROOT / "input")))
HOST = setting("PF_COMFY_HOST", "comfy_host", DEFAULT_COMFY_HOST).rstrip("/")


# ---------------------------------------------------------------- 可选的角色锚点
# character.json（本仓库不附带）：固定角色注入用的 anchor / appearance / clothing /
# pose / negative / palette。没有这个文件 = 不注入任何角色设定，原样吃用户提示词。
CHARACTER_PATH = ROOT / "character.json"


def load_character():
    """读角色锚点；没有/读坏了返回空字典。"""
    try:
        data = json.loads(CHARACTER_PATH.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


CHARACTER = load_character()


def write_local_config(comfy_root=None, comfy_host=None, keep_existing=True):
    """写 pf.local.json —— 别人在自己机器上一条命令就能对上路径。"""
    data = local_overrides() if keep_existing else {}
    if comfy_root:
        data["comfy_root"] = str(comfy_root)
    if comfy_host:
        data["comfy_host"] = str(comfy_host)
    LOCAL_CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return LOCAL_CONFIG_PATH


def env_summary():
    """给 doctor / 页面用：当前这套到底连哪、读哪个目录。"""
    return {
        "python": os.sys.version.split()[0],
        "comfy_root": str(COMFY_ROOT),
        "comfy_root_exists": COMFY_ROOT.is_dir(),
        "comfy_root_explicit": comfy_root_is_explicit(),
        "comfy_output": str(COMFY_OUTPUT),
        "comfy_output_exists": COMFY_OUTPUT.is_dir(),
        "comfy_host": HOST,
        "project_root": str(ROOT),
        "workflows": str(WORKFLOW_DIR),
        "local_config": str(LOCAL_CONFIG_PATH) if LOCAL_CONFIG_PATH.exists() else None,
    }

# 工作流来源：手写注册表（可选）+ scan 自动识别的外部工作流
BUILTIN_PATH = pathlib.Path(__file__).with_name("registry.builtin.json")
GENERATED_PATH = pathlib.Path(__file__).with_name("registry.generated.json")


def _load_registry_file(path):
    """读注册表 JSON；不存在或读坏了当空列表。"""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    items = data.get("workflows", []) if isinstance(data, dict) else data
    return [w for w in items if isinstance(w, dict) and w.get("id")]


# 手写注册表：本仓库不附带。删掉这个文件 = 只用 scan 自动识别的结果
REGISTRY = _load_registry_file(BUILTIN_PATH)

# 执行顺序预设（先快后慢，先看到结果再加码）：手写注册表按文件里的顺序排
ORDER_REGISTRY = [w["id"] for w in REGISTRY]
ORDER_FAST = ORDER_REGISTRY

# 能力标记（按底模家族给默认值，写死在注册表里的条目以自己的 nsfw 字段为准）
#   anima / sdxl / moss     实测能出
#   krea2                  CFG1 蒸馏 + 多个画师 LoRA，抬 CFG 就崩，基本出不来
NSFW_BY_FAMILY = {"anima": True, "sdxl": True, "moss": True, "krea2": False}
NSFW_SUFFIX = "-nsfw"


def nsfw_by_family(family):
    """外部工作流用：家族能出 NSFW 就给 True，没见过的家族返回 None（未测）。"""
    return NSFW_BY_FAMILY.get(str(family or "").lower())


def nsfw_supported(entry):
    """这套工作流能不能出 NSFW；None = 没测过（外部新工作流）。"""
    if "nsfw" in entry:
        return bool(entry["nsfw"])
    return nsfw_by_family(entry.get("family"))


def nsfw_name(model, feature, nsfw):
    """命名规则：支持 → 模型-特色-nsfw；不支持 → 模型-特色。"""
    return f"{model}-{feature}{NSFW_SUFFIX if nsfw else ''}"


def load_generated():
    """自动检测出来的外部工作流（discovery 写入）。"""
    if not GENERATED_PATH.exists():
        return []
    try:
        data = json.loads(GENERATED_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = data.get("workflows", data if isinstance(data, list) else [])
    return [w for w in items if isinstance(w, dict) and w.get("id")]


def all_workflows(include_unusable=False):
    out = list(REGISTRY)
    seen = {w["id"] for w in out}
    for w in load_generated():
        if w["id"] in seen:
            continue
        seen.add(w["id"])
        out.append(w)
    if not include_unusable:
        out = [w for w in out if w.get("usable", True)]
    return out


def by_id():
    return {w["id"]: w for w in all_workflows(include_unusable=True)}


def ensure_dirs():
    for d in (OUT_DIR, RUNS_DIR, UPLOAD_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def run_order(mode="fast", only=None):
    """返回要执行的工作流条目列表。

    fast     = 按预估耗时升序（先快后慢）
    registry = 手写注册表按文件顺序，外部工作流接在后面
    """
    ws = all_workflows()
    if isinstance(only, str):
        only = [x.strip() for x in only.split(",") if x.strip()]
    if only:
        # --only 既认 id（w1）也认代码（W1），大小写不敏感
        want = {str(x).strip().lower() for x in only}
        ws = [w for w in ws
              if w["id"].lower() in want or str(w.get("code", "")).lower() in want]
    if mode == "fast":
        ws.sort(key=lambda w: (1 if w.get("run_mode") == "manual" else 0, w.get("est") or 60))
    else:
        base_pos = {wid: i for i, wid in enumerate(ORDER_REGISTRY)}
        ws.sort(key=lambda w: (0, base_pos.get(w["id"], 99)) if w["id"] in base_pos
                else (1, w.get("order", 999)))
    return ws
