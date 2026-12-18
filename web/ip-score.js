import { usage } from './ip-facts.js';
import { policies, policyDate } from './ip-regions.js';

export const bands = [
  [85, 'excellent', '较好'],
  [70, 'good', '一般'],
  [50, 'watch', '需留意'],
  [0, 'poor', '重点复核'],
];
export function band(v) {
  return (Number.isFinite(v) && bands.find(([min]) => v >= min)) || [null, 'empty', '未评分'];
}

const days = (t, now) => (now - Date.parse(t)) / 86400000;
const behavior = ['abuser', 'fraud', 'scam', 'compromised', 'blocklist', 'scraper'];
const exposure = ['proxy', 'public_proxy', 'tor', 'vpn'];
const coverage = (rows, keys) => rows.filter((p) => keys.some((k) => typeof p.signals?.[k] === 'boolean'));
const hits = (rows, keys) => rows.filter((p) => keys.some((k) => p.signals?.[k] === true));
const names = (rows) => rows.map((p) => p.name).join('、');
// Retain positive evidence through repeated failures until the same source checks that field again.
export function trackMissing(previous, report) {
  const sources = new Map(report.providers.map((p) => [p.id, p]));
  const riskKeys = new Set([...behavior, ...exposure, 'anonymous', 'relay', 'hosting']);
  const pending = new Map(previous?.ip === report.ip ? previous.pending : []);
  for (const p of report.providers) {
    if (p.state !== 'ok') continue;
    const fields = new Set(pending.get(p.id));
    for (const [key, value] of Object.entries(p.signals || {})) {
      if (!riskKeys.has(key)) continue;
      if (value === true) fields.add(key);
      if (value === false) fields.delete(key);
    }
    if (fields.size) pending.set(p.id, fields);
    else pending.delete(p.id);
  }
  const missing = [];
  for (const [id, fields] of pending) {
    const p = sources.get(id);
    if (p?.state !== 'ok' || [...fields].some((k) => p.signals?.[k] !== true)) missing.push(p?.name || id);
  }
  return { ip: report.ip, pending, missing };
}

export function purity(f, now = Date.now()) {
  // Each provider has one vote per dimension. Never add correlated flags on the same record.
  const rows = [
    ...new Map(
      f.rows
        .filter((p) => p.state === 'ok' && !['rir', 'ripe', 'radar'].includes(p.id))
        .map((p) => [p.id, p]),
    ).values(),
  ];
  const abuse = rows.find((p) => p.id === 'abuse');
  const behaviorRows = coverage(rows, behavior),
    bad = hits(behaviorRows, behavior);
  const recent = abuse && days(abuse.last_report, now);
  const strong =
    abuse?.reports > 0 && recent >= 0 && recent <= 30 && abuse.reporters >= 2 && abuse.confidence >= 50;
  const a =
    strong && recent >= 0 && recent <= 7 && abuse.confidence >= 80 && bad.length >= 2
      ? 45
      : strong || bad.length >= 2
        ? 28
        : bad.length
          ? 12
          : 0;
  const proxies = coverage(rows, exposure),
    positives = hits(proxies, exposure);
  const consensus = exposure.filter((k) => hits(proxies, [k]).length >= 2);
  const weak = rows.filter(
    (p) => p.signals?.anonymous || p.signals?.relay || p.classification?.endsWith('_proxy'),
  );
  const p =
    consensus.includes('tor') || consensus.includes('public_proxy')
      ? 40
      : consensus.length
        ? 30
        : positives.length
          ? 18
          : weak.length
            ? 10
            : 0;
  const classified = rows.filter(usage),
    dc = classified.filter((p) => usage(p) === '机房托管');
  const h =
    dc.length >= 2 && dc.length * 2 > classified.length ? (dc.length === classified.length ? 15 : 8) : 0;
  const missing = (f.missing || []).map((name) => name + ' 上次命中的证据');
  if (!behaviorRows.length) missing.push('行为记录');
  if (!exposure.some((k) => coverage(proxies, [k]).length >= 2)) missing.push('两家同类代理检查');
  if (classified.length < 2) missing.push('两家接入分类');
  const cap = a === 45 || p === 40;
  const conflict = f.riskConflict;
  const reasons = [
    ['滥用与信誉', a, behaviorRows, bad.length ? names(bad) + ' 有行为标记' : '有效来源未见行为标记'],
    [
      '代理与匿名出口',
      p,
      proxies,
      positives.length
        ? names(positives) + ' 有命中'
        : weak.length
          ? names(weak) + ' 有匿名或中继提示'
          : '有效来源未见代理标记',
    ],
    ['接入属性', h, classified, dc.length ? names(dc) + ' 判机房' : f.typeNote],
  ];
  const value = missing.length ? null : Math.min(cap ? 49 : 100, Math.max(0, 100 - a - p - h));
  return {
    value,
    cap,
    conflict,
    missing,
    reasons,
    abuse,
    label: missing.length
      ? '证据不足'
      : cap
        ? '高风险封顶'
        : conflict
          ? '分数分歧'
          : behaviorRows.length === 1
            ? '初评'
            : band(value)[2],
  };
}

