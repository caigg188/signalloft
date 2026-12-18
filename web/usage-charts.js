import { h, I } from './ui.js';
import { logo } from './usage-icons.js';

const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
function scale(n) {
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    i++;
    n /= 1024;
  }
  return { i, unit: units[i], div: 1024 ** i };
}
function number(n, div) {
  const v = n / div;
  if (v > 0 && v < 0.01) return '<0.01';
  return String(+v.toFixed(v >= 100 ? 1 : 2));
}
const fmt = (n) => {
  const { unit, div } = scale(n);
  return `${number(n, div)} ${unit}`;
};
const amount = (n, big = false) => {
  const { unit, div } = scale(n);
  return `<span class="${big ? 'big' : 'amt'}">${h(number(n, div))}<small class="unit">${unit}</small></span>`;
};
const pct = (n, total) => (total ? ((n * 100) / total).toFixed(1) + '%' : '—');
const kpis = ({ down, up }) =>
  `<div class="totals">${[down, up].map((v, i) => `<span class="metric"><span class="dir" ${i ? 'style="--bg:#e2faf5;--fg:#089782"' : ''}>${I(i ? 'upload' : 'download', 16)}</span><small>${i ? '上传' : '下载'}</small>${amount(v)}</span>`).join('')}</div>`;
const periods = { day: '今日', week: '近 7 天', month: '本月' };
const titles = { app: '应用', site: '网站', node: '节点', group: '分组' };
const key = (r) =>
  `<span class="key"><i class="dot" style="--color:${r.color}"></i><span>${h(r.label)}</span></span>`;
const action = (id, content, cls = 'link', title = '') =>
  `<button type="button" data-u="${h(id)}" class="${cls}" ${title ? `aria-label="${h(title)}" title="${h(title)}"` : ''}>${content}</button>`;
