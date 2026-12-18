import { dayLabel } from './ip-history.js';
import { preferences } from './preferences.js';
import { product, networkBadges, origin, jump, score, verdict as serviceState } from './ip-panels.js';
import { assess, aiKeys, band, groups, preference, products, ready, required, states } from './ip-score.js';
import { choice, subline, box, note, mark, updateDialog } from './probe-ui.js';
import {
  vm,
  mixedPort,
  $,
  $$,
  h,
  text,
  api,
  popup,
  toast,
  project,
  ms,
  regionGroups,
  sky,
  sea,
  ochre,
  stamp,
  flag,
  I,
  chip,
  btn,
  pairs,
  iconlink,
  pageTitle,
} from './ui.js';
const defaultFilters = {
  q: '',
  src: '',
  area: '',
  type: '',
  service: '',
  sort: '',
  tested: false,
  active: false,
  page: 0,
};
const filt = { ...defaultFilters, view: 'info', filtersOpen: false, limit: 50 };

export function resetNodeFilters() {
  Object.assign(filt, defaultFilters, { filtersOpen: false });
}

function picker(t, list, v, id) {
  return `<label class="pick"><select aria-label="${t}" data-pick="${id}">${id !== 'limit' ? `<option value="">${t}</option>` : ''}${list.map((n) => `<option value="${h(n)}" ${n == v ? 'selected' : ''}>${h(n)}${id === 'limit' ? ' 条 / 页' : ''}</option>`).join('')}</select>${I('down', 14)}</label>`;
}
const canProbe = (n) => n?.loaded && !['DIRECT', 'REJECT'].includes(n.name);
const maxProbes = 3;
const latencyFailure = () => chip(I('x', 14) + '失败', 'bad latencyFailure');
function signalBars(delay) {
  const bars = delay >= 230 ? 2 : delay >= 150 ? 3 : 4;
  const color = !delay ? 'currentColor' : bars === 2 ? ochre : bars === 3 ? sky : sea;
  return `<svg aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="${color}">${[0, 1, 2, 3].map((i) => `<rect x="${i * 4}" y="${11 - i * 2.8}" width="2.5" height="${4 + i * 2.8}" rx="1" opacity="${i < bars ? 1 : 0.2}"/>`).join('')}</svg>`;
}
function latency(n, interactive = false) {
  if (!n.loaded) return '<small>未载入</small>';
  const busy = vm.latencyPending.has(n.node_ref);
  const state = n.probe?.state;
  const failed = state === 'failed' || (!n.probe && !n.delay && n.alive === false);
  const time = n.probe?.checked_at || n.measured;
  const baseline = `Gstatic 204 · ${n.probe ? 'HTTPS' : n.baseline || 'HTTPS'}`;
  const attrs = `data-latency="${n.node_ref}"`;
  let label, value;
  if (busy) {
    label = '测试中';
    value = signalBars() + label;
  } else if (failed) {
    label = '失败';
    value = latencyFailure();
  } else if (state === 'unknown') {
    label = '未确认';
    value = chip(label, 'neutral');
  } else if (n.delay) {
    label = n.delay + ' 毫秒';
    value = signalBars(n.delay) + ms(n.delay);
  } else {
    label = '未测试';
    value = `<small>${I('zap', 14)}${label}</small>`;
  }
  const title = time && !busy ? `${baseline} · ${stamp(time)}` : 'Gstatic 204 · HTTPS';
  if (!interactive || !canProbe(n))
    return `<span class="latency" ${attrs} title="${h(title)}">${value}</span>`;
  const action = busy ? '正在测试延迟' : time || failed ? '重新测试延迟' : '测试延迟';
  return choice(
    'probe:latency:' + n.node_ref,
    `<span class="latency">${value}</span>${busy ? '' : I('refresh', 14)}`,
    'latencyTest',
    `${attrs} aria-busy="${busy}" aria-disabled="${busy}" aria-label="${action} · ${h(n.name)} · ${label}" title="${action} · ${time && !busy ? '上次 ' : ''}${h(title)}"`,
  );
}

const checked = (n) => vm.ipSelected.has(n.node_ref);
const inUse = (n) => !!n.scenes?.length;
const isCurrent = (n) =>
  n.match && n.ipRecord && !n.ipRecord.phase && !n.ipRecord.options &&
  (!n.ipRecord.expires || n.ipRecord.expires * 1000 > Date.now());
const exitIP = (n) => (isCurrent(n) && n.match.observation?.binding === 'stable' ? n.match.ip : '');
const details = (n) => (isCurrent(n) ? assess(n.ipRecord) : null);
function counter(list) {
  const result = new Map();
  for (const n of list) {
    const ip = n.exit?.status === 'ok' ? n.exit.ip : exitIP(n);
    if (ip) result.set(ip, (result.get(ip) || 0) + 1);
  }
  return result;
}
const shared = () => chip(I('chain', 12) + '同出口');
const nScore = (m, shape = 'number') =>
  !m
    ? '<span class="dim">—</span>'
    : m.value == null
      ? `<small class="naScore" title="${h(m.label)}">${h(m.label)}</small>`
      : score(m.value, shape, '—', m.label);
