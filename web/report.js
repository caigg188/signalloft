import { mixedPort, vm, $, h, api, toast, popup, project, stamp, I, ico, flag, iconlink, btn, pageTitle } from './ui.js';
import { controls } from './ip-panels.js';
import { products, preference, required, scenarios } from './ip-score.js';
import { applyArchive, applyBasics, readArchive, evidenceFor, expireReports } from './ip-history.js';
import { filteredHistory, recentFilter, recentPanel, updateRecent } from './ip-recent.js';
import { facts } from './ip-facts.js';
import { rememberReports, restoreReports } from './ip-session.js';
import { progress, tick } from './ip-loading.js';
import { fullReport } from './ip-view.js';
import { preferences } from './preferences.js';

const selector = { mode: 'node', ref: '', value: '', history: '' };
const modes = { node: '指定节点', manual: '输入 IP', web: 'Web 出口' };
const drawer = () => $('#ipDrawer');
const selected = () => (selector.mode === 'node' ? selector.ref : selector.mode);
const node = (ref) => vm.nodes.find((n) => n.node_ref === ref);
const current = () => (drawer().open ? drawer().dataset.ref : vm.view === 'nodes' ? vm.ipFocus : selected());
const title = (n) => [n.source, n.display].filter(Boolean).join(' · ');
const privacy =
  'IPQuery、RIPEstat、IP2Location.io、ipapi.is、proxycheck.io、IPfastcheck、IPLocate、已配置时的 AbuseIPDB 和 Layer3 Intel（仅 IPv4）接收待查 IP，Cloudflare Radar 只接收 ASN。';
const pathNote = '通过 ipify 和 IP.SB 观测 IPv4 出口，两站结果不同时由你选择。';

export function openQuery(data = vm.status.check) {
  selector.mode = 'manual';
  selector.value = data.ip || '';
  selector.history = data.ip
    ? `${data.reference_only ? '仅供参考' : '历史出口'} · ${data.node || data.name || 'Web'} · ${stamp(data.last_at || data.ts || data.checked_at)}，当前出口可能已变化`
    : '';
  vm.ipRecords.delete('manual');
  $('#dialog').close();
  location.hash = 'report';
}

function options(q = '') {
  return (
    vm.nodes
      .filter((n) => [n.name, n.display, n.region, n.country].join(' ').toLowerCase().includes(q.toLowerCase().trim()))
      .map(
        (n) => `<button type="button" data-act="ip:pick:${n.node_ref}" ${n.loaded ? '' : 'disabled'}
      aria-pressed="${n.node_ref === selector.ref}">${flag(n.country)}${h(title(n))}${n.loaded ? '' : ' · 未载入'}</button>`,
      )
      .join('') || '<small>没有匹配的节点</small>'
  );
}
function form() {
  const mode = selector.mode,
    n = node(selector.ref);
  const field =
    mode === 'node'
      ? `<details id="ipPicker">
    <summary class="qfield">${n ? flag(n.country) : I('nodes')}<span>${n ? h(title(n)) : '请选择已载入节点'}</span>${I('down', 15)}</summary>
    <div class="ipMenu"><input type="search" id="ipSearch" placeholder="搜索节点或来源" aria-label="搜索节点或来源" autocomplete="off">
      <div id="ipOptions">${options()}</div></div></details>`
      : mode === 'manual'
        ? `<label class="qfield">${I('search', 16)}<input id="ip" aria-label="公网 IP" required maxlength="45"
      autocomplete="off" spellcheck="false" placeholder="输入公网 IPv4 或 IPv6" value="${h(selector.value)}"></label>`
        : `<span class="qfield read">${I('globe', 16)}当前分流 · Web 出口</span>`;
  const again = !!vm.ipRecords.get(selected())?.report && !vm.ipHistory.size;
  const button = mode === 'manual' ? (again ? '重新查询' : '查询 IP') : again ? '重新检测' : '检测出口';
  return `<form id="lookup" class="reportForm">
    <div class="mode">${Object.entries(modes)
      .map(
        ([k, v]) =>
          `<button type="button" data-act="ip:mode:${k}" aria-pressed="${mode === k}" class="${mode === k ? 'on' : ''}">${v}</button>`,
      )
      .join('')}</div>
    ${field}<button type="submit" class="btn primary" ${vm.ipJob || (mode === 'node' && !n?.loaded) ? 'disabled' : ''}>
    ${I(again ? 'refresh' : 'cross', 16)}${vm.ipJob === selected() ? '检测中…' : button}</button>
  </form>`;
}
const jumpScope = () =>
  `<button type="button" class="link" data-act="ip:scope">${I('filter', 15)} 选择要预检的服务</button>`;
