import { mixedPort, h, text, I, flag, stamp, chip, point, mapPath, coords, iconlink, palette, btn } from './ui.js';

import { loading } from './ip-loading.js';
import { assess, preference } from './ip-score.js';
import { scoreBox, scoreDetails, origin, accessBadge, serviceSummary, serviceTable, jump } from './ip-panels.js';
import { asn, country, signals, usage } from './ip-facts.js';

const stateNames = {
  failed: '请求失败',
  invalid: '数据无法核实',
  offline: '连接失败',
  tls: 'TLS 连接失败',
  timeout: '请求超时',
  denied: '访问受限',
  limited: '额度受限',
  unconfigured: '未配置密钥',
  changed: '密钥已变更，请重新检测',
  unsafe: '密钥文件不可用',
  no_asn: '缺少可确认的 ASN',
  multiple: '存在多个 BGP 起源',
  empty: '暂无样本',
  unsupported: '仅支持 IPv4',
  ambiguous: '注册地有分歧',
  ready: '可查询新 ASN',
};
const state = (p) => p.primary_error && ['offline', 'timeout', 'tls'].includes(p.state)
  ? '主备均连接失败' : stateNames[p.state] || '未返回';
const canRetry = (p) =>
  ['failed', 'invalid', 'offline', 'tls', 'timeout', 'ready', 'denied'].includes(p.state);
const sourceAction = (p, f) =>
  !f.archived && canRetry(p)
    ? `<button class="retry" data-act="ip:retry:${p.id}">${I('refresh', 14)}${p.state === 'ready' ? '查询' : '重试该源'}</button>`
    : '';
const places = (geo) => [...new Set([country(geo), geo?.city || geo?.region].filter(Boolean))].join(' · ');

function trace(r, restored) {
  const o = r.observation;
  const reused = r.cached ? ' · 情报已复用' : '';
  if (!o)
    return `<span class="ipTrace">手动输入 <i class="separator"></i>${stamp(r.checked_at)} 查询${reused}</span>`;
  const count = o.echoes.filter((s) => s.ip === r.ip).length;
  const label =
    o.binding === 'multiple'
      ? '多出口'
      : o.binding === 'unconfirmed'
        ? '回显不完整'
        : o.binding === 'stable'
          ? '前后回显一致'
          : count === 2
            ? '双源一致'
            : o.echoes.every((s) => s.ip)
              ? '多出口 · 已选 IP'
              : '仅单源返回';
  return `<span class="ipTrace"><span class="${(o.binding ? o.binding === 'stable' : count === 2) ? 'yes' : 'warn'}">${I((o.binding ? o.binding === 'stable' : count === 2) ? 'good' : 'info', 15)} ${label}</span>
    <i class="separator"></i>${restored ? '上次检测' : o.node_ref ? '节点实测' : 'Web 出口'} · ${stamp(o.observed_at)}${reused}</span>`;
}
function geoPlot(code) {
  const pin = Object.hasOwn(coords, code);
  const [x, y] = pin ? coords[code] : [240, 122];
  return `<svg viewBox="${x - 214} ${y - 59} 292 129" preserveAspectRatio="xMaxYMid slice" class="geoplot" aria-hidden="true">
  <g fill="none" stroke="#aecbf9" stroke-width="2.6" stroke-linecap="round" opacity=".88">
    ${[-564, 0, 564].map((q) => `<path transform="translate(${q} 0)" d="${mapPath}"/>`).join('')}
  </g>${pin ? `<g transform="translate(${x} ${y})"><circle fill="#fff" stroke="#acc4fd" r="29" style="fill-opacity:.27" stroke-width=".6"/><circle r="15" fill="#2455e6" opacity=".12"/><circle r="8.8" fill="#2455e6" opacity=".22"/><circle fill="#2455e6" stroke="white" stroke-width="1.8" r="5"/><path d="M0 -29v-5M0 29v5M-29 0h-5M29 0h5" stroke="#90b0ee" stroke-width="1"/></g>` : ''}</svg>`;
}
function identity(r, f, restored) {
  const location = [f.used, f.city].filter(Boolean).join(' · ') || f.location;
  return `<section class="overview">${geoPlot(f.code)}
    <div class="rlabel">${flag(f.code)}${h(location)} ${chip(origin(f))}</div>
    <div class="address ${r.ip.includes(':') ? 'v6' : ''}">${h(r.ip)}${iconlink('copy', '复制 IP', 'ip:copy')}</div>
    ${trace(r, restored)}</section>`;
}

