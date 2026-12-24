# MirrorX 组织 / 作者图标来源与许可

本目录收录 MirrorX 模型页「常用模型组织 / 厂商图标」，独立于 `public/families/` 的模型家族图标。
共 **48** 个自包含 SVG，全部随仓库分发，运行时不依赖 CDN、外网或新增 npm 依赖。

- 生成 / 核对日期：2026-12-24（Asia/Shanghai）
- 上游包版本：`@lobehub/icons-static-svg@1.107.0`（MIT）、`simple-icons@16.41.0`（CC0-1.0）、`simple-icons@13.21.0`（CC0-1.0，仅向 `salesforce` 提供兼容来源）
- 代码入口：`frontend/src/lib/orgIcons.ts` → `ORG_ICON_MAP` / `orgIcon(authorOrRepo)` / `orgInitial(authorOrRepo)`
- 校验脚本：`frontend/scripts/verify-org-icons.mjs`（XML 可解析、无外链、映射与文件一致、别名命中/不误命中）

## 一、统一处理说明（对上游 SVG 的修改）

所有上游 SVG 均由 npm 发布包（通过 `npm pack` 下载）解包取得，没有在运行时引用外链。为在浅色 / 暗色主题与 `<img>` 中保持清晰，统一做了以下**格式与配色归一化**，不重绘、不拼接、不伪造任何品牌路径：

1. 仅保留上游的路径 / 形状 / 渐变定义（原样保留所有 `d`、`transform`、渐变与 `fill-rule`），移除上游 `<title>`、`<desc>` 与 `width="1em"`、`height="1em"`、`style="flex:none;line-height:1"` 等展示属性，并写入本地的无障碍 `<title>` / `aria-label`。
2. 输出统一为 `viewBox="0 0 48 48"`、`width="48"`、`height="48"`：glyph 等比缩放并居中在 30×30 的区域内。
3. 图标自带一个柔和的浅色圆角底块（`#F3F4F6`，圆角 11.25，描边 `#DCE3EA`），因此放在浅色或暗色 UI 上均清晰，不依赖 UI 再套一层背景；若宿主已有自己的底块，建议直接以 20–28px 显示，无需重复叠加。
4. 仅单色（`currentColor`）图标把颜色固定为墨色 `#111827`：原文件在 `<img>` 中会继承默认黑色，暗色主题下不可读。彩色变体保留原品牌色（含渐变）；少数彩色变体内部仍混用 `currentColor` 的，将其固定为 `#111827`。
5. `simple-icons` 的图标本体只有单色路径、无填充声明：`databricks`、`salesforce`、`xiaomi` 分别以其公开品牌主色 `#FF3621`、`#00A1E0`、`#FF6900` 填充，形状未改。
6. 每个 `<svg>` 均为独立文档，不含 `<script>`、`<image>`、`<foreignObject>`、事件属性或外部 `href`；渐变引用均为文档内 `url(#…)`。

## 二、许可与商标声明

- **@lobehub/icons-static-svg**：MIT License，Copyright (c) 2023 LobeHub；许可全文见 [LICENSE.lobehub.txt](./LICENSE.lobehub.txt)。上游项目：<https://github.com/lobehub/lobe-icons>。
- **simple-icons**：CC0 1.0 Universal（公有领域贡献）；许可全文见 [LICENSE.simple-icons.txt](./LICENSE.simple-icons.txt)。上游项目：<https://github.com/simple-icons/simple-icons>。当前版本 16.41.0；`salesforce` 取自仍包含该图标的 13.21.0（同为 CC0-1.0）。
- **商标权不随代码许可转让**：上述许可覆盖 SVG 图形文件的版权；各组织的名称、商标与品牌标识归各自权利人所有，此处仅用于在 MirrorX 中标识模型来源 / 组织归属（名义性使用）。如需移除某个品牌图标，删除对应 SVG、TS 中该组别名和本表对应行即可，UI 会自动走通用首字母兜底。

## 三、图标清单（文件 → 组织 → 上游来源 / 许可）

