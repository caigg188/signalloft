import {
  vm,
  mixedPort,
  $,
  h,
  text,
  api,
  popup,
  toast,
  ms,
  sky,
  stamp,
  I,
  ico,
  point,
  chip,
  btn,
  iconlink,
  pairs,
  fill,
  pageTitle,
  last,
  modeName,
  nodeFor,
  shortNode,
  flag,
  resolve,
  readable,
} from './ui.js';
import { product } from './ip-panels.js';
import { mark, choice, box, subline, note, updateDialog } from './probe-ui.js';

const verdicts = {
  normal: ['正常', 'good', '收到了预期的入口响应。没有验证登录、聊天或播放功能。'],
  challenge: ['需验证', 'good', '站点返回了验证页。请在浏览器打开网站，确认能否正常使用。'],
  login: ['需登录', 'good', '网站要求登录。请在浏览器中确认账户状态。'],
  limited: ['限流', 'warm', '网站限制了请求频率，稍后再试。'],
  denied: ['拒绝访问', 'warm', '站点拒绝了这次请求。仅凭 403 无法确认地区限制。'],
  region: ['地区限制', 'warm', '入口页面提示地区不受支持。请核对当前出口和站点支持范围。'],
  redirect: ['跳转', 'warm', '站点要求跳转。检测在第一个响应处停止，未访问跳转地址。'],
  unexpected: ['待核实', 'warm', '响应不符合这个入口的预期，请在浏览器核对。'],
  server: ['服务异常', 'bad', '收到了服务端错误。可对比同一出口的其他网站。'],
  timeout: ['超时', 'bad', '超过单站 6 秒检测预算。可重测并对照同一出口的其他网站。'],
  get proxy() {
    return ['代理异常', 'bad', `连接本机 ${mixedPort()} 失败，请确认 Clash 已启动并监听该端口。`];
  },
  connect: ['隧道失败', 'bad', '本地代理未能建立 CONNECT 隧道，请检查分流和代理状态。'],
  tls: ['TLS 异常', 'bad', '无法完成 HTTPS 握手，请检查证书、系统时间和当前线路。'],
  transport: ['连接异常', 'bad', '响应中断或无法解析，请重测并对比其他网站。'],
  busy: ['繁忙', 'neutral', '已有检测占用本机资源，稍后可重测。'],
  unknown: ['未确认', 'neutral', '没有取得完整检测结果，请检查本机服务后重试。'],
  idle: ['未测', 'neutral', '尚未检测这个网站。'],
};
const stages = {
  proxy: '本机代理',
  connect: '代理隧道',
  tls: 'TLS 握手',
  headers: '等待响应头',
  body: '读取响应',
};
const sites = () => vm.siteDiagnostics?.sites || vm.net?.sites || [];
const groups = () => [...new Set(sites().map((t) => t.group))];
const members = (group) => sites().filter((t) => t.group === group);
const site = (key) => sites().find((t) => t.id === key);
const failures = () => sites().filter((t) => last(t.id) && !isUsable(last(t.id)));
const bucketNames = { good: '可用', warm: '受限', bad: '不通', neutral: '未确认' };
function isUsable(row) {
  return Boolean(row) && status(row)[1] === 'good';
}
const intervalNames = { 30: '每 30 分钟', 60: '每小时', 120: '每 2 小时', 360: '每 6 小时' };
const intervalName = (minutes) => intervalNames[minutes] || `每 ${minutes} 分钟`;

export function applyDiagnostics(snapshot) {
  if (!snapshot || !Array.isArray(snapshot.sites)) return;
  vm.siteDiagnostics = snapshot;
  const known = new Set(snapshot.sites.map((t) => t.id));
  for (const t of snapshot.sites) {
    const rows = snapshot.history?.[t.id];
    vm.diagnoses[t.id] = Array.isArray(rows) ? rows : [];
  }
  for (const key of Object.keys(vm.diagnoses)) {
    if (key !== 'web' && key !== 'dns' && !known.has(key)) delete vm.diagnoses[key];
  }
}

function spacingText(minutes, count) {
  if (!count) return '—';
  const seconds = (minutes * 60) / count;
  return seconds >= 90 ? `${Math.round(seconds / 60)} 分钟` : `${Math.round(seconds)} 秒`;
}

function ageText(value) {
  const when = Date.parse(value);
  if (!Number.isFinite(when)) return '';
  const elapsed = Math.max(0, Date.now() - when);
  const text =
    elapsed < 60000
      ? '刚刚'
      : elapsed < 3600000
        ? `${Math.max(1, Math.floor(elapsed / 60000))} 分钟前`
        : elapsed < 86400000
          ? `${Math.floor(elapsed / 3600000)} 小时前`
          : `${Math.floor(elapsed / 86400000)} 天前`;
  const settings = vm.siteDiagnostics?.settings;
  const stale = settings?.enabled && elapsed > 2 * settings.interval_minutes * 60000;
  return text + (stale ? ' · 待更新' : '');
}
const status = (row) =>
  verdicts[row?.state || (row?.available ? 'normal' : row ? 'transport' : 'idle')] || verdicts.unknown;
const action = (key, label, cls, extra) => choice('diag:' + key, label, cls, extra);
const repeat = (key, label) =>
  action(key, I('refresh', 15), 'retest', `aria-label="${h(label)}" title="${h(label)}"`);
const checkedTime = (value) =>
  value
    ? stamp(value) + '<span class="seconds">' + h(new Date(value).toTimeString().slice(5, 8)) + '</span>'
    : '—';
const baseChecks = ['web', 'dns'];
let errorsOnly = false,
  selection = new Set(),
  preset,
  previousRun,
  proxyUnavailable = false;

