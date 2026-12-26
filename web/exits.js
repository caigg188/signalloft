import { $, vm, h, I, ico, flag, chip, scenes, nodeFor, readable, modeName } from './ui.js';
import { identityIcon } from './brands.js';

const kinds = new Map([
  ['select', ['手动选择', 'select']],
  ['url-test', ['自动测速', 'zap']],
  ['fallback', ['故障转移', 'fallback']],
  ['load-balance', ['负载均衡', 'gauge']],
]);
const colors = ['#4866df', '#07887f', '#8961cb', '#3589c3', '#b15f8c', '#6777ac', '#418579'];
const kindOf = (g) => kinds.get(g?.kind) || ['代理组', 'network'];
const action = (kind, key) => `data-act="exitconn:${kind}:${h(encodeURIComponent(key))}"`;
const nodeName = (key) => key === 'DIRECT' ? '直连' : key === 'REJECT' ? '拒绝' : nodeFor(key)?.display || key || '未解析';
const connections = () => vm.traffic.connected ? vm.traffic.items : [];
const entryOf = (c) => c.chains.at(-1);

function exitFlowGroups() {
  return new Map([...(vm.net?.groups || []), ...(vm.net?.hidden_groups || [])].map((g) => [g.name, g]));
}

function strategy(route, groups) {
  const { name, target, path = [] } = route;
  const via = path.slice(1, -1);
  // A fallback group can resolve through another selector or latency group.
  const key = via.find((id) => groups.get(id)?.kind === 'fallback') || via.at(-1) || name;
  const group = groups.get(key);
  let [label, icon] = kindOf(group);
  let tone = group?.kind || 'select';
  if (!target) {
    [label, icon, tone] = [vm.net.connected ? '未解析' : '未连接', 'info', 'offline'];
  } else if (!via.length && (!group?.kind || group.kind === 'select')) {
    if (target === 'DIRECT') [label, icon, tone] = ['本机直连', 'exit', 'direct'];
    else if (target === 'REJECT') [label, icon, tone] = ['拒绝连接', 'shield', 'reject'];
    else [label, icon, tone] = ['固定节点', 'thumbtack', 'fixed'];
  } else if (via.length) {
    if (key === '🚀 节点选择' && group?.kind === 'select') {
      [label, icon, tone] = ['跟随默认流量', 'link2', 'follow'];
    } else {
      let scope = readable(key);
      if (scope.startsWith(route.label + ' ')) scope = scope.slice(route.label.length + 1);
      if (group?.kind === 'url-test') scope = scope.replace(/自动选择$/, '').trim();
      if (scope === label) scope = '';
      if (/^(美国|香港|台湾|新加坡|日本|其他)$/.test(scope)) scope += '组';
      label = [scope, group && label].filter(Boolean).join(' · ');
      if (via[0] === '🚀 节点选择') label = '跟随默认 · ' + label;
    }
  }
  const title = [...path.slice(0, -1).map(readable), nodeName(target)].join(' / ');
  const attrs = group ? action('group', key) : 'disabled';
  return `<button class="ef-strategy k-${h(tone)}" ${attrs} title="${h(title)}">${I(icon, 15)}<span>${h(label)}</span></button>`;
}

function sceneStats(routes) {
  const byName = new Map(routes.map((r) => [r.name, { target: r.target, count: 0, old: 0, others: new Set() }]));
  let total = 0, old = 0;
  for (const c of connections()) {
    const row = byName.get(entryOf(c));
    if (!row) continue;
    total++;
    row.count++;
    if (row.target && c.chains[0] !== row.target) {
      row.others.add(c.chains[0]);
      row.old++;
      old++;
    }
  }
  return { byName, total, old };
}

const oldNote = (row) => !row.old ? '' : row.others.size === 1
  ? `${row.old} 条仍走${nodeName(row.others.values().next().value)}`
  : `${row.old} 条仍走其他 ${row.others.size} 个出口`;