| 本地文件 | 组织 / 品牌（及主要代表作者） | 上游包 · 文件 | 来源 URL | 许可 | 归一化备注 |
| --- | --- | --- | --- | --- | --- |
| [`meta.svg`](./meta.svg) | Meta | `@lobehub/icons-static-svg@1.107.0` · `meta-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/meta-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`mistral.svg`](./mistral.svg) | Mistral AI | `@lobehub/icons-static-svg@1.107.0` · `mistral-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/mistral-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`apple.svg`](./apple.svg) | Apple | `@lobehub/icons-static-svg@1.107.0` · `apple.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/apple.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`google.svg`](./google.svg) | Google | `@lobehub/icons-static-svg@1.107.0` · `google-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/google-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`deepmind.svg`](./deepmind.svg) | Google DeepMind | `@lobehub/icons-static-svg@1.107.0` · `deepmind-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/deepmind-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`microsoft.svg`](./microsoft.svg) | Microsoft | `@lobehub/icons-static-svg@1.107.0` · `microsoft-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/microsoft-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`anthropic.svg`](./anthropic.svg) | Anthropic | `@lobehub/icons-static-svg@1.107.0` · `anthropic.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/anthropic.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`openai.svg`](./openai.svg) | OpenAI | `@lobehub/icons-static-svg@1.107.0` · `openai.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/openai.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`nvidia.svg`](./nvidia.svg) | NVIDIA | `@lobehub/icons-static-svg@1.107.0` · `nvidia-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/nvidia-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`huggingface.svg`](./huggingface.svg) | Hugging Face | `@lobehub/icons-static-svg@1.107.0` · `huggingface-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/huggingface-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`modelscope.svg`](./modelscope.svg) | ModelScope | `@lobehub/icons-static-svg@1.107.0` · `modelscope-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/modelscope-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`qwen.svg`](./qwen.svg) | Qwen | `@lobehub/icons-static-svg@1.107.0` · `qwen-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/qwen-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`alibaba.svg`](./alibaba.svg) | Alibaba | `@lobehub/icons-static-svg@1.107.0` · `alibaba-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/alibaba-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`baidu.svg`](./baidu.svg) | Baidu ERNIE | `@lobehub/icons-static-svg@1.107.0` · `baidu-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/baidu-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`bytedance.svg`](./bytedance.svg) | ByteDance | `@lobehub/icons-static-svg@1.107.0` · `bytedance-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/bytedance-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`doubao.svg`](./doubao.svg) | Doubao | `@lobehub/icons-static-svg@1.107.0` · `doubao-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/doubao-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`tencent.svg`](./tencent.svg) | Tencent | `@lobehub/icons-static-svg@1.107.0` · `tencent-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/tencent-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`hunyuan.svg`](./hunyuan.svg) | Hunyuan | `@lobehub/icons-static-svg@1.107.0` · `hunyuan-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/hunyuan-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`huawei.svg`](./huawei.svg) | Huawei | `@lobehub/icons-static-svg@1.107.0` · `huawei-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/huawei-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`deepseek.svg`](./deepseek.svg) | DeepSeek | `@lobehub/icons-static-svg@1.107.0` · `deepseek-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/deepseek-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`zhipu.svg`](./zhipu.svg) | Zhipu AI (Z.ai / GLM) | `@lobehub/icons-static-svg@1.107.0` · `zhipu-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/zhipu-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`chatglm.svg`](./chatglm.svg) | ChatGLM (THUDM) | `@lobehub/icons-static-svg@1.107.0` · `chatglm-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/chatglm-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`kimi.svg`](./kimi.svg) | Kimi (Moonshot AI) | `@lobehub/icons-static-svg@1.107.0` · `kimi-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/kimi-color.svg) | MIT | 彩色变体，其中 `currentColor` 固定为 #111827，保留原品牌色 |
| [`minimax.svg`](./minimax.svg) | MiniMax | `@lobehub/icons-static-svg@1.107.0` · `minimax-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/minimax-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`xai.svg`](./xai.svg) | xAI | `@lobehub/icons-static-svg@1.107.0` · `xai.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/xai.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`cohere.svg`](./cohere.svg) | Cohere | `@lobehub/icons-static-svg@1.107.0` · `cohere-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/cohere-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`stability.svg`](./stability.svg) | Stability AI | `@lobehub/icons-static-svg@1.107.0` · `stability-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/stability-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`baai.svg`](./baai.svg) | BAAI | `@lobehub/icons-static-svg@1.107.0` · `baai.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/baai.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`internlm.svg`](./internlm.svg) | InternLM (Shanghai AI Lab) | `@lobehub/icons-static-svg@1.107.0` · `internlm-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/internlm-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`jina.svg`](./jina.svg) | Jina AI | `@lobehub/icons-static-svg@1.107.0` · `jina.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/jina.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`ai2.svg`](./ai2.svg) | Ai2 (Allen Institute for AI) | `@lobehub/icons-static-svg@1.107.0` · `ai2-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/ai2-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`snowflake.svg`](./snowflake.svg) | Snowflake | `@lobehub/icons-static-svg@1.107.0` · `snowflake-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/snowflake-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`databricks.svg`](./databricks.svg) | Databricks | `simple-icons@16.41.0` · `databricks.svg` | [上游 SVG](https://unpkg.com/simple-icons@16.41.0/icons/databricks.svg) | CC0-1.0 | 上游为单色路径；按品牌主色 #FF3621 着色 |
| [`perplexity.svg`](./perplexity.svg) | Perplexity | `@lobehub/icons-static-svg@1.107.0` · `perplexity-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/perplexity-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`salesforce.svg`](./salesforce.svg) | Salesforce | `simple-icons@13.21.0` · `salesforce.svg` | [上游 SVG](https://unpkg.com/simple-icons@13.21.0/icons/salesforce.svg) | CC0-1.0 | 上游为单色路径；按品牌主色 #00A1E0 着色（该图标在当前 16.x 中已移除，故取自已发布且同为 CC0 的 13.21.0） |
| [`zeroone.svg`](./zeroone.svg) | 01.AI (Yi) | `@lobehub/icons-static-svg@1.107.0` · `zeroone-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/zeroone-color.svg) | MIT | 彩色变体，其中 `currentColor` 固定为 #111827，保留原品牌色 |
| [`stepfun.svg`](./stepfun.svg) | StepFun | `@lobehub/icons-static-svg@1.107.0` · `stepfun-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/stepfun-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`skywork.svg`](./skywork.svg) | Skywork AI | `@lobehub/icons-static-svg@1.107.0` · `skywork-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/skywork-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`xiaomi.svg`](./xiaomi.svg) | Xiaomi | `simple-icons@16.41.0` · `xiaomi.svg` | [上游 SVG](https://unpkg.com/simple-icons@16.41.0/icons/xiaomi.svg) | CC0-1.0 | 上游为单色路径；按品牌主色 #FF6900 着色 |
| [`iflytek.svg`](./iflytek.svg) | iFlytek | `@lobehub/icons-static-svg@1.107.0` · `iflytekcloud-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/iflytekcloud-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`vidu.svg`](./vidu.svg) | Vidu (Shengshu) | `@lobehub/icons-static-svg@1.107.0` · `vidu-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/vidu-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`bfl.svg`](./bfl.svg) | Black Forest Labs | `@lobehub/icons-static-svg@1.107.0` · `bfl.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/bfl.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`tii.svg`](./tii.svg) | Technology Innovation Institute | `@lobehub/icons-static-svg@1.107.0` · `tii-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/tii-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`baichuan.svg`](./baichuan.svg) | Baichuan AI | `@lobehub/icons-static-svg@1.107.0` · `baichuan-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/baichuan-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`antgroup.svg`](./antgroup.svg) | Ant Group | `@lobehub/icons-static-svg@1.107.0` · `antgroup-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/antgroup-color.svg) | MIT | 彩色变体（含渐变/裁剪定义），保留原品牌色 |
| [`ling.svg`](./ling.svg) | Ling (Inclusion AI) | `@lobehub/icons-static-svg@1.107.0` · `ling-color.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/ling-color.svg) | MIT | 彩色变体，保留原品牌色 |
| [`liquid.svg`](./liquid.svg) | Liquid AI | `@lobehub/icons-static-svg@1.107.0` · `liquid.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/liquid.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |
| [`nousresearch.svg`](./nousresearch.svg) | Nous Research | `@lobehub/icons-static-svg@1.107.0` · `nousresearch.svg` | [上游 SVG](https://unpkg.com/@lobehub/icons-static-svg@1.107.0/icons/nousresearch.svg) | MIT | 单色（`currentColor`）glyph 固定为墨色 #111827，置于浅色底块 |

> 说明：表中「组织 / 品牌」一列以 TS 别名表为准；完整别名见 `frontend/src/lib/orgIcons.ts` 的 `ORG_ICON_MAP`。每个图标文件均为 48×48 viewBox 的自包含 SVG，约 0.5–20 KB。

## 四、品牌代理与覆盖边界（避免误解）

以下组织在我们采用的公开图标包中没有独立的官方企业标志，因此采用其**公开的模型 / 产品品牌标识**作代理；它们不是伪造的官方企业 logo，也不代表这些品牌只做该产品：

- **THUDM（智谱 AI / Z.ai / GLM）**：`chatglm.svg` 使用 THUDM / 智谱的 ChatGLM 品牌标识代表 `thudm`、`thu-dm` 等作者；`zhipu.svg` 使用 Zhipu 图标代表 `zhipu`、`ZhipuAI`、`zai-org`、`Z.ai` 等。
- **Shanghai AI Lab / 上海人工智能实验室**：这里没有独立的实验室图标，`internlm.svg` 使用该实验室的 InternLM 模型品牌标识，覆盖 `internlm`、`InternLM`、`InternVL`、`OpenGVLab`、`Shanghai_AI_Laboratory` 等作者。
- **Shengshu / 生数科技**：这里没有独立的企业图标，`vidu.svg` 使用其 Vidu 模型品牌标识，覆盖 `ShengshuAI`、`shengshu`、`vidu` 等。
- **iFlytek / 科大讯飞**：使用其开放平台 `iflytekcloud` 的彩色标识，覆盖 `iFlytek`、`xfyun`、`xunfei` 等作者。
- **Inclusion AI**：`ling.svg` 使用其开源的 Ling 模型品牌标识，覆盖 `inclusionAI`、`Ling` 等；集团层面另有 `antgroup.svg` 对应 `Ant Group`。
- **ByteDance**：`bytedance.svg` 为公司标识；`doubao.svg` 为豆包模型品牌，分别覆盖 `ByteDance` / `ByteDance-Seed` 与 `Doubao` 等作者。
- **Tencent**：`tencent.svg` 为腾讯标识，`hunyuan.svg` 为混元模型标识；`Tencent-Hunyuan` 归到腾讯标识，`hunyuan` 归到混元标识。
- **Alibaba**：`alibaba.svg` 为阿里巴巴标识，`qwen.svg` 为通义千问标识；`Qwen`、`Tongyi-MAI`、`Tongyi` 等归到 Qwen 标识。
- **Google DeepMind**：`deepmind.svg` 使用 DeepMind 标识覆盖 `google-deepmind`，其余 `google` 系作者使用 `google.svg`。

### 暂无图标、由代码兜底的组织（`orgIcon()` 返回 `null`）

以下组织在 `@lobehub/icons-static-svg@1.107.0`、`simple-icons@16.41.0` 以及 Iconify 检索中均未找到可明确追溯许可的品牌图标；不伪造 logo，由调用方用 `orgInitial()` 的首字母浅色圆角块兜底：

- **Nomic**（`nomic-ai`、`nomic` 等）
- **EleutherAI**（`eleutherai`、`eleuther` 等）
- **BigScience**（`bigscience`、`bigcode` 等；BigCode 为 BigScience 与 ServiceNow 的联合项目）
- **OpenBMB**（`openbmb`、`ModelBest` 等）

其他未列入别名的作者同样返回 `null`，不会出现错误的品牌归属。若后续找到带清晰许可的官方 SVG，按本文件同样流程加入 `public/orgs/`、`ORG_ICON_MAP` 与本表即可。

## 五、复现 / 核对方法

```powershell
# 1) 取得上游包（仅生成时一次性下载，不写入 package.json）
npm pack @lobehub/icons-static-svg@1.107.0
npm pack simple-icons@16.41.0
npm pack simple-icons@13.21.0
# 2) 解包后核对本目录 SVG 可解析、映射完整、别名行为正确（仓库内自带脚本）
cd frontend
node scripts/verify-org-icons.mjs
```

来源列中的 unpkg 链接指向与 npm 发布包完全一致的版本与文件路径（也可换用 `https://registry.npmjs.org/@lobehub/icons-static-svg/-/icons-static-svg-1.107.0.tgz`、`https://registry.npmjs.org/simple-icons/-/simple-icons-16.41.0.tgz`、`https://registry.npmjs.org/simple-icons/-/simple-icons-13.21.0.tgz` 直接下载）。