function empty() {
  const mode = selector.mode;
  const intro =
    mode === 'node'
      ? '预检 18 个服务入口，保持当前代理选择'
      : mode === 'web'
        ? `按本机 ${mixedPort()} 当前规则分流，仅代表回显站点`
        : '支持公网 IPv4 或 IPv6，不重测节点出口';
  const labels = { node: '检测指定节点的出口', web: '查看 Web 实际出口', manual: '查询公网地址' };
  const history =
    mode === 'manual' && vm.status.check.ip && !selector.history
      ? `<button class="link" data-act="ip:history">填入上次检测 IP${vm.status.check.reference_only ? '（仅供参考）' : ''} · ${stamp(vm.status.check.last_at)}${I('next', 14)}</button>`
      : '';
  return `<section class="card ipIntro">
    <svg viewBox="0 0 292 124" aria-hidden="true"><path d="M15 79H89Q110 79 110 58V54Q110 33 131 33H276M147 33V80Q147 96 165 96H246" stroke="#b4cafa" stroke-dasharray="4 4" fill="none"/>
    <g fill="#fff" stroke="#a4bffa"><circle cx="45" cy="79" r="6"/><circle cx="246" cy="33" r="6"/><circle cx="225" cy="96" r="6"/></g>
    <circle cx="147" cy="54" r="39" fill="#e6eeff"/><circle cx="147" cy="54" r="28" fill="#285bec"/>
    <g transform="translate(130 37)" color="white">${I(mode === 'node' ? 'nodes' : mode === 'web' ? 'globe' : 'search', 34)}</g></svg>
    <h2>${labels[mode]}</h2><p>${h(intro)}</p>${history}
    <details class="providerInfo"><summary>检测时会访问哪些服务？</summary>
      <small>${mode === 'manual' ? '' : pathNote}${privacy} 仅在点击检测后查询。</small></details>
    ${mode === 'node' ? jumpScope() : ''}
    ${sourceLink()}
  </section>`;
}
let sourceCount;
function sourceSummary() {
  if (sourceCount == null) return 'IP 数据源';
  const ipv6 = selector.mode === 'manual' && selector.value.includes(':');
  return `${sourceCount - Number(ipv6)} 项来源可参与`;
}
export async function updateSourceSummary() {
  const el = $('.reportSettings');
  if (!el) return;
  try {
    const { keys } = await api('settings/keys');
    if (!el.isConnected) return;
    // Seven public feeds, two anonymous fallbacks and two personal-only feeds.
    sourceCount = 7 + Object.entries(keys).filter(([id, key]) =>
      key.state === 'configured' || (key.state === 'missing' && ['ipapi', 'proxycheck'].includes(id)),
    ).length;
    el.querySelector('b').textContent = sourceSummary();
  } catch {
    sourceCount = null;
    if (el.isConnected) el.querySelector('b').textContent = 'IP 数据源';
  }
}
function sourceLink() {
  return `<div class="reportSettings">${I('db', 17)}<b>${sourceSummary()}</b><span>按地址类型与返回结果为准</span>
    <a class="link" href="#settings/sources">管理数据源${I('next', 14)}</a></div>`;
}
function content() {
  const item = vm.ipRecords.get(selected());
  const waiting = !drawer().open && (item?.phase || item?.options || item?.error);
  const help = vm.ipHistory.size
    ? `<div class="recHelp"><details><summary>${I('info',15)}检测说明 ${I('down',14)}</summary>${empty()}</details>
       ${selector.mode === 'node' ? jumpScope() : ''}<span class="push"></span>
       <a href="#settings/sources" class="link">${I('db',15)}管理数据源</a></div>` : '';
  const intro = waiting ? fullReport(item, false, node(item.key)) : vm.ipHistory.size ? '' : empty();
  return `<div class="firstUse">${intro}${recentPanel()}</div>${help}`;
}
export function reportPage() {
  if (!selector.ref)
    selector.ref =
      (vm.nodes.find((n) => n.role && n.loaded) || vm.nodes.find((n) => n.loaded))?.node_ref || '';
  return `<div class="ipPage">${pageTitle(form())}${selector.mode === 'manual' ? `<div id="ipHistory" class="dim">${h(selector.history)}</div>` : ''}
    <div id="ipResults">${content()}</div></div>`;
}