function heading(icon, title, more = '') {
  return `<div class="between"><h3>${I(icon, 18)}${title}</h3>${more}</div>`;
}

function networkInfo(r, f, node) {
  const fields = [
    ...(node
      ? [
          ['节点协议', node.protocol.toUpperCase()],
          ['流量倍率', node.multiplier_known === false ? '未标注' : node.multiplier == null ? '' : node.multiplier + '×'],
        ]
      : []),
    ['网络组织', f.org],
    [f.ripe.state === 'ok' ? '自治系统' : '自治系统 · 参考', f.network],
    ['BGP 前缀', f.ripe.prefix],
    ['地址类型', r.ip.includes(':') ? '公网 IPv6' : '公网 IPv4'],
  ];
  return `<section>${heading('network', node ? '节点与网络' : '网络信息', jump('查看来源', 'sources'))}
    <dl class="netFields">${fields.map(([name, value]) => `<div><dt>${name}</dt><dd>${text(value)}</dd></div>`).join('')}</dl></section>`;
}

function geography(f, drawer) {
  const votes = [
    ['国家 / 地区', f.used || (f.countries.total === 1 ? f.location : ''), f.countries],
    ['城市', f.city, f.cityVotes],
    ['接入类型', f.usage, f.typeVotes],
  ];
  return `<section>${heading('pin', '归属地与接入判断', jump('数据库比对', drawer ? 'tab:db' : 'matrix'))}
    <div class="voteGrid">${votes
      .map(([label, value, tally], i) => {
        const mixed = i === 2 ? f.typeMixed : tally.mixed;
        const hint = mixed && !tally.winner ? '存在分歧' : '待确认';
        return `<div title="${h(i === 2 ? f.typeNote : tally.note)}"><small>${label}</small>
        <b class="${mixed && !tally.winner ? 'warn' : ''}">${i === 2 ? accessBadge(value || hint) : h(value || hint)}</b>
        <div><span class="voteMarks ${mixed && !tally.winner ? 'split' : ''}" aria-hidden="true">
        ${Array.from({ length: tally.total }, (_, j) => `<i class="${j < tally.hits ? 'filled' : ''}"></i>`).join('')}</span>
        <small>${tally.note}</small></div></div>`;
      })
      .join('')}</div></section>`;
}

function riskInfo(f, q, drawer) {
  const rows = [
    ['代理', f.proxy],
    ['公共代理', f.pub],
    ['VPN', f.vpn],
    ['Tor', f.tor],
  ];
  const abuse = q.abuse;
  const report = abuse
    ? `近 30 天 <b>${abuse.reports}</b> 次举报　<span>置信分 <b>${abuse.confidence} / 100</b></span>`
    : state(f.rows.find((p) => p.id === 'abuse') || {});
  return `<section>${heading('shield', '代理与滥用', jump('评分依据', drawer ? 'tab:score' : 'section:score'))}
    <div class="riskGrid">${rows
      .map(
        ([name, v]) => `<div><div class="between"><b>${name}</b>
      <small>${v.total ? v.hits + '/' + v.total : '—'}</small></div>
      <span class="${!v.total ? 'dim' : v.hits ? 'warn' : 'clear'}">${I(!v.total || v.hits ? 'info' : 'good', 15)}${v.label}</span></div>`,
      )
      .join('')}</div>
    <div class="abuseStrip ${!abuse ? 'dim' : abuse.reports ? 'warn' : 'clear'}">${I(!abuse || abuse.reports ? 'info' : 'good', 16)} ${report}<small>AbuseIPDB</small></div></section>`;
}

function purityDetail(q, drawer) {
  const values = q.reasons.map(([name, loss, sources, reason], index) => {
    const max = [45, 40, 15][index];
    const total = max - loss;
    const known = q.value != null;
    const color = !known ? 'empty' : !loss ? 'pass' : loss > max / 2 ? 'high' : 'partial';
    return `<div class="component ${color}"><div><b>${name}</b><small>${h(sources.length ? reason : '缺少有效来源')}</small></div>
      <span aria-hidden="true">${Array.from({ length: max / 5 }, (_, k) => `<i style="--earned:${known ? Math.max(0, Math.min(5, total - k * 5)) * 20 : 0}%"></i>`).join('')}</span>
      <b>${known ? total : '—'}<small> / ${max}</small></b></div>`;
  });
  const note = q.missing.length
    ? '暂不出分，缺少' + q.missing.join('、')
    : q.cap
      ? '强风险命中，综合分上限为 49 分'
      : '';
  return `<section>${heading('rules', '纯净度明细', jump('查看扣分规则', drawer ? 'tab:score' : 'section:score'))}
    ${values.join('')}${note ? `<p>${h(note)}</p>` : ''}</section>`;
}