const countText = (n) => vm.traffic.connected ? String(n) : '—';
const totalText = (n) => vm.traffic.connected ? `${n} 条场景连接` : '连接数据不可用';
const oldText = (n) => n ? `${n} 条连接仍走旧出口` : '';

// Polling only changes text. Keep the track, focus and any in-flight pulse intact.
function updateCounts() {
  const routes = scenes();
  const stats = sceneStats(routes);
  const set = (selector, value) => {
    const el = $(selector);
    if (el && el.textContent !== value) el.textContent = value;
  };
  routes.forEach((r, i) => {
    const row = stats.byName.get(r.name);
    set(`[data-flow-scene-count="${i}"]`, countText(row.count));
    set(`[data-flow-old="${i}"]`, oldNote(row));
  });
  set('#totalConns', totalText(stats.total));
  set('.ef-oldnote', oldText(stats.old));
}

// Each row is 100 SVG units tall. Equal grid rows share an endpoint at the
// vertical midpoint of the bundle, even when a long label increases row height.
function track(index, size) {
  const end = 50 * (size - 2 * index);
  const d = end === 50 ? 'M0 50H1000' : `M0 50H685C830 50 820 ${end} 965 ${end}H1000`;
  return `<svg class="ef-track" aria-hidden="true" viewBox="0 0 1000 100" preserveAspectRatio="none">
    <path d="${d}"/><path class="ef-pulse" pathLength="1000" d="${d}"/>
  </svg>`;
}

function exitCard(target, size) {
  if (!target) return `<div class="ef-unresolved">${I('info', 16)}${vm.net.connected ? '出口未解析' : 'Clash 未连接'}</div>`;
  const node = nodeFor(target);
  const direct = target === 'DIRECT', reject = target === 'REJECT';
  const icon = node ? flag(node.country) : I(direct ? 'exit' : reject ? 'shield' : 'nodes', 19);
  const source = node?.source || (direct ? '本机路由' : reject ? '拒绝连接' : '');
  const usage = node?.type || (node?.exit?.status === 'failed' ? '出口待核对' : '');
  const channel = [source, node?.protocol?.toUpperCase()].filter(Boolean).join(' · ');
  const shared = size > 1 ? `${size} 个场景共用` : '';
  const meta = [channel, usage, shared].filter(Boolean).join(' · ');
  const caption = h(channel) + (usage ? `<span class="ef-usage"> · ${h(usage)}</span>` : '') +
    (shared ? `<span class="ef-shared">${channel ? ' · ' : ''}${shared}</span>` : '');
  return `<button class="ef-exit" ${action('exit', target)} title="${h([target, meta].filter(Boolean).join(' · '))}">
    ${icon}<span class="ef-main"><b>${h(node?.display || target)}</b><small>${caption}</small></span>
    ${node ? `<span class="ef-ms">${node.delay != null ? `${h(node.delay)}<small> ms</small>` : '—'}</span>` : ''}
  </button>`;
}