function ticks(key, size = 24, large = false) {
  const history = vm.diagnoses[key] || [];
  const bars = Array.from({ length: size }, (_, i) => {
    const row = history[history.length - size + i];
    if (!row) return '<i class="t-z"></i>';
    const [label, tone] = status(row);
    const color = { good: 's', warm: 'a', bad: 'r', neutral: 'z' }[tone];
    return `<i class="t-${color}" title="${stamp(row.checked_at)} · ${label}"></i>`;
  });
  return `<span class="siteTicks ${large ? 'bigger' : ''}${size > 12 ? ' dense' : ''}" aria-label="最近 ${size} 次检测">${bars.join('')}</span>`;
}

function pathLabel(list) {
  const paths = list.filter((t) => last(t.id)).map((t) => last(t.id).route?.chain);
  if (!paths.length) return '';
  if (paths.every((p) => !p)) return '路径未捕获';
  if (paths.some((p) => !p)) return '部分已捕获';
  const n = new Set(paths.map((p) => JSON.stringify(p))).size;
  if (n > 1) return n + ' 条路径';
  const name = paths[0].at(-1);
  if (name === 'DIRECT') return '直连';
  return nodeTag(name);
}
function nodeName(name) {
  const node = nodeFor(name);
  return node?.source ? `${node.source}-${shortNode(name)}` : shortNode(name);
}
function nodeTag(name) {
  const node = nodeFor(name);
  return (node ? flag(node.country) + '<span class="nodeDot" aria-hidden="true">·</span>' : '')
    + `<span class="nodeText" title="${h(name)}">${h(nodeName(name))}</span>`;
}
function routeLeaf(name) {
  if (!name) return '';
  return name === 'DIRECT' ? '<span class="directTag">直连</span>' : nodeTag(name);
}
function siteRow(t) {
  const r = last(t.id),
    run = vm.diagnosticRun,
    queued = run?.pending.has(t.id),
    retesting = vm.retesting.has(t.id),
    active = Boolean(run?.active.has(t.id) || retesting);
  const [label, tone] = status(r);
  const usable = isUsable(r);
  const chain = r?.route?.chain || [];
  const leaf = chain.at(-1);
  const routeTitle = chain.length
    ? `${chain.join(' → ')}${r?.route?.rule ? ' · ' + r.route.rule : ''}`
    : '本次实际分流未捕获';
  const pathLine = `<small class="sitePath" title="${h(routeTitle)}">${
    chain.length ? routeLeaf(leaf) : '<span class="pathText missing">路径未捕获</span>'
  }</small>`;
  const stateExtra = usable && r?.state && r.state !== 'normal'
    ? `<span class="extraState">${h(label)}</span>` : '';

  let right;
  if (active) {
    right = `<span class="timing loadingTiming"><span class="timingMain"><i class="siteSpin"></i>${retesting ? '重测中' : '检测中'}</span><small class="age">刚刚</small></span>`;
  } else if (queued || !r) {
    right = `<span class="st">${queued ? '排队中' : '未测'}</span>`;
  } else if (usable) {
    right = action(
      'retest:' + t.id,
      `<span class="timingMain">${ms(r.elapsed)}${I('good', 16)}<span class="retestGlyph">${I('refresh', 13)}</span></span><small class="age">${h(ageText(r.checked_at))}</small>`,
      'timing timingButton',
      `type="button" aria-label="重测 ${h(t.name)}" title="点击重测"`,
    );
  } else {
    right = action(
      'retest:' + t.id,
      `<span class="timingMain">${label}${I(r.state === 'timeout' ? 'clock' : tone === 'warm' ? 'shield' : 'info', 16)}<span class="retestGlyph">${I('refresh', 13)}</span></span><small class="age">${h(ageText(r.checked_at))}</small>`,
      `timing timingButton ${tone}-ink`,
      `type="button" aria-label="重测 ${h(t.name)}" title="点击重测"`,
    );
  }
  return `<div class="site-row${active ? ' rowLoading' : ''}" data-act="diag:detail:${h(t.id)}" role="button" tabindex="0" aria-label="${h(t.name)} · ${active ? (retesting ? '重测中' : '检测中') : queued ? '排队中' : label} · 查看详情">
    ${mark(t.id)}<b class="nameStack"><span class="siteNameLine">${h(t.name)}${stateExtra}</span>${pathLine}</b>${r ? ticks(t.id) : '<span></span>'}${right}
  </div>`;
}
function category(name, i) {
  const list = members(name),
    known = list.filter((t) => last(t.id)),
    count = known.filter((t) => isUsable(last(t.id))).length;
  const show = errorsOnly ? list.filter((t) => last(t.id) && !isUsable(last(t.id))) : list;
  if (!show.length) return '';
  const run = vm.diagnosticRun;
  const hint = run
    ? list.some((t) => run.active.has(t.id))
      ? '检测中'
      : list.some((t) => run.pending.has(t.id))
        ? '等待中'
        : ''
    : pathLabel(list);
  const stat = known.length
    ? `<small class="gstat" title="最近可用 / 已测">${count} / ${known.length}</small>`
    : '';
  return `<section class="card category"><div class="between"><h2>${h(name)}${stat}</h2><div class="row"><small>${hint}</small>${run ? '' : repeat('group:' + i, '检测' + name)}</div></div>
    <div class="site-list">${show.map(siteRow).join('')}</div></section>`;
}
function googleOutcome(check) {
  if (check.reference_only) return '仅供参考';
  if (check.execution_error) return '执行失败';
  return check.ok ? '通过' : '异常';
}
function otherTests() {
  const slice = (key, icon, color, title, summary) =>
    action(
      key,
      ico(icon, color) + subline(title, summary) + I('next', 16),
      'slice',
      vm.diagnosticRun ? 'disabled' : '',
    );
  const c = vm.status.check,
    web = last('web'),
    dns = last('dns');
  const services = c.services || [];
  const info = vm.status.checking
    ? '检测中…'
    : c.last_at
      ? `${googleOutcome(c)} · ${services.filter((s) => s.ok).length}/${services.length} · ${stamp(c.last_at)} · ${h(nodeName(c.node))}`
      : '尚未检测';
  const base = (r, detail) => (r?.available ? detail + ' · ' + ms(r.elapsed) : r ? '未取得结果' : '尚未检测');
  return `<section class="card other-tests">${slice('infra', 'globe', sky, 'Web 出口', base(web, h(web?.ip) + ' · ' + text(web?.country)))}${slice('infra', 'network', '#148a82', 'DNS 解析', base(dns, '递归出口 ' + text(dns?.servers?.[0])))}${slice('google', 'google', sky, 'Google 专项', info)}</section>`;
}
function summary() {
  const results = sites()
    .map((t) => last(t.id))
    .filter(Boolean);
  if (!results.length)
    return `<section class="stage"><div class="between"><div class="overview"><h2>网站连通性</h2><small>还没有检测记录</small></div>${action('all', '检测全部 ' + (sites().length + baseChecks.length) + ' 项' + I('next', 14), 'link')}</div></section>`;
  const failed = failures().length;
  const counts = [
    ['good', '可用', '#0fa687'],
    ['warm', '受限', '#df961e'],
    ['bad', '不通', '#dc5563'],
    ['neutral', '未确认', '#8190a9'],
  ]
    .map(([code, label, color]) => {
      const matching = results.filter((r) => status(r)[1] === code);
      if (!matching.length) return '';
      return `<span>${point(color)}<b>${matching.length}</b> ${label}</span>`;
    })
    .join('');
  return `<section class="summary between"><div class="overview"><h2>各站最近结果</h2><div class="counts">${counts}</div></div><div class="functions"><div class="seg">${action('show', '全部 ' + sites().length, errorsOnly ? '' : 'sel')}${action('issues', '待查 ' + failed, errorsOnly ? 'sel' : '', failed ? '' : 'disabled')}</div>${action('retry', I('refresh', 15) + '重测待查项', 'link', failed ? '' : 'disabled')}</div></section>`;
}