function traffic(f) {
  const p = f.radar;
  return `<section class="trafficMix">${heading('bars', 'ASN 人机流量', `<small>${h(f.network)}　近 7 天</small>`)}
    ${
      p.state === 'ok'
        ? `<div class="between"><span>${point('var(--human)')}真人 <b>${p.human.toFixed(1)}%</b></span>
    <span>${point('var(--bot)')}Bot <b>${p.bot.toFixed(1)}%</b></span></div>
    <div class="flowBar"><i style="width:${p.human}%"></i></div>
    <small>整个 ASN 的 HTTP 流量估算，不参与单个 IP 的评分</small>`
        : `<p>${state(p)} ${sourceAction(p, f)}</p>`
    }</section>`;
}

const mark = (v) =>
  v == null
    ? '<span class="missing">—</span>'
    : `<span class="mark ${v ? 'hot' : ''}">${I(v ? 'info' : 'check', 15)}${v ? '命中' : '未命中'}</span>`;
const sourceLabel = (p, i) =>
  `<span class="cellname">${point(p.state === 'ok' ? palette[i % palette.length] : '#98a8bd')}${h(p.name)}</span>`;
function matrix(f, only, drawer = false) {
  const { data } = f;
  const knownAsns = [...data.map((p) => p.asn), ...(f.ripe.asns || [])].filter(Boolean);
  const columns = [
    ['国家/地区', (p) => text(country(p.geo)), f.countries.mixed],
    ['城市', (p) => text(p.geo?.city), f.cityVotes.mixed],
    [
      '自治系统',
      (p) => text(asn(p.asn)),
      knownAsns.some((a) => (f.ripe.asns?.length ? !f.ripe.asns.includes(a) : a !== knownAsns[0])),
    ],
    ['网络用途', (p) => usage(p) ? accessBadge(usage(p)) : text(p.signals?.hosting === false ? '未标记机房' : ''), f.typeMixed],
    ...['proxy', 'public_proxy', 'vpn', 'tor'].map((k) => [
      signals[k],
      (p) => mark(p.signals?.[k]),
      (k === 'public_proxy' ? f.pub : f[k]).mixed,
    ]),
    ['滥用标记', (p) => mark(p.signals?.abuser), f.abuser.mixed],
    ['风险分', (p) => (p.score == null ? '—' : h(p.score) + ' / 100'), f.riskConflict],
  ];
  const count = columns.filter((c) => c[2]).length;
  only = only && count;
  const cols = only ? columns.filter((c) => c[2]) : columns;
  const toggle = count
    ? `<button class="toggle" data-act="ip:diff" aria-pressed="${!!only}"><span class="track"></span>只看分歧</button>`
    : '';
  const html = data
    .map((p, i) => {
      const cells = cols.map(
        ([, show, conflict]) => `<td class="${conflict ? 'compcol' : ''}">${show(p)}</td>`,
      );
      const fail = `<td colspan="${cols.length}"><div class="between">${state(p)} ${sourceAction(p, f)}</div></td>`;
      return `<tr><td>${sourceLabel(p, i)}</td>${p.state === 'ok' ? cells.join('') : fail}</tr>`;
    })
    .join('');
  const proxyMark = (p) =>
    p.signals?.public_proxy != null
      ? '公共代理 ' + mark(p.signals.public_proxy)
      : '代理 ' + mark(p.signals?.proxy);
  const mobile = data
    .map((p, i) =>
      p.state !== 'ok'
        ? `<div class="ipFailed">${sourceLabel(p, i)}${state(p)} ${sourceAction(p, f)}</div>`
        : `<details ${only || !i ? 'open' : ''}><summary>${sourceLabel(p, i)}<span class="ipMobileFlag">${proxyMark(p)}</span>${I('down', 14)}</summary>
      <div class="ipFacts">${cols.map(([key, show, conflict]) => `<div class="${conflict ? 'compcol' : ''}"><small>${key}</small><b>${show(p)}</b></div>`).join('')}</div></details>`,
    )
    .join('');
  return `<details class="card compare" ${drawer || only ? 'open' : ''}><summary class="compareBar"><h2>数据库交叉比对</h2>${count ? chip(count + ' 项分歧', 'warm') : ''}<small>${f.coverage} 项已返回</small>${I('down', 16)}</summary>
    <div class="paneltitle"><div class="ipFlex"><b>${h(f.risk.summary)}</b></div>
    <div class="ipFlex">${toggle}<button class="flat" data-act="ip:sources">${I('rules', 15)}数据项 ${f.coverage}</button></div></div>
    <div class="tableWrap"><table><thead><tr><th>数据源</th>${cols
      .map(([title, , diff]) => `<th class="${diff ? 'compcol' : ''}">${title}</th>`)
      .join('')}</tr></thead><tbody>${html}</tbody></table></div>
    <div class="ipMobile">${mobile}</div>
    <div class="datafoot"><span>— 表示缺少同口径数据。各库独立评分，0 分或未命中均不保证安全</span><button class="link" data-act="ip:sources">查看来源与明细 ${I('next', 14)}</button></div>
  </details>`;
}
function sourceDetails(r, f, drawer = false) {
  const echoes =
    [...(r.observation?.echoes || []), ...(r.observation?.after || [])]
      .map(
        (e, i) =>
          `<span>${r.observation.after ? (i < r.observation.echoes.length ? '检测前 · ' : '检测后 · ') : ''}${h(e.host)}　${h(e.ip) || '未返回'}</span>`,
      )
      .join('') || '';
  const rows = f.rows
    .map((p, i) => {
      const g = p.geo;
      const info = [
        p.primary_error && `主接口${stateNames[p.primary_error] || '连接失败'} · 新加坡备用${p.state === 'ok' ? '成功' : stateNames[p.state] || '失败'}`,
        places(g),
        p.elapsed_ms != null && !p.cached && p.state !== 'unconfigured' && '耗时 ' + p.elapsed_ms + ' ms',
        p.reports != null &&
          `30 天内 ${p.reports} 次举报 · ${p.reporters} 名举报者 · 置信分 ${p.confidence}/100`,
        p.last_report && '上次举报 ' + stamp(p.last_report),
        p.id === 'abuse' && p.state === 'unconfigured' && '未接入个人密钥，不推定为 0 次举报',
        p.retry_after && `额度冷却 ${p.retry_after} 秒`,
        p.score != null && '原库风险分 ' + p.score,
        p.id === 'radar' && p.state === 'ok' && `真人 ${p.human.toFixed(1)}% · Bot ${p.bot.toFixed(1)}%`,
        g?.timezone,
        g?.lat != null && g.lon != null ? `${g.lat}°, ${g.lon}°` : '',
        p.hostname,
        asn(p.asn),
        p.org,
        p.asns?.map(asn).join(' / '),
        p.prefix,
        p.registry,
        p.registered_code && '注册地 ' + country({ code: p.registered_code }),
        p.registered && '登记于 ' + p.registered,
        p.classification && '来源分类 ' + p.classification,
        p.as_type && 'AS 类型 ' + p.as_type,
        p.company_type && '机构类型 ' + p.company_type,
        p.usage,
        p.basic && '匿名基础数据',
        p.updated && '数据更新于 ' + stamp(p.updated),
      ]
        .filter(Boolean)
        .map(h)
        .join(' · ');
      const flags = Object.entries(p.signals || {})
        .map(([k, v]) => `<span>${signals[k]} ${mark(v)}</span>`)
        .join('');
      const status = p.state === 'ok' ? (p.cached ? '已复用' : '已返回') : state(p);
      return `<div class="sourceItem"><div class="between">${sourceLabel(p, i)}<small>${stamp(p.checked_at)}　${status} ${sourceAction(p, f)} ${['ipapi','proxycheck','radar','abuse'].includes(p.id) ? `<a class="link" href="#settings/sources/${p.id}">管理密钥</a>` : ''}</small></div>
      ${info ? `<p>${info}</p>` : ''}${flags ? `<div class="ipFlex">${flags}</div>` : ''}</div>`;
    })
    .join('');
  return `<details class="card ipSources" ${drawer ? 'open' : ''}><summary>来源与检测记录 <small>${f.coverage} 项已返回</small>${I('down', 16)}</summary>
    ${echoes ? `<div class="ipFlex">${echoes}</div>` : ''}${rows}
    <small>国家或地区与城市均需至少两家支持且过半，城市仅计入获选地区。登记地不参与投票。原生或广播仅表示登记国家与使用地是否一致，不能证明实际路由。地图仅示意国家或地区。网络用途来自明确分类或机房、移动标记，无法确认入户线路及速率。公共代理包括 PUB 和开放代理。人机比例为该 ASN 近 7 天的 HTTP 请求估算。</small>
  </details>`;
}
const credits = `<div class="credits">
  <span>SignalLoft uses IP2Location.io <a href="https://www.ip2location.io" target="_blank" rel="noopener noreferrer">IP geolocation</a> web service.</span>
  <span><a href="https://radar.cloudflare.com/" target="_blank" rel="noopener noreferrer">Cloudflare Radar</a> · <a href="https://creativecommons.org/licenses/by-nc/4.0/" target="_blank" rel="noopener noreferrer">CC BY-NC 4.0</a> · 比例四舍五入</span></div>`;