export const groups = [
  ['AI 网页', ['gpt', 'claude', 'gemini']],
  ['AI 网关', ['router', 'vercel']],
  ['流媒体', ['netflix', 'yt', 'disney', 'spotify']],
  ['社交与通讯', ['tg', 'x', 'discord', 'tik']],
  ['开发者工具', ['openai', 'claudeApi', 'google', 'studio']],
  ['会员入口', ['premium']],
];
export const products = {
  gpt: 'ChatGPT',
  claude: 'Claude',
  gemini: 'Gemini',
  router: 'OpenRouter',
  vercel: 'Vercel AI Gateway',
  netflix: 'Netflix',
  yt: 'YouTube',
  disney: 'Disney+',
  spotify: 'Spotify',
  tg: 'Telegram',
  x: 'X',
  discord: 'Discord',
  tik: 'TikTok',
  openai: 'OpenAI API',
  claudeApi: 'Anthropic API',
  google: 'Gemini API',
  studio: 'Google AI Studio',
  premium: 'YouTube Premium',
};
const reference = {
  gpt: 'open',
  openai: 'open',
  claude: 'claude',
  claudeApi: 'claude',
  gemini: 'gemini',
  studio: 'gstudio',
  google: 'gstudio',
};
export const scenarios = {
  网页对话: groups[0][1],
  'API 开发': ['openai', 'claudeApi', 'google', ...groups[1][1]],
};
export const preference = { mode: '网页对话', custom: ['gpt'] };
export const required = () => scenarios[preference.mode] || preference.custom;
export const aiKeys = [...groups[0][1], ...groups[4][1], ...groups[1][1]];
export const states = {
  normal: '入口正常',
  directory: '目录可见',
  login: '需登录',
  auth: '需认证',
  region: '地区受限',
  policy: '地区未列入',
  challenge: '需验证',
  limited: '限流',
  denied: '访问被拒',
  content: '内容受限',
  server: '平台异常',
  unexpected: '待核实',
  redirect: '发生跳转',
  offline: '连接失败',
  tls: 'TLS 失败',
  timeout: '超时',
  none: '未检测',
};
export const ready = (s) => s === 'normal' || s === 'directory';
export const authOnly = (s) => s === 'login' || s === 'auth';

export function assess(item, keys = required(), now = Date.now()) {
  const f = item.facts,
    observation = item.report.observation;
  const q = purity(f, now),
    code = f.code,
    node = !!observation?.node_ref || item.kind === 'node';
  const bound = node && observation.binding === 'stable';
  const checks = Object.fromEntries((observation?.checks || []).map((c) => [c.id, c]));
  const results = {};
  for (const [k, name] of Object.entries(products)) {
    const policy = policies[reference[k]],
      check = checks[k],
      actual = check?.state || 'none';
    const age = days(policyDate, now);
    const partial =
      (code === 'UA' && ['open', 'claude'].includes(reference[k])) || (code === 'CN' && k === 'gemini');
    const coverage = !policy
      ? ''
      : !code || age > 90 || age < -1 || partial
        ? '待核实'
        : policy.codes.has(code)
          ? '清单列入'
          : '清单未列入';
    const excluded = coverage === '清单未列入';
    const state = excluded && actual !== 'region' && actual !== 'none' ? 'policy' : actual;
    const e = ready(state) ? 100 : authOnly(state) ? 60 : null;
    const value =
      aiKeys.includes(k) && bound && code && !q.cap && q.value != null && e != null && coverage !== '待核实'
        ? Math.round(0.25 * q.value + 0.75 * e)
        : null;
    results[k] = { ...check, k, name, actual, state, coverage, url: policy?.url, value };
  }
  const included = keys.map((k) => results[k]);
  const restricted = included.filter((r) => r.state === 'region' || r.coverage === '清单未列入');
  const scored = included.filter((r) => r.value != null);
  const label = !node
    ? '仅指定节点'
    : !observation.checks
      ? '未预检'
      : !bound
        ? observation.binding === 'multiple'
          ? '多出口'
          : '出口待确认'
        : restricted.length
          ? restricted.some((r) => r.state === 'region')
            ? '地区受限'
            : '地区未列入'
          : q.cap
            ? '风险复核'
            : q.value == null
              ? '证据不足'
              : !code
                ? '地区待确认'
                : scored.length !== keys.length
                  ? '已评 ' + scored.length + '/' + keys.length
                  : '';
  const value =
    label || !keys.length ? null : Math.round(scored.reduce((a, r) => a + r.value, 0) / keys.length);
  return {
    q,
    ai: { value, label: label || band(value)[2], included, scored, restricted },
    results,
    node,
    bound,
  };
}