function exitGraph() {
  const routes = scenes();
  const groups = exitFlowGroups();
  const stats = sceneStats(routes);
  const bundles = new Map();
  routes.forEach((r, i) => {
    const key = r.target || '';
    if (!bundles.has(key)) bundles.set(key, []);
    bundles.get(key).push({ ...r, i });
  });
  const targets = [...bundles.keys()].filter(Boolean);
  const channels = new Set(targets.map((k) => nodeFor(k)?.source).filter(Boolean));
  const graph = [...bundles].map(([target, bundle], j) => {
    const color = !target || target === 'DIRECT' || target === 'REJECT' ? '#7c90a9' : colors[j];
    const rows = bundle.map((r, index) => {
      const data = stats.byName.get(r.name);
      return `<div class="ef-row">
        <button class="ef-scene" ${action('scene', r.name)} title="${h(r.name)} · 查看场景连接">
          ${ico(r.icon, r.color)}<span class="ef-main"><b>${h(r.label)}</b><small data-flow-old="${r.i}">${h(oldNote(data))}</small></span>
          <span class="ef-count"><span data-flow-scene-count="${r.i}">${countText(data.count)}</span> 条</span>
        </button>
        <div class="ef-line">${target ? track(index, bundle.length) : ''}${strategy(r, groups)}</div>
      </div>`;
    }).join('');
    return `<div class="ef-bundle${target ? '' : ' offline'}" style="--route:${color}">
      <div class="ef-branches">${rows}</div>${exitCard(target, bundle.length)}</div>`;
  }).join('');
  return `<section class="card exitFlow">
    <div class="ef-top"><h2>场景分流</h2>${chip(modeName(), 'cool')}
      <div class="ef-stats"><span><b>${routes.length}</b> 个场景</span><span><b>${targets.length}</b> 个出口</span>
        <span><b>${channels.size}</b> 个渠道</span><span id="totalConns">${totalText(stats.total)}</span></div>
    </div>
    <div class="ef-heads"><span>应用场景</span><span>选择策略</span><span>当前出口</span></div>
    <div class="ef-graph">${graph}</div>
    <div class="ef-foot"><span>${I('info', 14)}${vm.net.mode === 'rule' ? '点场景看连接，点策略查全组，点出口看场景' : '图中为场景组选择，实际连接以当前运行模式为准'}</span>
      <span class="ef-oldnote">${oldText(stats.old)}</span></div>
  </section>`;
}

const bytes = (n) => n >= 1048576 ? (n / 1048576).toFixed(2) + ' MB' : n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' B';
const volume = (c) => (c.down || 0) + (c.up || 0);
const pageSize = 40;

function selection(path, target, groups) {
  const steps = path.map((name) => {
    if (name === target) {
      const node = nodeFor(name);
      return `<span class="ec-step"><small>${h(node?.source || '当前出口')}</small><b>${node ? flag(node.country) : ''}${h(nodeName(name))}</b></span>`;
    }
    const group = groups.get(name);
    const [type] = kindOf(group);
    return `<button class="ec-step" ${group ? action('group', name) : 'disabled'} title="${h(name)}">
      <small>${h(type)}${group?.members != null ? ` · ${group.members} 项` : ''}</small><b>${h(readable(name))}</b></button>`;
  });
  if (!target) steps.push('<span class="ec-step"><small>当前出口</small><b>未解析</b></span>');
  return `<div class="ec-box"><b>当前选择</b><div class="ec-chain">${steps.join('')}</div></div>`;
}

function distribution(items, current, selected) {
  const counts = new Map();
  for (const { chains: [to] } of items) counts.set(to, (counts.get(to) || 0) + 1);
  const exits = [...counts].sort(([a, n], [b, m]) => Number(b === current) - Number(a === current) || m - n);
  if (!items.length && !selected) return '';
  const old = current ? items.length - (counts.get(current) || 0) : 0;
  // Published names include the channel and protocol, short display names may collide.
  const names = exits.map(([key]) => nodeName(key));
  const frequency = new Map();
  for (const name of names) frequency.set(name, (frequency.get(name) || 0) + 1);
  const parts = [], buttons = [];
  let oldIndex = 0;
  exits.forEach(([key, count], i) => {
    const other = current && key !== current;
    const color = other ? ['#e3a137', '#be673d', '#ad7951'][oldIndex++ % 3] : colors[i % colors.length];
    const name = frequency.get(names[i]) > 1 ? key : names[i];
    const label = `${name} · ${count} 条`;
    parts.push(`<span style="flex:${count};background:${color}" title="${h(label)}"></span>`);
    buttons.push(`<button ${action('filter', key)} style="--ec-color:${color}" aria-pressed="${key === selected}">
      <i></i>${h(name)}<b>${count} 条</b>${other ? '<em>旧出口</em>' : ''}</button>`);
  });
  return `<div class="ec-actual"><div class="ec-heading"><b>实际出口</b>
    <small>${old ? `${old} 条连接仍沿用旧路径` : `${exits.length} 个出口 · ${items.length} 条连接`}</small></div>
    <div class="ec-meter">${parts.join('')}</div><div class="ec-options">${buttons.join('')}</div></div>`;
}

