// MirrorX 组织 / 作者图标自检脚本（无第三方依赖，Node >= 18）。
// 用法：cd frontend && node scripts/verify-org-icons.mjs
//
// 校验内容：
// 1. public/orgs/*.svg 均非空、XML 良构、48×48 自包含（无脚本 / 外链 / currentColor）；
// 2. ORG_ICON_MAP 的每个值都指向真实存在的文件，且每个 SVG 都被映射引用；
// 3. orgIcon() 的大小写、别名、repo_id、URL 形式命中正确，近似名称不会误命中；
// 4. SOURCES.md / LICENSE 文件齐全，并覆盖每个图标文件名。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const frontendDir = fileURLToPath(new URL('../', import.meta.url));
const srcPath = path.join(frontendDir, 'src/lib/orgIcons.ts');
const orgsDir = path.join(frontendDir, 'public/orgs');

let failures = 0;
const fail = (message) => {
  failures += 1;
  console.error(`  ✗ ${message}`);
};
const assert = (condition, message) => {
  if (!condition) fail(message);
};

// ---------- load the TypeScript module (erasable TS only, no imports) ----------
const source = fs.readFileSync(srcPath, 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
  fileName: 'orgIcons.ts',
}).outputText;
const mod = await import(`data:text/javascript;base64,${Buffer.from(compiled, 'utf8').toString('base64')}`);
const { ORG_ICON_MAP, orgIcon, orgInitial, normalizeOrgAuthor } = mod;
assert(ORG_ICON_MAP && typeof ORG_ICON_MAP === 'object', '缺少导出 ORG_ICON_MAP');
assert(typeof orgIcon === 'function', '缺少导出 orgIcon');
assert(typeof orgInitial === 'function', '缺少导出 orgInitial');
assert(typeof normalizeOrgAuthor === 'function', '缺少导出 normalizeOrgAuthor');
if (failures) process.exit(1);

// ---------- minimal strict XML well-formedness checker ----------
function checkXml(text, label) {
  const stack = [];
  let roots = 0;
  let i = 0;
  const n = text.length;
  while (i < n) {
    if (text[i] !== '<') {
      const next = text.indexOf('<', i);
      const chunk = text.slice(i, next === -1 ? n : next);
      if (chunk.includes('>')) fail(`${label}: 文本中出现未转义的 >`);
      // 校验裸 & 必须构成实体引用
      for (let k = 0; k < chunk.length; k += 1) {
        if (chunk[k] === '&' && !/^&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z_][\w.-]*);/.test(chunk.slice(k))) {
          fail(`${label}: 出现未转义的 &`);
          break;
        }
      }
      if (stack.length === 0 && chunk.trim()) fail(`${label}: 根元素外存在文本`);
      i = next === -1 ? n : next;
      continue;
    }
    if (text.startsWith('<?', i)) {
      const end = text.indexOf('?>', i);
      if (end === -1) return fail(`${label}: 未闭合的处理指令`);
      i = end + 2;
      continue;
    }
    if (text.startsWith('<!--', i)) {
      const end = text.indexOf('-->', i);
      if (end === -1) return fail(`${label}: 未闭合的注释`);
      i = end + 3;
      continue;
    }
    if (text.startsWith('<![CDATA[', i)) {
      const end = text.indexOf(']]>', i);
      if (end === -1) return fail(`${label}: 未闭合的 CDATA`);
      i = end + 3;
      continue;
    }
    // 查找标签结束的 >（跳过引号内的内容）
    let j = i + 1;
    let quote = null;
    for (; j < n; j += 1) {
      const ch = text[j];
      if (quote) {
        if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (ch === '<') {
        return fail(`${label}: 标签内出现未转义的 <`);
      } else if (ch === '>') {
        break;
      }
    }
    if (j >= n) return fail(`${label}: 标签未闭合`);
    const raw = text.slice(i, j + 1);
    i = j + 1;
    if (raw.startsWith('<!')) continue;
    if (raw.startsWith('</')) {
      const name = raw.slice(2, -1).trim();
      if (!/^[A-Za-z_][\w:.-]*$/.test(name)) return fail(`${label}: 非法结束标签 ${raw}`);
      const open = stack.pop();
      if (open !== name) return fail(`${label}: 标签不匹配，期望 </${open ?? '?'}>，实际 </${name}>`);
      continue;
    }
    const selfClosing = /\/\s*>$/.test(raw);
    const nameMatch = raw.match(/^<([A-Za-z_][\w:.-]*)/);
    if (!nameMatch) return fail(`${label}: 非法起始标签 ${raw.slice(0, 40)}`);
    const attrPart = raw.slice(nameMatch[0].length, selfClosing ? raw.length - 2 : raw.length - 1);
    // 属性必须全部是 name="value" / name='value'，且不能重复
    const seen = new Set();
    const attrRe = /\s+([A-Za-z_:][\w:.-]*)\s*=\s*("([^"]*)"|'([^']*)')/y;
    let pos = 0;
    while (pos < attrPart.length) {
      attrRe.lastIndex = pos;
      const m = attrRe.exec(attrPart);
      if (!m) return fail(`${label}: 属性语法非法 ${attrPart.slice(pos, pos + 40)}`);
      pos = attrRe.lastIndex;
      if (seen.has(m[1])) return fail(`${label}: 重复属性 ${m[1]}`);
      seen.add(m[1]);
    }
    if (stack.length === 0) roots += 1;
    if (!selfClosing) stack.push(nameMatch[1]);
  }
  if (stack.length) fail(`${label}: 未闭合的标签 ${stack.join(', ')}`);
  assert(roots === 1, `${label}: 必须有且仅有一个根元素，实际 ${roots}`);
}