const record = (key) => vm.ipHistory.get(key) || vm.ipRecords.get(key);
const target = (item) => item.kind === 'node' ? item.report.observation.node_ref : item.kind || item.key;
function order() {
  const list = vm.ipOrder.filter((k) => vm.ipRecords.has(k));
  return list.length ? list : [...vm.ipRecords.keys()].filter((k) => node(k));
}
function freshBar(item, n) {
  if (item.phase && item.phase !== 'retry') return '';
  const r = item.report, at = r?.observation?.observed_at || r?.checked_at;
  const time = at ? stamp(at).replace('-', '/') + ' 检测' : '';
  const updated = n && r?.observation && stamp(r.checked_at) !== stamp(at);
  const expiry = updated ? `<span class="different">IP 情报更新于 ${stamp(r.checked_at)}</span>`
    : item.expires ? `<span>${stamp(item.expires * 1000).replace('-', '/')} 到期</span>` : '';
  const text = n ? '重新检测节点' : target(item) === 'web' ? '重新检测出口' : '重新查询 IP';
  const action = vm.ipJob || vm.ipBatch ? '' : btn(text, 'ip:repeat', 'refresh', 'white');
  return `<div class="drawerFresh"><div class="reportDate">${time ? I('clock',15) + time : ''}
    ${expiry ? '<i></i>' + expiry : ''}</div>${action}</div>`;
}
export function showDrawer(key, top = false) {
  const d = drawer(), item = record(key);
  if (!item) return d.close();
  const n = node(target(item));
  const scroll = d.open && d.dataset.ref === key && !top ? d.scrollTop : 0;
  const history = vm.ipHistory.has(key);
  const list = history ? filteredHistory().map(({ item }) => item.key) : order();
  const index = list.indexOf(key);
  d.dataset.ref = key;
  vm.ipFocus = key;
  for (const row of document.querySelectorAll('#rows tr[data-id]'))
    row.classList.toggle('ipOpen', !!n && row.dataset.id === String(n.id));
  const move = (step, label, icon) => {
    const next = list[index + step];
    return `<button class="iconlink" aria-label="${label}" title="${label}"
      ${next ? `data-act="ip:drawer:${h(next)}"` : 'disabled'}>${I(icon,17)}</button>`;
  };
  const heading = n ? title(n) : item.kind === 'node' ? '原节点已变更' : target(item) === 'web' ? 'Web 出口' : '手动输入';
  const counter = index < 0 ? '' : `<div class="moveReport">${move(-1, '上一份报告', 'prev')}
    <span>${index + 1} / ${list.length}</span>${move(1, '下一份报告', 'next')}</div>`;
  d.innerHTML = `<div class="ipDrawerBar"><div><small>${history ? '最近检测' : n ? '节点报告' : 'IP 质量报告'}</small>
    <h2 id="drawerTitle" title="${h(heading)}">${h(heading)}</h2></div>
    <div class="navSide">${counter}${iconlink('close', '关闭报告', 'ip:close')}</div></div>
    ${freshBar(item, n)}<div class="ipDrawerBody">${fullReport(item, true, n)}</div>`;
  if (!d.open) d.showModal();
  d.scrollTop = item.phase && item.phase !== 'retry' ? 0 : scroll;
}
drawer().addEventListener('close', () => {
  if (drawer().open) return;
  drawer().replaceChildren();
  vm.ipFocus = null;
  for (const row of document.querySelectorAll('#rows .ipOpen')) row.classList.remove('ipOpen');
});
drawer().addEventListener('click', (e) => {
  if (e.target === drawer() && e.clientX < drawer().getBoundingClientRect().left) drawer().close();
});
document.addEventListener('click', (e) => {
  const picker = $('#ipPicker');
  if (picker && !picker.contains(e.target)) picker.open = false;
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.id === 'ipSearch') {
    e.preventDefault();
    if (!e.isComposing) $('#ipOptions button:not(:disabled)')?.click();
  }
  if (e.key === 'Escape' && $('#ipPicker')?.open) {
    $('#ipPicker').open = false;
    $('#ipPicker summary').focus();
  }
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'findRec') {
    recentFilter.q = e.target.value;
    recentFilter.limit = 50;
    updateRecent();
  }
  if (e.target.id === 'ipSearch') $('#ipOptions').innerHTML = options(e.target.value);
  if (e.target.id === 'ip') {
    $('#lookup [type=submit]').innerHTML = I('cross', 16) + '查询 IP';
    selector.value = e.target.value;
    selector.history = '';
    $('#ipHistory').textContent = '';
    vm.ipRecords.delete('manual');
    if (!vm.ipHistory.size || $('.ipBlank')) $('#ipResults').innerHTML = content();
  }
});

