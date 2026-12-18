import { statsQuota, allQuotas, quotaDetail } from './quota-ui.js';
import { mixedPort, vm, $, h, I, api, popup, toast, palette, readable, shortNode } from './ui.js';
import { clearAppIcons, loadAppIcons, logo } from './usage-icons.js';
import {
  periods,
  titles,
  scale,
  number,
  fmt,
  amount,
  pct,
  kpis,
  action,
  hint,
  key,
  picker,
  trend,
  spark,
  donut,
  sankey,
  highlight,
} from './usage-charts.js';

let range = 'week',
  view = 'overview',
  matrix = 'site',
  flowBy = 'app',
  third = 'node';
let stats = null,
  error = '',
  requestId = 0,
  dialogId = 0,
  listed = [];
const views = { overview: '趋势排行', flow: '流量去向', nic: '网卡用量' };
const scope = () => (view === 'nic' ? 'nic' : 'clash');
const count = (r) => r.down + r.up;
const sum = (values) => values.reduce((a, b) => a + b, 0);
const dt = (stamp) => new Date(stamp + 28800000).toISOString();
const date = (t) => dt(t).slice(5, 10).replace('-', '/');
const time = (t) => dt(t).slice(11, 16);
const segment = (state, value, entries) =>
  `<div class="segments">${Object.entries(entries)
    .map(
      ([k, l]) =>
        `<button data-u="${state}:${k}" aria-pressed="${value === k}" class="${value === k ? 'active' : ''}">${l}</button>`,
    )
    .join('')}</div>`;
