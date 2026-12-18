import { vm, $, h, flag, I, stamp } from './ui.js';
import { assess } from './ip-score.js';
import { networkBadges, origin, score } from './ip-panels.js';
import { dayLabel } from './ip-history.js';

export const recentFilter = { kind: 'all', q: '', limit: 50 };
const types = { all: '全部', node: '指定节点', manual: '手动 IP', web: 'Web 出口' };
const icons = { node: 'nodes', web: 'globe', manual: 'edit' };
const label = (item, n) => n?.display || (item.kind === 'node' ? '原节点已变更' : types[item.kind]);
export function filteredHistory() {
  const query = recentFilter.q.trim().toLowerCase();
  const refs = new Map(vm.nodes.map((n) => [n.node_ref, n]));
  const rows = [];
  for (const item of vm.ipHistory.values()) {
    if (recentFilter.kind !== 'all' && recentFilter.kind !== item.kind) continue;
    const n = refs.get(item.report.observation?.node_ref);
    const f = item.facts;
    const terms = [item.ip, f.location, f.network, f.org, f.usage, origin(f), n?.name, label(item, n)];
    for (const m of item.members) {
      const member = refs.get(m.observation.node_ref);
      terms.push(member?.name, member?.display, member?.source);
    }
    if (terms.join(' ').toLowerCase().includes(query)) rows.push({ item, n });
  }
  return rows;
}
const num = (s) => s.value == null ? `<span class="noScore" title="${h(s.label)}">—</span>` : score(s.value, 'line', '—', s.label);

function row({ item, n }) {
  const { ip, report, facts: f, members } = item;
  const s = assess(item);
  const historical = item.kind === 'node' && !members.some((m) => m.observation.node_ref === n?.node_ref);
  const left = item.expires * 1000 - Date.now();
  const note = left <= 86400000 ? '即将到期' : historical ? '历史出口' : '';
  const place = [...new Set([f.used, f.city].filter(Boolean))].join(' · ') || f.location;
  const shared = members.length > 1
    ? `<span class="sharedHint" title="${members.length} 个节点使用此出口">${I('chain',13)}${members.length}</span>` : '';
  return `<button class="recLine recItem" data-act="ip:drawer:${h(item.key)}" aria-label="查看 ${h(ip)} 的报告">
    <span class="rcWhen"><time class="realDate" title="${stamp(report.checked_at)}">${dayLabel(report.checked_at)} <span>${stamp(report.checked_at, true)}</span></time>${note ? `<small class="ageNote ${left <= 86400000 ? 'closing' : ''}">${note}</small>` : ''}</span>
    <span class="rcAddr"><b class="ipText">${h(ip).replaceAll(':', ':<wbr>')}</b>${shared}</span>
    <span class="rcGeo"><span class="geoName" title="${h(place)}">${flag(f.code)}<span>${h(place)}</span></span></span>
    <span class="rcSource"><span class="recSource" title="${h(n?.name || label(item,n))}">${I(icons[item.kind],15)}<span>${h(label(item,n))}</span></span></span>
    <span class="rcType">${networkBadges(f)}</span>
    <span class="rcScore"><small>纯净度</small>${num(s.q)}</span>
    <span class="rcAi"><small>AI</small>${num(s.ai)}</span><span class="rcOpen">${I('next',17)}</span></button>`;
}
function table(rows) {
  if (!rows.length) return `<div class="zeroSearch">${I('search',23)}<h3>没有匹配的检测记录</h3>
    <button class="link" data-act="ip:recent:reset">清除筛选</button></div>`;
  return `<div class="recTable"><div class="recLine recHdr"><span>检测时间 ${I('down',13)}</span>
    <span>IP 地址</span><span>实际地区</span><span>检测来源</span><span>接入类型</span><span>纯净度</span><span>AI 适用度</span><span></span></div>
    ${rows.slice(0,recentFilter.limit).map(row).join('')}</div>
    ${rows.length > recentFilter.limit ? '<button class="link recMore" data-act="ip:more">显示更多记录</button>' : ''}`;
}
export function updateRecent() {
  if (!$('#recordBody')) return;
  const rows = filteredHistory();
  $('#recordBody').innerHTML = table(rows);
  $('#hits').textContent = '近 15 天 · ' + rows.length + ' 个 IP';
}

export function recentPanel() {
  const rows = filteredHistory();
  const available = vm.ipHistory.size > 0;
  const message = vm.ipHistoryError || (vm.ipHistoryReady ? '还没有检测记录' : '正在读取本机记录…');
  return `<section class="card ${available ? 'recent' : 'recZero'}">
    <div class="recHead"><div class="recTitle"><span class="recClock">${I('clock',20)}</span><h2>最近检测</h2>
      <span class="recCount" id="hits">近 15 天 · ${rows.length} 个 IP</span></div>
      ${available ? `<div class="recTools"><div class="seg typeSeg">${Object.entries(types).map(([k,v]) =>
        `<button data-act="ip:recent:${k}" class="${k===recentFilter.kind?'sel':''}" aria-pressed="${k===recentFilter.kind}">${v}</button>`).join('')}</div>
      <label class="findRec">${I('search',16)}<input id="findRec" type="search" placeholder="搜索 IP、节点或地区"
        aria-label="搜索最近检测" autocomplete="off" value="${h(recentFilter.q)}"></label></div>` : ''}
    </div>
    ${available ? `<div id="recordBody">${table(rows)}</div>`
      : `<div>${I('inbox',27)}<b>${h(message)}</b><small>完成检测后，报告会在这里保留 15 天</small></div>`}
    <div class="recFoot"><span>${I('lock',14)}保存在本机，同一 IP 只保留最新报告</span>
      <a class="link" href="#settings/privacy">数据与隐私${I('next',14)}</a></div></section>`;
}
