/**
 * 常用模型组织 / 作者的本地品牌图标。
 *
 * 背景：Hugging Face / ModelScope 等仓库的 repo_id 通常写作 `org/model`，
 * 但作者（author）并不总与模型家族一致（例如 `mistralai/Mistral-7B`、
 * `meta-llama/Llama-3.1-8B`、`apple/...`）。本模块按“作者 / 组织”提供
 * 与家族无关的品牌图标，供在线发现、模型库等卡片在家族图标之外优先使用。
 *
 * 约定：
 * - 只做精确别名匹配（大小写不敏感），并额外兼容空格、连字符、下划线和点的差异；
 *   不做子串 / 前缀匹配，所以 `my-meta-lab/foo`、`metallamas/foo` 不会命中 Meta。
 * - 返回的地址是 Vite `public/` 下的站内静态资源，运行时不请求外网、不读取远程图片。
 * - 每个 SVG 是自包含的 48×48 圆角浅色底块 + 品牌 glyph，浅色 / 暗色主题下都清晰，
 *   不依赖 `currentColor` 或 UI 主题变量；可直接放进 `<img src={icon} alt="" />`。
 * - 找不到图标时返回 `null`，由调用方回退到通用首字母占位（可用 {@link orgInitial}），
 *   不要为没有可用标识的组织伪造 logo。
 *
 * 图标来源、版本、链接与许可见 `frontend/public/orgs/SOURCES.md`。
 */

/** 图标目录：Vite 会把 `frontend/public/orgs/*.svg` 原样发布到站点的 `/orgs/`。 */
const ORG_ICON_ROOT = '/orgs';

/**
 * 作者 / 组织别名（小写）→ 本地图标地址。
 *
 * 键为规范化后的精确作者名：裸 author（`Qwen`）与 repo_id（`Qwen/Qwen3-8B`）
 * 都可以作为 {@link orgIcon} 的输入。同一组织的常见拼写（`zhipuai` / `zai-org`、
 * `01-ai` / `01.ai`、`stabilityai` / `stability-ai` 等）指向同一文件。
 * 该表只读；新增组织时同时补充 `public/orgs/<slug>.svg` 与 SOURCES.md。
 */
