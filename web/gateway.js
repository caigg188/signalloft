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
  if (path.slice(1, -1).some(p => p.endsWith('自动选择'))) return policiesByKind.auto;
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
  if ($('.graphCard')) updateCounts();
}
function updateCounts() {
  const items = vm.traffic.items;
  scenes().forEach((s, i) => {
    const el = $('#scene' + i);
    if (el)
      el.textContent = vm.traffic.connected
        ? items.filter((r) => r.chains.at(-1) === s.name).length + ' 条连接'
        : '—';
  });
  if ($('#totalConns'))
    $('#totalConns').textContent = vm.traffic.connected ? items.length + ' 条活跃连接' : '未连接';
}
function exits() {
  const routes = scenes().map(r => ({ ...r, policy: routePolicy(r) }));
  const focus = routes[vm.focus] || routes[0];
  // 两条线路可以共享出口，却分别来自固定节点和自动选择。
  const dest = routes.filter((r, i) => routes.findIndex(d => d.target === r.target) === i);
  const targetIndex = r => dest.findIndex(d => d.target === r.target);
  const strategies = [];
  for (const r of routes) {
    let item = strategies.find(s => s.target === r.target && s.policy === r.policy);
    if (!item) {
      item = { ...r, count: 0 };
      strategies.push(item);
    }
    item.count++;
    r.strategy = item;
  }
  const height = 64 * routes.length;
  const pos = (list, i) => list.length === 1 ? height / 2 : 32 + (height - 64) * i / (list.length - 1);
  const column = (label, body) => `<div class="column"><small>${label}</small><div>${body}</div></div>`;
  const tracks = (lines) =>
    `<div class="tracks"><svg viewBox="0 0 160 ${height}" preserveAspectRatio="none" fill="none">${lines}</svg></div>`;
  const line = (y, end, color, active) =>
    `<path d="M0 ${y}C85 ${y} 72 ${end} 160 ${end}" stroke="${color}" class="${active ? 'lit' : ''}"/>`;
  const left = routes.map((r, i) =>
    `<button class="origin ${r === focus ? 'focus' : ''}" aria-pressed="${r === focus}" data-act="origin-${i}" data-label="${h(shortNode(r.target))}"><span class="connName">${ico(r.icon, r.color)}${r.label}</span><small id="scene${i}"></small></button>`,
  ).join('');
  const lines = routes.map((r, i) =>
    line(pos(routes, i), pos(strategies, strategies.indexOf(r.strategy)), r.strategy.color, r === focus),
  ).join('');
  const policies = strategies.map(s =>
    `<div class="policy ${s === focus.strategy ? 'lit' : ''}" style="--lineColor:${s.color}">${ico(s.policy.icon, s.color)}<b>${s.policy.label}</b><small>${s.count} 个场景</small></div>`,
  ).join('');
  const legs = strategies.map((s, i) =>
    line(pos(strategies, i), pos(dest, targetIndex(s)), s.color, s === focus.strategy),
  ).join('');
  const end = dest.map(d => {
    const n = nodeFor(d.target);
    const current = d.target === focus.target;
    return `<button class="destination ${current ? 'lit' : ''}" data-act="dest-${routes.indexOf(current ? focus : d)}" style="--lineColor:${current ? focus.strategy.color : d.color}">${n ? flag(n.country) : ico('exit', sea)}<div><b>${h(shortNode(d.target))}</b><small>${text(n?.ip || n?.source || (d.target ? '本机路由' : '无记录'))}</small></div>${n?.delay ? ms(n.delay) : ''}${I('next', 14)}</button>`;
  }).join('');
  const trace = focus.path.map(x => {
    const n = nodeFor(x);
    if (n) return `<button class="traceNode" data-act="dest-${routes.indexOf(focus)}" title="${h(n.name)}">${flag(n.country)}<b>${h(n.display)}</b></button>`;
    return `<b>${groupIcon(x, 15)} ${h(readable(x))}</b>`;
  }).join(I('next', 13));
  const details = { AI: 'ChatGPT、Claude、Copilot', Google: '搜索、Gemini、AI Studio' };
  const hint = vm.net.mode === 'rule'
    ? [focus.policy.label, details[focus.label] || '活跃连接可能沿用旧路径'].join(' · ')
    : '当前模式下分组可能不生效';
  const graph = panel(
    '场景分流',
    `<div class="graph" style="--graph-height:${height}px">${column('应用场景', left)}${tracks(lines)}${column('生效策略', policies)}${tracks(legs)}${column('所选出口', end)}</div><div class="trace">${I('routes', 18)}${trace || 'Clash 未连接'}<small>${hint}</small></div>`,
    `<span class="row">${chip(modeName())}<small id="totalConns"></small></span>`,
    'graphCard',
  );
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
    ) + `<div class="stack">${graph}${ports}</div>`
  );
}
export { home, exits, traffic, updateTraffic, updateCounts, listConnections };
