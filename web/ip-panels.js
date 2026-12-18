import { h, I, chip, btn, stamp } from './ui.js';
import { mark } from './probe-ui.js';
import {
  aiKeys,
  band,
  bands,
  groups,
  products,
  preference,
  scenarios,
  states,
  ready,
  authOnly,
} from './ip-score.js';
import { policyDate } from './ip-regions.js';

const accessTypes = new Map([
  ['住宅宽带', ['residential', 'home']],
  ['企业网络', ['business', 'network']],
  ['商业带宽', ['commercial', 'bars']],
  ['机房托管', ['hosting', 'nodes']],
  ['移动网络', ['wireless', 'bars']],
  ['无线网络', ['wireless', 'wifi']],
  ['教育网络', ['public', 'globe']],
  ['政府网络', ['public', 'globe']],
]);

export function accessBadge(label) {
  const [tone, icon] = accessTypes.get(label) || ['unknown', 'question'];
  return `<span class="chip accessBadge ${tone}">${I(icon, 13)}${h(label || '待确认')}</span>`;
}

export const product = (id, size = 21) =>
  `<span class="ipProduct">${mark(id, size, 'ip')}${products[id]}</span>`;
export const jump = (t, a, icon = 'next') =>
  `<button class="link" data-act="ip:${a}">${t} ${I(icon, 14)}</button>`;
export const origin = (f) =>
  f.alignment === '一致' ? '原生 IP' : f.alignment === '不一致' ? '广播 IP' : '待确认';
export function originBadge(f) {
  const tone = f.alignment === '一致' ? 'native' : f.alignment === '不一致' ? 'broadcast' : 'unknown';
  const note = tone === 'unknown' ? '登记地或使用地证据不足' : `登记地 ${f.registered} · 使用地 ${f.used}，仅作地区对照`;
  return `<span class="originBadge ${tone}" title="${h(note)}">${I(tone === 'native' ? 'globe' : tone === 'broadcast' ? 'routes' : 'info', 11)}${origin(f)}</span>`;
}
export function networkBadges(f) {
  const time = f.typeAt ? '类型核对 · ' + stamp(f.typeAt * 1000) : '';
  return `<span class="typeStack" title="${h(time)}">${accessBadge(f.usage || '类型待确认')}${originBadge(f)}</span>`;
}
const label = (k) => (k === 'q' ? 'IP 纯净度' : 'AI 适用度');

export function score(value, shape = 'number', fallback = '—', note = '') {
  const [, tone, grade] = band(value),
    pct = value ?? 0;
  const title = note || grade;
  const text = value ?? fallback;
  return `<span class="ipScore is-${tone} s-${shape}" title="${h(title)}" aria-label="${h(text)} ${h(title)}">
    <strong>${h(text)}</strong>${shape === 'rail' ? '<small>/ 100</small>' : ''}${['rail', 'line'].includes(shape) ? `<i><b style="width:${pct}%"></b></i>` : ''}</span>`;
}
export function scoreBox(s, drawer = false) {
  const entry = (k) => {
    const v = s[k],
      q = k === 'q';
    const losses = q ? v.reasons.filter((r) => r[1]).sort((a, b) => b[1] - a[1]) : [];
    const primary = losses.length
      ? losses[0][0].split('与')[0] +
        ' −' +
        losses[0][1] +
        (losses.length > 1 ? ' 等 ' + losses.length + ' 项' : '')
      : '未见扣分项';
    const note = q
      ? v.missing.length
        ? '缺少' + v.missing[0]
        : primary
      : v.restricted.length
        ? v.restricted[0].name + ' ' + (v.restricted[0].state === 'region' ? '地区受限' : '未列入地区清单')
        : preference.mode + ' · ' + v.scored.length + '/' + v.included.length + ' 项可评';
    const scoreText = score(v.value, 'rail', '—', v.label + ' · ' + note);
    return `<button class="railScore" data-act="ip:${drawer ? 'tab' : 'section'}:score"><span>${label(k)}</span>${scoreText}<small>${h(v.label)}</small></button>`;
  };
  return entry('q') + entry('ai');
}
const bindNote = (s) => (s.node && !s.bound ? '出口未确认一致，保留单项预检，暂停 AI 评分。' : '');
export function scoreDetails(s) {
  const { q, ai } = s;
  return `<div class="basis">
    <div><h3>IP 纯净度　${score(q.value)} ${chip(q.label, 'neutral')}</h3>
    ${q.reasons.map(([name, loss, rows, reason]) => `<div class="basisRow"><div><b>${name}</b> · ${rows.length} 个来源<small>${rows.length ? h(reason) : '暂无有效证据'}</small></div><b>${!rows.length ? '—' : loss ? '−' + loss : '0'}</b></div>`).join('')}
    <p>${h(q.missing.length ? '暂不出分，缺少' + q.missing.join('、') : q.cap ? '多源强风险证据，最高 49 分' : '从 100 分中扣除三项分值，每项只扣一次')}。${q.conflict ? '各库风险分差距大，建议核对来源。' : ''}来源数按字段统计，未确认上游独立性。</p></div>
    <div><div class="between"><h3>AI 适用度　${score(ai.value)}</h3>${jump(preference.mode, 'prefs', 'down')}</div>
    ${ai.included.map((r) => `<div class="basisRow">${product(r.k, 18)}${verdict(r)}${score(r.value)}</div>`).join('')}
    <p>${h(bindNote(s))}${ai.value == null ? h(ai.label) + '。' : ''}逐项取纯净度的 25% 和入口分的 75%，四舍五入后等权平均。正常入口或公开目录 100，登录或认证入口 60。必需项不全时保留分项。</p></div>
    <div class="ipFlex gradeKey">${bands.map(([min, c, t], i) => `<span class="ipScore is-${c}">${min}–${i ? bands[i - 1][0] - 1 : 100} ${t}</span>`).join('')}<small>v1 · 分数仅供比较，无法预测账号风控</small></div></div>`;
}

