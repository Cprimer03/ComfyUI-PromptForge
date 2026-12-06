# 命令与配置

所有命令都在项目根目录跑：`python pf.py <子命令>`（Windows 上也可以双击 `start.bat`）。

---

## 配置优先级

```
环境变量  >  pf.local.json  >  自动探测常见安装位置  >  默认值
```

`pf.local.json`（本机文件，不进仓库；模板见 `pf.local.json.example`）：

```json
{
  "comfy_root": "D:\\ComfyUI",
  "comfy_host": "http://127.0.0.1:8188",
  "server_host": "lan",
  "server_port": 8199,
  "token": "你的口令"
}
```

| 键 | 环境变量 | 作用 |
| --- | --- | --- |
| `comfy_root` | `PF_COMFY_ROOT` | ComfyUI 安装目录（读 `models/`、`output/`、`user/default/workflows/`） |
| `comfy_host` | `PF_COMFY_HOST` | ComfyUI 的 HTTP 地址 |
| `comfy_output` | `PF_COMFY_OUTPUT` | 出图目录，默认 `<comfy_root>/output` |
| `comfy_input` | `PF_COMFY_INPUT` | 输入目录（参考图拷进去），默认 `<comfy_root>/input` |
| `server_host` | — | `serve` 的默认监听地址，`lan` = 局域网可访问 |
| `server_port` | — | `serve` 的默认端口（8199） |
| `token` | `PF_TOKEN` | 网页口令 |

---

## 子命令

### `list`

```
python pf.py list [--only w1,w2]
```

一张表：顺序、代码、名称、来源（手写/自动识别）、家族、运行方式（自动/手动）、预估耗时、
能力标记、说明。`--only` 也认代码。

### `scan`

```
python pf.py scan [--write]
```

扫描 ComfyUI 工作流目录并识别槽位。不加 `--write` 只打印差异（新增 / 有改动 / 已删除 / 跳过及原因）；
加了才写 `promptforge/registry.generated.json` 和 `docs/工作流目录_自动.md`。

### `check`

```
python pf.py check [--refresh] [-v]
```

逐套把 UI 工作流转成 API 图，**不排队**。`OK` = 能直跑；`MANUAL` = 只能导出 JSON 手动 Queue；
`ERR` = 转换失败（退出码 2）。`--refresh` 重新拉 `/object_info`，`-v` 打印每个节点的入参。

### `plan` / `run`

```
python pf.py plan "雨夜霓虹街，撑伞回眸" -n "低质量, 水印"
python pf.py run  "雨夜霓虹街，撑伞回眸" -n "低质量, 水印" --only w1,W2 --seed 12345
```

| 参数 | 说明 |
| --- | --- |
| `text`（位置参数） | 正面提示词：中文需求或英文 tag 都行 |
| `-n/--negative` | 负面提示词，只进负面节点；留空 = 用各工作流自带的负面 |
| `--ref 路径` | 参考图；不给 `-n` 时也会用它反推 tag |
| `--only w1,w2` | 只跑这几套（认 id 和代码） |
| `--order fast\|registry` | `fast`（默认）先快后慢；`registry` 按注册表顺序 |
| `--seed N` | 固定种子；不给就随机，并写进 `manifest.json` |
| `--aspect portrait\|landscape\|square` | 覆盖画布尺寸（按家族给保守值） |
| `--batch N` | 每套跑几张（改画布节点的 batch 维度） |
| `--char-mode canon\|ref\|custom\|none` | 角色设定怎么来，见 [prompts.md](prompts.md) |
| `--no-tagger` | 参考图不跑 WD14，只读 PNG 元数据 |
| `--passthrough` | 原文直通：不翻译、不重排、不补角色 |
| `--timeout-scale N` | 单套超时倍数（默认 8，按预估耗时算） |
| `--ref-denoise 0.55` | 图生图 denoise 覆盖（0.35 很像原图 / 0.55 默认 / 0.7 大改） |

`plan` 只打印，不写文件也不排队 —— 调词阶段用它。

`run` 的产物目录：

```
out/runs/<run_id>/
  images/       从 ComfyUI/output 复制回来的成品
  ui/           改写后的 UI 工作流（manual 的那几套在这里，可拖进 GUI 点 Queue）
  api/          实际提交的 API 图（排查用）
  manifest.json 机器可读：每套的状态、耗时、种子、尺寸、提示词、错误
  prompts.md    人读的提示词包（正面/负面分段）
  index.html    联系表：图 + 提示词 + 状态徽标
```

### `tag`

```
python pf.py tag --ref refs/sample.png
python pf.py tag --ref refs/sample.png --meta-only
```

先读 PNG 里的 ComfyUI 元数据（`prompt` / `workflow` 文本块），读不到再走 WD14。
`--meta-only` 只打印元数据里的提示词。

### `serve`

```
python pf.py serve [--host lan] [--port 8199] [--token 口令] [--no-browser] [--no-local-bypass]
```

网页控制台。默认只听 `127.0.0.1`；`--host lan` 让同一网络的人开网页就能用（出图仍在你机器上）。
细节见 [share.md](share.md)。

### `open`

```
python pf.py open            # ComfyUI 出图目录
python pf.py open --runs     # 本项目的 out/runs
python pf.py open --path 目录
```

### `doctor`

```
python pf.py doctor
```

自检：Python、项目目录、配置文件、ComfyUI 目录与在线状态、显卡与版本、
每套工作流文件在不在、每套要的模型缺哪个。换机器 / 给别人之前先跑这个。

### `setup`

```
python pf.py setup --comfy-root "D:\ComfyUI" [--comfy-host http://127.0.0.1:8188] [--host lan] [--reset]
```

写 `pf.local.json`。`--reset` 清掉已有配置重写。

---

## 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 正常 |
| 1 | 运行期错误（ComfyUI 连不上、提交失败等） |
| 2 | `check` 有套转不成 API 图 |