const hint = () => action('info', I('info', 16), 'icon', '统计说明');
function picker(value, kind, ks) {
  return `<label class="picker">${titles[value]}${kind === 'third' ? '排行' : ''}${I('down', 15)}<select data-u-select="${kind}" aria-label="切换${kind === 'third' ? '排行' : '流向'}维度">${ks.map((d) => `<option value="${d}" ${value === d ? 'selected' : ''}>${titles[d]}</option>`).join('')}</select></label>`;
}
function pointLabel(p) {
  return `${p.label}　${!p.observed ? '未采集' : `${fmt(p.n)}${p.partial ? ' · 部分采集' : ''}\n下载 ${fmt(p.down)}　上传 ${fmt(p.up)}`}`;
}
function tick(p, i, length) {
  const skip = length > 7 ? Math.ceil(length / 7) : 1;
  return i % skip === 0 || length === 1 ? (p.today ? '今天' : p.label) : '';
}
function trend(s) {
  const { points, total, range } = s,
    max = Math.max(1, ...points.map((p) => p.n));
  const { unit, div } = scale(max);
  const raw = (max * 1.18) / 4 / div,
    base = 10 ** Math.floor(Math.log10(raw)),
    step = (Math.ceil((raw / base) * 2) / 2) * base;
  const cap = step * 4 * div;
  const lines = Array.from(
    { length: 5 },
    (_, i) =>
      `<span class="tick" style="bottom:${i * 25}%"><span>${h(number(step * i, 1))}</span><i></i></span>`,
  ).join('');
  const columns = points
    .map((p, i) => {
      const tip = h(pointLabel(p)),
        peak = max === p.n && points.findIndex((r) => r.n === max) === i;
      return `<button class="uBar ${peak ? 'peak' : ''} ${p.today ? 'now' : ''} ${p.future ? 'future' : !p.observed ? 'gap' : ''}" ${p.future ? 'disabled' : ''} data-u="point:${i}" data-tip="${tip}" aria-label="${tip}">
   <span class="bar-stack" style="height:${p.observed ? (100 * p.n) / cap : p.future ? 0 : 5}%">${p.n ? `<i style="height:${(100 * p.down) / p.n}%"></i>${p.up ? `<i style="height:${(100 * p.up) / p.n}%"></i>` : ''}` : ''}</span>
   ${p.observed && (points.length <= 10 || peak) ? `<span class="bar-value" style="bottom:${(100 * p.n) / cap}%">${h(number(p.n, div))}</span>` : ''}
   <span class="bar-date">${tick(p, i, points.length)}</span></button>`;
    })
    .join('');
  return `<section class="card"><div class="heading"><div class="inline"><h2>用量趋势</h2>${hint()}</div><span class="caption">${range === 'day' ? '每小时' : '每日'}用量 · ${unit}</span></div>
 <div class="kpis">${s.first ? amount(total, true) : '<div class="waiting">等待采集</div>'}${s.first ? `<span class="vr"></span>${kpis(s)}` : ''}</div>
 <div class="plot ${points.length > 7 ? 'many' : ''}"><div class="uTicks">${lines}</div><div class="bars">${columns}</div></div></section>`;
}
function spark(s) {
  const { points, total } = s,
    max = Math.max(1, ...points.map((d) => d.n)),
    peak = points.findIndex((p) => p.n === max);
  const X = (i) => (points.length === 1 ? 50 : 5 + (90 * i) / (points.length - 1)),
    Y = (i) => 94 - (71 * points[i].n) / max;
  let paths = '',
    i = 0;
  // An unobserved hour cuts the curve instead of implying a drop to zero.
  while (i < points.length) {
    if (!points[i].observed) {
      i++;
      continue;
    }
    const first = i;
    let d = `M${X(i)} ${Y(i)}`;
    while (points[++i]?.observed) {
      const cx = (X(i - 1) + X(i)) / 2;
      d += `C${cx} ${Y(i - 1)} ${cx} ${Y(i)} ${X(i)} ${Y(i)}`;
    }
    paths += `<path d="${d}V96H${X(first)}Z" fill="url(#fade)"/><path d="${d}" vector-effect="non-scaling-stroke" stroke="#9ff4ed" stroke-width="2.6" fill="none"/>`;
  }
  return `<section class="card focuscard"><div class="heading"><div class="inline"><h2>${periods[s.range]}用量</h2>${hint()}</div><span class="caption">Clash 统计</span></div>
 ${s.first ? amount(total, true) + kpis(s) : '等待采集'}
 <div class="spark"><svg aria-label="用量趋势" role="img" viewBox="0 0 100 100" preserveAspectRatio="none"><defs><linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#80fbf0" stop-opacity=".45"/><stop offset="1" stop-color="#a2ceff" stop-opacity=".015"/></linearGradient></defs>
 ${[24, 59, 94].map((y) => `<path d="M4 ${y}H96" stroke="white" opacity=".24" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>`).join('')}${paths}</svg>
 <div class="spark-buttons">${points
   .map(
     (
       p,
       i,
     ) => `<button data-u="point:${i}" ${p.future ? 'disabled' : ''} data-tip="${h(pointLabel(p))}" style="left:${X(i)}%;width:${90 / points.length}%" aria-label="${h(pointLabel(p))}">
 ${p.observed ? `<i style="position:absolute;top:${Y(i)}%;left:50%;transform:translate(-50%,-50%);width:${i === peak ? 10 : 6}px;aspect-ratio:1;border-radius:50%;border:1.6px solid white;background:${i === peak ? '#48b9d2' : '#2352ca'}"></i>` : ''}
 ${i === peak ? `<b class="sparkPeak" style="left:50%;top:calc(${Y(i)}% - 10px);transform:translate(${X(i) < 18 ? '-15%' : X(i) > 82 ? '-85%' : '-50%'},-100%)">${h(fmt(p.n))}</b>` : ''}
 <span>${tick(p, i, points.length)}</span></button>`,
   )
   .join('')}</div></div></section>`;
}
function donut(routes, total, nic) {
  let cursor = 0;
  const primary = nic ? routes[0]?.n : routes.reduce((n, r) => n + (r.id.startsWith('s:') ? r.n : 0), 0);
  const { unit, div } = scale(primary || 0);
  return `<div class="ring"><svg viewBox="0 0 172 172" role="img" aria-label="用量占比"><circle cx="86" cy="86" r="73" fill="none" stroke="#eef2fa" stroke-width="20"/>${routes
    .map((r) => {
      if (!total || !r.n) return '';
      const len = (r.n / total) * 100;
      const arc = `<circle cx="86" cy="86" r="73" fill="none" stroke="${r.color}" stroke-width="20" pathLength="100" stroke-dasharray="${len - Math.min(0.63, len * 0.15)} 100" stroke-dashoffset="${-cursor}" data-tip="${h(r.label)}　${pct(r.n, total)}"/>`;
      cursor += len;
      return arc;
    })
    .join(
      '',
    )}</svg><div class="hole"><b>${!total ? '—' : nic ? pct(primary, total) : h(number(primary, div))}</b><small>${nic ? '首位占比' : '订阅合计 · ' + unit}</small></div></div>`;
}