export const ORG_ICON_MAP: Readonly<Record<string, string>> = Object.freeze({
  // Meta → /orgs/meta.svg
  'meta': `${ORG_ICON_ROOT}/meta.svg`,
  'meta-ai': `${ORG_ICON_ROOT}/meta.svg`,
  'metaai': `${ORG_ICON_ROOT}/meta.svg`,
  'meta-llama': `${ORG_ICON_ROOT}/meta.svg`,
  'metallama': `${ORG_ICON_ROOT}/meta.svg`,
  'facebook': `${ORG_ICON_ROOT}/meta.svg`,
  'facebookai': `${ORG_ICON_ROOT}/meta.svg`,
  'facebook-ai': `${ORG_ICON_ROOT}/meta.svg`,
  'facebookresearch': `${ORG_ICON_ROOT}/meta.svg`,

  // Mistral AI → /orgs/mistral.svg
  'mistral': `${ORG_ICON_ROOT}/mistral.svg`,
  'mistralai': `${ORG_ICON_ROOT}/mistral.svg`,
  'mistral-ai': `${ORG_ICON_ROOT}/mistral.svg`,

  // Apple → /orgs/apple.svg
  'apple': `${ORG_ICON_ROOT}/apple.svg`,
  'apple-ai': `${ORG_ICON_ROOT}/apple.svg`,
  'appleai': `${ORG_ICON_ROOT}/apple.svg`,

  // Google → /orgs/google.svg
  'google': `${ORG_ICON_ROOT}/google.svg`,
  'googleai': `${ORG_ICON_ROOT}/google.svg`,
  'google-ai': `${ORG_ICON_ROOT}/google.svg`,
  'google-research': `${ORG_ICON_ROOT}/google.svg`,
  'googleresearch': `${ORG_ICON_ROOT}/google.svg`,
  'googlebrain': `${ORG_ICON_ROOT}/google.svg`,
  'google-brain': `${ORG_ICON_ROOT}/google.svg`,

  // Google DeepMind → /orgs/deepmind.svg
  'deepmind': `${ORG_ICON_ROOT}/deepmind.svg`,
  'google-deepmind': `${ORG_ICON_ROOT}/deepmind.svg`,
  'googledeepmind': `${ORG_ICON_ROOT}/deepmind.svg`,

  // Microsoft → /orgs/microsoft.svg
  'microsoft': `${ORG_ICON_ROOT}/microsoft.svg`,
  'microsoft-ai': `${ORG_ICON_ROOT}/microsoft.svg`,
  'microsoftai': `${ORG_ICON_ROOT}/microsoft.svg`,
  'microsoftresearch': `${ORG_ICON_ROOT}/microsoft.svg`,
  'microsoft-research': `${ORG_ICON_ROOT}/microsoft.svg`,
  'msft': `${ORG_ICON_ROOT}/microsoft.svg`,

  // Anthropic → /orgs/anthropic.svg
  'anthropic': `${ORG_ICON_ROOT}/anthropic.svg`,
  'anthropic-ai': `${ORG_ICON_ROOT}/anthropic.svg`,
  'anthropicai': `${ORG_ICON_ROOT}/anthropic.svg`,

  // OpenAI → /orgs/openai.svg
  'openai': `${ORG_ICON_ROOT}/openai.svg`,
  'open-ai': `${ORG_ICON_ROOT}/openai.svg`,

  // NVIDIA → /orgs/nvidia.svg
  'nvidia': `${ORG_ICON_ROOT}/nvidia.svg`,
  'nvidia-ai': `${ORG_ICON_ROOT}/nvidia.svg`,
  'nvidiaai': `${ORG_ICON_ROOT}/nvidia.svg`,

  // Hugging Face → /orgs/huggingface.svg
  'huggingface': `${ORG_ICON_ROOT}/huggingface.svg`,
  'hugging-face': `${ORG_ICON_ROOT}/huggingface.svg`,
  'huggingfaceh4': `${ORG_ICON_ROOT}/huggingface.svg`,
  'huggingfacetb': `${ORG_ICON_ROOT}/huggingface.svg`,
  'huggingfacem4': `${ORG_ICON_ROOT}/huggingface.svg`,

  // ModelScope → /orgs/modelscope.svg
  'modelscope': `${ORG_ICON_ROOT}/modelscope.svg`,
  'modelscope-ai': `${ORG_ICON_ROOT}/modelscope.svg`,
  'modelscopeai': `${ORG_ICON_ROOT}/modelscope.svg`,
  'ai-modelscope': `${ORG_ICON_ROOT}/modelscope.svg`,
  'aimodelscope': `${ORG_ICON_ROOT}/modelscope.svg`,

  // Qwen → /orgs/qwen.svg
  'qwen': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwenlm': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwen-lm': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwenai': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwen-ai': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwen-team': `${ORG_ICON_ROOT}/qwen.svg`,
  'qwenteam': `${ORG_ICON_ROOT}/qwen.svg`,
  'tongyi': `${ORG_ICON_ROOT}/qwen.svg`,
  'tongyi-mai': `${ORG_ICON_ROOT}/qwen.svg`,
  'tongyimai': `${ORG_ICON_ROOT}/qwen.svg`,
  'tongyi-lab': `${ORG_ICON_ROOT}/qwen.svg`,
  'tongyilab': `${ORG_ICON_ROOT}/qwen.svg`,

  // Alibaba → /orgs/alibaba.svg
  'alibaba': `${ORG_ICON_ROOT}/alibaba.svg`,
  'alibaba-cloud': `${ORG_ICON_ROOT}/alibaba.svg`,
  'alibabacloud': `${ORG_ICON_ROOT}/alibaba.svg`,
  'alibaba-nlp': `${ORG_ICON_ROOT}/alibaba.svg`,
  'alibabanlp': `${ORG_ICON_ROOT}/alibaba.svg`,
  'damo': `${ORG_ICON_ROOT}/alibaba.svg`,
  'damo-academy': `${ORG_ICON_ROOT}/alibaba.svg`,
  'damoacademy': `${ORG_ICON_ROOT}/alibaba.svg`,

  // Baidu ERNIE → /orgs/baidu.svg
  'baidu': `${ORG_ICON_ROOT}/baidu.svg`,
  'baidu-ai': `${ORG_ICON_ROOT}/baidu.svg`,
  'baiduai': `${ORG_ICON_ROOT}/baidu.svg`,
  'baiducloud': `${ORG_ICON_ROOT}/baidu.svg`,
  'baidu-cloud': `${ORG_ICON_ROOT}/baidu.svg`,
  'ernie': `${ORG_ICON_ROOT}/baidu.svg`,
  'ernie-ai': `${ORG_ICON_ROOT}/baidu.svg`,
  'ernieai': `${ORG_ICON_ROOT}/baidu.svg`,
  'wenxin': `${ORG_ICON_ROOT}/baidu.svg`,
  'wenxin-ai': `${ORG_ICON_ROOT}/baidu.svg`,
  'wenxinai': `${ORG_ICON_ROOT}/baidu.svg`,

  // ByteDance → /orgs/bytedance.svg
  'bytedance': `${ORG_ICON_ROOT}/bytedance.svg`,
  'byte-dance': `${ORG_ICON_ROOT}/bytedance.svg`,
  'bytedance-seed': `${ORG_ICON_ROOT}/bytedance.svg`,
  'bytedanceseed': `${ORG_ICON_ROOT}/bytedance.svg`,
  'bytedance-ai': `${ORG_ICON_ROOT}/bytedance.svg`,
  'bytedanceai': `${ORG_ICON_ROOT}/bytedance.svg`,

  // Doubao → /orgs/doubao.svg
  'doubao': `${ORG_ICON_ROOT}/doubao.svg`,
  'doubao-ai': `${ORG_ICON_ROOT}/doubao.svg`,
  'doubaoai': `${ORG_ICON_ROOT}/doubao.svg`,

  // Tencent → /orgs/tencent.svg
  'tencent': `${ORG_ICON_ROOT}/tencent.svg`,
  'tencent-hunyuan': `${ORG_ICON_ROOT}/tencent.svg`,
  'tencenthunyuan': `${ORG_ICON_ROOT}/tencent.svg`,
  'tencent-ai-lab': `${ORG_ICON_ROOT}/tencent.svg`,
  'tencentailab': `${ORG_ICON_ROOT}/tencent.svg`,
  'tencentai': `${ORG_ICON_ROOT}/tencent.svg`,

  // Hunyuan → /orgs/hunyuan.svg
  'hunyuan': `${ORG_ICON_ROOT}/hunyuan.svg`,
  'hunyuan-ai': `${ORG_ICON_ROOT}/hunyuan.svg`,
  'hunyuanai': `${ORG_ICON_ROOT}/hunyuan.svg`,

  // Huawei → /orgs/huawei.svg
  'huawei': `${ORG_ICON_ROOT}/huawei.svg`,
  'huawei-cloud': `${ORG_ICON_ROOT}/huawei.svg`,
  'huaweicloud': `${ORG_ICON_ROOT}/huawei.svg`,
  'huawei-noah': `${ORG_ICON_ROOT}/huawei.svg`,
  'huaweinoah': `${ORG_ICON_ROOT}/huawei.svg`,
  'huawei-ai': `${ORG_ICON_ROOT}/huawei.svg`,
  'huaweiai': `${ORG_ICON_ROOT}/huawei.svg`,

  // DeepSeek → /orgs/deepseek.svg
  'deepseek': `${ORG_ICON_ROOT}/deepseek.svg`,
  'deepseek-ai': `${ORG_ICON_ROOT}/deepseek.svg`,
  'deepseekai': `${ORG_ICON_ROOT}/deepseek.svg`,

  // Zhipu AI (Z.ai / GLM) → /orgs/zhipu.svg
  'zhipu': `${ORG_ICON_ROOT}/zhipu.svg`,
  'zhipuai': `${ORG_ICON_ROOT}/zhipu.svg`,
  'zhipu-ai': `${ORG_ICON_ROOT}/zhipu.svg`,
  'zai': `${ORG_ICON_ROOT}/zhipu.svg`,
  'z-ai': `${ORG_ICON_ROOT}/zhipu.svg`,
  'zai-org': `${ORG_ICON_ROOT}/zhipu.svg`,
  'zaiorg': `${ORG_ICON_ROOT}/zhipu.svg`,
  'z-ai-org': `${ORG_ICON_ROOT}/zhipu.svg`,

  // ChatGLM (THUDM) → /orgs/chatglm.svg
  'thudm': `${ORG_ICON_ROOT}/chatglm.svg`,
  'thu-dm': `${ORG_ICON_ROOT}/chatglm.svg`,
  'chatglm': `${ORG_ICON_ROOT}/chatglm.svg`,
  'chat-glm': `${ORG_ICON_ROOT}/chatglm.svg`,

  // Kimi (Moonshot AI) → /orgs/kimi.svg
  'kimi': `${ORG_ICON_ROOT}/kimi.svg`,
  'kimi-ai': `${ORG_ICON_ROOT}/kimi.svg`,
  'moonshot': `${ORG_ICON_ROOT}/kimi.svg`,
  'moonshotai': `${ORG_ICON_ROOT}/kimi.svg`,
  'moonshot-ai': `${ORG_ICON_ROOT}/kimi.svg`,

  // MiniMax → /orgs/minimax.svg
  'minimax': `${ORG_ICON_ROOT}/minimax.svg`,
  'minimaxai': `${ORG_ICON_ROOT}/minimax.svg`,
  'minimax-ai': `${ORG_ICON_ROOT}/minimax.svg`,
  'mini-max': `${ORG_ICON_ROOT}/minimax.svg`,

  // xAI → /orgs/xai.svg
  'xai': `${ORG_ICON_ROOT}/xai.svg`,
  'x-ai': `${ORG_ICON_ROOT}/xai.svg`,
  'xai-org': `${ORG_ICON_ROOT}/xai.svg`,
  'xaiorg': `${ORG_ICON_ROOT}/xai.svg`,
  'x-ai-org': `${ORG_ICON_ROOT}/xai.svg`,

  // Cohere → /orgs/cohere.svg
  'cohere': `${ORG_ICON_ROOT}/cohere.svg`,
  'cohereforai': `${ORG_ICON_ROOT}/cohere.svg`,
  'cohere-for-ai': `${ORG_ICON_ROOT}/cohere.svg`,
  'cohereai': `${ORG_ICON_ROOT}/cohere.svg`,
  'cohere-ai': `${ORG_ICON_ROOT}/cohere.svg`,
  'coherelabs': `${ORG_ICON_ROOT}/cohere.svg`,
  'cohere-labs': `${ORG_ICON_ROOT}/cohere.svg`,

  // Stability AI → /orgs/stability.svg
  'stability': `${ORG_ICON_ROOT}/stability.svg`,
  'stabilityai': `${ORG_ICON_ROOT}/stability.svg`,
  'stability-ai': `${ORG_ICON_ROOT}/stability.svg`,
  'stabilityai-community': `${ORG_ICON_ROOT}/stability.svg`,

  // BAAI → /orgs/baai.svg
  'baai': `${ORG_ICON_ROOT}/baai.svg`,
  'baai-ai': `${ORG_ICON_ROOT}/baai.svg`,
  'baaiai': `${ORG_ICON_ROOT}/baai.svg`,
  'flagopen': `${ORG_ICON_ROOT}/baai.svg`,
  'flagopen-ai': `${ORG_ICON_ROOT}/baai.svg`,
  'flagopenai': `${ORG_ICON_ROOT}/baai.svg`,

  // InternLM (Shanghai AI Lab) → /orgs/internlm.svg
  'internlm': `${ORG_ICON_ROOT}/internlm.svg`,
  'internlm-ai': `${ORG_ICON_ROOT}/internlm.svg`,
  'internlmai': `${ORG_ICON_ROOT}/internlm.svg`,
  'internvl': `${ORG_ICON_ROOT}/internlm.svg`,
  'opengvlab': `${ORG_ICON_ROOT}/internlm.svg`,
  'open-gvlab': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghai_ai_laboratory': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghai-ai-laboratory': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghai-ai-lab': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghaiailaboratory': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghaiailab': `${ORG_ICON_ROOT}/internlm.svg`,
  'shanghailab': `${ORG_ICON_ROOT}/internlm.svg`,

  // Jina AI → /orgs/jina.svg
  'jina': `${ORG_ICON_ROOT}/jina.svg`,
  'jinaai': `${ORG_ICON_ROOT}/jina.svg`,
  'jina-ai': `${ORG_ICON_ROOT}/jina.svg`,

  // Ai2 (Allen Institute for AI) → /orgs/ai2.svg
  'ai2': `${ORG_ICON_ROOT}/ai2.svg`,
  'ai-2': `${ORG_ICON_ROOT}/ai2.svg`,
  'allenai': `${ORG_ICON_ROOT}/ai2.svg`,
  'allen-ai': `${ORG_ICON_ROOT}/ai2.svg`,
  'allenai-institute': `${ORG_ICON_ROOT}/ai2.svg`,
  'allenaiinstitute': `${ORG_ICON_ROOT}/ai2.svg`,

  // Snowflake → /orgs/snowflake.svg
  'snowflake': `${ORG_ICON_ROOT}/snowflake.svg`,
  'snowflakeai': `${ORG_ICON_ROOT}/snowflake.svg`,
  'snowflake-ai': `${ORG_ICON_ROOT}/snowflake.svg`,

  // Databricks → /orgs/databricks.svg
  'databricks': `${ORG_ICON_ROOT}/databricks.svg`,
  'databricks-ai': `${ORG_ICON_ROOT}/databricks.svg`,
  'databricksai': `${ORG_ICON_ROOT}/databricks.svg`,

  // Perplexity → /orgs/perplexity.svg
  'perplexity': `${ORG_ICON_ROOT}/perplexity.svg`,
  'perplexityai': `${ORG_ICON_ROOT}/perplexity.svg`,
  'perplexity-ai': `${ORG_ICON_ROOT}/perplexity.svg`,

  // Salesforce → /orgs/salesforce.svg
  'salesforce': `${ORG_ICON_ROOT}/salesforce.svg`,
  'salesforceai': `${ORG_ICON_ROOT}/salesforce.svg`,
  'salesforce-ai': `${ORG_ICON_ROOT}/salesforce.svg`,
  'salesforceairesearch': `${ORG_ICON_ROOT}/salesforce.svg`,
  'salesforceai-research': `${ORG_ICON_ROOT}/salesforce.svg`,
  'salesforce-research': `${ORG_ICON_ROOT}/salesforce.svg`,

  // 01.AI (Yi) → /orgs/zeroone.svg
  '01-ai': `${ORG_ICON_ROOT}/zeroone.svg`,
  '01ai': `${ORG_ICON_ROOT}/zeroone.svg`,
  '01.ai': `${ORG_ICON_ROOT}/zeroone.svg`,
  'zeroone': `${ORG_ICON_ROOT}/zeroone.svg`,
  'zero-one': `${ORG_ICON_ROOT}/zeroone.svg`,
  'zerooneai': `${ORG_ICON_ROOT}/zeroone.svg`,
  'zero-one-ai': `${ORG_ICON_ROOT}/zeroone.svg`,

  // StepFun → /orgs/stepfun.svg
  'stepfun': `${ORG_ICON_ROOT}/stepfun.svg`,
  'stepfun-ai': `${ORG_ICON_ROOT}/stepfun.svg`,
  'stepfunai': `${ORG_ICON_ROOT}/stepfun.svg`,

  // Skywork AI → /orgs/skywork.svg
  'skywork': `${ORG_ICON_ROOT}/skywork.svg`,
  'skyworkai': `${ORG_ICON_ROOT}/skywork.svg`,
  'skywork-ai': `${ORG_ICON_ROOT}/skywork.svg`,

  // Xiaomi → /orgs/xiaomi.svg
  'xiaomi': `${ORG_ICON_ROOT}/xiaomi.svg`,
  'xiaomi-ai': `${ORG_ICON_ROOT}/xiaomi.svg`,
  'xiaomimimo': `${ORG_ICON_ROOT}/xiaomi.svg`,
  'xiaomi-mimo': `${ORG_ICON_ROOT}/xiaomi.svg`,
  'mimo-ai': `${ORG_ICON_ROOT}/xiaomi.svg`,

  // iFlytek → /orgs/iflytek.svg
  'iflytek': `${ORG_ICON_ROOT}/iflytek.svg`,
  'iflytek-cloud': `${ORG_ICON_ROOT}/iflytek.svg`,
  'iflytekcloud': `${ORG_ICON_ROOT}/iflytek.svg`,
  'iflytek-ai': `${ORG_ICON_ROOT}/iflytek.svg`,
  'xfyun': `${ORG_ICON_ROOT}/iflytek.svg`,
  'xunfei': `${ORG_ICON_ROOT}/iflytek.svg`,

  // Vidu (Shengshu) → /orgs/vidu.svg
  'vidu': `${ORG_ICON_ROOT}/vidu.svg`,
  'vidu-ai': `${ORG_ICON_ROOT}/vidu.svg`,
  'viduai': `${ORG_ICON_ROOT}/vidu.svg`,
  'shengshu': `${ORG_ICON_ROOT}/vidu.svg`,
  'shengshuai': `${ORG_ICON_ROOT}/vidu.svg`,
  'shengshu-ai': `${ORG_ICON_ROOT}/vidu.svg`,
  'shengshu-ai-lab': `${ORG_ICON_ROOT}/vidu.svg`,

  // Black Forest Labs → /orgs/bfl.svg
  'bfl': `${ORG_ICON_ROOT}/bfl.svg`,
  'blackforestlabs': `${ORG_ICON_ROOT}/bfl.svg`,
  'black-forest-labs': `${ORG_ICON_ROOT}/bfl.svg`,
  'blackforestlab': `${ORG_ICON_ROOT}/bfl.svg`,
  'black-forest-lab': `${ORG_ICON_ROOT}/bfl.svg`,

  // Technology Innovation Institute → /orgs/tii.svg
  'tii': `${ORG_ICON_ROOT}/tii.svg`,
  'tiiuae': `${ORG_ICON_ROOT}/tii.svg`,
  'tii-uae': `${ORG_ICON_ROOT}/tii.svg`,

  // Baichuan AI → /orgs/baichuan.svg
  'baichuan': `${ORG_ICON_ROOT}/baichuan.svg`,
  'baichuan-inc': `${ORG_ICON_ROOT}/baichuan.svg`,
  'baichuaninc': `${ORG_ICON_ROOT}/baichuan.svg`,
  'baichuanai': `${ORG_ICON_ROOT}/baichuan.svg`,
  'baichuan-ai': `${ORG_ICON_ROOT}/baichuan.svg`,

  // Ant Group → /orgs/antgroup.svg
  'antgroup': `${ORG_ICON_ROOT}/antgroup.svg`,
  'ant-group': `${ORG_ICON_ROOT}/antgroup.svg`,

  // Ling (Inclusion AI) → /orgs/ling.svg
  'ling': `${ORG_ICON_ROOT}/ling.svg`,
  'lingai': `${ORG_ICON_ROOT}/ling.svg`,
  'ling-ai': `${ORG_ICON_ROOT}/ling.svg`,
  'inclusionai': `${ORG_ICON_ROOT}/ling.svg`,
  'inclusion-ai': `${ORG_ICON_ROOT}/ling.svg`,
  'inclusionai-org': `${ORG_ICON_ROOT}/ling.svg`,

  // Liquid AI → /orgs/liquid.svg
  'liquid': `${ORG_ICON_ROOT}/liquid.svg`,
  'liquidai': `${ORG_ICON_ROOT}/liquid.svg`,
  'liquid-ai': `${ORG_ICON_ROOT}/liquid.svg`,

  // Nous Research → /orgs/nousresearch.svg
  'nousresearch': `${ORG_ICON_ROOT}/nousresearch.svg`,
  'nous-research': `${ORG_ICON_ROOT}/nousresearch.svg`,
  'nousresearchai': `${ORG_ICON_ROOT}/nousresearch.svg`,
});