export function verdict(r, compact = false) {
  const state = r?.state || 'none',
    name = states[state] || '未确认';
  const tone = ready(state)
    ? 'ok'
    : authOnly(state)
      ? 'auth'
      : ['region', 'policy', 'denied', 'content'].includes(state)
        ? 'no'
        : state === 'none'
          ? 'none'
          : 'unknown';
  const icon = { ok: 'good', auth: 'lock', no: 'close', none: '', unknown: 'info' }[tone];
  return `<span class="verdict v-${tone} ${compact ? 'symbol' : ''}" aria-label="${name}" title="${name}">${icon ? I(icon, compact ? 16 : 14) : '—'}${compact ? '' : name}</span>`;
}

const previewNote = '仅检测公开入口，未验证登录、模型调用、播放或消息收发';
const serviceGroups = [
  groups[0],
  groups[4],
  groups[1],
  ['流媒体', [...groups[2][1], ...groups[5][1]]],
  groups[3],
];

export function serviceSummary(s) {
  if (!s.node)
    return `<section class="regionOnly"><h3>产品地区参考</h3><p>仅按 IP 地区核对公开清单，选择指定节点可预检入口并计算 AI 适用度。</p>${policyList(s)}</section>`;
  const count = Object.values(s.results).filter((r) => r.id).length;
  return `<section class="servicePreview"><div class="between"><h3>${I('globe')}常用 AI 服务</h3>${jump(`全部服务 · ${count}/${Object.keys(products).length}`, 'section:services')}</div>
    ${bindNote(s) ? `<div class="ipNotice">${bindNote(s)}</div>` : ''}
    ${groups[0][1].map((k) => `<button class="entryLine" data-act="ip:detail:${k}">${entryContent(s.results[k])}</button>`).join('')}
    <div class="between">${jump('AI 偏好 · ' + preference.mode, 'prefs', 'down')}${jump('分项检测', 'scope', 'filter')}</div>
    <small>${previewNote}</small></section>`;
}

function policyList(s) {
  return `<div class="policyList">${[...groups[0][1], ...groups[4][1]]
    .map((k) => {
      const r = s.results[k];
      return `<a href="${r.url}" target="_blank" rel="noopener noreferrer">${product(k, 16)}<span>${r.coverage} ${I('upRight', 12)}</span></a>`;
    })
    .join(
      '',
    )}</div><small>地区清单核对于 ${policyDate}，超过 90 天标记待核实。账号、组织及地区例外另计。</small>`;
}