function byHost(items) {
  const hosts = new Map();
  for (const c of items) {
    if (!hosts.has(c.host)) hosts.set(c.host, { host: c.host, count: 0, total: 0, paths: new Map() });
    const row = hosts.get(c.host);
    row.count++;
    row.total += volume(c);
    const key = JSON.stringify(c.chains);
    if (!row.paths.has(key)) row.paths.set(key, { chains: c.chains, count: 0 });
    row.paths.get(key).count++;
  }
  return [...hosts.values()].sort((a, b) => b.total - a.total);
}

function actualPath(chains, count, current, groups) {
  const to = chains[0];
  const path = [...chains].reverse().map((key) =>
    `<span>${h(groups.has(key) ? readable(key) : nodeName(key))}</span>`).join('');
  const source = nodeFor(to)?.source;
  return `<span class="ec-path"><span class="ec-steps">${path}</span>${source ? `<small>${h(source)}</small>` : ''}
    ${count ? `<small>${count} 条</small>` : ''}${current && to !== current ? '<em>旧路径</em>' : ''}</span>`;
}

function connectionRow(row, current, groups, amount) {
  const grouped = !!row.paths;
  const paths = grouped ? [...row.paths.values()] : [row];
  const lines = paths.map((p) => actualPath(p.chains, paths.length > 1 ? p.count : 0, current, groups)).join('');
  const icon = identityIcon('site', row.host, 22) || I('globe', 18);
  const heading = `<b>${h(row.host || '未知主机')}</b>${grouped ? `<small>× ${row.count}</small>` : ''}`;
  const size = grouped ? bytes(row.total) : `↓ ${bytes(row.down || 0)}　↑ ${bytes(row.up || 0)}`;
  const tag = grouped && row.count > 1 ? 'button' : 'div';
  return `<${tag} class="ec-row" ${tag === 'button' ? `${action('host', row.host)} title="逐条查看此主机的连接"` : ''}>
    <span class="ec-site">${icon}</span><span class="ec-main">
    <span class="ec-rowtop">${heading}<span class="ec-bytes">${amount(size)}</span></span>${lines}</span>
  </${tag}>`;
}

function connectionList(items, current, groups, state, amount) {
  const { filter, host, single } = state;
  const filtered = items.filter((c) => (!filter || c.chains[0] === filter) && (host == null || c.host === host));
  const rows = single ? filtered.sort((a, b) => volume(b) - volume(a)) : byHost(filtered);
  const pages = Math.ceil(rows.length / pageSize);
  const page = Math.min(state.page || 0, Math.max(0, pages - 1));
  const shown = rows.slice(page * pageSize, (page + 1) * pageSize);
  const total = filtered.reduce((sum, c) => sum + volume(c), 0);
  const empty = !vm.traffic.connected ? '连接数据不可用' : filter || host != null ? '没有符合筛选条件的连接' : '当前没有活跃连接';
  const clear = (key, label) => `<button data-act="exitconn:${key}" title="移除此筛选">${h(label)}${I('close', 13)}</button>`;
  return `<div class="ec-heading"><div><b>连接明细</b><small>${filtered.length} 条 · ${amount(bytes(total))}</small></div>
    <div class="seg"><button data-act="exitconn:hosts" aria-pressed="${!single}" class="${single ? '' : 'sel'}">按主机</button>
    <button data-act="exitconn:single" aria-pressed="${!!single}" class="${single ? 'sel' : ''}">逐条</button></div></div>
    <div class="ec-filters">${filter ? clear('filter', nodeName(filter)) : ''}${host != null ? clear('unhost', host || '未知主机') : ''}</div>
    <div class="ec-list">${shown.map((r) => connectionRow(r, current, groups, amount)).join('') || `<div class="ec-empty">${empty}</div>`}</div>
    ${pages > 1 ? `<div class="ec-pager"><button ${action('page', page - 1)} ${page ? '' : 'disabled'}>上一页</button>
      ${page + 1} / ${pages}<button ${action('page', page + 1)} ${page + 1 < pages ? '' : 'disabled'}>下一页</button></div>` : ''}`;
}