function rankRow(r, dim, routes, i, kind = 'detail') {
  const raw = r.name;
  let label = !raw
    ? { app: '未识别', site: '未知网站', node: '直连或未归属', group: '未知分组' }[dim]
    : raw === '@other'
      ? '其他' + titles[dim]
      : raw;
  if (dim === 'node' && raw) label = shortNode(raw);
  if (dim === 'group' && raw) label = readable(raw);
  const parts = new Map(r.parts.map((p) => [p.id, p]));
  const down = sum(r.parts.map((p) => p.down)),
    up = sum(r.parts.map((p) => p.up));
  return {
    dim,
    name: raw,
    label,
    down,
    up,
    n: down + up,
    action: `${kind}:${dim}:${i}`,
    parts,
    values: routes.map((rt) => (parts.has(rt.id) ? count(parts.get(rt.id)) : 0)),
  };
}
function projectUsage(data) {
  const nic = data.scope === 'nic';
  const routes = new Map();
  if (!nic)
    for (const src of vm.sources) routes.set('s:' + src.id, { label: src.label, src, color: src.color });
  for (const r of data.meters) {
    if (!routes.has(r.id) && !['direct', 'unknown'].includes(r.id))
      routes.set(r.id, {
        label: nic ? r.id : r.id.slice(2) + '（历史）',
        color: palette[routes.size % palette.length],
      });
  }
  if (!nic) {
    routes.set('direct', { label: '直连', color: '#9083db' });
    routes.set('unknown', { label: '未归属', color: '#bbc6d9' });
  }
  data.routes = [...routes.entries()].map(([id, meta]) => {
    const v = data.meters.find((m) => m.id === id) || { down: 0, up: 0 };
    return { ...meta, ...v, id, n: count(v) };
  });
  if (nic) data.routes.sort((a, b) => b.n - a.n);
  data.routes.forEach((r, i) => (r.index = i));
  data.points = data.points.map((p) => ({
    ...p,
    n: count(p),
    future: p.at > data.now,
    partial: p.observed > 0 && p.observed + 3000 < Math.min(data.step, data.now - p.at),
    today: data.range !== 'day' && date(p.at) === date(data.now),
    label: data.range === 'day' ? time(p.at) : date(p.at),
  }));
  data.down = sum(data.points.map((p) => p.down));
  data.up = sum(data.points.map((p) => p.up));
  data.total = count(data);
  for (const [d, rank] of Object.entries(data.ranks))
    rank.rows = rank.rows.map((r, i) => rankRow(r, d, data.routes, i));
  return data;
}
function headline(s) {
  const period = s ? (range === 'day' ? date(s.now) : date(s.points[0].at) + ' – ' + date(s.now)) : '';
  return `<div class="title"><div class="tools"><h1>用量统计</h1><div class="scope">${segment('view', view, views)}</div></div>
 <div class="tools"><div class="date">${I('clock', 15)}${period}</div>${segment('range', range, periods)}
 ${action('settings', I('filter', 18), 'usageSettings', '统计设置')}</div></div>`;
}
function distribution(s) {
  const nic = s.scope === 'nic';
  const group = s.routes.filter((r) => !nic || r.n || !s.total);
  const legend = group
    .map((r) =>
      action(
        'route:' + r.index,
        `${key(r)}<b>${s.first ? h(fmt(r.n)) : '—'}</b><small>${pct(r.n, s.total)}</small>`,
        'leg',
        r.label,
      ),
    )
    .join('');
  return `<section class="card distribution ${nic ? 'network' : ''}"><div class="heading"><div class="inline"><h2>${nic ? '物理网卡' : '订阅与直连'}</h2>${hint()}</div><span class="caption">${nic ? '按接口统计' : '本机估算'}</span></div>
 <div class="split">${donut(group, s.total, nic)}<div class="legend ${nic ? 'netlegend' : ''}">${legend || '<small>等待网卡数据</small>'}</div></div>
 ${nic ? '<div class="quota"><h3>仅统计物理网卡</h3><p class="hint">包含局域网和绕过 Clash 的流量，与 Clash 用量有重叠</p></div>' : statsQuota(s.routes)}</section>`;
}
function emptyRank(s, d) {
  const off = (d === 'site' && !s.settings.sites) || (d === 'app' && !s.settings.apps);
  const missing = off
    ? titles[d] + '统计未开启'
    : !s.first
      ? '正在等待首次采集'
      : d === 'app' && s.total
        ? '暂时无法识别应用'
        : '暂无可识别的' + titles[d] + '流量';
  return `<div class="noapp">${I(d === 'site' ? 'globe' : 'grid', 29)}<strong>${missing}</strong>${off || d === 'app' ? action('settings', '统计设置') : hint()}</div>`;
}
function entry(r, max) {
  const label = r.dim === 'app' ? h(r.label).replaceAll('.', '.<wbr>') : h(r.label);
  const route = r.dim === 'node' && r.name ? stats.routes.find((t) => r.parts.has(t.id)) : null;
  const body = `${logo(r.dim, r.name)}<span class="itemName">${label}${route ? `<small> · ${h(route.label)}</small>` : ''}</span>
 <span class="meter"><span style="width:${(r.n / max) * 100}%">${r.values.map((n, i) => `<i style="width:${(n / r.n) * 100}%;--color:${stats.routes[i].color}"></i>`).join('')}</span></span>${amount(r.n)}`;
  const tip = [
    r.label + '　' + fmt(r.n),
    ...r.values.map((n, i) => (n ? stats.routes[i].label + '　' + fmt(n) : '')).filter(Boolean),
  ].join('\n');
  return `<button data-u="${r.action}" class="entry" data-tip="${h(tip)}" aria-label="${h(tip)}">${body}</button>`;
}
const recognized = (s, d) =>
  ['app', 'site'].includes(d) && s.total && (s.ranks[d].count || s.settings[d + 's'])
    ? `<span class="identified">已识别 ${pct(s.ranks[d].identified, s.total)}</span>`
    : '';