// ---------- 1. SVG files ----------
console.log('1) 检查 SVG 文件');
const svgFiles = fs.readdirSync(orgsDir).filter((f) => f.endsWith('.svg')).sort();
assert(svgFiles.length > 0, 'public/orgs 下没有 SVG');
const slugs = svgFiles.map((f) => f.replace(/\.svg$/, ''));
for (const file of svgFiles) {
  const label = `public/orgs/${file}`;
  const full = path.join(orgsDir, file);
  const buf = fs.readFileSync(full);
  const text = buf.toString('utf8');
  assert(buf.length > 0, `${label}: 0 字节`);
  assert(buf.length < 64 * 1024, `${label}: 体积异常（${buf.length} 字节）`);
  checkXml(text, label);
  assert(/^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg" width="48" height="48" viewBox="0 0 48 48" role="img" aria-label="[^"]+">/.test(text), `${label}: 根节点规格不是 48×48 自包含 SVG`);
  assert(/<title>[^<]+<\/title>/.test(text), `${label}: 缺少无障碍 title`);
  assert(/<rect [^>]*fill="#F3F4F6"[^>]*stroke="#DCE3EA"/.test(text), `${label}: 缺少统一的浅色圆角底块`);
  assert(!/currentColor|var\(--|<script|<image|<foreignObject|<iframe|<!DOCTYPE|<!ENTITY/i.test(text), `${label}: 含 currentColor / 脚本 / 外链类元素`);
  assert(!/\son[a-z]+\s*=/i.test(text), `${label}: 含事件属性`);
  assert(!/\b(?:href|src|xlink:href)\s*=/.test(text), `${label}: 含 href/src 属性`);
  // 只允许文档内引用 url(#id)；任何 url( 后必须紧跟 #
  for (const m of text.matchAll(/url\(\s*([^)]*)\)/g)) {
    assert(m[1].trim().startsWith('#'), `${label}: 存在非文档内 url() 引用 ${m[1]}`);
    const id = m[1].trim().slice(1).replace(/^['"]|['"]$/g, '');
    assert(text.includes(`id="${id}"`) || text.includes(`id='${id}'`), `${label}: 引用了不存在的内部 id ${id}`);
  }
  assert(!/https?:\/\/(?!www\.w3\.org\/2000\/svg)/.test(text.replace(/xmlns="http:\/\/www\.w3\.org\/2000\/svg"/, '')), `${label}: 含外部链接`);
}
console.log(`   ✓ ${svgFiles.length} 个 SVG 均非空、XML 良构、自包含且规格统一`);

// ---------- 2. map <-> files ----------
console.log('2) 检查 ORG_ICON_MAP 与文件一致性');
const entries = Object.entries(ORG_ICON_MAP);
const mappedFiles = new Set();
for (const [alias, icon] of entries) {
  if (alias !== alias.toLowerCase()) fail(`ORG_ICON_MAP 键应小写: ${alias}`);
  if (!/^\/orgs\/[a-z0-9-]+\.svg$/.test(icon)) {
    fail(`ORG_ICON_MAP['${alias}'] 值非法: ${icon}`);
    continue;
  }
  mappedFiles.add(icon.replace('/orgs/', ''));
  assert(svgFiles.includes(icon.replace('/orgs/', '')), `ORG_ICON_MAP['${alias}'] 指向不存在的文件 ${icon}`);
}
for (const file of svgFiles) assert(mappedFiles.has(file), `SVG 未被 ORG_ICON_MAP 引用: ${file}`);
console.log(`   ✓ ${entries.length} 个别名 → ${mappedFiles.size} 个图标，全部一一对应`);

// ---------- 3. lookup behaviour ----------
console.log('3) 检查 orgIcon() 行为（大小写 / repo_id / URL / 不误命中）');
const positives = [
  ['meta-llama/Llama-3.1-8B', 'meta'],
  ['meta-llama', 'meta'],
  ['MistralAI/Mistral-7B-Instruct-v0.3', 'mistral'],
  ['mistralai', 'mistral'],
  ['apple/MLX-community-model', 'apple'],
  ['google/gemma-2-9b-it', 'google'],
  ['google-deepmind/gemma', 'deepmind'],
  ['microsoft/Phi-3-mini-4k-instruct', 'microsoft'],
  ['anthropic/claude-3.5-sonnet', 'anthropic'],
  ['openai/gpt-oss-20b', 'openai'],
  ['nvidia/Llama-3.1-Nemotron-70B-Instruct-HF', 'nvidia'],
  ['huggingface/transformers', 'huggingface'],
  ['HuggingFaceTB/SmolLM2-1.7B', 'huggingface'],
  ['HuggingFaceH4/zephyr-7b-beta', 'huggingface'],
  ['modelscope', 'modelscope'],
  ['AI-ModelScope/Qwen-Image', 'modelscope'],
  ['Qwen/Qwen3-8B', 'qwen'],
  ['Tongyi-MAI/Qwen-Image', 'qwen'],
  ['alibaba-nlp/gte-Qwen2-7B-instruct', 'alibaba'],
  ['baidu', 'baidu'],
  ['ERNIE/ernie-4.0', 'baidu'],
  ['ByteDance-Seed/Seed-OSS-36B-Instruct', 'bytedance'],
  ['Doubao/doubao-pro', 'doubao'],
  ['Tencent-Hunyuan/Hunyuan-A13B-Instruct', 'hunyuan'],
  ['Tencent-Hunyuan/Hy4.1-flash', 'hunyuan'],
  ['hunyuan', 'hunyuan'],
  ['huawei/foo', 'huawei'],
  ['deepseek-ai/DeepSeek-V3', 'deepseek'],
  ['deepseek-ai', 'deepseek'],
  ['zhipuai/glm-4', 'zai'],
  ['ZhipuAI/GLM-4-Plus', 'zai'],
  ['zai-org/GLM-4.5', 'zai'],
  ['Z-ai/glm', 'zai'],
  ['THUDM/glm-4-9b-chat', 'zai'],
  ['moonshotai/Kimi-K2-Instruct', 'kimi'],
  ['Kimi/kimi-k2', 'kimi'],
  ['MiniMaxAI/MiniMax-M2', 'minimax'],
  ['MiniMax', 'minimax'],
  ['xai-org/grok-1', 'xai'],
  ['x-ai/grok-code', 'xai'],
  ['CohereForAI/aya-23-8B', 'cohere'],
  ['CohereLabs/command-r', 'cohere'],
  ['stabilityai/stable-diffusion-xl-base-1.0', 'stability'],
  ['Stability-AI/sd', 'stability'],
  ['BAAI/bge-large-en-v1.5', 'baai'],
  ['baai', 'baai'],
  ['InternLM/InternLM2.5-7B-Chat', 'internlm'],
  ['internvl', 'internlm'],
  ['Shanghai_AI_Laboratory/InternVL3-8B', 'internlm'],
  ['OpenGVLab/InternVL', 'internlm'],
  ['jinaai/jina-embeddings-v3', 'jina'],
  ['ai2', 'ai2'],
  ['allenai/OLMo-7B', 'ai2'],
  ['Ai2/foo', 'ai2'],
  ['snowflake/arctic-embed', 'snowflake'],
  ['databricks/dolly-v2-12b', 'databricks'],
  ['perplexity-ai/r1', 'perplexity'],
  ['SalesforceAIResearch/uni2ts', 'salesforce'],
  ['01-ai/Yi-34B', 'zeroone'],
  ['01.ai/Yi', 'zeroone'],
  ['zero-one', 'zeroone'],
  ['stepfun-ai/Step-3', 'stepfun'],
  ['SkyworkAI/SkyReels', 'skywork'],
  ['xiaomi', 'xiaomi'],
  ['XiaomiMiMo/MiMo-7B-RL', 'xiaomi'],
  ['Xiaomi-MiMo/MiMo-VL', 'xiaomi'],
  ['iFlyTek/spark', 'iflytek'],
  ['xfyun', 'iflytek'],
  ['ShengshuAI/Vidu', 'vidu'],
  ['shengshu-ai', 'vidu'],
  ['vidu', 'vidu'],
  ['black-forest-labs/FLUX.1-dev', 'bfl'],
  ['tiiuae/falcon-7b', 'tii'],
  ['baichuan-inc/Baichuan2-7B', 'baichuan'],
  ['ant-group', 'antgroup'],
  ['inclusionAI/Ling-lite-1.5', 'ling'],
  ['Ling/ling', 'ling'],
  ['LiquidAI/LFM2-1.2B', 'liquid'],
  ['NousResearch/Hermes', 'nousresearch'],
  ['  Qwen / Qwen3-8B  ', 'qwen'],
  ['Meta_LLaMA/Llama-3.1-8B', 'meta'],
  ['https://huggingface.co/meta-llama/Llama-3.1-8B', 'meta'],
  ['https://hf.co/Qwen/Qwen2.5-7B-Instruct', 'qwen'],
  ['https://www.huggingface.co/api/models/apple/foo', 'apple'],
  ['https://modelscope.cn/models/deepseek-ai/DeepSeek-R1', 'deepseek'],
  ['https://www.modelscope.cn/models/Qwen/Qwen2.5-7B-Instruct?tab=model#readme', 'qwen'],
  ['modelscope.cn/models/Qwen/Qwen2.5-7B-Instruct', 'qwen'],
];
for (const [input, slug] of positives) {
  const expected = `/orgs/${slug}.svg`;
  const actual = orgIcon(input);
  assert(actual === expected, `orgIcon(${JSON.stringify(input)}) = ${JSON.stringify(actual)}，期望 ${expected}`);
  assert(svgFiles.includes(`${slug}.svg`), `测试期望的 ${slug}.svg 不存在`);
}
const negatives = [
  '', '   ', null, undefined, '/', '///',
  'my-meta-lab/Foo', 'not-meta/Foo', 'metallamas/Foo', 'meta-llama-community/Foo', 'meta2/Foo',
  'googlee/Foo', 'qwen2/Foo', 'qwen-plus/Foo', 'openai-community/gpt2', 'openai-extra/Foo',
  'mistralish/Foo', 'applepie/Foo', 'deepseek-v3/Foo', 'THUDM-extra/Foo', 'zai-org-extra/Foo',
  'salesforces/Foo', 'snowflakery/Foo', 'lingonberry/Foo', 'liquid-cooling/Foo',
  'nomic-ai/nomic-embed-text-v1.5', 'eleutherai/pythia-70m', 'EleutherAI/lm-evaluation-harness',
  'bigscience/bloom-560m', 'bigcode/starcoder', 'openbmb/MiniCPM-1B', 'OpenBMB',
  'random-org/random-model', 'https://example.com/meta-llama/Llama', 'developer/Foo',
];
for (const input of negatives) {
  const actual = orgIcon(input);
  assert(actual === null, `orgIcon(${JSON.stringify(input)}) = ${JSON.stringify(actual)}，应返回 null`);
}
// 每个别名：原样 / 大写 / repo_id 形式都要命中同一图标。
let aliasChecked = 0;
for (const [alias, icon] of entries) {
  for (const variant of [alias, alias.toUpperCase(), `${alias}/some-model`, `${alias.toUpperCase()}/Some-Model`]) {
    const actual = orgIcon(variant);
    assert(actual === icon, `别名回查失败: orgIcon(${JSON.stringify(variant)}) = ${JSON.stringify(actual)}，期望 ${icon}`);
    aliasChecked += 1;
  }
  assert(orgIcon(`${alias}-unknown-suffix`) === null, `别名 ${alias} 存在前缀式误命中: ${alias}-unknown-suffix`);
}
// normalizeOrgAuthor / orgInitial 示例
assert(normalizeOrgAuthor('meta-llama/Llama-3.1-8B') === 'meta-llama', 'normalizeOrgAuthor 提取 repo 作者失败');
assert(normalizeOrgAuthor('MistralAI') === 'mistralai', 'normalizeOrgAuthor 小写化失败');
assert(normalizeOrgAuthor('') === null && normalizeOrgAuthor(null) === null, 'normalizeOrgAuthor 空值处理失败');
assert(orgInitial('nomic-ai/nomic-embed-text-v1.5') === 'N', 'orgInitial Nomic 失败');
assert(orgInitial('EleutherAI/pythia-70m') === 'E', 'orgInitial EleutherAI 失败');
assert(orgInitial('BigScience/bloom') === 'B', 'orgInitial BigScience 失败');
assert(orgInitial('OpenBMB/MiniCPM') === 'O', 'orgInitial OpenBMB 失败');
assert(orgInitial('') === null && orgInitial(undefined) === null, 'orgInitial 空值处理失败');
assert(orgInitial('通义千问/qwen') === '通', 'orgInitial 中文字符兜底失败');
console.log(`   ✓ ${positives.length} 个正向样例、${negatives.length} 个负向样例、${aliasChecked} 次别名回查全部通过`);

// ---------- 4. docs / licenses ----------
console.log('4) 检查来源说明与许可文件');
for (const file of ['SOURCES.md', 'LICENSE.lobehub.txt', 'LICENSE.simple-icons.txt']) {
  const full = path.join(orgsDir, file);
  assert(fs.existsSync(full) && fs.statSync(full).size > 200, `缺少或过小: public/orgs/${file}`);
}
const sourcesText = fs.existsSync(path.join(orgsDir, 'SOURCES.md')) ? fs.readFileSync(path.join(orgsDir, 'SOURCES.md'), 'utf8') : '';
for (const file of svgFiles) {
  assert(sourcesText.includes(`[\`${file}\`](./${file})`), `SOURCES.md 缺少 ${file} 的来源行`);
}
assert(sourcesText.includes('MIT') && sourcesText.includes('CC0-1.0'), 'SOURCES.md 缺少许可说明');
assert(!/\bTODO\b|占位/.test(sourcesText), 'SOURCES.md 含占位内容');
console.log('   ✓ SOURCES.md 覆盖全部图标，MIT / CC0 许可文件齐全');

if (failures) {
  console.error(`\n✗ 校验失败：${failures} 项`);
  process.exit(1);
}
console.log(`\n✓ 全部通过：${svgFiles.length} 个组织图标，${entries.length} 个别名。`);
