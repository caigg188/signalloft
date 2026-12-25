import { homeQuota } from './quota-ui.js';
import { probeButtons } from './nodes.js';
import {
  vm,
  $,
  h,
  text,
  api,
  popup,
  ms,
  number,
  sky,
  sea,
  stamp,
  shortStamp,
  readable,
  flag,
  I,
  ico,
  online,
  chip,
  link,
  btn,
  pairs,
  panel,
  pageTitle,
  mapPath,
  coords,
  scenes,
  nodeFor,
  shortNode,
  modeName,
  totals,
} from './ui.js';
import { identityIcon } from './brands.js';
import { groupIcon } from './usage-icons.js';

function systemStatus() {
  const { available, proxies } = vm.system;
  const active = Object.values(proxies).filter((p) => p.enabled);
  const endpoints = [...new Set(active.map((p) => p.address).filter(Boolean))];
  const label = !available
    ? '代理状态未知'
    : !active.length
      ? '系统代理未开启'
      : active.length === 3
        ? '系统代理已开启'
        : '部分代理已开启';
  return {
    badge: active.length === 3 ? online(label) : chip(label, 'warm'),
    address:
      endpoints.length === 1 ? h(endpoints[0]) : endpoints.length ? '多个地址' : available ? '未开启' : '未知',
  };
}
function usage() {
  const total = totals();
  const summary = total.total === '—'
    ? '<small>暂无可用的额度数据</small>'
    : `${number(total.remaining, 'GiB 剩余')}<small>${total.partial ? '已知额度' : '共'} ${total.total} GiB</small>`;
  return panel(
    '订阅余量',
    `<div class="remaining">${summary}</div>${vm.sources.map(homeQuota).join('')}`,
    link('管理订阅', 'subscriptions'),
    'usagePanel',
  );
}
function map(routes) {
  const pts = [...new Set(routes.map((r) => nodeFor(r.target)?.country))].filter((c) =>
    Object.hasOwn(coords, c),
  );
  function dot(x, y, label, c, dx, dy) {
    return `<g transform="translate(${x} ${y})"><circle r="19" fill="${c}" opacity=".13"/><circle r="11" fill="${c}" opacity=".22"/><circle r="6.8" fill="${c}" stroke="#fff" stroke-width="2.8"/><g transform="translate(${dx} ${dy})"><rect x="-31" y="-13" width="62" height="26" rx="7" fill="${c}" /><text y="4.8" font-size="14" font-weight="600" fill="white" text-anchor="middle">${label}</text></g></g>`;
  }
  return `<svg class="planet" viewBox="0 0 560 300" aria-label="按节点地区绘制的线路示意" role="img"><defs><linearGradient id="dots"><stop stop-color="#bed7ff"/><stop offset="1" stop-color="#84aafa"/></linearGradient></defs><path stroke="url(#dots)" stroke-linecap="round" stroke-width="3.1" opacity=".85" d="${mapPath}"/>
 ${pts
   .map((c) => {
     const [x, y] = coords[c];
     const color = routes.find(r => nodeFor(r.target)?.country === c).color;
     return (
       `<path fill="none" d="M165 119Q${(x + 165) / 2 + (Math.abs(x - 165) < 55 ? 45 : 0)} ${y > 125 ? 140 : Math.min(y, 119) - Math.abs(x - 165) * 0.42} ${x} ${y}" stroke="${color}" stroke-width="2.2"/>` +
       dot(
         x,
         y,
         h(vm.nodes.find((n) => n.country === c).region),
         color,
         c === 'HK' ? -40 : x < 65 ? 36 : x < 220 ? 45 : 0,
         y > 119 ? 24 : -25,
       )
     );
   })
   .join('')}${dot(165, 119, '本机', sky, -48, -8)}</svg>`;
}
const policiesByKind = {
  offline: { label: '未连接', icon: 'cross' },
  direct: { label: '直连', icon: 'exit' },
  reject: { label: '拒绝', icon: 'shield' },
  fixed: { label: '固定节点', icon: 'thumbtack' },
  auto: { label: '自动选择', icon: 'zap' },
  group: { label: '分组选择', icon: 'cross' },
};