export async function restoreTab() {
  const key = await restoreReports(vm, api);
  if (key && !selector.ref) selector.ref = key;
}

let generation = 0, restoredRevision, expiryTimer;
export function resetRecall(render) {
  generation++;
  restoredRevision = undefined;
  for (const [key, item] of vm.ipRecords) {
    if (node(key) && !item.phase) vm.ipRecords.delete(key);
  }
  if (vm.status) {
    repaint(render);
    if (preferences().recall) refreshArchive(render, true).then((changed) => { if (changed) repaint(render); });
  }
}

function scheduleExpiry(render) {
  clearTimeout(expiryTimer);
  let at = Infinity;
  for (const map of [vm.ipHistory, vm.ipRecords]) {
    for (const item of map.values()) {
      if (item.expires && !item.phase) at = Math.min(at, item.expires);
      for (const m of item.members || []) at = Math.min(at, m.expires);
    }
  }
  if (Number.isFinite(at)) expiryTimer = setTimeout(() => {
    if (expireReports(vm)) repaint(render);
    scheduleExpiry(render);
  }, Math.max(1, at * 1000 - Date.now()));
}

// A late response must not undo a detection, a profile change or a changed browser preference.
export async function refreshArchive(render, force = false) {
  if (!vm.status || !['nodes', 'report', 'exits'].includes(vm.view)) return false;
  if (!force && (vm.ipBatch || vm.ipJob)) return false;
  // 代理出口只需要节点出口摘要（接入类型 / 是否核对）；不加载完整 IP 报告。
  const basicOnly = vm.view === 'exits' || (vm.view === 'nodes' && !preferences().recall);
  if (!force && restoredRevision && restoredRevision === (basicOnly ? 'basic-' : '') + vm.status.ip_history_revision) return false;
  const request = ++generation;
  try {
    const { entries, revision, summary } = basicOnly
      ? await api('ip-history', { basic: true }, 6000) : await readArchive(api);
    if (request !== generation) return false;
    applyBasics(vm, summary);
    if (basicOnly) {
      restoredRevision = 'basic-' + revision;
      return true;
    }
    applyArchive(vm, entries, preferences().recall);
    vm.ipHistoryReady = true;
    vm.ipHistoryError = '';
    restoredRevision = revision;
    scheduleExpiry(render);
  } catch (error) {
    if (request !== generation) return false;
    restoredRevision = undefined;
    vm.ipHistoryError = error.message;
    if (vm.view === 'nodes' || vm.view === 'exits' || vm.ipHistory.size) toast(error.message);
  }
  return true;
}