const incidentKeys = { openai: 'gpt', claudeApi: 'claude', studio: 'gemini', google: 'gemini', premium: 'yt' };
const incidentPages = {
  gpt: 'https://status.openai.com/',
  claude: 'https://status.claude.com/',
  gemini: 'https://aistudio.google.com/status',
  router: 'https://status.openrouter.ai/',
};
function entryContent(r) {
  return `${product(r.k, 19)}${verdict(r)}<span>${r.value == null ? '—' : score(r.value) + ' 分'}</span>`;
}
function row(r, open, available) {
  const statusPage = incidentPages[incidentKeys[r.k] || r.k];
  const info = [
    r.host,
    r.status && 'HTTP ' + r.status,
    r.ms != null && r.ms + ' ms',
    r.at && stamp(r.at),
  ].filter(Boolean);
  return `<div class="serviceEntry"><button class="entryLine" data-act="ip:row:${r.k}" aria-expanded="${open}">
  ${entryContent(r)}${I(open ? 'down' : 'next', 14)}</button>
  ${
    open
      ? `<div class="entryInfo">
  <p>指定节点　${states[r.actual]}　${h(info.join(' · '))}</p>
  ${r.site_hint ? `<p>站点跳转路径提示　${h(r.site_hint)} · 仅供参考，未核验片库和播放权限</p>` : ''}
  ${statusPage ? `<a href="${statusPage}" target="_blank" rel="noopener noreferrer">官方服务状态 ${I('upRight', 12)}</a>` : ''}
  ${r.url ? `<a href="${r.url}" target="_blank" rel="noopener noreferrer">官方地区清单 · ${r.coverage} ${I('upRight', 12)}</a>` : ''}
  ${available ? jump('单项重测', 'single:' + r.k, 'refresh') : ''}</div>`
      : ''
  }</div>`;
}
export function serviceTable(item, s, available = true) {
  const selected = item.filter || 'all';
  const options = serviceGroups
    .map(
      ([name], index) =>
        `<option value="${index}" ${selected === String(index) ? 'selected' : ''}>${name}</option>`,
    )
    .join('');
  const visible = serviceGroups.filter((_, i) => selected === 'all' || selected === String(i));
  const keys = visible.flatMap(([, ids]) => ids);
  const count = keys.filter((k) => s.results[k].id).length;
  return `<section class="serviceTable">
  <div class="between"><h3>${I('globe')}服务检测 <small>${count} / ${keys.length} 项已测</small></h3><div class="ipFlex">
    <select aria-label="服务场景" data-ip-change="filter"><option value="all">全部服务</option>${options}</select>${available ? btn('分项检测', 'ip:scope', 'filter', 'white') : ''}</div></div>
  <p>${h(bindNote(s))}${previewNote}</p>
  <div class="entryGroups">${visible
    .map(
      ([title, ids]) => `<section><h4>${title}<small>${ids.length} 项</small></h4>
    ${ids.map((k) => row(s.results[k], item.expanded === k, available)).join('')}</section>`,
    )
    .join('')}</div>
  <details class="policyRef"><summary>官方地区清单 · ${policyDate}</summary>${policyList(s)}</details></section>`;
}

export function controls(kind, checked) {
  const prefs = kind === 'prefs',
    columns = kind === 'columns';
  const options = prefs ? aiKeys : Object.keys(products);
  return `<form id="ipSettings" data-kind="${kind}">
    ${prefs ? `<div class="ipFlex prefModes">${[...Object.keys(scenarios), '自选'].map((v) => `<label><input type="radio" name="preference" value="${v}" ${v === preference.mode ? 'checked' : ''}>${v}</label>`).join('')}</div>` : ''}
    <div class="serviceChoices">${options.map((k) => `<label><input type="checkbox" name="service" value="${k}" ${checked.includes(k) ? 'checked' : ''}>${product(k, 18)}</label>`).join('')}</div>
    <p>${prefs ? '调整当前页面所有节点的必需产品与评分，不发起网络请求。' : columns ? '选择 1–6 项服务在列表中对照。' : '重新核对本节点出口，只显示本轮勾选的预检结果。未测必需项不出总分。'}</p>
    <div class="between"><span role="alert"></span><button type="submit" class="btn primary">${prefs || columns ? '应用' : '开始检测'}</button></div></form>`;
}