function drawerParts(kind, key, state, amount = (value) => value) {
  const groups = exitFlowGroups(), routes = scenes();
  const items = connections();
  let conns, title, eyebrow, icon, current, extra = '', path, refs;
  if (kind === 'scene') {
    const route = routes.find((r) => r.name === key);
    if (!route) return null;
    conns = items.filter((c) => entryOf(c) === key);
    current = route.target;
    path = route.path || [key, current].filter(Boolean);
    title = route.label;
    eyebrow = '场景 · 当前连接';
    icon = ico(route.icon, route.color);
  } else if (kind === 'group') {
    const g = groups.get(key);
    if (!g) return null;
    const [type, glyph] = kindOf(g);
    conns = items.filter((c) => c.chains.includes(key));
    refs = routes.filter((r) => r.path?.includes(key));
    current = g.target;
    path = g.path || [key, current].filter(Boolean);
    title = readable(key);
    eyebrow = `代理组 · ${type}`;
    icon = ico(glyph);
    extra = `<small>${g.hidden ? '隐藏自动组 · ' : ''}${g.members ?? '—'} 个选项</small>`;
  } else {
    const node = nodeFor(key);
    conns = items.filter((c) => c.chains[0] === key);
    refs = routes.filter((r) => r.target === key);
    title = nodeName(key);
    eyebrow = '出口 · 场景与连接';
    icon = node ? flag(node.country) : ico(key === 'DIRECT' ? 'exit' : 'shield');
    if (node) extra = `<button class="ec-node" data-act="node-${node.id}">节点详情</button>`;
  }
  const head = `<div class="ec-title">${icon}<h2 id="exitConnTitle">${h(title)}</h2>${extra}</div>
    <div class="ec-stats">${vm.traffic.connected ? `<span><b>${conns.length}</b> 条活跃连接</span>
      <span><b>${new Set(conns.map((c) => c.host)).size}</b> 个主机</span>` : '连接数据不可用'}
      ${refs ? `<span><b>${refs.length}</b> 个场景引用</span>` : ''}</div>`;
  const references = refs?.length ? `<div class="ec-refs"><b>${kind === 'group' ? '被引用的场景' : '当前选择此出口'}</b>
    ${refs.map((r) => `<button ${action('scene', r.name)}>${I(r.icon, 14)}${h(r.label)}
      <small>${countText(conns.filter((c) => entryOf(c) === r.name).length)} 条${kind === 'exit' ? '经此出口' : '经此组'}</small></button>`).join('')}</div>` : '';
  return {
    bar: `${state.back ? `<button data-act="exitconn:back">${I('back', 15)}返回</button>` : ''}<span>${h(eyebrow)}</span>
      <button class="ec-close" data-act="exitconn:close" aria-label="关闭">${I('close', 18)}</button>`,
    summary: head + (path ? selection(path, current, groups) : '') + references,
    distribution: kind === 'exit' ? '' : distribution(conns, current, state.filter),
    records: connectionList(conns, current, groups, state, amount),
  };
}

function exitConnectionsHtml(kind, key, state = {}) {
  const parts = drawerParts(kind, key, state);
  return parts ? partsHtml(parts) : '';
}

function partsHtml(parts) {
  return Object.entries(parts).map(([name, html]) => `<div class="ec-${name}">${html}</div>`).join('');
}