export function reconcileReports(profileChanged) {
  if (profileChanged) {
    generation++;
    restoredRevision = undefined;
    vm.ipHistory.clear();
    vm.exits.clear();
    vm.ipHistoryReady = false;
  }
  expireReports(vm);
  const valid = new Set(vm.net.nodes.map((n) => n.node_ref));
  for (const key of vm.ipRecords.keys()) {
    if (key !== 'manual' && key !== 'web' && (profileChanged || !valid.has(key))) vm.ipRecords.delete(key);
  }
  if (profileChanged) rememberReports(vm);
  if (profileChanged && vm.ipBatch) vm.ipBatch.stop = true;
  for (const key of vm.ipSelected) if (profileChanged || !valid.has(key)) vm.ipSelected.delete(key);
  if (profileChanged || !valid.has(selector.ref)) selector.ref = '';
  if (drawer().open && !record(drawer().dataset.ref)) drawer().close();
}

function repaint(render) {
  project();
  if (vm.view === 'nodes' || vm.view === 'report' || vm.view === 'exits') render();
  if (drawer().open) showDrawer(drawer().dataset.ref);
}
async function detect(key, render, { choice, source, batch, services = Object.keys(products) } = {}) {
  if (vm.ipBatch && !batch) return toast('正在批量检测 IP');
  if (vm.ipJob) return toast('已有 IP 检测进行中');
  if (source && vm.ipRecords.get(key)?.options) return toast('请先选择本次出口');
  const n = node(key),
    manual = key === 'manual';
  if (!manual && key !== 'web' && !n?.loaded) return toast('请刷新并选择已载入的节点');
  generation++;
  const item = vm.ipRecords.get(key) || {};
  item.key = key;
  vm.ipRecords.set(key, item);
  if (n && !batch) {
    selector.ref = key;
    selector.mode = 'node';
  }
  const active = () => vm.ipRecords.get(key) === item;
  vm.ipJob = key;
  if (!batch && !source && !choice) {
    item.phase = manual ? 'lookup' : 'observe';
    if (drawer().open) drawer().dataset.ref = key;
  }
  item.error = '';
  item.retryError = '';
  item.options = null;
  item.started = performance.now();
  if (!choice && !source) item.count = n ? services.length : 0;
  if (!batch && !source && !choice) showDrawer(key, true);
  const timer = source ? null : setInterval(() => tick(item), 1000);
  try {
    if (!source && !choice && !manual) {
      item.phase = 'observe';
      item.ip = '';
      repaint(render);
      const { observation } = await api(
        'ip-observe',
        n ? { kind: 'node', ref: key, services } : { kind: 'web' },
        75000,
      );
      if (!active()) return;
      if ((observation.node_ref || 'web') !== key) throw new Error('节点已变化，请刷新后重测');
      item.observation = observation;
      const valid = [
        ...new Map(
          [...observation.echoes, ...(observation.after || [])].filter((e) => e.ip).map((e) => [e.ip, e]),
        ).values(),
      ];
      if (!valid.length) throw new Error('两个站点均未取得出口，已停止查询');
      if (new Set(valid.map((s) => s.ip)).size > 1) {
        item.options = valid;
        return;
      }
      item.ip = valid[0].ip;
    }
    const ip = source ? item.report.ip : manual ? selector.value.trim() : choice || item.ip;
    const id = source ? item.reportHandle : item.observation?.id;
    const observing = item.phase === 'observe';
    item.phase = source ? 'retry' : 'lookup';
    if (observing) progress(item, n);
    else repaint(render);
    const { report } = await api('ip-quality', { ip, observation: id, source });
    if (!active()) return;
    if (!manual && (report.ip !== ip || (report.observation?.node_ref || 'web') !== key))
      throw new Error('出口记录不匹配，请重新检测');
    if (report.history_error && item.report?.history && item.report.ip === report.ip) {
      item.retryError = report.history_error;
      if (batch) toast(report.history_error);
      return;
    }
    item.evidence = evidenceFor(report, item.evidence);
    if (!source) Object.assign(item, { filter: 'all', expanded: '', section: '', tab: 'attr' });
    Object.assign(item, {
      report,
      facts: { ...facts(report), missing: item.evidence.missing },
      ip: report.ip,
      reportHandle: id,
      expires: report.history?.node_expires ?? report.history?.expires ?? Date.now() / 1000 + 15 * 86400,
      historyError: report.history_error,
      restored: false,
      only: false,
    });
    if (manual) selector.value = report.ip;
    if (n) rememberReports(vm);
    if (report.history) {
      restoredRevision = undefined;
      if (!batch) await refreshArchive(render, true);
    }
  } catch (err) {
    if (source && item.report) item.retryError = err.message;
    else item.error = err.message;
  } finally {
    clearInterval(timer);
    item.phase = '';
    vm.ipJob = null;
    expireReports(vm);
    scheduleExpiry(render);
    repaint(render);
  }
}
export function submitReport(render) {
  return detect(selected(), render);
}
export async function reportAction(action, render) {
  const [, kind, val] = action.split(':');
  const key = current(),
    item = record(key);
  switch (kind) {
    case 'cancel-exits':
    case 'fast-exits':
    case 'refresh-exits': {
      const cancel = kind === 'cancel-exits', fast = kind === 'fast-exits';
      const body = cancel ? { cancel } : { [fast ? 'fast' : 'queue']: [...vm.ipSelected] };
      const { updates } = await api('settings/exits', body);
      toast(cancel ? `已取消 ${updates.cancelled} 个排队任务`
        : `已安排 ${updates.queued} 个节点${fast ? '快速更新' : '依次更新出口'}`);
      if (await refreshArchive(render, true)) repaint(render);
      return;
    }
    case 'recent':
      recentFilter.kind = val;
      recentFilter.limit = 50;
      if (val === 'reset') {
        recentFilter.kind = 'all';
        recentFilter.q = '';
      }
      return render();
    case 'more':
      recentFilter.limit += 50;
      return updateRecent();
    case 'repeat': {
      if (!item) return;
      const next = target(item);
      if (!next || next === 'manual') {
        selector.mode = 'manual';
        selector.value = item.report?.ip || selector.value;
        selector.history = '';
        if (vm.ipRecords.get('manual')?.ip !== selector.value) vm.ipRecords.delete('manual');
        return detect('manual', render);
      }
      return detect(next, render);
    }
    case 'mode':
      selector.mode = val;
      render();
      if (val === 'manual') $('#ip').focus();
      break;
    case 'pick':
      selector.ref = val;
      render();
      $('#ipPicker summary').focus();
      break;
    case 'history':
      selector.value = vm.status.check.ip;
      selector.history = `上次检测 IP${vm.status.check.reference_only ? '（仅供参考）' : ''} · ${stamp(vm.status.check.last_at)}，当前出口可能已变化`;
      render();
      break;
    case 'tab':
      item.tab = val;
      return showDrawer(key, true);
    case 'section':
      item.section = val === 'close' ? '' : val;
      item.filter = 'all';
      item.expanded = '';
      render();
      $('#ipSection')?.scrollIntoView({ block: 'nearest' });
      return;
    case 'detail':
      item.section = 'services';
      item.expanded = val;
      item.filter = 'all';
      render();
      return $('#ipSection [aria-expanded=true]')?.scrollIntoView({ block: 'center' });
    case 'row':
      item.expanded = item.expanded === val ? '' : val;
      return drawer().open ? showDrawer(key) : render();
    case 'filter':
      item.filter = val;
      item.expanded = '';
      return drawer().open ? showDrawer(key) : render();
    case 'prefs':
    case 'scope':
    case 'columns':
      if (kind === 'scope' && item?.kind && !node(target(item))) return toast('请选择已载入节点');
      return settings(kind, item ? target(item) : key, render);
    case 'single':
      return settings('scope', item ? target(item) : key, render, [val]);
    case 'check':
      if (vm.ipBatch) return;
      if (vm.ipSelected.has(val)) vm.ipSelected.delete(val);
      else if (vm.ipSelected.size >= 3) return toast('同批最多比较 3 个节点');
      else vm.ipSelected.add(val);
      vm.ipCollapse = false;
      return render();
    case 'clear':
      if (!vm.ipBatch) vm.ipSelected.clear();
      return render();
    case 'collapse':
      vm.ipCollapse = !vm.ipCollapse;
      return render();
    case 'batch':
      if (vm.ipBatch) {
        vm.ipBatch.stop = true;
        return render();
      }
      return multi(render);
    case 'start':
      $('#dialog').close();
      if (!drawer().open && vm.view !== 'nodes' && vm.view !== 'report') location.hash = 'report';
      return detect(val, render);
    case 'site':
      if (!vm.ipRecords.has(val)) return;
      $('#dialog').close();
      Object.assign(vm.ipRecords.get(val), {
        filter: 'all',
        tab: 'services',
        expanded: action.split(':')[3],
      });
      showDrawer(val, true);
      return drawer().querySelector('.entryLine[aria-expanded=true]')?.scrollIntoView({ block: 'center' });
    case 'drawer':
      $('#dialog').close();
      if (record(val)) record(val).tab = 'attr';
      return showDrawer(val, true);
    case 'close':
      return drawer().close();
    case 'choose':
      return detect(key, render, { choice: item.options[Number(val)].ip });
    case 'retry':
      if (item?.restored) return toast('请重新检测后再重试来源');
      return detect(key, render, { source: val });
    case 'matrix': {
      const table = $('#ipResults .compare');
      table.open = true;
      table.scrollIntoView({ block: 'start' });
      return;
    }
    case 'diff':
      item.only = !item.only;
      if (drawer().open) return showDrawer(key);
      render();
      $('.compare').open = true;
      return;
    case 'sources': {
      if (drawer().open) {
        item.tab = 'sources';
        return showDrawer(key, true);
      }
      const box = (drawer().open ? drawer() : $('#ipResults')).querySelector('.ipSources');
      box.open = true;
      box.scrollIntoView({ block: 'nearest' });
      return box.querySelector('summary').focus({ preventScroll: true });
    }
    case 'copy':
      await navigator.clipboard.writeText(item.report.ip);
      if (!drawer().open) return toast('IP 已复制');
      for (const b of drawer().querySelectorAll('.address button')) b.innerHTML = I('check');
      break;
  }
}