function routePolicy({ target, path }) {
  if (!target) return policiesByKind.offline;
  if (target === 'DIRECT') return policiesByKind.direct;
  if (target === 'REJECT') return policiesByKind.reject;
  if (path.length === 2 && nodeFor(target)) return policiesByKind.fixed;
  const kinds = exitFlowGroups();
  if (path.slice(1, -1).some((p) => kinds.get(p)?.kind === 'url-test' || p.endsWith('自动选择'))) return policiesByKind.auto;
  return policiesByKind.group;
}

function gateway() {
  const routes = scenes();
  const list = routes.slice(0, routes.findIndex(r => r.name === '🚀 节点选择') + 1);
  return `<section class="card gateway">${map(list)}<div class="gatewayBody">${systemStatus().badge}<h2>${h(vm.status.profile.name)}</h2><div class="tagLine">Clash Verge <i></i>${modeName()}<i></i>${vm.nodes.length} 个节点</div><div class="outlets">${list
    .map((r, i) => {
      const n = nodeFor(r.target);
      const label = r.name === '🚀 节点选择' ? '默认出口' : r.label + (r.target ? ' · ' + routePolicy(r).label : '');
      return `<a href="#exits" class="outlet" data-scene="${i}" title="${h(r.path.join(' → '))}">${n ? flag(n.country) : groupIcon(r.target)}<div><small>${label}</small><b>${h(shortNode(r.target))}</b></div>${n?.delay ? ms(n.delay) : ''}</a>`;
    })
    .join('')}</div></div><a class="jump" href="#exits">代理出口 ${I('arrow', 15)}</a></section>`;
}
function rate(value) {
  if (value == null) return number('—', 'KB/s');
  const scale = value >= 1048576 ? 1048576 : 1024;
  return number((value / scale).toFixed(scale === 1024 ? 1 : 2), scale === 1024 ? 'KB/s' : 'MB/s');
}
function traffic() {
  const span = vm.chart ? 300 : 60,
    now = vm.traffic.at;
  const rows = vm.samples.filter((x) => now - x.at <= span);
  const max = Math.max(1024, ...rows.map((r) => Math.max(r.up, r.down)));
  function line(k, c) {
    if (!rows.length) return '';
    const a = rows.map((row) => [620 * (1 - (now - row.at) / span), 115 - (105 * row[k]) / max]);
    const d = a.map(([x, y], i) => (i ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1)).join(' ');
    return `<defs><linearGradient id="g${k}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${c}" stop-opacity=".23"/><stop offset="1" stop-color="${c}" stop-opacity=".015"/></linearGradient></defs><path d="${d}V120H${a[0][0]}Z" fill="url(#g${k})"/><path d="${d}" fill="none" stroke="${c}" stroke-width="2.25" vector-effect="non-scaling-stroke"/><circle cx="620" cy="${a.at(-1)[1]}" r="4.3" fill="${c}" stroke="white" stroke-width="1.8"/>`;
  }
  return panel(
    '实时流量',
    `<div class="rates">${[
      ['download', '下载', 'down', sky],
      ['upload', '上传', 'up', sea],
    ]
      .map(
        ([i, t, k, c]) => `<div><span style="color:${c}">${I(i, 17)}${t}</span>${rate(rows.at(-1)?.[k])}</div>`,
      )
      .join(
        '',
      )}<div class="liveCount"><small>活跃连接</small>${number(vm.traffic.connected ? vm.traffic.items.length : '—', '条')}</div></div>
 <div class="speed"><svg viewBox="0 0 628 123" preserveAspectRatio="none" role="img" aria-label="上传和下载流量"><path d="M0 17H621M0 49H621M0 81H621M0 115H621" stroke="#dce5f3" stroke-dasharray="4 4"/>${line('down', sky)}${line('up', sea)}</svg>${rows.length ? '' : `<small>${vm.traffic.connected ? '正在采样…' : '等待 Clash 连接'}</small>`}</div>
 <div class="ticks">${(vm.chart ? ['5 分钟前', '4 分钟前', '3 分钟前', '2 分钟前', '1 分钟前', '现在'] : ['60 秒前', '45 秒前', '30 秒前', '15 秒前', '现在']).map((t) => `<span>${t}</span>`).join('')}</div>`,
    `<div class="row">${link('用量统计', 'usage')}<div class="seg">${['1 分钟', '5 分钟'].map((t, i) => `<button class="${vm.chart === i ? 'sel' : ''}" data-act="chart-${i}">${t}</button>`).join('')}</div></div>`,
    'traffic',
  );
}
function trafficGroups() {
  const routes = scenes();
  const hosts = new Map();
  for (const item of vm.traffic.items) {
    const group = routes.find((r) => r.name === item.chains.at(-1));
    const route = group || { icon: 'globe', label: readable(item.chains.at(-1)), color: sea };
    const endpoint = shortNode(item.chains[0]);
    const key = JSON.stringify([item.host, endpoint, route.label]);
    const value = hosts.get(key) || { host: item.host, route, endpoint, bytes: 0, count: 0 };
    value.bytes += item.down + item.up;
    value.count++;
    hosts.set(key, value);
  }
  return [...hosts.values()].sort((a, b) => b.bytes - a.bytes);
}
function connectionIcon(host, size = 26) {
  return identityIcon('site', host, size) || I('globe', size - 2);
}
function active() {
  return panel(
    '活跃连接',
    `<div class="activeList">${
      trafficGroups()
        .slice(0, 4)
        .map(
          ({ route: r, host, endpoint }) =>
            `<a href="#exits" title="${h(host)}"><span class="connectionLogo">${connectionIcon(host)}</span><div><b>${text(host)}</b><small>${h(r.label)} · ${h(endpoint)}</small></div>${I('next', 15)}</a>`,
        )
        .join('') || '<small>暂无连接记录</small>'
    }</div>`,
    `<button class="link" data-act="connections">查看连接 ${I('next', 14)}</button>`,
    'usedNow',
  );
}
function listConnections() {
  const rows = trafficGroups().map(({ host, route, endpoint, bytes, count }) => [
    connectionIcon(host, 18) + text(host) + ` <small>× ${count}</small>`,
    `${h(route.label)} → ${h(endpoint)}<small>　${(bytes / 1048576).toFixed(2)} MB</small>`,
  ]);
  popup(
    '活跃连接 · ' + vm.traffic.items.length + ' 条',
    `<div class="popConns">${pairs(rows) || '<small>暂无连接记录</small>'}</div>`,
  );
}
function home() {
  const sys = vm.system;
  const net = panel(
    '本机网络',
    pairs([
      [
        '系统代理',
        `<button class="link" data-act="system">${systemStatus().address}${I('next', 14)}</button>`,
        'shield',
      ],
      ['网络接口', text(sys.interface), 'wifi'],
      ['局域网 IP', text(sys.local), 'monitor'],
      ['默认网关', text(sys.gateway), 'routes'],
      ['订阅 DNS', text(vm.net.dns.mode), 'network'],
    ]),
    link('网络诊断', 'diagnostics'),
    'homeNet',
  );
  return (
    pageTitle(shortStamp() + btn('网络检测', 'diagnostics')) +
    `<div class="grid homeA">${gateway()}${usage()}${traffic()}${net}${active()}</div>`
  );
}
let inFlight = false;
async function updateTraffic() {
  if (inFlight || document.hidden || !['home', 'exits'].includes(vm.view)) return;
  inFlight = true;
  try {
    const old = vm.traffic,
      now = await api('connections');
    if (now.connected && old.connected && now.at === old.at) return;
    const dt = now.at - old.at;
    if (
      dt > 0 &&
      dt < Math.max(8, (vm.trafficInterval || 2) * 1.75) &&
      now.down >= old.down &&
      now.up >= old.up &&
      Number.isFinite(now.down) &&
      Number.isFinite(now.up)
    ) {
      vm.samples.push({ at: now.at, down: (now.down - old.down) / dt, up: (now.up - old.up) / dt });
      vm.samples = vm.samples.filter((x) => now.at - x.at <= 300);
    } else vm.samples = [];
    vm.traffic = now;
  } catch {
    vm.traffic = { items: [], connected: false };
    vm.samples = [];
  } finally {
    inFlight = false;
  }
  if (!vm.status) return;
  if ($('.traffic')) {
    $('.traffic').outerHTML = traffic();
    // Leave unchanged host rows in place so polling does not refetch their icons.
    const current = $('.usedNow');
    const template = document.createElement('template');
    template.innerHTML = active();
    const next = template.content.firstElementChild;
    if (!current.isEqualNode(next)) current.replaceWith(next);
  }
  if ($('.exitFlow')) {
    updateCounts();
    refreshExitConnections();
  }
}
function updateCounts() {
  const items = vm.traffic.items;
  scenes().forEach((s, i) => {
    const el = document.querySelector(`[data-flow-scene-count="${i}"]`);
    if (el)
      el.textContent = vm.traffic.connected
        ? String(items.filter((r) => r.chains.at(-1) === s.name).length)
        : '—';
  });
  if (document.querySelectorAll) {
    document.querySelectorAll('[data-flow-group-count]').forEach((el) => {
      const name = el.dataset.flowGroupCount;
      el.textContent = vm.traffic.connected ? String(items.filter((c) => c.chains.includes(name)).length) : '—';
    });
  }
  if ($('#totalConns'))
    $('#totalConns').textContent = vm.traffic.connected ? items.length + ' 条活跃连接' : '未连接';
}
const flowKinds = {
  select: { label: '手动选择', icon: 'select' },
  'url-test': { label: '自动测速', icon: 'zap' },
  fallback: { label: '故障转移', icon: 'fallback' },
  'load-balance': { label: '负载均衡', icon: 'gauge' },
};