// One active drawer and at most one return destination. No extra polling timer.
let drawer = null;
function refreshExitConnections() {
  if (!drawer) return;
  const dialog = $('#exitConnections');
  if (dialog?.open) renderDrawer(dialog);
}

function renderDrawer(dialog) {
  const amounts = [];
  const parts = drawerParts(drawer.kind, drawer.key, drawer, (value) => {
    amounts.push(value);
    return '<span data-ec-amount></span>';
  });
  if (!parts) {
    drawer = null;
    dialog.close();
    return false;
  }
  const changed = Object.keys(parts).filter((name) => drawer.parts?.[name] !== parts[name]);
  const scroll = drawer.parts && changed.length ? dialog.scrollTop : null;
  const focused = dialog.contains(document.activeElement) ? document.activeElement.dataset.act : '';
  if (!drawer.parts) {
    dialog.innerHTML = partsHtml(parts);
  } else {
    for (const name of changed) dialog.querySelector(`.ec-${name}`).innerHTML = parts[name];
  }
  drawer.parts = parts;
  // Byte counters change much more often than hosts, paths or their order.
  dialog.querySelectorAll('[data-ec-amount]').forEach((el, i) => {
    if (el.textContent !== amounts[i]) el.textContent = amounts[i];
  });
  if (focused && !dialog.contains(document.activeElement)) {
    const controls = [...dialog.querySelectorAll('button[data-act]')];
    (controls.find((el) => el.dataset.act === focused) || dialog.querySelector('.ec-close')).focus({ preventScroll: true });
  }
  if (scroll != null) dialog.scrollTop = scroll;
  return true;
}

function showDrawer(state) {
  const dialog = $('#exitConnections');
  drawer = state;
  if (!renderDrawer(dialog)) return;
  dialog.onclick = (e) => {
    if (e.target === dialog && e.clientX < dialog.getBoundingClientRect().left) dialog.close();
  };
  dialog.onclose = () => {
    if (dialog.open) return;
    drawer = null;
    dialog.replaceChildren();
    dialog.onclick = dialog.onclose = null;
  };
  if (!dialog.open) dialog.showModal();
  else dialog.querySelector('.ec-close').focus({ preventScroll: true });
  dialog.scrollTop = state.scroll || 0;
}

function exitConnectionAction(value) {
  const [head, kind, arg = ''] = value.split(':');
  if (head !== 'exitconn') return;
  const dialog = $('#exitConnections');
  const key = decodeURIComponent(arg);
  if (kind === 'close') return dialog.close();
  if (['scene', 'group', 'exit'].includes(kind)) {
    let back;
    if (drawer && dialog.open) {
      if (drawer.kind === kind && drawer.key === key) return;
      const { kind: priorKind, key: priorKey, single, filter, host, page } = drawer;
      back = { kind: priorKind, key: priorKey, single, filter, host, page, scroll: dialog.scrollTop };
    }
    return showDrawer({ kind, key, back });
  }
  if (!drawer || !dialog.open) return;
  if (kind === 'back' && drawer.back) return showDrawer(drawer.back);
  drawer.page = 0;
  if (kind === 'hosts' || kind === 'single') {
    drawer.single = kind === 'single';
    drawer.host = null;
  } else if (kind === 'host') {
    drawer.single = true;
    drawer.host = key;
  } else if (kind === 'unhost') drawer.host = null;
  else if (kind === 'filter') drawer.filter = key === drawer.filter ? '' : key;
  else if (kind === 'page') drawer.page = Math.max(0, Number(key) || 0);
  refreshExitConnections();
  if (kind === 'page' || kind === 'host') dialog.querySelector('.ec-records')?.scrollIntoView({ block: 'start' });
}

export { exitFlowGroups, exitGraph, updateCounts, exitConnectionAction, exitConnectionsHtml, refreshExitConnections };