const reports = (n) => {
  const entry = n.ipRecord;
  if (!entry) return '<small>未检测</small>';
  if (entry.phase) return '<small class="inFlight">检测中…</small>';
  if (entry.options) return chip('待选出口', 'warm');
  if (entry.error && !entry.report) return chip('检测失败', 'warm');
  return '';
};
function compareTop() {
  const ns = vm.nodes.filter(checked);
  if (!ns.length) return '';
  const count = counter(ns);
  const cards = ns
    .map((n) => {
      const data = details(n);
      const normal = required().filter((k) => ready(data?.results[k]?.state)).length;
      const duplicate = count.get(exitIP(n)) > 1;
      return `<article><div class="between"><div class="ipFlex">${flag(n.country)}<b title="${h(n.name)}">${h(n.display)}</b>${duplicate ? shared() : data?.bound && normal === required().length ? chip(normal + ' 项入口正常', 'good') : ''}</div>
   ${vm.ipBatch ? '' : iconlink('close', '移出 ' + n.display, 'ip:check:' + n.node_ref)}</div>
   <div class="between cmpIP">${reports(n) || `<span class="mono">${h(n.ip)}</span>`}${latency(n)}</div>
   <div class="between cmpValues"><span>纯净度 ${nScore(data?.q)}</span><span>AI 适用度 ${nScore(data?.ai)}</span><span>入口正常 ${data ? `<b>${normal}/${required().length}</b>` : '—'}</span></div>
   </article>`;
    })
    .join('');
  const done = ns.filter(exitIP).length;
  return `<section class="card compareTop"><div class="between">
   <div class="ipFlex"><h2>${I('network', 17)} 节点比较</h2><small>${ns.length} 个节点 · ${count.size} 个独立出口${ns.length > done ? ' · ' + (ns.length - done) + ' 个待确认' : ''}</small></div>
   <div class="ipFlex">${jump(preference.mode, 'prefs', 'down')}${vm.ipBatch ? '' : jump('清空', 'clear', 'close')}${jump(vm.ipCollapse ? '展开' : '收起', 'collapse', 'down')}</div></div>
   ${vm.ipCollapse ? '' : `<div class="cmpGrid">${cards}</div>`}</section>`;
}
const byService = (k) => Object.values(products).indexOf(k);
function nodeList() {
  const types = [...new Set(vm.nodes.map((n) => n.type || '待检测'))];
  if (!types.includes(filt.type)) filt.type = '';
  const work = vm.ipBatch;
  const queued = vm.nodes.filter(n => n.exit?.queued).length;
  const fast = vm.nodes.some(n => n.exit?.queued === 2);
  const buttons =
    probeButtons('nodes') +
    (queued ? btn(`取消${fast ? '快速更新' : '排队'} · ${queued}`, 'ip:cancel-exits', 'close', 'white')
      : btn('更新出口', 'ip:refresh-exits', 'refresh', 'white')) +
    btn(
      work ? `${work.stop ? '停止中' : '停止检测'} ${work.done}/${work.keys.length}` : '批量检测 IP',
      'ip:batch',
      work ? 'close' : 'shield',
      work ? 'white' : 'primary',
    );
  const view = filt.view === 'services';
  const options = [...new Set(vm.nodes.map((n) => n.region).filter(Boolean))];
  if (options.some((r) => !regionGroups.has(r)) && !options.includes('其他')) options.push('其他');
  if (!options.includes(filt.area)) filt.area = '';
  return (
    pageTitle(buttons, chip(vm.nodes.length + ' 个节点', 'neutral')) +
    compareTop() +
    `<div class="between lastScan"><div class="ipFlex">${I('clock', 16)}<b id="latestScan"></b><span id="filtercount"></span></div>
    <div class="nodeActs">${queued ? '' : `<button class="link exitFast" data-act="ip:fast-exits" title="${vm.ipSelected.size ? '已选节点' : '全部节点'} · 只更新出口与网络资料">${I('zap', 14)}快速更新</button>`}<a class="link" href="#settings/privacy">${vm.autoExits ? '每 48 小时' : '更新设置'}${I('down', 13)}</a>
    <a href="#report" class="link">检测记录${I('next', 14)}</a>
    <button class="link" data-act="tested" aria-pressed="${filt.tested}">${I('filter', 15)}${filt.tested ? '显示全部' : '只看已测'}</button></div></div>` +
    `<section class="card nodeTable ipList">
 <div class="toolbar"><div class="input">${I('search')}<input id="search" type="search" value="${h(filt.q)}" placeholder="搜索节点、IP 或 ASN" aria-label="搜索节点、IP 或 ASN"></div>
 <button class="btn nodeFilters" aria-expanded="${filt.filtersOpen}" data-act="filters">${I('filter', 15)}筛选<span id="filterTotal"></span></button>
 <div class="nodeOptions">${picker(
   '全部来源',
   vm.sources.map((s) => s.label),
   filt.src,
   'src',
 )}${picker('全部地区', options, filt.area, 'area')}${picker('IP 类型', types, filt.type, 'type')}
 ${picker('必需服务', ['全部必需项', ...Object.values(products)], filt.service, 'service')}</div>
 <button class="link nodeReset" data-act="reset" title="重置筛选并恢复默认排序" disabled>${I('reset', 15)}重置</button>
 <div class="nodeViewControls"><div class="seg"><button data-act="view-info" class="${view ? '' : 'sel'}">节点信息</button><button data-act="view-services" class="${view ? 'sel' : ''}">服务对照</button></div>
 ${picker('默认排序', ['最近检测', '延迟优先', '纯净度优先', 'AI 适用度优先', '已测优先'], filt.sort, 'sort')}</div></div>
 <div class="between ipLegend"><div class="ipFlex"><button id="activeNodes" data-act="active" class="link" aria-pressed="${filt.active}" title="${filt.active ? '显示全部节点' : '只看在用节点'}" hidden></button><span class="nodeHint">${view ? `${serviceState({ state: 'normal' }, true)}入口正常或目录可见 ${serviceState({ state: 'login' }, true)}需登录或认证 ${serviceState({ state: 'region' }, true)}受限或拒绝 ${serviceState({ state: 'challenge' }, true)}待核实　— 未检测` : '点击行查看详情，点击延迟重测'}</span></div>
 <div class="ipFlex">${jump(preference.mode, 'prefs', 'down')}${view ? jump('自选服务列', 'columns', 'filter') : ''}</div></div>
 <div class="scrollnodes"><table class="${view ? 'svcTable' : 'infoTable'}"><thead><tr>
 <th>选择</th><th>节点 / 来源</th><th>${view ? '最近出口 IP' : '出口 IP / 网络组织'}</th>${view ? '' : '<th>接入类型</th>'}
 <th>纯净度</th><th>AI 适用度</th>${view ? vm.ipColumns.map((k) => `<th>${product(k, 17)}</th>`).join('') : '<th>风险线索</th><th>延迟</th><th>检测时间</th>'}<th>操作</th></tr></thead>
 <tbody id="rows"></tbody></table></div><footer id="pager"></footer></section>
 <button class="nodeTop" data-act="nodeTop" aria-label="回到顶部" title="回到顶部" hidden>${I('back',18)}</button>
 <details class="ipHelp"><summary>IP 检测说明</summary>勾选最多 3 个节点进行比较。更新出口和快速更新只核对网络资料，未勾选时更新全部节点。完整检测启动临时内核，经 ipify 与 IP.SB 核对前后出口，经节点预检 ${Object.values(products).join('、')} 等公开服务，经本机 ${mixedPort()} 向 IPQuery、RIPEstat、IP2Location.io、ipapi.is、proxycheck.io、IPfastcheck、IPLocate、Layer3 Intel 和已配置的 AbuseIPDB 查询出口 IP，仅向 Cloudflare Radar 提交 ASN。不会切换代理或使用账号。最近 15 天的报告保存在本机，同一 IP 仅保留最新情报。每个节点的出口与服务实测单独计时，手动查询不会延长实测期限。必需服务筛选仅保留入口正常或目录可见的单出口节点。</details>`
  );
}