function pending(item) {
  if (item.phase)
    return `<div class="ipPending" role="status">${I('refresh', 16)}正在更新该来源…${item.report ? ' · 上次结果保留如下' : ''}</div>`;
  const message = item.error || item.retryError;
  if (message)
    return `<div class="ipNotice" role="alert">${h(message)}${item.report ? ' · 下方为上次结果' : ''}</div>`;
  if (item.historyError && !item.options)
    return `<div class="ipNotice" role="alert">${h(item.historyError)}</div>`;
  if (item.options)
    return `<div class="ipNotice"><b>回显地址不同，请选择要查询的出口${item.report ? ' · 下方为上次结果' : ''}</b>
    ${item.options.map((e, i) => `<button class="btn white" data-act="ip:choose:${i}">${h(e.host)} · ${h(e.ip)}</button>`).join('')}</div>`;
  if (item.facts && !item.facts.rows.some((p) => p.state === 'ok'))
    return `<div class="ipNotice" role="alert">数据源均未返回可用结果，请检查本机 ${mixedPort()} 和各来源状态</div>`;
  return '';
}

export function fullReport(item, drawer = false, node) {
  if (item.phase && item.phase !== 'retry') return loading(item, node);
  const r = item.report,
    f = item.restored ? { ...item.facts, archived: true } : item.facts;
  if (!r) return `<div class="card ipBlank">${pending(item)}</div>`;
  const s = assess(item);
  const hero = `${pending(item)}<div class="ipRail">${identity(r, f, item.restored)}${scoreBox(s, drawer)}</div>`;
  const attrs = () => networkInfo(r, f, node) + geography(f, drawer);
  const risk = () => riskInfo(f, s.q, drawer);
  const breakdown = () => purityDetail(s.q, drawer);
  if (drawer) {
    const tab = item.tab || 'attr';
    const panels = {
      attr: [
        'IP 属性',
        () => `<div class="ipAttributes">${attrs()}${risk()}${breakdown()}${traffic(f)}</div>`,
      ],
      score: ['评分依据', () => scoreDetails(s)],
      db: ['数据库比对', () => matrix(f, item.only, true)],
      services: ['服务检测', () => s.node ? serviceTable(item, s, !!node) : serviceSummary(s)],
      sources: ['来源明细', () => sourceDetails(r, f, true)],
    };
    return `${hero}
   <div class="drawerTabs"><div>${Object.entries(panels)
     .map(([k, [name]]) => `<button data-act="ip:tab:${k}" aria-pressed="${tab === k}">${name}</button>`)
     .join('')}</div>${jump(preference.mode, 'prefs', 'down')}</div>
   <div class="drawerContent">${panels[tab][1]()}</div>${credits}`;
  }
  const details = !item.section
    ? ''
    : item.section === 'score'
      ? `<h2>评分依据</h2>${scoreDetails(s)}`
      : serviceTable(item, s);
  return `${hero}
    <div class="ipColumns">
      <div class="ipAttributes card">${attrs()}${breakdown()}</div>
      <div class="ipAttributes card">${risk()}${traffic(f)}${serviceSummary(s)}</div>
    </div>
    <div class="ipFolds">
    ${item.section ? `<section class="card reportSection" id="ipSection">${jump('收起', 'section:close', 'close')}${details}</section>` : ''}
    ${matrix(f, item.only)}${sourceDetails(r, f)}</div>${credits}`;
}