function patrolSettingsButton() {
  const settings = vm.siteDiagnostics?.settings;
  return `<button class="btn white patrolSet" data-act="diag:settings">${I('dial', 16)}巡检设置${
    settings ? `<span class="autoState ${settings.enabled ? 'on' : ''}">${settings.enabled ? '已开启' : '已暂停'}</span>` : ''
  }</button>`;
}

export function diagnostics() {
  const run = vm.diagnosticRun;
  const settings = vm.siteDiagnostics?.settings;
  const head = run
    ? action(
        'stop',
        I('close', 16) + (run.stopped ? '停止中…' : '停止检测'),
        'btn white',
        run.stopped ? 'disabled' : '',
      )
    : (previousRun ? `<span class="stamp">${previousRun}</span>` : '') +
      btn('分流核验', 'diag:routes', 'routes', 'white') +
      btn('选择范围', 'diag:scope', 'filter', 'white') +
      patrolSettingsButton() +
      btn('快速检测', 'diag:quick');
  const first = !sites().some((t) => last(t.id));
  const automatic = settings?.enabled
    ? `自动巡检 · ${intervalName(settings.interval_minutes)}${settings.next_at ? ` · 下次约 ${stamp(settings.next_at, true)}` : ''} · `
    : settings
      ? '自动巡检已暂停 · '
      : '';
  const message = run
    ? '停止后保留已完成的结果，未发出的请求将取消。'
    : first
      ? settings?.enabled
        ? '自动巡检已开启，第一轮会按板块依次测；也可以点「快速检测」。'
        : '快速检测覆盖 6 个代表网站、Web 出口和 DNS。'
      : `${automatic}色条显示最近 24 次检测，最右为最新一次；刷新后仍保留`;
  const alert = proxyUnavailable
    ? `<p class="bad-bg reason" role="alert">无法连接本机代理 ${mixedPort()}，已停止后续检测。请检查 Clash，网站保留上次结果。</p>`
    : '';
  const autoChip = settings
    ? chip(settings.enabled ? `自动巡检 · ${intervalName(settings.interval_minutes)}` : '自动巡检已暂停', settings.enabled ? 'good' : 'neutral')
    : '';
  return `<div class="diagPage">${pageTitle(head, chip(modeName(), 'neutral') + autoChip)}${alert}${summary()}<div class="categories">${groups().map(category).join('')}</div>
  <div class="explain between"><span>${I('info', 14)}${message}</span><span>仅检测网站入口，不验证登录、对话或播放</span></div>${otherTests()}</div>`;
}

// The selected node is a local comparison target only. Changing it never sends a request.
const routing = { result: null, ref: '', diff: false, busy: false, error: '' };