function filtered() {
  const wanted =
    filt.service === '全部必需项'
      ? required()
      : filt.service
        ? [Object.keys(products)[byService(filt.service)]]
        : [];
  const list = vm.nodes.filter(
    (n) =>
      [n.name, n.display, n.source, n.ip, n.protocol, n.region, n.country, n.profile?.org, n.profile?.network, n.profile && origin(n.profile)]
        .join(' ')
        .toLowerCase()
        .includes(filt.q.trim().toLowerCase()) &&
      (!filt.active || inUse(n)) &&
      (!filt.tested || isCurrent(n)) &&
      (!filt.src || n.source === filt.src) &&
      (!filt.area || (filt.area === '其他' ? !regionGroups.has(n.region) : n.region === filt.area)) &&
      (!filt.type || (n.type || '待检测') === filt.type) &&
      (!wanted.length || (exitIP(n) && wanted.every((k) => ready(details(n)?.results[k]?.state)))),
  );
  function order(n) {
    switch (filt.sort) {
      case '最近检测': return -((n.match && Date.parse(n.at)) || 0);
      case '延迟优先': return n.delay ?? Infinity;
      case '已测优先': return isCurrent(n) ? 0 : 1;
      case '纯净度优先': return -(details(n)?.q.value ?? -1);
      case 'AI 适用度优先': return -(details(n)?.ai.value ?? -1);
      default: return 0;
    }
  }
  // Pin before slicing. Comparison checkboxes never affect order or page size.
  return list.sort((a, b) => Number(inUse(b)) - Number(inUse(a)) || order(a) - order(b));
}
function visible() {
  const offset = filt.limit * filt.page;
  return filtered().slice(offset, offset + filt.limit);
}
function sceneLabel(n, all = false) {
  if (!inUse(n)) return '';
  const names = h(n.scenes.join(' · '));
  const extra = n.scenes.length > 1 ? ' +' + (n.scenes.length - 1) : '';
  return `<span class="sceneLabel" title="${names}">${I('thumbtack', 14)}${all ? names : h(n.scenes[0]) + extra}</span>`;
}
function riskSignal(n, data) {
  if (!data || !n.risk?.known) return '—';
  const lead = n.risk.lead;
  return `<span class="riskSignal ${lead ? 'hasRisk' : ''}">${I(lead ? 'info' : 'good', 15)}${h(lead || '未见标记')}</span>`;
}
function exitHint(n) {
  const x = n.exit;
  if (x?.queued) return '排队中';
  const update = ({ failed: '上次', multiple: '多出口', limited: '限流' })[x?.status];
  const stale = x?.at && Date.now() - x.at > 48 * 3600000;
  return update || (stale ? '待更新' : !n.measuredIP && n.ip ? '历史' : '');
}
function tableRow(n, count) {
  const view = filt.view === 'services',
    key = n.node_ref,
    data = details(n);
  const result = reports(n);
  const org = [n.profile?.network, n.profile?.org].filter(Boolean).join(' · ');
  const x = n.exit;
  const hint = exitHint(n);
  const address = n.ip
    ? `<span class="mono" title="出口核对 · ${stamp(x?.at || n.at)}">${h(n.ip)}</span>${hint ? `<small class="exitHint">${hint}</small>` : count.get(n.ip) > 1 ? shared() : ''}`
    : hint ? `<small>${x?.status === 'failed' ? '核对失败' : hint}</small>` : '';
  const property = n.profile ? networkBadges(n.profile) : '—';
  const state = n.ipRecord?.phase ? '检测中' : n.ipRecord ? '报告' : '检测 IP';
  const busy = vm.ipJob || vm.ipBatch;
  const expiry = n.ipRecord?.expires * 1000;
  const due = expiry && expiry - Date.now() <= 86400000;
  const date = n.match
    ? `<span class="whenBlock"><b>${dayLabel(n.at)}</b>${stamp(n.at, true)}</span>${due ? '<small>即将到期</small>' : ''}` : '—';
  const info = view
    ? vm.ipColumns
        .map((k) => {
          const r = data?.results[k];
          return `<td class="svcResult"><span class="svcName">${product(k, 14)}</span>${r ? `<button data-act="ip:site:${key}:${k}" title="${products[k]} · ${states[r.state]}">${serviceState(r, true)}</button>` : '—'}</td>`;
        })
        .join('')
    : `<td>${riskSignal(n, data)}</td><td class="latencyCell" aria-live="polite">${latency(n, true)}</td><td class="scanDate${due ? ' due' : ''}" title="${n.match ? stamp(n.at) : ''}${expiry ? ' · ' + stamp(expiry) + ' 到期' : ''}">${date}</td>`;
  return `<tr data-id="${n.id}" class="${inUse(n) ? 'inUse' : ''} ${checked(n) ? 'ipPicked' : ''} ${vm.ipFocus === key ? 'ipOpen' : ''}">
 <td><button class="ipCheck" role="checkbox" aria-label="比较 ${h(n.name)}" aria-checked="${checked(n)}" data-act="ip:check:${key}" ${!n.loaded || vm.ipBatch ? 'disabled' : ''}>${checked(n) ? I('check', 14) : ''}</button></td>
 <td><button class="nname" aria-haspopup="dialog" title="${h([n.name, ...(n.scenes || [])].join(' · '))}" data-act="node-${n.id}">${flag(n.country)}<span>
   <span class="nodeLabel"><b>${h(n.display)}</b>${sceneLabel(n)}</span>
   <small>${h(n.source)} · ${h(n.protocol.toUpperCase())}　${n.multiplier_known === false ? '未标注' : n.multiplier != null ? h(n.multiplier) + '×' : ''}</small></span></button></td>
 <td><div class="addrCell">${n.ipRecord ? result || address : address || result}</div>
   ${!view && org ? `<small class="ipOrg" title="${h(org)}">${h(org)}</small>` : ''}</td>
 ${view ? '' : `<td class="ipKind">${property}</td>`}
 <td class="qCell">${nScore(data?.q, view ? 'number' : 'line')}</td><td class="aiCell">${nScore(data?.ai, view ? 'number' : 'line')}</td>
 ${info}<td>${n.ipRecord && n.loaded && !busy ? iconlink('refresh', '重新检测 ' + n.display, 'ip:start:' + key) : ''}
 <button class="link ipRow" data-act="ip:${n.ipRecord ? 'drawer' : 'start'}:${key}" ${!n.ipRecord && (!n.loaded || busy) ? 'disabled' : ''}>${state} ${I('next', 13)}</button></td></tr>`;
}
function showRows(reset = false) {
  if (!$('#rows')) return;
  const list = filtered(),
    num = Math.max(1, Math.ceil(list.length / filt.limit));
  if (reset) filt.page = 0;
  filt.page = Math.min(filt.page, num - 1);
  const first = filt.limit * filt.page,
    ns = list.slice(first, first + filt.limit);
  vm.ipOrder = list.map((n) => n.node_ref);
  const count = counter(list);
  const filterCount = [filt.src, filt.area, filt.type, filt.service].filter(Boolean).length;
  if ($('#filterTotal')) $('#filterTotal').textContent = filterCount || '';
  const resetButton = $('.nodeReset');
  if (resetButton) resetButton.disabled = Object.keys(defaultFilters).every((key) => filt[key] === defaultFilters[key]);
  const active = $('#activeNodes');
  if (active) {
    const used = list.filter(inUse).length;
    active.hidden = !used && !filt.active;
    active.innerHTML = I('thumbtack', 16) + (filt.active ? '仅看在用' : '在用置顶') +
      `<b>${used}</b>` + (filt.active ? I('close', 13) : '');
  }
  $('#latestScan').textContent = `出口 ${list.filter((n) => n.measuredIP).length} / ${list.length}`;
  const measured = list.filter((n) => n.ipRecord?.report).length;
  const pending = list.filter(n => n.exit?.queued).length;
  $('#filtercount').textContent = pending ? `排队中 ${pending}` :
    measured || preferences().recall ? `可看报告 ${measured}` : '';
  $('#rows').innerHTML =
    ns.map((n) => tableRow(n, count)).join('') ||
    `<tr><td colspan="${filt.view === 'services' ? 6 + vm.ipColumns.length : 10}"><div class="empty">没有匹配的节点　<button class="link" data-act="reset">清除筛选</button></div></td></tr>`;

  const pageButtons = Array.from({ length: num }, (_, i) => i).filter(
    (i) => !i || i === num - 1 || Math.abs(i - filt.page) < 2,
  );
  $('#pager').innerHTML =
    `<div class="range">${list.length ? first + 1 : 0} – ${first + ns.length}　/　共 ${list.length} 个节点</div>${picker('每页条数', [20, 50, 100], filt.limit, 'limit')}<div class="pagerNav"><button aria-label="上一页" data-page="${filt.page - 1}" ${first === 0 ? 'disabled' : ''}>${I('prev', 14)}</button>${pageButtons.map((i, j) => `${i - pageButtons[j - 1] > 1 ? '…' : ''}<button class="${i === filt.page ? 'active' : ''}" data-page="${i}">${i + 1}</button>`).join('')}<button aria-label="下一页" data-page="${filt.page + 1}" ${filt.page + 1 >= num ? 'disabled' : ''}>${I('next', 14)}</button></div>`;
}
const benchmarks = {
  cloudflare: { label: 'Cloudflare 204', host: 'cp.cloudflare.com', icon: 'cf' },
  connectivity: { label: 'Google 204', host: 'www.google.com', icon: 'google' },
  latency: { label: 'Gstatic 204', host: 'www.gstatic.com', icon: 'google' },
};
const connectivity = ['cloudflare', 'connectivity'];
let draft,
  latest,
  onlyFailed = false;
