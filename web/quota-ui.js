import { vm, $, h, gb, I, link, percent, quotaGiB, remainingPercent, ring, totals } from './ui.js';
import { quota } from './quota.js';
import { mark } from './source-controls.js';

export const dateText = (s) => `${Number(s.slice(5, 7))} 月 ${Number(s.slice(-2))} 日`;
const short = (s) => s.slice(5, 10).replace('-', '/');
const dot = (s) => `<i class="rx-dot" style="background:${s.color}"></i>`;
function meter(s, ratio, label, value) {
  if (ratio == null) return '';
  const width = percent(ratio);
  return `<div class="rx-meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${width}"
    aria-label="${h(s.label)}${label}流量" aria-valuetext="${value}" title="${value}" style="color:${s.color}"><i style="width:${width}%"></i></div>`;
}
const usedMeter = (s) => meter(s, s.ratio, '已用', `已用 ${s.ratio}%`);
function balanceText(ratio) {
  if (ratio > 0 && ratio < 0.1) return '&lt;0.1%';
  if (ratio > 99.9 && ratio < 100) return '&gt;99.9%';
  return +ratio.toFixed(1) + '%';
}
function balanceMeter(s, ratio) {
  if (ratio == null) return '';
  return meter(s, ratio, '剩余', `剩余 ${balanceText(ratio)}，${quotaGiB(s.remaining)} GiB`);
}
const used = (s) => `<b>${quotaGiB(s.used)}</b> / ${s.total > 0 ? quotaGiB(s.total) : '—'} GiB`;
const avail = (s) => s.total > 0 ? quotaGiB(s.remaining) : '—';
const calc = (s) => quota(s, vm.status.now);
const actionable = (q) => q.mode === 'auto' && !q.reset && !q.expired && !q.stale;
const hasDate = (q) => q.reset && !q.early && !q.expired;
function due(q, staleLabel = '待刷新') {
  if (q.expired) return '套餐已到期';
  if (q.early) return '到期前不重置';
  if (q.reset) return short(q.reset) + ' 重置';
  if (q.mode === 'auto') return q.stale ? staleLabel : '重置日未知';
  return q.label;
}
const act = (s, key) => `data-act="quota:${key}:${h(encodeURIComponent(s.id))}"`;
const edit = (s, body, cl = '') => `<button class="rx-edit ${cl}" ${act(s,'edit')} aria-label="设置${h(s.label)}的流量重置规则">${body}</button>`;
function sync(s, q) {
  if (q.stale) return '待刷新';
  const t = Date.parse(s.last_success_at);
  if (!Number.isFinite(t)) return '尚未同步';
  const stamp = new Date(t + 8 * 3600000).toISOString();
  return short(stamp) + ' ' + stamp.slice(11, 16) + ' 同步';
}

export function resetLine(s) {
  if (s.kind === 'manual') return '<span class="reset-local">—</span>';
  const q = calc(s);
  const title = actionable(q) ? '设置重置日' : hasDate(q) ? dateText(q.reset) : due(q);
  const count = hasDate(q) ? `<small>${q.days} 天后重置</small>` : '';
  return edit(s, `${I('calendar',15)}<span><b>${title}</b>${count}</span>${I('edit',14)}`, 'reset-line' + (q.early ? ' early' : ''));
}

function homeBalance(s, q, ratio) {
  if (ratio == null) return Number.isFinite(s.used)
    ? `<small>已用 ${quotaGiB(s.used)} GiB · 总量未知</small>` : '<small>额度未知</small>';
  const prefs = vm.status.reminders?.settings;
  const threshold = prefs?.enabled && prefs.traffic ? prefs.percent : 10;
  const low = !q.stale && !q.expired && ratio <= threshold;
  return `<span class="rx-balance">剩余 <strong>${avail(s)}</strong> / ${quotaGiB(s.total)} GiB
    <b class="rx-percent${low ? ' low' : ''}">${low ? I('error',13) : ''}${ratio === 0 ? '用尽' : balanceText(ratio)}</b></span>`;
}