function routePanel() {
  const nodes = vm.nodes.filter((n) => n.loaded);
  if (routing.result?.version !== vm.net.profile_version) routing.result = null;
  const selected =
    nodes.find((n) => n.node_ref === routing.ref) ||
    nodes.filter((n) => n.match).sort((a, b) => Date.parse(b.at) - Date.parse(a.at))[0] ||
    nodes.find((n) => n.role) ||
    nodes[0];
  routing.ref = selected?.node_ref || '';
  const choices = nodes
    .map(
      (n) =>
        `<option value="${n.node_ref}" ${n === selected ? 'selected' : ''}>${h(n.source)} · ${h(n.display)}</option>`,
    )
    .join('');
  const rows = (routing.result?.routes || []).map((r) => {
    const lastHop = r.route?.chain.at(-1);
    const same = lastHop && selected ? lastHop === selected.name : null;
    return { ...r, lastHop, same };
  });
  const same = rows.filter((r) => r.same).length;
  const diff = rows.filter((r) => r.same === false).length;
  const unknown = rows.filter((r) => !r.lastHop).length;
  const filtered = routing.diff && selected ? rows.filter((r) => r.same === false) : rows;
  const table = filtered
    .map(({ id, host, route, lastHop, same }) => {
      const status = !lastHop ? '未捕获' : same == null ? '已捕获' : same ? '一致' : '不同';
      return `<details><summary>${product(id, 18)}
      <span class="routeNode">${lastHop ? nodeTag(lastHop) : '—'}</span>
      <span class="${same == null ? 'dim' : same ? 'routeMatch' : 'routeDiff'}">${status}</span>${I('down', 14)}</summary>
      <p>${h(host)}　${h(route?.rule)}</p><p>${h(route?.chain.join(' → ') || '未捕获本次连接，无法确认路径')}</p></details>`;
    })
    .join('');
  const counts = selected ? `${same} 项一致 · ${diff} 项不同` : `${rows.length - unknown} 项已捕获`;
  popup(
    '分流核验',
    `<div class="routeTools"><label>对照节点
    <select id="routeTarget" ${nodes.length ? '' : 'disabled'}>${choices || '<option>无已载入节点</option>'}</select></label>
    ${routing.busy ? '<button class="btn white" disabled>正在核验…</button>' : btn(rows.length ? '重新核验' : '开始核验', 'diag:route-check', 'routes')}</div>
    <p class="routeHint">通过本机 ${mixedPort()} 核对日常分流，不切换节点。路径不同可能符合规则，不影响 IP 评分。</p>
    ${routing.error ? `<p role="alert">${h(routing.error)}</p>` : ''}
    <div role="status">${routing.busy ? '正在核对 18 项服务的实际连接路径…' : ''}</div>
    ${
      rows.length
        ? `<div class="between routeStats"><span>${stamp(routing.result.checked_at)}　${counts} · ${unknown} 项未捕获</span>
    ${selected ? `<button class="link" data-act="diag:route-diff" aria-pressed="${routing.diff}">${routing.diff ? '显示全部' : '只看差异'}</button>` : ''}</div>
    <div class="routePaths">${table || '<p>没有已确认的路径差异</p>'}</div>`
        : ''
    }`,
    'centered routeCheck',
    '18 项服务 · 仅检查握手路径',
  );
  $('#routeTarget').onchange = (event) => {
    routing.ref = event.target.value;
    routing.diff = false;
    routePanel();
    $('#routeTarget').focus();
  };
}

async function sampleRoutes() {
  if (routing.busy) return;
  const version = vm.net.profile_version;
  Object.assign(routing, { busy: true, diff: false, error: '' });
  routePanel();
  try {
    const data = await api('diagnose', { kind: 'routes' }, 40000);
    routing.result = { ...data, version };
  } catch (error) {
    routing.error = error.message;
  } finally {
    routing.busy = false;
    if ($('#dialog[open] #routeTarget')) routePanel();
  }
}