const option = (key, label, cls = '', extra = '') => choice('probe:' + key, label, cls, extra);
const passed = (result) => result?.state === 'passed';
function verdict(result, kind) {
  if (!result) return chip('未测', 'neutral');
  if (passed(result)) return chip('符合预期', 'good');
  if (result.state === 'failed') return kind === 'latency' ? latencyFailure() : chip('未达预期', 'warm');
  return chip(result.state === 'busy' ? '繁忙' : '未确认', 'neutral');
}
function stopLabel(batch) {
  return `${batch.cancelled ? '正在停止' : '停止测试'} ${batch.done}/${batch.total}`;
}
function probeButtons(view) {
  if (vm.batch) return btn(stopLabel(vm.batch), 'probe:cancel', 'close', 'white');
  const recall =
    latest && latest.profile === vm.net.profile_version
      ? btn('上次结果', 'probe:results', 'doc', 'white')
      : '';
  return (
    recall +
    (view === 'exits'
      ? btn('检测出口', 'testExits')
      : btn('延迟测试', 'latency', 'zap', 'white') + btn('连通性测试', 'connectivity', 'pulse', 'white'))
  );
}

const serviceCategories = {
  全部: Object.keys(products),
  AI: aiKeys,
  流媒体: [...groups[2][1], ...groups[5][1]],
  社交通讯: groups[3][1],
};
function serviceMatrix(n, data, category) {
  if (!data) {
    const pending = n.ipRecord?.phase || n.ipRecord?.options;
    const reason = pending ? reports(n) : n.ipRecord?.error ? '检测失败' : '暂无匹配的服务报告';
    const hint = pending ? '请查看检测进度或选择出口。' : '检测当前节点的出口后，可查看评分和服务预检结果。';
    return `<section class="nodeNoReport">${I('shield', 30)}<h3>${reason}</h3><p>${hint}</p></section>`;
  }
  const buttons = Object.keys(serviceCategories).map((name) =>
    choice('node:category:' + name, name, '', `aria-pressed="${name === category}"`)).join('');
  const keys = serviceCategories[category];
  const results = keys.map((key) => {
    const r = data.results[key];
    return choice(`ip:site:${n.node_ref}:${key}`, product(key, 17) + serviceState(r), 'nodeService',
      `title="${h(products[key])} · ${h(states[r.state])}"`);
  }).join('');
  return `<section class="nodeServices">
    <div class="between"><h3>服务对照 <small>${keys.length}</small></h3>
      <div class="nodeCategories" role="group" aria-label="筛选服务">${buttons}</div></div>
    <div class="nodeServiceGrid" style="--rows:${Math.ceil(keys.length / 2)}">${results}</div></section>`;
}