function exitFlowGroups() {
  const info = new Map();
  for (const g of vm.net?.groups || []) info.set(g.name, g);
  for (const g of vm.net?.hidden_groups || []) info.set(g.name, g);
  return info;
}

function exitFlowCounts(items) {
  const counts = new Map();
  for (const c of items) for (const name of new Set(c.chains)) counts.set(name, (counts.get(name) || 0) + 1);
  return counts;
}

const exitFlowArrow = () => `<span class="ef-arrow">${I('next', 13)}</span>`;

function exitFlowGroupChip(name, info, counts) {
  const g = info.get(name) || { name, kind: '', members: null };
  const k = flowKinds[g.kind] || { label: g.kind || '代理组', icon: 'select' };
  const count = counts.get(name) || 0;
  return `<button class="ef-g k-${h(g.kind || 'select')}" data-act="exitconn:group:${encodeURIComponent(name)}" title="${h(name)} · ${h(k.label)} · ${g.members ?? '—'} 项 · 全组 ${count} 条活跃连接">
      <span class="ef-gname">${h(readable(name))}</span>
      <span class="ef-gmeta">${I(k.icon, 10)}${h(k.label)} · ${g.members ?? '—'} 项 · 全组 <span data-flow-group-count="${h(name)}">${count}</span> 条连接</span>
    </button>`;
}