const more = (d) => action('list:' + d + ':0', '查看全部' + I('next', 13));
function rank(s, d, swap = false) {
  const rows = s.ranks[d].rows.filter((r) => r.name && r.name !== '@other').slice(0, 5);
  return `<section class="card"><div class="heading"><div class="inline"><h2>${swap ? picker(d, 'third', ['node', 'group']) : titles[d] + '排行'}</h2>${recognized(s, d)}</div>${s.ranks[d].count ? more(d) : ''}</div>
 ${!rows.length ? emptyRank(s, d) : rows.map((r) => entry(r, rows[0].n)).join('')}</section>`;
}
function comparison(s) {
  const rows = s.ranks[matrix].rows.filter((r) => r.name && r.name !== '@other').slice(0, 5);
  const columns = s.routes.filter((r) => r.n || r.src);
  const max = Math.max(1, ...rows.flatMap((r) => r.values));
  const { unit, div } = scale(max);
  const grid = `style="--columns:${columns.length};--min:${Math.max(480, columns.length * 122 + 280)}px"`;
  return `<section class="card cross"><div class="heading"><div class="tools"><h2>用量明细</h2>${segment('matrix', matrix, { site: '网站', app: '应用', node: '节点', group: '分组' })}</div>
 <div class="inline">${recognized(s, matrix)}${s.ranks[matrix].count ? more(matrix) : ''}</div></div>
 ${
   !rows.length
     ? emptyRank(s, matrix)
     : `<div class="matrixScroll" ${grid}><div class="table-row th"><span>${titles[matrix]} · ${unit}</span>${columns.map(key).join('')}<span class="inline">合计 ${I('download', 14)}</span></div>
 ${rows
   .map(
     (
       r,
     ) => `<button class="table-row" data-u="${r.action}" title="${h(r.name)}"><span class="identity">${logo(matrix, r.name)}<span>${h(r.label)}</span></span>
 ${columns
   .map((route) => {
     const v = r.values[route.index];
     return `<span class="cell ${v ? '' : 'zero'}">${v ? `<i><span style="--color:${route.color};width:${(100 * v) / max}%"></span></i><b>${h(number(v, div))}</b>` : '—'}</span>`;
   })
   .join('')}<span class="amt">${h(number(r.n, div))}</span></button>`,
   )
   .join('')}</div>`
 }</section>`;
}
function analytics(s) {
  const available = ['app', 'site', 'group', 'node'].filter((d) => s.ranks[d].identified > 0);
  const dim = available.includes(flowBy) ? flowBy : available[0];
  const diagram = dim && s.total ? sankey(s, dim, available) : distribution(s);
  return `<div class="grid layout b-layout">${diagram}${spark(s)}</div>${comparison(s)}`;
}
function overview(s) {
  const bottom =
    s.scope === 'nic'
      ? `<div class="grid netcards">${s.routes
          .filter((r) => r.n)
          .map(
            (
              r,
            ) => `<section class="card"><div class="heading"><div class="inline">${logo('nic', r.label)}<h2>${h(r.label)}</h2></div><small>占网卡总量 ${pct(r.n, s.total)}</small></div>
 <div class="kpis">${amount(r.n, true)}${kpis(r)}</div><div class="track"><i style="width:${pct(r.n, s.total)};--color:${r.color}"></i></div></section>`,
          )
          .join('')}</div>`
      : `<div class="grid ranks">${rank(s, 'site')}${rank(s, 'app')}${rank(s, third, true)}</div>`;
  return `<div class="grid layout">${trend(s)}${distribution(s)}</div>${bottom}`;
}
function summary(s) {
  const nic = s.scope === 'nic';
  const start = s.points[0].at,
    observed = sum(s.points.map((p) => p.observed));
  const coverage = pct(Math.min(observed, s.now - start), s.now - start);
  const status = !s.settings.enabled
    ? '已暂停统计'
    : s.write_error
      ? '写入中断，正在重试'
      : !(nic ? s.nic_online : s.clash_online)
        ? '等待' + (nic ? '网卡计数' : 'Clash 连接')
        : !s.first
          ? '正在采集，约 30 秒后更新'
          : `自 ${date(s.first)} ${time(s.first)} 起 · 时段覆盖 ${coverage}`;
  return `<div class="summary"><span class="inline">${I('shield', 15)}${nic ? '物理网卡单独计量' : 'Clash 流量 · 明细为估算'}${action('info', '统计说明')}</span>
 <span class="inline">${status}${s.last ? ' · 截至 ' + date(s.last) + ' ' + time(s.last) : ''}${nic || !s.routes.some(r => r.src && r.src.kind !== 'manual') ? '' : action('quota', '服务商额度' + I('next', 13))}</span></div>`;
}
function usagePage() {
  const s = stats;
  return `<div class="usage">${headline(s)}${error ? `<div class="usageNotice">${h(error)} ${action('retry', '重试')}</div>` : ''}
 ${!s ? '<div class="card empty">等待统计数据</div>' : `${!s.settings.enabled || s.write_error ? `<div class="usageNotice">${s.write_error ? '统计写入中断，正尝试恢复' : '统计已暂停，以下为已保存的数据'} ${action('settings', '统计设置')}</div>` : ''}${view === 'flow' ? analytics(s) : overview(s)}${summary(s)}`}<div id="usage-tip" hidden></div></div>`;
}
function paint() {
  if (vm.view === 'usage') $('#page').innerHTML = usagePage();
}
async function loadUsage(openSettings = false) {
  const id = ++requestId;
  try {
    const data = await api(`usage?range=${range}&scope=${scope()}`);
    if (id !== requestId || vm.view !== 'usage') return;
    stats = projectUsage(data);
    if (!stats.settings.enabled || !stats.settings.apps) clearAppIcons();
    else if (stats.ranks.app) void loadAppIcons(stats.ranks.app.rows, { range, limit: 10 });
    error = '';
    if (openSettings === true) settings();
  } catch (e) {
    if (id !== requestId) return;
    error = e.message;
  }
  paint();
}