function detail(t) {
  const r = last(t.id);
  const [label, tone, why] = status(r);
  const path = r?.route?.chain || [];
  const bucket = bucketNames[tone] || '未确认';
  const statusCode = r?.status ? 'HTTP ' + r.status + ' · ' : '';
  const retry = r?.retry_after
    ? Math.max(0, Math.ceil(r.retry_after - (Date.now() - Date.parse(r.checked_at)) / 1000))
    : 0;
  const stage = r && !isUsable(r) && r.stage && (!r.status || r.state === 'timeout') ? stages[r.stage] : '';
  const trigger = r?.trigger === 'auto' ? '自动巡检' : r?.trigger === 'manual' ? '手动检测' : '';
  let chain = '<span class="v3noPath">未捕获到实际分流</span>';
  if (path.length) {
    chain = '<span class="step">本机 Clash</span>' + path.map((name, index) => {
      const leaf = index === path.length - 1 && name !== 'DIRECT';
      const inside = leaf ? nodeTag(name) : h(name === 'DIRECT' ? '直连' : name);
      return `<span class="arrow">${I('next', 12)}</span><span class="step${leaf ? ' node' : ''}">${inside}</span>`;
    }).join('');
  }
  const recent = (vm.diagnoses[t.id] || []).slice(-4).reverse();
  const recentRows = recent.map((row) => {
    const [rowLabel, rowTone] = status(row);
    const rowClass = { good: 'v3ok', warm: 'v3warn', bad: 'v3bad', neutral: 'muted' }[rowTone] || 'muted';
    const lastNode = row.route?.chain?.at(-1);
    const route = lastNode
      ? (lastNode === 'DIRECT' ? '<span class="muted">直连</span>' : h(nodeName(lastNode)))
      : '<span class="muted">未捕获</span>';
    const rowTrigger = row.trigger === 'auto' ? '自动巡检' : row.trigger === 'manual' ? '手动检测' : '';
    return `<div class="v3row"><span>${checkedTime(row.checked_at)}</span><span class="${rowClass}">${h(bucketNames[rowTone])} · ${h(rowLabel)}</span><span>${Number.isFinite(row.elapsed) ? h(row.elapsed) + ' ms' : '—'}</span><span class="muted">${rowTrigger ? h(rowTrigger) + ' · ' : ''}${route}</span></div>`;
  }).join('');
  const dialog = $('#dialog');
  dialog.className = 'probeUI centered v3detail';
  dialog.innerHTML = `<div class="v3detailWrap">
    <div class="v3detHead">
      <div class="v3detTitle">${mark(t.id, 40)}<div><h2 id="dialogTitle">${h(t.name)}</h2><p>${h(t.host)} · ${h(t.group)}</p></div></div>
      ${iconlink('close', '关闭', 'close')}
    </div>
    <div class="v3detTop">
      <div class="v3detState">
        <div class="v3stateLine">${r ? chip(`${bucket} · ${label}`, tone) : chip('未测', 'neutral')}${trigger ? chip(trigger, 'neutral') : ''}</div>
        <div class="v3ms">${Number.isFinite(r?.elapsed) ? `${h(r.elapsed)}<small> ms</small>` : '—'}</div>
        <div class="v3time">${checkedTime(r?.checked_at)}${r?.checked_at ? ` <span>· ${h(ageText(r.checked_at))}</span>` : ''}</div>
        <p class="detailWhy">${r ? statusCode + h(why) + (stage ? ' · ' + h(stage) : '') + (retry ? ` · 建议等待 ${retry} 秒` : '') : h(why)}</p>
      </div>
      <div class="v3detPath">
        <div class="between"><h3>实际分流</h3><span class="v3ruleLabel">${r?.route?.rule ? `命中规则：${h(r.route.rule)}` : '规则未捕获'}</span></div>
        <div class="v3chain">${chain}</div>
      </div>
    </div>
    <div class="v3hist"><div class="v3histHead"><h3>最近 24 次</h3><small>早 → 晚 · 最近 7 天</small></div>${ticks(t.id, 24, true)}</div>
    <div class="v3histHead"><h3>最近记录</h3><small>最新 4 条</small></div>
    ${recent.length ? `<div class="v3table"><div class="v3row head"><span>时间</span><span>结果</span><span>延时</span><span>检测方式 / 实际分流</span></div>${recentRows}</div>` : '<p class="v3empty">还没有检测记录。</p>'}
    <div class="v3detFoot">
      <span>最近结果保存在本机；点延时可以原地重测。</span>
      <div><button type="button" class="btn white" data-act="close">关闭</button>${btn(r ? '重测 ' + h(t.name) : '检测 ' + h(t.name), 'diag:one:' + t.id, 'refresh', 'soft')}</div>
    </div>
  </div>`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
function infra() {
  const web = last('web'),
    dns = last('dns');
  function card(key, name, icon, color, value, caption, fields) {
    const row = last(key);
    const query =
      key === 'web' && web?.ip && !web.ip.includes(':')
        ? choice('webQuery', 'IP 质量 ' + I('next', 14), 'link')
        : '';
    return `<section class="netitem"><div class="between"><h3>${ico(icon, color)}${name}</h3>${repeat('one:' + key, '检测' + name)}</div>
      <strong>${row?.available ? h(value) : row ? '未取得结果' : '尚未检测'}</strong><small>${caption}</small>
      ${pairs([...fields, ['最近响应', row ? stamp(row.checked_at) + ' · ' + ms(row.elapsed) : '—']])}
      <div class="between"><small>近期连通性</small>${query}</div>${ticks(key, 36, true)}</section>`;
  }
  popup(
    'Web 与 DNS',
    `<div class="infraGrid">
    ${card('web', 'Web 出口', 'globe', sky, web?.ip, '此站点的出口地址', [
      ['检测路径', `${mixedPort()} → Cloudflare`],
      ['所在地区', text(web?.country)],
    ])}
    ${card('dns', 'DNS 解析', 'network', '#0c987f', dns?.servers?.join('、'), '递归解析器的公网地址', [
      ['查询域名', 'whoami.akamai.net'],
      ['订阅模式', text(vm.net.dns.mode)],
      ['配置上游', text(vm.net.dns.servers.join(' / '))],
    ])}</div>
    ${note('Web 出口只代表 Cloudflare 本次请求。递归出口可能因缓存或上游策略而变化。')}
    <div class="btnrow">${choice('close', '返回', 'btn white')}${btn('检测两项', 'diag:both', 'refresh')}</div>`,
    'centered infraDialog',
    '仅保留本页记录，最多 36 次',
  );
}

const svcNames = {
  'google.com': 'Google 首页',
  'google-204': 'Google 204',
  'gstatic-204': 'Gstatic 204',
  'google-search': 'Google 搜索',
  accounts: 'Google 账号',
  myaccount: '账号管理',
  gmail: 'Gmail',
  drive: 'Google Drive',
  youtube: 'YouTube',
  gemini: 'Gemini',
  aistudio: 'AI Studio',
  play: 'Google Play',
  maps: 'Google Maps',
};
function google() {
  const c = vm.status.check,
    group = vm.status.google?.group || vm.status.ai.group,
    list = c.services || [],
    geo = c.geo || [];
  const max = Math.max(1, ...list.map((s) => s.elapsed || 0));
  const method = {
    'clash-api': '组内选择',
    preferred: '回退至偏好节点',
    'first-us': '回退至美国节点',
    'first-node': '回退至首节点',
  }[c.method];
  const history = vm.status.history
    .map(
      (r, i) =>
        `<div title="${h(r.issues?.join('、'))}"><span>${stamp(r.ts)}</span><span>${r.node ? nodeTag(r.node) : '—'}</span>${r.ip ? choice('history-' + i, h(r.ip), 'link') : '—'}<span class="${r.ok || r.reference_only ? '' : 'failed'}">${r.services.filter((s) => s.ok).length}/${r.services.length} ${googleOutcome(r)}</span></div>`,
    )
    .join('');
  const src = geo.map((g) => [h(g.source), text([g.country, g.city].filter(Boolean).join(' · '))]);
  const reasons = [...(c.issues || []), ...(c.geo_errors || [])]
    .map((e) => `<p class="failed">${h(e)}</p>`)
    .join('');
  popup(
    'Google 专项',
    `<section class="gout"><div class="between"><h3>${c.node ? nodeTag(c.node) : '—'}</h3>${choice('query', '查询 IP 质量 ' + I('next', 14), 'link')}</div>
 <div class="between"><strong>${text(c.ip)}</strong>${!c.last_at ? '尚未检测' : chip(googleOutcome(c), c.ok && !c.reference_only ? 'good' : 'warm')}</div>
 <small>上次检测　${stamp(c.last_at)} ${method ? ' · ' + method : ''}${c.retried ? ' · 已重试' : ''}</small>
 <div class="googleSelection"><small>当前选择</small>${I('google', 15)} ${h(readable(group))} ${I('next', 12)} ${nodeTag(resolve(group).target)}</div>
 ${src.length ? `<details><summary>地理来源 · ${src.length}</summary>${pairs(src)}</details>` : ''}</section>${reasons}
 <div class="between listTitle"><h3>服务响应时间</h3>${list.length ? chip(list.filter((s) => s.ok).length + ' / ' + list.length + ' 通过', list.every((s) => s.ok) ? 'good' : 'warm') : ''}</div>
 <div class="gladder">${list.map((s) => `<div><span class="googleService">${mark(s.name, 16, 'monitor')}${h(svcNames[s.name] || s.name)}</span>${fill((100 * (s.elapsed || 0)) / max, s.ok ? sky : '#d84456')}${ms(s.elapsed)}<small class="${s.ok ? '' : 'failed'}">${I(s.ok ? 'check' : 'close', 13)} ${h(s.status) || '—'}</small></div>`).join('') || '<small>暂无检测记录</small>'}</div>
 <details class="glog" open><summary>检测记录 <small>最近 36 次</small></summary>${history || '<small>暂无记录</small>'}</details>
 <div class="btnrow"><small>沿用原有 Telegram 通知设置</small>${vm.status.checking ? '<button disabled class="btn">检测中…</button>' : btn('运行专项', 'diag:check')}</div>`,
    'centered googleDialog',
    `${vm.status.config.monitor_schedule?'每天 '+vm.status.config.monitor_schedule:'自动检测未启用'} · 临时内核单节点检测`,
  );
}

function selectPreset(key) {
  preset = key;
  selection = new Set(
    key === 'none'
      ? []
      : key === 'issues'
        ? failures().map((t) => t.id)
        : [
            ...sites()
              .filter((t) => key === 'all' || t.quick)
              .map((t) => t.id),
            ...baseChecks,
          ],
  );
}
function picker() {
  const toggle = (key, label, selected, part = false, css = '') =>
    action(
      key,
      box(selected, part) + label,
      'opt ' + css + (selected ? ' chosen' : ''),
      `role="checkbox" aria-checked="${part ? 'mixed' : selected}"`,
    );
  const cats = groups()
    .map((name, i) => {
      const list = members(name),
        len = list.filter((t) => selection.has(t.id)).length;
      return `<section class="catselect"><div class="between">${toggle('category:' + i, h(name), len === list.length, !!len && len < list.length, 'otype')}<small>${len} / ${list.length}</small></div>
     <div class="checks">${list.map((t) => toggle('toggle:' + t.id, mark(t.id, 17) + h(t.name), selection.has(t.id), false, 'sitecheck')).join('')}</div></section>`;
    })
    .join('');
  const options = [
    ['all', '全部选择'],
    ['quick', '快速检测'],
    ['issues', '仅待查'],
    ['none', '全部清除'],
  ]
    .map(([k, name]) =>
      action(
        'preset:' + k,
        name,
        preset === k ? 'selected' : '',
        k === 'issues' && !failures().length ? 'disabled' : '',
      ),
    )
    .join('');
  const m = baseChecks.filter((k) => selection.has(k)).length;
  popup(
    '选择检测范围',
    `<div class="rangeacts">${options}</div><div class="pickcats">${cats}</div>
  <div class="extra"><h3>附加检查</h3><div>${toggle('toggle:web', 'Web 出口', selection.has('web'))}${toggle('toggle:dns', 'DNS 解析', selection.has('dns'))}</div></div>
  ${note('Google 专项单独运行。网站检测仅在本页留存，不发送通知。')}
  <div class="btnrow">${subline('已选 ' + (selection.size - m) + ' 个网站' + (m ? ' + ' + m + ' 项检查' : ''), '最多同时检测 4 项')}${action('start', I('pulse', 17) + '开始检测', 'btn primary', selection.size ? '' : 'disabled')}</div>`,
    'centered rangeDialog',
    `经本机 Clash ${mixedPort()}，按当前模式访问所选网站`,
  );
}

async function runChecks(keys, render) {
  if (vm.diagnosticRun || vm.retesting.size || vm.batch || vm.latencyPending.size || !keys.length)
    return toast('已有检测运行或未选择目标');
  $('#dialog').close();
  errorsOnly = false;
  if (keys.some(site)) proxyUnavailable = false;
  const run = {
    pending: new Set(keys),
    active: new Set(),
    total: keys.length,
    done: 0,
    stopped: false,
    skipped: 0,
  };
  vm.diagnosticRun = run;
  const update = () => {
    if (vm.view === 'diagnostics') render();
  };
  async function worker() {
    while (!run.stopped && run.pending.size) {
      const key = run.pending.values().next().value;
      run.pending.delete(key);
      run.active.add(key);
      let result;
      try {
        result = await api('diagnose', { kind: key });
      } catch (error) {
        result = {
          ok: false,
          available: false,
          state: error.status === 409 ? 'busy' : 'unknown',
          checked_at: new Date().toISOString(),
        };
      }
      run.active.delete(key);
      if (result.state === 'proxy') {
        proxyUnavailable = true;
        run.localError = true;
        run.stopped = true;
        run.skipped++;
      } else if (result.skipped) run.skipped++;
      else {
        const history = (vm.diagnoses[key] ??= []);
        history.push(result);
        if (history.length > 24) history.shift();
      }
      run.done++;
      update();
    }
  }
  try {
    const workers = Array.from({ length: Math.min(4, keys.length) }, worker);
    update();
    await Promise.all(workers);
  } finally {
    vm.diagnosticRun = null;
    previousRun = `${run.localError ? `${mixedPort()} 不可用` : run.stopped ? '已停止' : '本轮'} · ${run.done - run.skipped}/${run.total} 项${run.skipped && !run.localError ? ' · ' + run.skipped + ' 项限流跳过' : ''} · ${stamp(Date.now(), true)}`;
    update();
  }
  if (vm.view === 'diagnostics' && !$('#dialog').open && !run.stopped) {
    if (keys.every((k) => baseChecks.includes(k))) return infra();
    if (keys.length === 1 && !run.skipped) return detail(site(keys[0]));
  }
  toast(run.localError ? `无法连接本机 ${mixedPort()}，已停止后续检测` : previousRun);
}

const patrolDraft = { busy: false, error: '', pending: '', name: '', url: '', auto: true };

function patrolSettings() {
  const snap = vm.siteDiagnostics;
  if (!snap) {
    popup('巡检设置', '<p class="patrolError" role="alert">巡检状态还没有读取，请关闭后刷新页面。</p>', 'centered patrolDialog', '自动巡检');
    return;
  }
  const s = snap.settings;
  const custom = snap.sites.filter((t) => t.custom);
  const active = snap.sites.filter((t) => t.auto !== false).length;
  const options = s.interval_options || [30, 60, 120, 360];
  const busy = patrolDraft.busy ? 'disabled' : '';
  const full = custom.length >= 30;
  const frequency = options
    .map((m) =>
      action(
        'auto-interval:' + m,
        intervalName(m),
        m === s.interval_minutes ? 'sel' : '',
        `aria-pressed="${m === s.interval_minutes}" ${busy}`,
      ),
    )
    .join('');
  const rows = custom
    .map((t) => {
      const confirming = patrolDraft.pending === t.id;
      return `<div class="patrolSite">
        <span class="mark serviceMark patrolMark" style="--mark-size:28px">${I('globe', 16)}</span>
        <span class="patrolSiteText"><b>${h(t.name)}</b><small>${h(t.host)}${t.path && t.path !== '/' ? h(t.path) : ''}</small></span>
        <small class="patrolMode ${t.auto ? '' : 'off'}">${t.auto ? '自动检测' : '仅手动'}</small>
        <button type="button" class="patrolSwitch tiny" role="switch" aria-checked="${t.auto}" aria-label="自动检测 ${h(t.name)}" data-act="diag:site-auto:${h(t.id)}:${t.auto ? 0 : 1}" ${busy}><i></i></button>
        ${
          confirming
            ? `<button type="button" class="patrolDanger" data-act="diag:site-remove-confirm:${h(t.id)}" ${busy}>确认移除</button><button type="button" class="link" data-act="diag:site-remove-cancel">取消</button>`
            : `<button type="button" class="link patrolRemove" data-act="diag:site-remove:${h(t.id)}">移除</button>`
        }
      </div>`;
    })
    .join('');
  const next = s.enabled && s.next_at ? `下次约 ${stamp(s.next_at, true)} · ` : '';
  popup(
    '巡检设置',
    `<div class="patrolBlocks">
      <section class="patrolBlock">
        <div class="between patrolLead">
          <div class="patrolLeadText">
            <div class="patrolTitle"><h3>自动巡检</h3>${chip(s.enabled ? '已开启' : '已暂停', s.enabled ? 'good' : 'neutral')}</div>
            <p>${s.enabled ? `${intervalName(s.interval_minutes)}一轮，按六个板块轮流，同一时间只测一个网站，并自动错开时间。` : '已暂停，后台不再主动访问这些网站；已有记录会保留。'}</p>
          </div>
          <button type="button" class="patrolSwitch" role="switch" aria-checked="${s.enabled}" aria-label="自动巡检" data-act="diag:auto-toggle" ${busy}><i></i></button>
        </div>
        <div class="patrolFreq">
          <span class="patrolLabel">检查频率</span>
          <div class="seg">${frequency}</div>
          <small>${s.enabled ? `${next}约每 ${spacingText(s.interval_minutes, active)}测一项` : '重新开启后，从当前时间开始排'}</small>
        </div>
      </section>
      ${patrolDraft.error ? `<p class="patrolError" role="alert">${h(patrolDraft.error)}</p>` : ''}
      <section class="patrolBlock">
        <div class="between patrolBlockTitle">
          <div><h3>自选网站 <small>${custom.length} / 30</small></h3><p>也走 Clash 当前的模式和规则，不单独指定线路。</p></div>
          <small>默认加入自动巡检</small>
        </div>
        <div class="patrolSites">${rows || '<p class="patrolEmpty">还没有自选网站，填在下面就能加。</p>'}</div>
        <div class="patrolAdd">
          <div class="patrolFields">
            <label class="patrolField"><span>显示名</span><input id="patrolSiteName" maxlength="40" value="${h(patrolDraft.name)}" placeholder="例如 Notion" autocomplete="off" spellcheck="false"></label>
            <label class="patrolField"><span>网站地址</span><input id="patrolSiteUrl" maxlength="500" value="${h(patrolDraft.url)}" placeholder="https://notion.so/" autocomplete="off" spellcheck="false"></label>
          </div>
          <div class="patrolAddFoot">
            <button type="button" class="patrolSwitch tiny" role="switch" aria-checked="${patrolDraft.auto}" aria-label="添加后自动检测" data-act="diag:site-add-auto"><i></i></button>
            <span>添加后自动检测</span>
            <button type="button" class="btn soft patrolAddBtn" data-act="diag:site-add" ${patrolDraft.busy || full ? 'disabled' : ''}>${I('plus', 15)}添加</button>
          </div>
        </div>
        ${note('只接受公开域名的 HTTPS 地址（443），不要带账号、参数或 #；最多 30 个，不跟随跳转、不读取完整正文。')}
      </section>
    </div>
    <div class="btnrow"><small>${I('info', 14)}修改后立即生效</small>${choice('close', '完成', 'btn white')}</div>`,
    'centered patrolDialog',
    '自动巡检默认开启 · 修改后立即生效',
  );
}

async function patrolApply(body, render, message, after) {
  if (patrolDraft.busy) return false;
  patrolDraft.busy = true;
  patrolDraft.error = '';
  updateDialog(patrolSettings);
  try {
    const data = await api('site-diagnostics', body);
    applyDiagnostics(data);
    if (after) after();
    toast(message);
    render();
    return true;
  } catch (error) {
    patrolDraft.error = error.message;
    return false;
  } finally {
    patrolDraft.busy = false;
    if ($('#dialog').open && $('#dialog').classList.contains('patrolDialog')) updateDialog(patrolSettings);
  }
}

globalThis.document?.addEventListener('input', (event) => {
  if (event.target.id === 'patrolSiteName') patrolDraft.name = event.target.value;
  else if (event.target.id === 'patrolSiteUrl') patrolDraft.url = event.target.value;
});

async function retestSite(id, render) {
  const target = site(id);
  if (!target || vm.retesting.has(id)) return;
  if (vm.diagnosticRun) return toast('检测进行中');
  vm.retesting.add(id);
  proxyUnavailable = false;
  render();
  try {
    let result;
    try {
      result = await api('diagnose', { kind: id });
    } catch (error) {
      result = {
        ok: false,
        available: false,
        state: error.status === 409 ? 'busy' : 'unknown',
        checked_at: new Date().toISOString(),
      };
    }
    if (result.state === 'proxy') {
      proxyUnavailable = true;
      toast(`无法连接本机 ${mixedPort()}，请检查 Clash`);
    } else if (result.skipped) {
      toast(result.retry_after ? `${target.name} 正在限流冷却，约 ${result.retry_after} 秒后再试` : `${target.name} 正在等待，稍后再试`);
    } else {
      const history = (vm.diagnoses[id] ??= []);
      history.push(result);
      if (history.length > 24) history.shift();
      toast(`${target.name}：${status(result)[0]}`);
    }
  } finally {
    vm.retesting.delete(id);
    if (vm.view === 'diagnostics') render();
  }
}

export async function diagnosticAction(command, render, refresh) {
  const [, key, id, flag] = command.split(':');
  if (key === 'stop' && vm.diagnosticRun) {
    vm.diagnosticRun.stopped = true;
    render();
    return;
  }
  if (vm.diagnosticRun) return toast('检测进行中');

  if (key === 'settings') {
    if (!vm.siteDiagnostics) return toast('巡检状态尚未读取，请刷新页面');
    Object.assign(patrolDraft, { busy: false, error: '', pending: '', name: '', url: '', auto: true });
    return patrolSettings();
  }
  if (key.startsWith('auto-') || key.startsWith('site-')) {
    if (!vm.siteDiagnostics) return toast('巡检状态尚未读取，请刷新页面');
    const settings = vm.siteDiagnostics.settings;
    if (key === 'auto-toggle') {
      return patrolApply(
        { action: 'settings', enabled: !settings.enabled, interval_minutes: settings.interval_minutes },
        render,
        settings.enabled ? '自动巡检已暂停' : '自动巡检已开启',
      );
    }
    if (key === 'auto-interval') {
      const minutes = Number(id);
      if (minutes === settings.interval_minutes) return;
      if (!(settings.interval_options || []).includes(minutes)) return toast('请选择有效的巡检频率');
      return patrolApply(
        { action: 'settings', enabled: settings.enabled, interval_minutes: minutes },
        render,
        `已改为${intervalName(minutes)}一轮`,
      );
    }
    if (key === 'site-add-auto') {
      patrolDraft.auto = !patrolDraft.auto;
      return updateDialog(patrolSettings);
    }
    if (key === 'site-add') {
      if (!patrolDraft.url.trim()) {
        patrolDraft.error = '请填写网站地址';
        return updateDialog(patrolSettings);
      }
      return patrolApply(
        { action: 'add', name: patrolDraft.name.trim(), url: patrolDraft.url.trim(), auto: patrolDraft.auto },
        render,
        '已添加网站',
        () => Object.assign(patrolDraft, { name: '', url: '', auto: true }),
      );
    }
    if (key === 'site-auto') {
      return patrolApply(
        { action: 'set_auto', id, auto: flag === '1' },
        render,
        flag === '1' ? '已加入自动巡检' : '已改为仅手动检测',
      );
    }
    if (key === 'site-remove') {
      patrolDraft.pending = id;
      patrolDraft.error = '';
      return updateDialog(patrolSettings);
    }
    if (key === 'site-remove-cancel') {
      patrolDraft.pending = '';
      return updateDialog(patrolSettings);
    }
    if (key === 'site-remove-confirm') {
      return patrolApply(
        { action: 'remove', id },
        render,
        '已移除网站',
        () => {
          patrolDraft.pending = '';
        },
      );
    }
    return;
  }

  switch (key) {
    case 'routes':
      return routePanel();
    case 'route-check':
      return sampleRoutes();
    case 'route-diff':
      routing.diff = !routing.diff;
      return updateDialog(routePanel);
    case 'scope':
      selectPreset('quick');
      return picker();
    case 'quick':
    case 'all':
    case 'retry':
      selectPreset(key === 'retry' ? 'issues' : key);
      return runChecks([...selection], render);
    case 'start':
      return runChecks([...selection], render);
    case 'one':
      return runChecks([id], render);
    case 'retest':
      return retestSite(id, render);
    case 'both':
      return runChecks(baseChecks, render);
    case 'group':
      return runChecks(
        members(groups()[+id]).map((t) => t.id),
        render,
      );
    case 'preset':
      selectPreset(id);
      return updateDialog(picker);
    case 'toggle':
      preset = null;
      selection.has(id) ? selection.delete(id) : selection.add(id);
      return updateDialog(picker);
    case 'category': {
      preset = null;
      const group = members(groups()[+id]);
      const remove = group.every((t) => selection.has(t.id));
      group.forEach((t) => (remove ? selection.delete(t.id) : selection.add(t.id)));
      return updateDialog(picker);
    }
    case 'show':
    case 'issues':
      errorsOnly = key === 'issues';
      return render();
    case 'detail':
      return detail(site(id));
    case 'infra':
      return infra();
    case 'google':
      return google();
    case 'check':
      $('#dialog').close();
      await api('check', {});
      return refresh(true);
  }
}

export { status as siteStatus, nodeName as nodePathName };