/** 把别名折叠为紧凑键（仅保留 a-z0-9），用于兼容大小写之外的连接符差异。 */
function compactOrgKey(value: string): string {
  return value.replace(/[^a-z0-9]+/g, '');
}

const COMPACT_ORG_ICON_INDEX: ReadonlyMap<string, string> = (() => {
  const index = new Map<string, string>();
  for (const [alias, icon] of Object.entries(ORG_ICON_MAP)) {
    const compact = compactOrgKey(alias);
    if (compact && !index.has(compact)) index.set(compact, icon);
  }
  return index;
})();

/**
 * 从 author、repo_id（`org/model`）或 Hugging Face / ModelScope 的模型页 URL 中
 * 提取规范化的作者名；无法提取时返回 `null`。
 *
 * 例：
 * - `'meta-llama/Llama-3.1-8B'` → `'meta-llama'`
 * - `'MistralAI'` → `'mistralai'`
 * - `'https://huggingface.co/Qwen/Qwen3-8B'` → `'qwen'`
 * - `'https://modelscope.cn/models/deepseek-ai/DeepSeek-V3'` → `'deepseek-ai'`
 */
export function normalizeOrgAuthor(authorOrRepo: string | null | undefined): string | null {
  if (typeof authorOrRepo !== 'string') return null;
  let value = authorOrRepo.trim().toLowerCase();
  if (!value) return null;

  // 丢弃 URL 的 query / fragment。带协议的 URL 只接受 Hugging Face / ModelScope 的模型站域名，
  // 其他站点直接视为无法识别（避免把 example.com/meta-llama/x 之类的路径误认成作者）。
  value = value.replace(/[?#].*$/, '');
  const schemeHost = value.match(/^([a-z][a-z0-9+.-]*):\/\/([^/]*)(.*)$/);
  if (schemeHost) {
    const host = (schemeHost[2] ?? '').replace(/:\d+$/, '');
    if (!/^(?:www\.)?(?:huggingface\.co|hf\.co|modelscope\.cn|modelscope\.ai)$/.test(host)) return null;
    value = schemeHost[3] ?? '';
  } else {
    // 兼容省略协议的模型页 URL：huggingface.co/Qwen/...、modelscope.cn/models/Qwen/...
    value = value.replace(/^(?:www\.)?(?:huggingface\.co|hf\.co|modelscope\.cn|modelscope\.ai)(?=\/|$)\/?/, '');
  }
  value = value.replace(/^@+/, '');

  // 只取路径第一段有效部分：跳过 `models`、`datasets`、`api` 等路由前缀。
  const segments = value.split('/').map((part) => part.trim()).filter(Boolean);
  const routePrefixes = new Set(['api', 'models', 'model', 'datasets', 'dataset', 'spaces', 'organizations', 'organization', 'orgs', 'org', 'profile']);
  while (segments.length > 1 && routePrefixes.has(segments[0] ?? '')) segments.shift();
  const author = segments[0] ?? '';
  return author || null;
}

/**
 * 根据作者、repo_id 或模型页 URL 查找本地组织图标。
 *
 * @param authorOrRepo 作者名、`org/model` 或 Hugging Face / ModelScope 模型页 URL
 * @returns 站内图标地址（如 `'/orgs/meta.svg'`）；未知组织或空输入返回 `null`
 *
 * @example
 * orgIcon('meta-llama/Llama-3.1-8B')            // '/orgs/meta.svg'
 * orgIcon('MistralAI')                          // '/orgs/mistral.svg'
 * orgIcon('Tongyi-MAI/Qwen3-...')               // '/orgs/qwen.svg'
 * orgIcon('https://huggingface.co/apple/foo')   // '/orgs/apple.svg'
 * orgIcon('nomic-ai/nomic-embed-text-v1.5')     // null → UI 可用首字母兜底
 */
export function orgIcon(authorOrRepo: string | null | undefined): string | null {
  const author = normalizeOrgAuthor(authorOrRepo);
  if (!author) return null;
  const direct = ORG_ICON_MAP[author];
  if (direct) return direct;
  const compact = compactOrgKey(author);
  return compact ? COMPACT_ORG_ICON_INDEX.get(compact) ?? null : null;
}

/**
 * 无品牌图标时的通用首字母兜底（不伪造 logo）。
 * 例：`orgInitial('nomic-ai/x') === 'N'`、`orgInitial('  ') === null`。
 * UI 可把它放进与品牌图标相同的圆角浅色底块中。
 */
export function orgInitial(authorOrRepo: string | null | undefined): string | null {
  const author = normalizeOrgAuthor(authorOrRepo);
  if (!author) return null;
  const first = Array.from(author)[0];
  return first ? first.toUpperCase() : null;
}