function exitFlowNodeName(name) {
  if (name === 'DIRECT') return '直连';
  if (name === 'REJECT') return '拒绝';
  return nodeFor(name)?.display || name;
}

function exitFlowLeafChip(name) {
  if (name === 'DIRECT' || name === 'REJECT') {
    return `<span class="ef-exit ef-direct">${I(name === 'DIRECT' ? 'exit' : 'shield', 13)}<b>${name === 'DIRECT' ? 'DIRECT' : 'REJECT'}</b></span>`;
  }
  const n = nodeFor(name);
  if (!n) return `<span class="ef-gname">${h(name)}</span>`;
  const c = vm.sources.find((s) => s.label === n.source)?.color || '#63728c';
  return `<span class="ef-exit">${flag(n.country)}<b>${h(n.display)}</b>${n.source ? `<span class="ef-src" style="--c:${c}"><i></i>${h(n.source)}</span>` : ''}${n.delay != null ? `<span class="ef-ms">${n.delay}<small> ms</small></span>` : ''}</span>`;
}

function exitFlowOldPaths(routes, items) {
  let total = 0;
  const parts = [];
  for (const r of routes) {
    const olds = items.filter((c) => c.chains.at(-1) === r.name && c.chains[0] !== r.target);
    if (!olds.length) continue;
    total += olds.length;
    const names = [...new Set(olds.map((c) => exitFlowNodeName(c.chains[0])))];
    parts.push(`${r.label} → ${names.join('、')}`);
  }
  return { total, text: parts.join('；') };
}