function flowRows(s, dim) {
  const left = s.ranks[dim].rows.filter((r) => r.name && r.name !== '@other').slice(0, 5);
  const missing = s.ranks[dim].rows.find((r) => !r.name);
  if (missing) left.push(missing);
  // The API pages over the ranked dimension. Preserve every destination's total.
  const parts = s.routes.map((r, i) => r.n - left.reduce((n, row) => n + row.values[i], 0));
  const n = parts.reduce((a, b) => a + b, 0);
  if (n > 0) left.push({ label: '其余 / 未记录', name: '', values: parts, n, action: `list:${dim}:0` });
  return left;
}
function positions(rows, height, s) {
  const slots = rows.map((r) => Math.max(35, r.n * s + 5));
  const gap = (height - slots.reduce((a, b) => a + b, 0)) / Math.max(1, slots.length - 1);
  let y = rows.length === 1 ? gap / 2 : 0;
  return slots.map((slot) => {
    const mid = y + slot / 2;
    y += slot + gap;
    return mid;
  });
}
function sankey(s, dim, available) {
  const left = flowRows(s, dim),
    right = s.routes.filter((r) => r.n);
  const height = Math.max(268, 44 * right.length);
  let weight = Math.min(166 / s.total, 80 / Math.max(...left.map((r) => r.n)));
  const needed = (rows) => rows.reduce((n, r) => n + Math.max(35, r.n * weight + 5), 0);
  while (Math.max(needed(left), needed(right)) > height) weight *= 0.92;
  const y1 = positions(left, height, weight),
    y2 = positions(right, height, weight);
  const { unit, div } = scale(Math.max(...right.map((r) => r.n)));
  const top = (y) => `top:${(y / height) * 100}%`;
  const offset = y2.map((v, i) => v - (right[i].n * weight) / 2);
  let edges = '',
    ends = '',
    leftLabels = '',
    rightLabels = '';
  right.forEach((r, j) => {
    ends += `<rect x="495" width="5" y="${offset[j]}" height="${Math.max(r.n * weight, 2)}" rx="2" fill="${r.color}"/>`;
    rightLabels += `<button style="${top(y2[j])}" class="anchor right-label" data-edge="r${j}" data-u="route:${r.index}" title="${h(r.label)}">${key(r)}<b>${h(number(r.n, div))}</b></button>`;
  });
  left.forEach((r, i) => {
    let y = y1[i] - (r.n * weight) / 2;
    ends += `<rect x="0" width="5" y="${y}" height="${Math.max(2, r.n * weight)}" rx="2" fill="#839bd4"/>`;
    leftLabels += `<button style="${top(y1[i])}" class="anchor left-label ${dim === 'site' ? 'long-label' : ''}" data-edge="l${i}" data-u="${r.action}" title="${h(r.label)}"><span class="identity">${logo(dim, r.name)}<span>${h(r.label)}</span></span><b>${h(number(r.n, div))}</b></button>`;
    right.forEach((dest, j) => {
      const v = r.values[dest.index];
      if (!v) return;
      const thick = v * weight,
        z = offset[j];
      const edge = `M4 ${y}C210 ${y} 290 ${z} 496 ${z}V${z + thick}C290 ${z + thick} 210 ${y + thick} 4 ${y + thick}Z`;
      edges += `<path class="ribbon" data-edge="l${i} r${j}" data-tip="${h(r.label)} → ${h(dest.label)}　${h(fmt(v))}" data-u="${r.action.startsWith('detail:') ? r.action + ':' + dest.index : r.action}" d="${edge}" fill="url(#g${j})"/>`;
      y += thick;
      offset[j] += thick;
    });
  });
  const gradients = right
    .map(
      (r, i) =>
        `<linearGradient id="g${i}" x1="0" x2="1" y1="0" y2="0"><stop stop-color="${r.color}" stop-opacity=".34"/><stop offset="1" stop-color="${r.color}" stop-opacity=".73"/></linearGradient>`,
    )
    .join('');
  return `<section class="card flow-card"><div class="heading"><div class="tools"><h2>流量去向<small class="justmobile"> · ${unit}</small></h2><div class="inline flow-direction">${picker(dim, 'flow', available)}${I('arrow', 17)}订阅与直连</div></div>
 <span class="caption">本机估算 · ${unit} ${hint()}</span></div><div class="flow" style="height:${height}px"><div class="left">${leftLabels}</div><svg class="stream" viewBox="0 0 500 ${height}" preserveAspectRatio="none" role="img" aria-label="各${titles[dim]}经订阅和直连的用量"><defs>${gradients}</defs>${edges}${ends}</svg><div class="right">${rightLabels}</div></div></section>`;
}
function highlight(edge) {
  const target = document.querySelector('.usage .flow');
  if (!target || target.dataset.highlight === edge) return;
  target.dataset.highlight = edge;
  target.classList.toggle('focus', !!edge);
  const values = edge.split(' ');
  target.querySelectorAll('.ribbon').forEach((el) =>
    el.classList.toggle(
      'lit',
      values.every((v) => el.dataset.edge.split(' ').includes(v)),
    ),
  );
  target
    .querySelectorAll('.anchor')
    .forEach((el) =>
      el.classList.toggle(
        'dim',
        !values.includes(el.dataset.edge) && values.some((v) => v.charAt(0) === el.dataset.edge.charAt(0)),
      ),
    );
}

export {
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
};