function scoreRing(title, score, subtitle) {
  const value = score?.value;
  const label = value == null ? score?.label || '未评分' : subtitle || score.label;
  return `<div class="nodeMetric"><span class="ipScore is-${band(value)[1]}">
    <svg viewBox="0 0 54 54" aria-hidden="true"><circle cx="27" cy="27" r="22" />
      ${value ? `<circle cx="27" cy="27" r="22" pathLength="100" stroke-dasharray="${value} 100" transform="rotate(-90 27 27)"/>` : ''}</svg>
      <strong>${value ?? '—'}</strong></span><div><b>${title}</b><small>${h(label)}</small></div></div>`;
}

function exitInfo(n) {
  const rows = connectivity.map((key) => {
    const result = n.connectivity?.[key], site = benchmarks[key];
    return `<div class="nodeProbe" title="${stamp(result?.checked_at)}">${mark(site.icon, 18)}
      <b>${site.label}</b><span>${ms(result?.delay)}</span>${verdict(result)}</div>`;
  }).join('');
  const f = n.profile;
  const location = f?.code ? flag(f.code) + ' ' + text(f.location) : '待确认';
  const org = f ? `<span>${h(f.network)}${f.org ? `<small>${h(f.org)}</small>` : ''}</span>` : '';
  const hint = exitHint(n);
  const ip = n.ip
    ? `<span class="mono">${h(n.ip)}</span>${hint ? chip(hint, 'neutral') : ''}${iconlink('copy', '复制出口 IP', 'node:copy')}`
    : n.exit?.status === 'failed' ? '核对失败' : hint || '未采集';
  return `<section class="nodeFacts"><div class="between"><h3>出口信息</h3><small>${stamp(n.exit?.at || n.at)}</small></div>
    ${pairs([
      ['出口 IP', ip],
      ['标注地区', text(n.region)],
      ['实测地区', location],
      ['网络组织', f?.network || f?.org ? org : '—'],
      ['接入类型', f ? networkBadges(f) : '—'],
    ])}
    <div class="between"><h3>连通性</h3><small>本页最近结果</small></div>${rows}</section>`;
}