function exitFlowExitCard(target, idx, routes) {
  const node = nodeFor(target);
  const shared = routes.filter((r) => node ? nodeFor(r.target)?.node_ref === node.node_ref : r.target === target).length;
  if (!node) {
    const direct = target === 'DIRECT';
    return `<div class="ef-exit ef-direct" data-flow-exit="${idx}">
      <span class="ef-directicon">${I(direct ? 'exit' : 'shield', 17)}</span>
      <span class="ef-exitmain"><span class="ef-exittop"><b>${direct ? 'DIRECT' : h(target || '—')}</b><span class="ef-src" style="--c:#5a6c86"><i></i>${direct ? '直连' : '拒绝'}</span></span><span class="ef-exitmeta">${direct ? '本机路由' : '拒绝连接'} · ${shared} 个场景</span></span>
    </div>`;
  }
  const usage = node.type || (node.exit?.status === 'failed' ? '出口待核对' : '');
  const bits = [node.protocol ? node.protocol.toUpperCase() : '', usage];
  if (shared > 1) bits.push(`${shared} 个场景共用`);
  const c = vm.sources.find((s) => s.label === node.source)?.color || '#63728c';
  return `<button class="ef-exit" data-flow-exit="${idx}" data-act="node-${node.id}" title="${h(node.name)} · ${h(node.source)} · ${h(node.protocol)}${node.exit?.facts?.org ? ' · ' + h(node.exit.facts.org) : ''}">
      ${flag(node.country)}
      <span class="ef-exitmain"><span class="ef-exittop"><b>${h(node.display)}</b>${node.source ? `<span class="ef-src" style="--c:${c}"><i></i>${h(node.source)}</span>` : ''}</span><span class="ef-exitmeta">${h(bits.filter(Boolean).join(' · '))}</span></span>
      ${node.delay != null ? `<span class="ef-ms">${node.delay}<small> ms</small></span>` : `<span class="ef-ms">—</span>`}
      <span class="ef-chev">${I('next', 13)}</span>
    </button>`;
}