export function homeQuota(s, index = 0) {
  const name = mark(s.color,index) + h(s.label);
  if (s.kind === 'manual') return `<div class="rx-home-row"><div class="between"><b class="rx-source">${name}</b><small>本机节点</small></div></div>`;
  const q = calc(s);
  const ratio = remainingPercent(s);
  const when = hasDate(q) ? `${q.days} 天后重置` : due(q, '重置日未知');
  const reset = actionable(q) ? edit(s, I('calendar',14) + '设置重置日') : `<span>${I('calendar',14)}${when}</span>`;
  const expiry = q.stale ? '数据待刷新' : q.expiry ? q.expiry + ' 到期' : '到期日未知';
  return `<div class="rx-home-row${q.stale ? ' stale' : ''}">
    <div class="between"><button class="rx-source" ${act(s,'detail')} aria-haspopup="dialog" aria-label="查看${h(s.label)}的订阅余量">${name}</button>
      ${homeBalance(s,q,ratio)}</div>
    ${balanceMeter(s,ratio)}
    <div class="between rx-dates${q.early || q.expired ? ' early' : ''}">${reset}<small>${expiry}</small></div>
  </div>`;
}

const remote = (r) => r.src && r.src.kind !== 'manual';
export function statsQuota(routes) {
  const sources = routes.filter(remote);
  if (!sources.length) return '';
  const rows = sources.map(({ src: s, index }) => {
    const q = calc(s);
    return `<button class="rx-statrow" data-u="route:${index}"><b>${dot(s)}${h(s.label)}</b>
      <span class="rx-track"><small>${used(s)}</small>${usedMeter(s)}</span>
      <span class="rx-stamp">${hasDate(q) ? `${q.days} 天后重置` : due(q)}</span>${I('next',14)}</button>`;
  }).join('');
  return `<section class="rx-stats"><div class="between rx-statshead"><h3>服务商额度</h3><button class="link" data-u="quota">查看全部 ${I('next',14)}</button></div>${rows}</section>`;
}

function show(title, body, kind, subtitle = '') {
  const d = $('#dialog');
  d.className = 'rx-dialog ' + kind;
  d.innerHTML = `<div class="rx-title"><div><h2 id="dialogTitle">${title}</h2>${subtitle}</div><button class="iconlink rx-close" data-act="close" aria-label="关闭">${I('close',19)}</button></div>` + body;
  if (!d.open) d.showModal();
  else d.querySelector('button').focus({ preventScroll: true });
  d.scrollTop = 0;
}

export function allQuotas(routes) {
  const all = routes.filter(remote).map(({ src: s, index }) => {
    const q = calc(s);
    return `<button class="rx-all-item" data-u="route:${index}:all">
      <span class="rx-id">${ring(s.ratio,s.color,44)}<b>${h(s.label)}</b></span>
      <span><b>${avail(s)} GiB 可用</b><small>${s.total > 0 ? `共 ${gb(s.total)} GiB` : '总量未知'}</small></span>
      <span class="rx-stamp"><b>${due(q)}</b>${hasDate(q) ? `<small>${q.days} 天后</small>` : ''}</span>${I('next',16)}</button>`;
  }).join('');
  const t = totals();
  show('服务商额度', `<div class="rx-all">${all}</div><div class="rx-bottom"><small>按服务商最近一次回报显示</small>${link('管理订阅','subscriptions')}</div>`,
    'rx-quota', `<p>剩余 ${t.remaining} GiB　/　${t.partial ? '已知' : '共'} ${t.total} GiB</p>`);
}

export function quotaFacts(s) {
  const q = calc(s);
  const ratio = remainingPercent(s);
  const balance = ratio == null ? '额度未知' : `<strong>${avail(s)}</strong> GiB 可用`;
  const consumption = Number.isFinite(s.used) ? `<small>已用 ${used(s)}</small>` : '';
  const name = q.mode === 'auto' && q.reset ? '订阅提供' : q.label;
  const items = [
    ['下次重置', hasDate(q) ? q.reset : due(q)],
    ['套餐到期', q.expiry || '未知'],
  ];
  const rule = `<span>重置规则</span><b>${name}${I('edit',14)}</b>`;
  return `<div class="between rx-dhead"><h3>服务商额度</h3><small>${sync(s,q)}</small></div>
    <div class="between rx-btext"><div>${balance}</div>${consumption}</div>
    ${vm.view === 'home' ? balanceMeter(s, ratio) : usedMeter(s)}
    <div class="rx-facts">${items.map(([k, v]) => `<div><small>${k}</small><b>${v}</b></div>`).join('')}</div>
    ${edit(s, rule, 'rx-rule')}`;
}

export function quotaDetail(s, local = '', links = '', back = false) {
  const prev = back ? `<button class="iconlink" data-u="quota" aria-label="返回全部额度">${I('prev')}</button>` : '';
  show(prev + dot(s) + h(s.label), `${local}<section class="rx-detailbox">${quotaFacts(s)}</section>${links}`, 'rx-detail');
}