function nodeDetail(n, category = '全部') {
  if (!n) return;
  const d = $('#dialog'), data = details(n);
  const order = vm.view === 'nodes' ? vm.ipOrder : [];
  const index = order.indexOf(n.node_ref);
  const move = (dir, label, disabled) => choice('node:' + dir, I(dir), 'iconlink',
    `aria-label="${label}" title="${label}" ${disabled ? 'disabled' : ''}`);
  const nav = index < 0 ? '' : `<small>${index + 1} / ${order.length}</small>
    ${move('prev', '上一个节点', index === 0)}${move('next', '下一个节点', index + 1 >= order.length)}`;
  const multiplier = n.multiplier_known === false || n.multiplier == null ? '未标注' : h(n.multiplier) + '×';
  const report = data || n.ipRecord?.phase || n.ipRecord?.options;
  const busy = vm.ipJob || vm.ipBatch;
  const action = report
    ? btn(data ? '完整 IP 报告' : '查看检测', 'ip:drawer:' + n.node_ref, 'doc')
    : choice('ip:start:' + n.node_ref, I('shield', 16) + '检测 IP', 'btn primary',
      !canProbe(n) || busy ? 'disabled' : '');
  d.className = 'nodeDetail';
  d.innerHTML = `<header class="nodeHead" data-ref="${h(n.node_ref)}">
    ${flag(n.country)}<div class="nodeTitle"><div><h2 id="dialogTitle" tabindex="-1" title="${h(n.name)}">${h(n.display)}</h2>${sceneLabel(n, true)}</div>
      <small>${[h(n.source), h(n.protocol.toUpperCase()), multiplier].filter(Boolean).join(' · ')}</small></div>
    <div class="nodeNav">${nav}${iconlink('close', '关闭详情', 'close')}</div></header>
    <div class="nodeBody"><div class="nodeMetrics">
      ${scoreRing('IP 纯净度', data?.q)}${scoreRing('AI 适用度', data?.ai, preference.mode)}
      <div><small>延迟 · Gstatic</small>${latency(n, true)}</div>
      <div><small>风险线索</small>${riskSignal(n, data)}</div>
    </div>
    <div class="nodeColumns">${exitInfo(n)}${serviceMatrix(n, data, category)}</div></div>
    <footer class="nodeFooter"><small role="status">${I('info', 14)}${data ? '仅预检公开入口，未登录账号' : '检测仅通过此节点，不切换代理'}</small>
      ${choice('speed-' + n.id, I('pulse', 16) + '连通性测试', 'btn white', canProbe(n) ? '' : 'disabled')}${action}</footer>`;
  if (!d.open) d.showModal();
  $('#dialogTitle').focus({ preventScroll: true });
}

export function refreshNodeDetail() {
  const head = $('#dialog.nodeDetail[open] .nodeHead');
  if (!head) return;
  const n = vm.nodes.find((n) => n.node_ref === head.dataset.ref);
  if (!n) return $('#dialog').close();
  const offset = $('.nodeBody').scrollTop;
  const category = $('.nodeCategories [aria-pressed=true]')?.textContent;
  updateDialog(() => nodeDetail(n, category));
  $('.nodeBody').scrollTop = offset;
}

export async function nodeAction(action) {
  const head = $('#dialog.nodeDetail[open] .nodeHead');
  if (!head) return;
  const n = vm.nodes.find((n) => n.node_ref === head.dataset.ref);
  if (!n) return $('#dialog').close();
  const [, key, value] = action.split(':');
  if (key === 'copy') {
    const button = $('.nodeFacts [data-act="node:copy"]');
    try {
      await navigator.clipboard.writeText(n.ip);
      button.innerHTML = I('check');
      button.setAttribute('aria-label', '已复制');
    } catch {
      button.replaceWith('请手动复制');
    }
  } else if (key === 'category') {
    $('.nodeServices').outerHTML = serviceMatrix(n, details(n), value);
    $('.nodeCategories [aria-pressed=true]')?.focus({ preventScroll: true });
  } else {
    const index = vm.ipOrder.indexOf(n.node_ref);
    if (index < 0) return;
    const ref = vm.ipOrder[index + (key === 'next' ? 1 : -1)];
    const category = $('.nodeCategories [aria-pressed=true]')?.textContent;
    nodeDetail(vm.nodes.find((item) => item.node_ref === ref), category);
  }
}

