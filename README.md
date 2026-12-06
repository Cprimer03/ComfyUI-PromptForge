# ComfyUI-PromptForge

> **ComfyUI workflows + PromptForge: run all your workflows from one prompt (Anima / Silvermoon / Krea2 / MOSS)**

一句话：**你只写一次提示词，PromptForge 把它翻译成每套 ComfyUI 工作流各自吃得下的写法，再按「先快后慢」自动排队跑完整批，最后收图、出清单和联系表。**

![python](https://img.shields.io/badge/python-3.9%2B-3776ab)
![deps](https://img.shields.io/badge/dependencies-none-brightgreen)
![platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![license](https://img.shields.io/badge/license-MIT-blue)

---

## About

ComfyUI 里的工作流越多，重复劳动越离谱：同一句「雨夜霓虹街，撑伞回眸」，
Anima 系要 tag 串，Krea2 要自然语言长句，MOSS 要「介质 → 主体 → 服装 → 场景 → 光 → 构图」的段落，
分段选择器那几套还只能改指定槽位。于是每加一套工作流，就多一份手工改词、点 Queue、收图、比图的工作。

PromptForge 把这段流程做成一条流水线：

```
一句中文 / 一张参考图
        │
        ├─ 解析：中文词表 → 维度（外观 / 服装 / 姿势 / 镜头 / 光 / 场景 / 画师 / 负面）
        │
        ├─ 编排：按每套工作流自己的「方言」生成提示词包
        │        Anima 单段 · Anima 分段选择器 · 参考图定脸 · Krea2 长句 · MOSS 段落 · 外部工作流追加
        │
        ├─ 改写：只动该动的节点（提示词 / 画布尺寸 / seed / LoRA 权重 / 参考图），其余原样
        │
        ├─ 排队：先快后慢全跑一遍，ComfyUI 一次只吃一个任务也不会堵
        │
        └─ 收尾：图片 + manifest.json + prompts.md + index.html 联系表，落在 out/runs/<时间戳>/
```

**本仓库不带任何工作流**：`workflows/`、`promptforge/registry.builtin.json`、
`promptforge/registry.generated.json`、`character.json` 全在 `.gitignore` 里 ——
仓库里只有引擎，没有工作流、没有本机路径、没有模型清单。
克隆下来第一件事是 `pf.py scan --write`，把你自己的 ComfyUI 工作流收进来：
**有几套跑几套**，这个数字只存在于你自己的机器上。

| | |
| --- | --- |
| 输入 | 一句中文 / 一段英文 tag / 一张参考图（自动读 PNG 元数据或跑 WD14 反推） |
| 输出 | 每套工作流各自命中的提示词 + 改写后的工作流 JSON + 出图 + `manifest.json` / `prompts.md` / `index.html` |
| 依赖 | 纯 Python 标准库，不装任何包；只要一个能开的 ComfyUI |
| 不碰 | 模型权重、ComfyUI 本体、你的工作流文件内容（只改提示词/尺寸/seed 这些槽位） |

---

## 它替你做的四件事

1. **一句输入，N 份提示词** —— 中文需求先过词表拆成维度，再按方言重组：
   单段 tag 串、分段选择器只改「有意见」的那几段、Krea2 的自然语言、MOSS 的英文段落。
2. **改写只落在该改的节点** —— 从 UI 工作流反查 prompt / latent / seed / LoRA / LoadImage 槽位，
   其余节点与连线原样保留，出图参数还是作者那一套。
3. **批量顺序执行 + 自动收图** —— 按预估耗时升序排队（先出构图草稿，再上精修），
   跑完把图从 ComfyUI 的 `output/` 复制进 `out/runs/<run_id>/images/`，附时间、状态、错误。
4. **网页控制台** —— `pf.py serve` 起一个本地页面：正负提示词两栏、参考图上传、逐套预览、
   一键全跑、运行中实时日志、出图目录直接打开。

---

## 快速开始

```bash
git clone https://github.com/wangkc03/ComfyUI-PromptForge.git
cd ComfyUI-PromptForge

# 1) 告诉它 ComfyUI 装在哪（写进 pf.local.json，换机器不用改代码）
python pf.py setup --comfy-root "D:\ComfyUI"

# 2) 自检：路径 / ComfyUI 在线没 / 显卡 / 缺哪个模型
python pf.py doctor

# 3) 把 ComfyUI 里的工作流扫进来（ComfyUI 要先启动）
python pf.py scan --write

# 4) 看一眼排期，再只看提示词，最后开跑
python pf.py list
python pf.py plan "雨夜霓虹街，撑伞回眸" -n "低质量, 水印"
python pf.py run  "雨夜霓虹街，撑伞回眸" -n "低质量, 水印"
```

跑完：`out/runs/<run_id>/index.html` 是本次联系表，`manifest.json` 是机器可读的结果。

网页版：

```bash
python pf.py serve            # http://127.0.0.1:8199
```

Windows 上双击 `start.bat` 等价；要给别人用双击 `share-lan.bat`。

---

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `pf.py list [--only w1,w2]` | 列出工作流、来源（手写/自动识别）、家族、运行方式、预估耗时、能力标记 |
| `pf.py scan [--write]` | 扫描 ComfyUI 工作流目录，识别提示词/画布/采样/保存槽位；`--write` 写进注册表并刷新 `docs/工作流目录_自动.md` |
| `pf.py check [--refresh] [-v]` | 逐套验证「UI 工作流 → API 图」能不能转成功（不排队，只校验） |
| `pf.py plan "…" [-n 负面] [--ref 图] [--only …]` | 只打印每套工作流会收到的提示词，不跑图 |
| `pf.py run "…" [-n 负面] [--ref 图] [--only …] [--order fast\|registry] [--seed N] [--aspect …] [--batch N] [--ref-denoise 0.55] [--passthrough]` | 顺序全跑，收图，出清单 |
| `pf.py tag --ref 图 [--meta-only]` | 参考图反推 tag：先读 PNG 自带元数据，读不到再走 WD14 |
| `pf.py serve [--host lan] [--port 8199] [--token 口令]` | 网页控制台；`--host lan` + `--token` 可以给同一网络的人用 |
| `pf.py open [--runs] [--path 目录]` | 打开 ComfyUI 出图目录 / 本次运行目录 |
| `pf.py doctor` | 自检：配置、ComfyUI 在线状态、显卡、工作流文件在不在、缺哪个模型 |
| `pf.py setup --comfy-root 路径 [--comfy-host 地址] [--reset]` | 写 `pf.local.json` |

`--only` 同时认 id（`w1`）和代码（`W1`），大小写无所谓。
`--passthrough` = 照抄你的英文提示词，不翻译、不重排、不补任何角色设定。

---

## 工作流从哪来

PromptForge 不去猜你的工作流长什么样，它只有两个入口：

**① 自动识别（推荐）** —— `python pf.py scan --write`
扫描 `ComfyUI/user/default/workflows/`，找出正面/负面提示词节点（含选择器、字符串拼接、
PrimitiveNode 这类间接喂词），以及画布尺寸、KSampler seed、SaveImage、LoadImage、LoRA 节点。
识别结果写到 `promptforge/registry.generated.json`；转不成 API 图的（SetNode / 动态子图等）
标成 `manual`，仍然给你一份「提示词已经改好」的工作流 JSON，打开 GUI 点 Queue 就行。

**② 手写注册表** —— 照 `promptforge/registry.example.json` 写一份 `promptforge/registry.builtin.json`。
适合你想指定「这套用哪种方言改词」的场合（`anima_full` / `anima_turbo` / `anima_segments` /
`anima_scene_ref` / `krea2` / `moss` / `moss_img2img` / `tag_append` / `ext_prompt`），
字段含义见 [docs/workflows.md](docs/workflows.md)。

两份注册表都不随仓库发布 —— 你的工作流、你的路径、你的模型名，只留在你自己机器上。

---

## 目录结构

```
pf.py                      CLI 入口（list / scan / check / plan / run / tag / serve / doctor / setup）
start.bat                  双击起网页控制台
share-lan.bat              双击起局域网共享（带口令）
pf.local.json.example     ComfyUI 目录 / 地址的模板
character.example.json    可选的「固定角色锚点」模板（不写 = 不注入任何角色设定）
promptforge/
  config.py               路径、ComfyUI 地址、注册表加载、执行顺序
  comfy.py                ComfyUI HTTP 客户端 + UI 工作流 → API 图
  discovery.py            工作流自动识别（提示词槽位 / 画布 / 采样 / 保存 / 参考图 / LoRA）
  planner.py              中文提示词解析 + 各工作流的提示词方言
  patch.py                改写工作流节点（含负面词净化、按段替换/追加）
  runner.py               规划 → 改写 → 排队 → 收图 → 出清单 / 联系表
  server.py / webui.html  网页控制台（标准库 http.server，零前端构建）
  tagger.py               参考图反推（PNG 元数据 + WD14）
  lexicon.py              中文词表、场景库、tag 分类与冲突表
docs/
  workflows.md            注册表字段 + scan 的识别规则
  prompts.md              提示词解析与各方言的重组规则
  commands.md             所有命令与参数
  share.md                局域网 / 异地共享给别人用
```

运行产物（`out/`、`refs/`、`samples/`）与私有注册表都在 `.gitignore` 里，不会进仓库。

---

## 环境与已知限制

- **ComfyUI**：0.3.x 之后都行；`/object_info` 与 `/prompt`、`/history` 三个接口是全部依赖。
- **Python**：3.9+（实测 3.13 / 3.14），纯标准库。
- **显存**：流程本身不占显存；画幅覆盖按家族给的是保守值（Anima 832×1216、Krea2 896×1344、
  MOSS 832×1152），8G 卡能跑，想要更大自己改工作流。
- **转不成 API 的套**会标 `manual`：不是失败，是这类节点（SetNode / 动态子图 / 部分自定义节点）
  目前只能导出改好的 JSON 让你手动 Queue。
- **参考图工作流**没上传图时沿用工作流自带的 `LoadImage` 文件名，`plan` 里会写明这一点。
- **改词有边界**：`plan` 打印的就是最终会写进节点的内容，不满意先调 `plan`，别直接跑整批。

---

## 常见坑

| 现象 | 原因 / 处理 |
| --- | --- |
| `list` 是空的 | 还没扫：先启动 ComfyUI，再 `python pf.py scan --write` |
| `doctor` 说 ComfyUI 离线 | ComfyUI 没起，或 `pf.local.json` / `PF_COMFY_HOST` 指错端口 |
| 某套提示词没变 | 那套是 `manual` 或分段工作流，你这次没触发任何可改的维度（`plan` 的注解会写明） |
| 中文没生效 | SDXL 系不吃中文；MOSS / Krea2 的文本编码器吃，原句会保留在提示词末尾 |
| 图全糊 / 全是噪点 | 该套的 CFG 与步数是作者蒸馏过的，别在 `run` 之外手动抬 CFG |

---

## License

MIT，见 [LICENSE](LICENSE)。工作流文件、模型、LoRA 的版权归各自作者，本仓库不含也不分发它们。