function exits() {
  const info = exitFlowGroups();
  const routes = scenes().map((r) => ({ ...r, policy: routePolicy(r) }));
  const items = vm.traffic.items || [];
  const counts = exitFlowCounts(items);
  const sceneCounts = routes.map((r) => items.filter((c) => c.chains.at(-1) === r.name).length);
  const targets = [];
  const targetIndex = new Map();
  for (const r of routes) {
    if (r.target && !targetIndex.has(r.target)) {
      targetIndex.set(r.target, targets.length);
      targets.push(r.target);
    }
  }
  const arrow = exitFlowArrow();
  const sceneHtml = routes.map((r, i) => `<button class="ef-scene" data-act="exitconn:scene:${encodeURIComponent(r.name)}" title="${h(r.name)} · 点击查看这个场景的当前连接">
      ${ico(r.icon, r.color)}
      <span class="ef-scene-main"><b>${h(r.label)}</b><small>${h(r.policy.label)} · <span data-flow-scene-count="${i}">${sceneCounts[i]}</span> 条连接</small></span>
      <span class="ef-scene-chev">${I('next', 13)}</span>
    </button>`).join('');
  const chainHtml = routes.map((r, i) => {
    const names = r.path.filter((name) => name !== r.target);
    return `<div class="ef-chain" data-flow-chain="${i}" data-flow-exit="${targetIndex.get(r.target) ?? ''}">${names.map((name) => exitFlowGroupChip(name, info, counts)).join(arrow)}</div>`;
  }).join('');
  const exitHtml = targets.map((target, i) => exitFlowExitCard(target, i, routes)).join('');
  const old = exitFlowOldPaths(routes, items);
  const oldNote = old.total ? `<span class="ef-oldnote"><i></i>${old.total} 条连接沿用旧路径（${h(old.text)}）</span>` : '';
  const channels = new Set(routes.map((r) => nodeFor(r.target)?.source).filter(Boolean)).size;
  const ports = vm.system.ports.length ? panel(
    '独立代理',
    `<div class="three portCards">${vm.system.ports.map(({ port, listening }) => `<div>${ico('nodes', '#6261cf')}<div><b>127.0.0.1:${h(port)}</b><small>独立配置</small></div>${listening ? chip('监听中', 'good') : chip('未发现监听', 'neutral')}</div>`).join('')}</div>`,
    '<small>只读 · 按本机可见进程统计</small>',
    'ports',
  ) : '';
  return (
    pageTitle(
      btn('查看连接', 'connections', 'chain', 'white') + probeButtons('exits'),
      `<span class="stamp">系统代理　${systemStatus().address}</span>`,
    ) +
    `<div class="stack"><section class="card exitFlow">
      <div class="ef-top">
        <div><h2>场景分流</h2><p class="ef-sub">按 Clash 当前选择展开：场景 → 代理组（策略）→ 出口。点击场景或代理组，查看它当前承载的连接。</p></div>
        <div class="ef-stats">
          <span class="ef-stat"><b>${routes.length}</b> 个场景</span>
          <span class="ef-stat"><b>${targets.length}</b> 个出口</span>
          <span class="ef-stat"><b>${channels}</b> 个渠道</span>
          ${chip(modeName(), 'cool')}
          <small id="totalConns">${vm.traffic.connected ? items.length + ' 条活跃连接' : '未连接'}</small>
        </div>
      </div>
      <div class="ef-scroll"><div class="ef-graph">
        <div class="ef-heads"><span>应用场景</span><span>代理组 · 策略</span><span>出口 · 渠道</span></div>
        <div class="ef-cols">
          <div class="ef-scenes">${sceneHtml}</div>
          <div class="ef-mid">${chainHtml}</div>
          <div class="ef-exits">${exitHtml}</div>
        </div>
        <svg class="ef-tracks" aria-hidden="true"></svg>
      </div></div>
      <div class="ef-foot"><span>链路来自 Clash 当前选择；活跃连接可能沿用旧路径。</span>${oldNote || '<span></span>'}</div>
    </section>${ports}</div>`
  );
}

export function drawExitFlow() {
  if (vm.view !== 'exits') return;
  const graph = document.querySelector('.ef-graph');
  if (!graph) return;
  const svg = graph.querySelector('.ef-tracks');
  const scenesEl = graph.querySelector('.ef-scenes');
  const exitsEl = graph.querySelector('.ef-exits');
  if (!svg || !scenesEl || !exitsEl) return;
  exitsEl.style.height = scenesEl.offsetHeight + 'px';
  const gr = graph.getBoundingClientRect();
  svg.setAttribute('viewBox', `0 0 ${gr.width} ${gr.height}`);
  const sceneEls = [...graph.querySelectorAll('.ef-scene')];
  const chainEls = [...graph.querySelectorAll('.ef-chain')];
  const exitEls = new Map([...graph.querySelectorAll('.ef-exit')].map((el) => [el.dataset.flowExit, el]));
  const routes = scenes();
  const line = (a, b, color) => {
    const x1 = a.right - gr.left, y1 = a.top + a.height / 2 - gr.top;
    const x2 = b.left - gr.left, y2 = b.top + b.height / 2 - gr.top;
    const mid = (x1 + x2) / 2;
    return `<path d="M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" opacity=".42"/>`;
  };
  let paths = '';
  sceneEls.forEach((se, i) => {
    const ce = chainEls[i];
    const ee = ce && exitEls.get(ce.dataset.flowExit);
    if (!ce || !ee) return;
    const color = routes[i]?.color || '#2455e6';
    paths += line(se.getBoundingClientRect(), ce.getBoundingClientRect(), color);
    paths += line(ce.getBoundingClientRect(), ee.getBoundingClientRect(), color);
  });
  svg.innerHTML = paths;
}