function confirmProbe(kind, nodes = visible(), origin = 'nodes') {
  if (vm.batch || vm.diagnosticRun || vm.retesting.size || vm.latencyPending.size) return toast('已有检测运行中，请稍后再试');
  const loaded = nodes.filter(canProbe);
  const list = [...new Map(loaded.map((n) => [n.name, n])).values()];
  if (!list.length) return toast('没有已载入的可测节点，请确认 Clash 连接或更新配置');
  draft = {
    origin,
    list,
    profile: vm.net.profile_version,
    targets: new Set([kind === 'latency' ? 'latency' : 'cloudflare']),
  };
  probePicker();
}
function probePicker() {
  const { origin, list, targets } = draft;
  const count = list.length * targets.size;
  const speed = targets.has('latency'),
    exits = origin === 'exits',
    single = origin === 'single';
  const subtitle = single
    ? '仅测试所选的 1 个节点'
    : exits
      ? `当前场景去重后有 ${list.length} 个代理节点，已跳过直连`
      : `当前页 ${list.length} 个已载入节点，最多同时测试 ${maxProbes} 个`;
  const scope = single
    ? `<div class="oneNode">${flag(list[0].country)}${h(list[0].name)}</div>`
    : exits
      ? `<div class="nodechips">${list.map((n) => `<span>${flag(n.country)}${h(n.display)}</span>`).join('')}</div>`
      : '';
  const options = connectivity
    .map((k) => {
      const t = benchmarks[k],
        selected = targets.has(k);
      return option(
        'toggle:' + k,
        mark(t.icon, 29) + subline(t.label, t.host) + box(selected),
        'checkHost ' + (selected ? 'selected' : ''),
        `role="checkbox" aria-checked="${selected}"`,
      );
    })
    .join('');
  const targetsUI = speed
    ? ''
    : `<div class="between listTitle"><h3>选择基准站点</h3>${option('both', targets.size === 2 ? '仅 Cloudflare' : '全选', 'link')}</div><div class="nodeOpts">${options}</div>`;
  popup(
    speed ? '延迟测试' : exits ? '检测代理出口' : '节点连通性测试',
    scope +
      targetsUI +
      `<section class="how">${pairs([
        ['测试方式', 'Clash 内置测试 · 指定节点'],
        ['单项超时', '6 秒'],
        speed ? ['延迟基准', 'Gstatic 204 · HTTPS'] : ['判断依据', '本次检测是否符合 204 预期'],
      ])}</section>` +
      note(`不切换代理，不查询 IP 质量。检测日常网站请前往${choice('diagnostics', '网络诊断', 'link')}。`) +
      `<div class="btnrow">${subline(`${list.length} 个节点 × ${targets.size} 个站点`, `共 ${count} 项测试，可中途停止`)}${option('start', I('pulse', 16) + '开始测试', 'btn primary', count ? '' : 'disabled')}</div>`,
    'centered probeDialog',
    subtitle,
  );
}
const pending = (row) => latest.targets.some((k) => !passed(row.values[k]));
function results() {
  const { rows, targets, done, total, cancelled, at, origin } = latest;
  const failed = rows.filter(pending);
  const list = onlyFailed ? failed : rows;
  const val = (r, k) => (passed(r) ? `<span class="tested">${I('check', 15)}${ms(r.delay)}</span>` : verdict(r, k));
  const body = list
    .map(
      ({ node, values }) =>
        `<div><span title="${h(node.name)}">${flag(node.country)} ${h(node.display)}</span>${targets.map((k) => `<span>${val(values[k], k)}</span>`).join('')}</div>`,
    )
    .join('');
  popup(
    targets.includes('latency') ? '延迟测试结果' : origin === 'exits' ? '代理出口测试结果' : '节点测试结果',
    `<div class="between resHead"><h3>${rows.length - failed.length} / ${rows.length} 个节点通过</h3>
      <div class="seg">${option('all', '全部', onlyFailed ? '' : 'sel')}${option('failed', '待查 ' + failed.length, onlyFailed ? 'sel' : '')}</div></div>
    <div class="gridRes" style="--num:${targets.length}"><div class="rhead"><span>节点</span>${targets.map((k) => `<span>${mark(benchmarks[k].icon, 16)}${benchmarks[k].label}</span>`).join('')}</div>${body || '<p>没有待查节点</p>'}</div>` +
      note('缺少本次记录时显示“未确认”。连通性耗时不参与延迟排序。重测只更新待查项，保留已通过的结果。') +
      `<div class="btnrow">${choice('close', '完成', 'btn white')}${option('retry', I('refresh', 15) + '重测待查项', 'btn primary', failed.length ? '' : 'disabled')}</div>`,
    'drawer resultsDialog',
    `指定节点 · ${stamp(at)} · ${cancelled ? '已停止' : '本轮完成'} ${done}/${total} 项`,
  );
}