function settings(kind, key, render, initial) {
  const currentKeys =
    kind === 'prefs' ? required() : kind === 'columns' ? vm.ipColumns : Object.keys(products);
  popup(
    { prefs: 'AI 评分偏好', columns: '服务对照列', scope: '分项检测' }[kind],
    controls(kind, initial || currentKeys),
    'centered ipSettings',
  );
  const form = $('#ipSettings');
  form.onchange = (e) => {
    if (kind !== 'prefs') return;
    if (e.target.name === 'preference') {
      const ids = scenarios[e.target.value] || preference.custom;
      for (const input of form.querySelectorAll('[name=service]')) input.checked = ids.includes(input.value);
    } else form.querySelector('[value="自选"]').checked = true;
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    const data = new FormData(form),
      keys = data.getAll('service');
    if (!keys.length || (kind === 'columns' && keys.length > 6)) {
      form.querySelector('[role=alert]').textContent = keys.length ? '最多选 6 项' : '至少选一项';
      return;
    }
    $('#dialog').close();
    if (kind === 'scope') return detect(key, render, { services: keys });
    if (kind === 'columns') vm.ipColumns = keys;
    else {
      preference.mode = data.get('preference');
      if (preference.mode === '自选') preference.custom = keys;
      rememberReports(vm);
    }
    repaint(render);
  };
}
async function multi(render) {
  if (vm.ipJob || vm.ipBatch) return toast('已有检测运行中');
  const keys = [...vm.ipSelected].filter((k) => node(k)?.loaded);
  if (!keys.length) return toast('请先勾选 1–3 个已载入节点');
  const batch = (vm.ipBatch = { keys, done: 0, stop: false });
  try {
    for (const key of keys) {
      if (batch.stop || !node(key)?.loaded) break;
      await detect(key, render, { batch });
      batch.done++;
    }
  } finally {
    await refreshArchive(render, true);
    vm.ipBatch = null;
    repaint(render);
    toast(`${batch.stop ? '已停止' : '本轮完成'} · ${batch.done}/${keys.length} 个节点`);
  }
}