if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('resize', () => {
    if (vm.view === 'exits') requestAnimationFrame(drawExitFlow);
  });
}

let exitConnState = null;

function exitConnectionAggregate(items) {
  const map = new Map();
  for (const c of items) {
    let e = map.get(c.host);
    if (!e) { e = { host: c.host, count: 0, down: 0, up: 0, chains: new Map() }; map.set(c.host, e); }
    e.count++; e.down += c.down || 0; e.up += c.up || 0;
    const key = JSON.stringify(c.chains);
    const ch = e.chains.get(key) || { chains: c.chains, count: 0 };
    ch.count++; e.chains.set(key, ch);
  }
  return [...map.values()].sort((a, b) => (b.down + b.up) - (a.down + a.up));
}

const exitFlowBytes = (n) => n >= 1048576 ? (n / 1048576).toFixed(2) + ' MB' : n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' B';

function exitConnectionRowsHtml(items, currentTarget, info, counts) {
  const hosts = exitConnectionAggregate(items);
  if (!hosts.length) return '';
  return hosts.map((e) => {
    const tops = [...e.chains.values()].sort((a, b) => b.count - a.count);
    const top = tops[0];
    const node = nodeFor(top.chains[0]);
    const old = top.chains[0] !== currentTarget;
    const c = vm.sources.find((s) => s.label === node?.source)?.color || '#63728c';
    const rev = [...top.chains].reverse();
    const path = rev.map((name) => `<span class="ec-gn${name === rev[rev.length - 1] ? ' last' : ''}">${h(info.has(name) ? readable(name) : exitFlowNodeName(name))}</span>`).join(`<span class="ef-arrow">${I('next', 10)}</span>`);
    const icon = identityIcon('site', e.host, 22) || I('globe', 19);
    const extra = tops.length > 1 ? `<span class="ec-oldtag">另 ${tops.length - 1} 条路径</span>` : '';
    return `<div class="ec-row">
      <span class="ec-site">${icon}</span>
      <div class="ec-rowmain">
        <div class="ec-rowtop"><span class="ec-host" title="${h(e.host)}">${h(e.host)}</span>${e.count > 1 ? `<span class="ec-count">×${e.count}</span>` : ''}<span class="ec-bytes">${exitFlowBytes(e.down + e.up)}</span></div>
        <div class="ec-rowbot"><span class="ec-path">${path}</span>${node?.source ? `<span class="ef-src" style="--c:${c}"><i></i>${h(node.source)}</span>` : ''}${old ? '<span class="ec-oldtag">旧路径</span>' : ''}${extra}</div>
      </div>
    </div>`;
  }).join('');
}