async function runProbes({ rows, targets, origin, profile }, render, refresh) {
  if (vm.batch || vm.diagnosticRun || vm.retesting.size || vm.latencyPending.size) return toast('已有检测运行中，请稍后再试');
  if (!profile || profile !== vm.net.profile_version) {
    $('#dialog').close();
    return toast('订阅快照已更新，请重新选择节点');
  }
  const queue = rows
    .map((row) => ({ row, kinds: targets.filter((k) => !passed(row.values[k])) }))
    .filter((s) => s.kinds.length);
  if (!queue.length) return;
  $('#dialog').close();
  const batch = {
    rows,
    targets,
    origin,
    profile,
    done: 0,
    total: queue.reduce((n, s) => n + s.kinds.length, 0),
    cancelled: false,
  };
  vm.batch = batch;
  render();
  async function worker() {
    while (!batch.cancelled && queue.length) {
      const { row, kinds } = queue.shift(),
        node = row.node.name;
      for (const kind of kinds) {
        if (batch.cancelled) break;
        let result;
        try {
          result = await api('probe', { node, kind, version: profile });
          if (!batch.stale && profile === vm.net.profile_version)
            vm.probes.set(node, { ...vm.probes.get(node), [kind]: result });
        } catch (error) {
          if (error.status === 412) {
            batch.stale = batch.cancelled = true;
            break;
          }
          result = { state: error.status === 409 ? 'busy' : 'unknown' };
        }
        row.values[kind] = result;
        batch.done++;
        const stop = $('[data-act="probe:cancel"]');
        if (stop) stop.textContent = stopLabel(batch);
      }
    }
  }
  try {
    await Promise.all(Array.from({ length: Math.min(maxProbes, queue.length) }, worker));
  } finally {
    batch.at = Date.now();
    if (batch.stale) vm.probes.clear();
    latest = batch.stale ? null : batch;
    onlyFailed = false;
    vm.batch = null;
    project();
    if (['nodes', 'exits'].includes(vm.view)) render();
  }
  if (batch.stale || profile !== vm.net.profile_version) {
    toast('订阅配置已变化或不可用，已停止旧节点测试，请刷新后重测');
    return refresh(true);
  }
  if (['nodes', 'exits'].includes(vm.view) && !$('#dialog').open) results();
  else
    toast(
      `${batch.cancelled ? '已停止' : '测试完成'} · ${batch.done}/${batch.total} 项，可在节点列表查看结果`,
    );
}

// A row can also be visible in the comparison strip or an open detail dialog.
function updateLatency(ref, reorder = false) {
  const node = vm.nodes.find((n) => n.node_ref === ref);
  if (!node) return;
  const focused = document.activeElement?.closest('#rows button');
  const cells = $$(`[data-latency="${ref}"]`);
  if (reorder && filt.sort === '延迟优先' && vm.view === 'nodes') {
    showRows();
    refreshNodeDetail();
    if (cells.some((cell) => cell.matches('button')) && !$(`#rows [data-latency="${ref}"]`)) {
      const result = node.delay ? node.delay + ' ms' : node.probe?.state === 'unknown' ? '未确认' : '失败';
      toast(`${node.display} · 延迟测试 ${result}`);
    }
  }
  for (const cell of cells) {
    if (cell.isConnected) cell.outerHTML = latency(node, cell.matches('button'));
  }
  if (focused && !focused.isConnected)
    $(`#rows button[data-act="${focused.dataset.act}"]`)?.focus({ preventScroll: true });
}

async function testLatency(ref, refresh) {
  const node = vm.nodes.find((n) => n.node_ref === ref);
  const pending = vm.latencyPending;
  if (!canProbe(node) || pending.has(ref)) return;
  if (vm.batch || vm.diagnosticRun || vm.retesting.size) return toast('已有检测运行中，请稍后再试');
  if (pending.size >= maxProbes) return toast(`最多同时测试 ${maxProbes} 个节点，请稍后再试`);
  const version = vm.net.profile_version;
  if (!version) return toast('请刷新节点列表后重试');

  pending.add(ref);
  let measured = false;
  try {
    updateLatency(ref);
    const result = await api('probe', { node: node.name, kind: 'latency', version });
    if (pending !== vm.latencyPending || version !== vm.net.profile_version) return;
    vm.probes.set(node.name, { ...vm.probes.get(node.name), latency: result });
    project();
    measured = true;
  } catch (error) {
    if (pending !== vm.latencyPending) return;
    toast(error.message);
    if (error.status === 412) return refresh(true);
  } finally {
    pending.delete(ref);
    if (pending === vm.latencyPending) updateLatency(ref, measured);
  }
}

function probeAction(command, render, refresh) {
  const [, key, id] = command.split(':');
  switch (key) {
    case 'latency':
      return testLatency(id, refresh);
    case 'toggle':
      draft.targets.has(id) ? draft.targets.delete(id) : draft.targets.add(id);
      return updateDialog(probePicker);
    case 'both':
      draft.targets = new Set(draft.targets.size === 2 ? ['cloudflare'] : connectivity);
      return updateDialog(probePicker);
    case 'start':
      return runProbes(
        { ...draft, targets: [...draft.targets], rows: draft.list.map((node) => ({ node, values: {} })) },
        render,
        refresh,
      );
    case 'cancel':
      if (vm.batch) {
        vm.batch.cancelled = true;
        render();
        toast('已停止派发，等待在途请求结束');
      }
      return;
    case 'results':
      onlyFailed = false;
      return results();
    case 'all':
    case 'failed':
      onlyFailed = key === 'failed';
      return updateDialog(results);
    case 'retry':
      return runProbes(latest, render, refresh);
  }
}
export { filt, nodeList, showRows, nodeDetail, confirmProbe, probeButtons, probeAction };
