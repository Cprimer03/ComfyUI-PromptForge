# 工作流从哪来：注册表与自动识别

PromptForge 不内置任何工作流。它只认两处：

| 来源 | 文件 | 谁写 |
| --- | --- | --- |
| 自动识别 | `promptforge/registry.generated.json` | `python pf.py scan --write` |
| 手写注册表 | `promptforge/registry.builtin.json` | 你自己（可选） |

两个文件都在 `.gitignore` 里 —— 工作流文件、绝对路径、模型名都只留在本机。
`promptforge/registry.example.json` 是一份可直接抄的样板。

---

## 一、自动识别：`pf.py scan --write`

扫描 `ComfyUI/user/default/workflows/*.json`（以及项目里的 `workflows/`），对每个文件做启发式识别：

| 识别项 | 规则 |
| --- | --- |
| 正面提示词 | `CLIPTextEncode` 的 `text`；顺着 `ConditioningCombine` / `String Literal` / `PrimitiveNode` 往上游找真正喂词的那个节点；标题里带 negative / 负面 的算负面 |
| 负面提示词 | 同上，命中负面关键词的节点；没有就留空 |
| 采样器 | `KSampler*` / `KSamplerAdvanced`：节点 id + `seed` 下标 |
| 画布 | `EmptyLatentImage` / `EmptySD3LatentImage` / `EmptyFlux2LatentImage`：宽高下标 |
| 保存 | `SaveImage`：节点 id（只收没被旁路的） |
| 参考图 | `LoadImage`：节点 id（决定这套是不是「参考图工作流」） |
| LoRA | `LoraLoader` / `LoraLoaderModelOnly`：节点 id + 权重下标 |
| 家族 | 按 checkpoint / UNET / CLIP 名字猜 `anima` / `sdxl` / `krea2` / `moss` |
| 预估耗时 | 按家族 × 采样器数量 × 精修节点数量给一个粗估（只用于排序） |
| 缺模型 | 对照 `ComfyUI/models/**` 与 `/object_info` 的可选值，列出这套要而你没有的文件 |
| 能不能直跑 | 能转成 API 图 → `api`；含 SetNode / 动态子图 / 未注册节点 → `manual` |

`--write` 会同时刷新 `docs/工作流目录_自动.md`（按耗时排序的表，带来源、方式、状态）。
重扫是覆盖式的：删掉的工作流会标 `missing`，下次扫描后从目录里消失。

`manual` 不是失败：这套跑不了 API，但 PromptForge 仍然导出**提示词已经改好**的工作流 JSON，
放到 `out/runs/<run_id>/ui/`，你打开 ComfyUI 拖进去点 Queue 就行。

---

## 二、手写注册表：字段表

```json
{
  "workflows": [
    {
      "id": "w1",
      "code": "W1",
      "label": "示例-单段-立绘",
      "file": "sample-txt2img.json",
      "family": "anima",
      "dialect": "anima_full",
      "mode": "single",
      "desc": "单段提示词工作流 · 1024×1536",
      "pos": [12, 0],
      "neg": [13, 0],
      "latent": 14,
      "seeds": [15],
      "saves": [18],
      "ref": null,
      "lora": [20],
      "size": [1024, 1536],
      "est": 50,
      "nsfw": true,
      "nsfw_note": "判定依据，会显示在预览和目录里"
    }
  ]
}
```

| 字段 | 说明 |
| --- | --- |
| `id` | 唯一 id，`--only` 认它（小写） |
| `code` | 显示用短代码，`--only` 也认它（大小写不敏感） |
| `label` | 界面上显示的名字 |
| `file` | 工作流 JSON；先在项目 `workflows/` 找，再去 `ComfyUI/user/default/workflows/` |
| `family` | `anima` / `sdxl` / `krea2` / `moss`，决定安全画幅、默认负面、能力标记 |
| `dialect` | 提示词怎么写，见下表 |
| `mode` | `single` = 一个节点吃整段；`segments` = 选择器分段喂词 |
| `pos` / `neg` | 单段模式下的正面 / 负面节点：`[节点id, widgets_values下标]` |
| `targets` | 分段模式下每段写到哪：`{段名: [[节点id, 下标, "replace"\|"append"\|"outfit_clean"]]}` |
| `latent` | 画布节点 id（改宽高 / batch） |
| `seeds` | 采样器的 seed 下标列表：`[节点id]` → 写 `[seed, 下标0]`，同时把 `control_after_generate` 设成 `fixed` |
| `saves` | 要收的 `SaveImage` 节点 id |
| `ref` / `ref_targets` | 参考图 `LoadImage` 节点 id；`ref_targets` 是「要多处一起换图」时的列表 |
| `ref_driven` | 这套没有参考图就没意义（如 img2img），`run` 时会跳过并注明 |
| `denoise` | `[节点id, 下标]`，配 `--ref-denoise` 覆盖图生图强度 |
| `lora` | 角色 LoRA 节点 id；换装/参考图时自动降权 |
| `size` | 默认 `[宽, 高]` |
| `est` | 预估耗时（秒），只影响排队顺序 |
| `nsfw` | `true` / `false` / 省略（= 未测）。决定标记与名字后缀 |
| `nsfw_note` | 判定依据的文字，写清楚下次不用重新试 |

### 方言（`dialect`）怎么选

| 方言 | 写给谁 | 行为 |
| --- | --- | --- |
| `anima_full` | 单段 tag 工作流 | 八段式整段重写：质量 → 主体 → 角色 → 外观 → 服装 → 细节 → 姿势 → 一致性 |
| `anima_turbo` | 蒸馏 Turbo 套 | 同上但压到 40 tag 内，避免蒸馏把细节吃掉 |
| `anima_segments` | 选择器 / 分段工作流 | 只改「有意见」的段，其余保留作者原设定 |
| `anima_scene_ref` | RefAdapter 参考图定脸 | 只写场景/动作/镜头，不写角色外观（外观由参考图给） |
| `krea2` | CFG 1 蒸馏 + 画师 LoRA | 自然语言长句，负向是 `ConditioningZeroOut`，所以不写负面 |
| `moss` | MOSS / 长句文本编码器 | 英文段落：介质 → 主体 → 服装 → 场景 → 光 → 色调 → 构图 |
| `moss_img2img` | 同上 + 参考图 | 只描述「要变成什么样」，提示词末尾要求保留构图与布光 |
| `tag_append` | 别人的工作流，只想加场景 | 只追加场景/动作/服装/光影，画师 tag 与角色 tag 全保留 |
| `ext_prompt` | 自动识别出来的外部工作流 | 默认追加；你要成人向画面时改成整段替换（否则作者的衣服/场景词会跟它打架） |

### 命名约定

```
nsfw=true   →  <使用的模型>-<特色>-nsfw
nsfw=false  →  <使用的模型>-<特色>
```

名字只是标签，`scan` 生成的外部工作流按家族给默认值（`config.NSFW_BY_FAMILY`），
没见过的家族标「未测」，你确认后在手写注册表里写死即可。

---

## 三、加一套新工作流的最短路径

1. 把工作流存进 ComfyUI 的 `user/default/workflows/`（GUI 里能看见即可）；
2. `python pf.py scan --write` → 出现在 `list` 里，`desc` 会写「外部 · 家族 · 正面 N 段」；
3. `python pf.py plan "一句话" --only <它的代码>` 看它收到的词；
4. 不满意就把它抄进 `registry.builtin.json`，改 `dialect` / `targets` / `size`，再 `plan` 验证。