export function exitConnectionsHtml(kind, key) {
  const routes = scenes();
  const info = exitFlowGroups();
  const items = vm.traffic.items || [];
  const counts = exitFlowCounts(items);
  let conns, eyebrow, title, iconHtml, subtag, stats, path, currentTarget, refs = [], route;
  if (kind === 'scene') {
    route = routes.find((r) => r.name === key);
    if (!route) return '';
    conns = items.filter((c) => c.chains.at(-1) === route.name);
    eyebrow = '场景 · 当前连接';
    title = route.label;
    iconHtml = ico(route.icon, route.color);
    subtag = `<span class="ec-subtag">场景组 · ${h(route.name)}</span>`;
    path = route.path;
    currentTarget = route.target;
    stats = [[conns.length, '条活跃连接'], [new Set(conns.map((c) => c.host)).size, '个主机'], [new Set(conns.map((c) => c.chains[0])).size, '个出口']];
  } else {
    const g = info.get(key);
    if (!g) return '';
    refs = routes.filter((s) => s.path.includes(key));
    route = refs[0];
    const at = route ? route.path.indexOf(key) : -1;
    path = at >= 0 ? route.path.slice(at) : (g.path?.length ? g.path : [key, g.target].filter(Boolean));
    currentTarget = path[path.length - 1];
    conns = items.filter((c) => c.chains.includes(key));
    const k = flowKinds[g.kind] || { label: g.kind || '代理组', icon: 'select' };
    eyebrow = `代理组 · ${k.label}`;
    title = readable(key);
    iconHtml = `<span class="ec-gicon k-${h(g.kind || 'select')}">${I(k.icon, 18)}</span>`;
    subtag = `<span class="ec-subtag">${g.hidden ? '隐藏自动组 · ' : ''}${g.members ?? '—'} 个选项</span>`;
    stats = [[conns.length, '条活跃连接'], [new Set(conns.map((c) => c.host)).size, '个主机'], [new Set(conns.map((c) => c.chains[0])).size, '个出口'], [refs.length, '个场景引用']];
  }
  const policy = routePolicy(route || { target: '', path: [] }).label;
  const oldOnes = conns.filter((c) => c.chains[0] !== currentTarget);
  const warn = oldOnes.length
    ? `<div class="ec-warn">${I('info', 14)}<span><b>${oldOnes.length} 条连接仍沿用旧路径</b>：${h([...new Set(oldOnes.map((c) => exitFlowNodeName(c.chains[0])))].join('、'))}。当前选择是 <b>${h(exitFlowNodeName(currentTarget))}</b>，新连接按当前选择走。</span></div>`
    : '';
  const refsHtml = refs.length
    ? `<div class="ec-refs"><span>被引用的场景</span>${refs.map((s) => `<span class="ec-ref">${I(s.icon, 13)} ${h(s.label)} <small>${items.filter((c) => c.chains.at(-1) === s.name).length} 条连接</small></span>`).join('')}</div>`
    : '';
  const pathHtml = path.map((name) => info.has(name) ? exitFlowGroupChip(name, info, counts) : exitFlowLeafChip(name)).join(exitFlowArrow());
  const rows = exitConnectionRowsHtml(conns, currentTarget, info, counts);
  const total = conns.reduce((a, c) => a + (c.down || 0) + (c.up || 0), 0);
  return `<div class="ec-head">
      <div class="ec-eyebrow">${h(eyebrow)}</div>
      <button class="ec-close" aria-label="关闭" data-act="exitconn:close">${I('close', 18)}</button>
      <div class="ec-title">${iconHtml}<h2 id="exitConnTitle">${h(title)}</h2>${subtag}</div>
      <div class="ec-stats">${stats.map(([n, t]) => `<span><b>${n}</b> ${t}</span>`).join('')}</div>
    </div>
    <div class="ec-body">
      <div class="ec-box"><div class="ec-boxhead"><b>当前链路</b><span class="chip cool">${h(policy)}</span></div><div class="ec-chain">${pathHtml}</div></div>
      ${refsHtml}${warn}
      <div class="ec-listhead"><span>连接明细</span><small>${conns.length} 条 · 合计 ${exitFlowBytes(total)} · 按流量排序</small></div>
      <div class="ec-list">${rows || `<div class="ec-empty">这个${kind === 'scene' ? '场景' : '代理组'}当前没有活跃连接。</div>`}</div>
    </div>
    <div class="ec-foot">来自 Clash 当前连接；约每 2 秒更新。查看连接不会改变任何代理选择。</div>`;
}

function showExitConnections(kind, key) {
  const dialog = document.getElementById('exitConnections');
  if (!dialog) return;
  dialog.innerHTML = exitConnectionsHtml(kind, key);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  dialog.onclick = (e) => { if (e.target === dialog) dialog.close(); };
  exitConnState = { kind, key };
}

export function exitConnectionAction(action) {
  const [head, kind, ...rest] = action.split(':');
  if (head !== 'exitconn') return;
  if (kind === 'close') { document.getElementById('exitConnections')?.close(); return; }
  if (kind === 'scene' || kind === 'group') showExitConnections(kind, decodeURIComponent(rest.join(':')));
}

function refreshExitConnections() {
  if (!exitConnState) return;
  const dialog = document.getElementById('exitConnections');
  if (!dialog?.open) return;
  const top = dialog.scrollTop;
  dialog.innerHTML = exitConnectionsHtml(exitConnState.kind, exitConnState.key);
  dialog.scrollTop = top;
}

export { home, exits, traffic, updateTraffic, updateCounts, listConnections };