function modal(name, content) {
  dialogId++;
  popup(h(name), `<div class="usage">${content}</div>`);
}
function settings() {
  const { enabled, apps, helper, sites } = stats.settings;
  const toggle = (k, v, l) =>
    `<label class="list-row">${l}<input type="checkbox" data-pref="${k}" ${v ? 'checked' : ''} ${k === 'helper' && !apps ? 'disabled' : ''}></label>`;
  modal(
    '统计设置',
    `${toggle('enabled', enabled, '后台用量统计')}${toggle('sites', sites, '网站排行')}${toggle('apps', apps, '应用排行')}${toggle('helper', helper, '本机端口辅助识别')}
 <p class="desc">关掉页面后仍会记录。仅在本机保留可注册域名、进程名及小时汇总 35 天，总量、网卡、订阅、节点与分组保留 90 天。端口匹配仅查询本机用户连接至 ${mixedPort()} 的 TCP 客户端。</p>
 ${action('save', '保存设置', 'btn primary')}<h3>清除历史</h3><p class="desc">关闭开关会停止新增记录，已有统计可单独清除。</p>
 <div class="inline clearOptions">${['site', 'app', 'all'].map((k) => action('confirm:' + k, k === 'all' ? '全部用量统计' : titles[k] + '记录')).join('')}</div>`,
  );
}
function info() {
  modal(
    '统计说明',
    `<h3>两个范围分别计量</h3><p class="desc">趋势排行和流量去向统计经 Clash 处理的代理与直连。网卡用量还包含局域网和绕过 Clash 的流量，两者不能相加。按北京时间的自然日计算，1 GiB = 1024 MiB。</p>
 <h3>未采集与未归属</h3><p class="desc">约每 30 秒更新。斜线标记未采集时段，点选图表可查看覆盖情况。根据实际节点识别订阅，短连接及冲突字节归入未归属。服务商额度可能含其他设备、倍率和不同账期。</p>
 <h3>网站与应用</h3><p class="desc">按可注册域名归并。应用优先取内核进程，辅助识别只接受唯一匹配的本机客户端，可能显示中间代理。识别率为可识别的字节占时段内 Clash 总量的比例。</p>
 ${stats.conflicts ? `<p class="desc">发生 ${stats.conflicts} 次计数偏差，冲突方向的字节已计入未归属。</p>` : ''}${action('settings', '统计设置')}`,
  );
}
function detail(row, origin) {
  const r = stats.routes[origin];
  const value = r ? row.parts.get(r.id) : row;
  if (!value) return;
  const lines = stats.routes
    .filter((t) => row.values[t.index] && (!r || r === t))
    .map((t) => `<div class="list-row">${key(t)}${amount(row.values[t.index])}</div>`)
    .join('');
  modal(
    row.label + (r ? ' → ' + r.label : ''),
    `<p class="desc">${h(row.label !== row.name && row.name && row.name !== '@other' ? row.name + ' · ' : '')}${periods[range]} · 占总量 ${pct(count(value), stats.total)}</p>
 ${amount(count(value), true)}${kpis(value)}<h3>订阅与直连</h3>${lines}`,
  );
}
async function list(dim, offset = 0, origin = -1) {
  const r = stats.routes[origin];
  const query = new URLSearchParams({ range, by: dim, limit: 25, offset });
  if (r) query.set('route', r.id);
  const title = r ? r.label + ' · ' + titles[dim] : titles[dim] + '用量';
  modal(title, '正在读取…');
  const token = dialogId;
  try {
    const result = await api('usage/rank?' + query);
    if (dialogId !== token || !$('#dialog').open || vm.view !== 'usage') return;
    listed = result.rows.map((v, i) => rankRow(v, dim, stats.routes, i, 'listed'));
    if (dim === 'app' && stats.settings.enabled && stats.settings.apps) void loadAppIcons(listed, query);
    const next = offset + listed.length;
    modal(
      title,
      `<p class="desc">${periods[range]} · 共 ${result.count} 项</p>${listed.map((row) => entry(row, listed[0].n)).join('') || '暂无记录'}
  <div class="summary">${offset ? action(`list:${dim}:${offset - 25}:${origin}`, '上一页') : ''}${result.count ? `${offset + 1} – ${next}` : ''}
  ${next < result.count ? action(`list:${dim}:${next}:${origin}`, '下一页') : ''}</div>`,
    );
  } catch (e) {
    if (dialogId === token && $('#dialog').open) modal(title, h(e.message));
  }
}
function routeDetail(i, back) {
  const r = stats.routes[i];
  if (r.src && r.src.kind !== 'manual') {
    dialogId++;
    const local = `<section class="rx-local usage"><div class="between"><h3>本机用量</h3><small>${periods[range]} · 占总量 ${pct(r.n, stats.total)}</small></div>
      <div class="kpis">${stats.first ? amount(r.n, true) + kpis(r) : '尚无采集数据'}</div></section>`;
    const links = `<div class="usage rx-links">${Object.keys(titles)
      .map(d => action(`list:${d}:0:${i}`, titles[d] + '明细 ' + I('next',13), 'link')).join('')}</div>`;
    return quotaDetail(r.src, local, links, back);
  }
  const by =
    scope() === 'clash'
      ? `<p class="desc">查看这条路径的用量明细</p><div class="inline">${Object.keys(titles)
          .map((d) => action(`list:${d}:0:${i}`, titles[d] + I('next', 13)))
          .join('')}</div>`
      : '<p class="desc">仅统计物理接口，无法按订阅拆分</p>';
  modal(
    r.label,
    `<p class="desc">${periods[range]} · 占总量 ${pct(r.n, stats.total)}</p>${stats.first ? amount(r.n, true) + kpis(r) : '尚无采集数据'}${by}`,
  );
}
async function save(actionName, body) {
  if (vm.loading.has('usage-controls')) return;
  vm.loading.add('usage-controls');
  try {
    if (actionName === 'settings')
      await api('settings/privacy', { settings: body, expected: stats.settings });
    else await api('usage/' + actionName, body);
    clearAppIcons();
    $('#dialog').close();
    stats = null;
    listed = [];
    paint();
    await loadUsage();
    toast(actionName === 'settings' ? '统计设置已保存' : '已清除所选记录');
  } finally {
    vm.loading.delete('usage-controls');
  }
}
async function run(id) {
  const [k, v, i, j] = id.split(':');
  if (k === 'retry') return loadUsage();
  if (k === 'view' || k === 'range') {
    if (k === 'view') view = v;
    else range = v;
    if (stats?.scope !== scope() || stats?.range !== range) {
      stats = null;
      paint();
      return loadUsage();
    }
    paint();
    return;
  }
  if (!stats) return;
  switch (k) {
    case 'info':
      return info();
    case 'settings':
      return settings();
    case 'save': {
      const prefs = Object.fromEntries(
        [...document.querySelectorAll('#dialog [data-pref]')].map((el) => [el.dataset.pref, el.checked]),
      );
      return save('settings', prefs);
    }
    case 'confirm':
      return modal(
        '确认清除' + (titles[v] || '全部') + '用量记录',
        `<p class="desc">清除后无法恢复。订阅额度、配置和诊断历史不受影响，开启中的采集会继续记录新用量。</p><div class="inline">${action('settings', '返回设置', 'btn')}${action('clear:' + v, '确认清除', 'btn danger')}</div>`,
      );
    case 'clear':
      return save('clear', { dimension: v, confirm: true });
    case 'quota':
      dialogId++;
      return allQuotas(stats.routes);
    case 'route':
      return routeDetail(+v, i === 'all');
    case 'list':
      return list(v, +i, j == null ? -1 : +j);
    case 'listed':
      return detail(listed[i]);
    case 'detail':
      return detail(stats.ranks[v].rows[i], j);
    case 'matrix':
      matrix = v;
      paint();
      return;
    case 'point': {
      const p = stats.points[v];
      const duration = Math.min(stats.step, stats.now - p.at);
      return modal(
        p.label + ' 用量',
        p.observed
          ? `${amount(p.n, true)}${kpis(p)}<p class="desc">采集覆盖 ${pct(Math.min(duration, p.observed), duration)} · 占${periods[range]}用量 ${pct(p.n, stats.total)}</p>`
          : '该时段没有采集数据',
      );
    }
  }
}
document.addEventListener('click', (e) => {
  const target = e.target.closest('.usage [data-u], .rx-dialog [data-u]');
  if (!target) return;
  const tip = $('#usage-tip');
  if (tip) tip.hidden = true;
  const id = target.dataset.u;
  run(id)
    .then(() => {
      if (!e.detail && !$('#dialog').open && vm.view === 'usage')
        $(`#page [data-u="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
    })
    .catch((e) => toast(e.message));
});
document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.dataset.pref === 'apps') {
    const helper = $('#dialog [data-pref=helper]');
    helper.disabled = !t.checked;
    if (!t.checked) helper.checked = false;
  }
  const key = t.dataset.uSelect;
  if (!key) return;
  if (key === 'flow') flowBy = t.value;
  else third = t.value;
  paint();
  $(`[data-u-select="${key}"]`)?.focus({ preventScroll: true });
});
document.addEventListener('pointermove', (e) => {
  if (vm.view !== 'usage' || e.pointerType === 'touch' || $('#dialog').open) return;
  const tip = $('#usage-tip');
  if (!tip) return;
  highlight(e.target.closest('[data-edge]')?.dataset.edge || '');
  const el = e.target.closest('.usage [data-tip]');
  if (!el) {
    tip.hidden = true;
    return;
  }
  tip.textContent = el.dataset.tip;
  tip.hidden = false;
  tip.style.left = Math.max(6, Math.min(e.clientX + 13, innerWidth - tip.offsetWidth - 10)) + 'px';
  tip.style.top =
    Math.max(
      6,
      e.clientY + tip.offsetHeight + 16 > innerHeight ? e.clientY - tip.offsetHeight - 12 : e.clientY + 15,
    ) + 'px';
});
function hideTip() {
  const tip = $('#usage-tip');
  if (tip) {
    tip.hidden = true;
    highlight('');
  }
}
document.documentElement.addEventListener('pointerleave', hideTip);
window.addEventListener('scroll', hideTip, { passive: true });

export { usagePage, loadUsage };
