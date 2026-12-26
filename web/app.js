import { quotaAction } from './quota-editor.js';
import { subscriptionAction, resumeRefresh, openRoute, dismissMenu } from './subscription-ui.js';
import {
  vm,
  $,
  text,
  api,
  project,
  scenes,
  header,
  iconError,
  pages,
  popup,
  toast,
  stamp,
  pairs,
  btn,
  nodeFor,
  last,
} from './ui.js';
import { home, exits, traffic, updateTraffic, listConnections } from './gateway.js';
import { exitConnectionAction, refreshExitConnections } from './exits.js';
import {
  filt, nodeList, showRows, resetNodeFilters, nodeDetail, nodeAction, refreshNodeDetail, confirmProbe, probeAction,
} from './nodes.js';
import { diagnostics, diagnosticAction, applyDiagnostics } from './diagnostics.js';
import { startFlow, copySubscription } from './flow.js';
import { subscriptions, groupDialog } from './panels.js';
import { reportPage, openQuery, reportAction, submitReport, reconcileReports, restoreTab, refreshArchive, resetRecall, showDrawer, updateSourceSummary } from './report.js';
import { usagePage, loadUsage } from './usage.js';
import { reminderDialog } from './telegram.js';
import { mountSettings, leaveSettings, reloadSettings } from './settings.js';
import { categories } from './settings-view.js';
import { preferences, prefKey } from './preferences.js';
import { forgetReports } from './ip-session.js';

document.addEventListener('error', iconError, true);

const views = {
  home,
  usage: usagePage,
  nodes: nodeList,
  report: reportPage,
  exits,
  diagnostics,
  subscriptions,
};
let flow,
  offered = false;
const subscriptionUI = { render, refresh, openFlow };
function openFlow(options = {}) {
  if (flow) return;
  offered = true;
  const label = options.source ? '核对订阅节点' : options.setup ? '首次设置' : options.check ? '接入状态' : '添加订阅';
  document.title = label + ' · SignalLoft';
  flow = startFlow(options, async (another = false, telegram = false, route = null) => {
    flow = null;
    history.replaceState(null, '', '#subscriptions');
    move();
    await refresh(true);
    if (route) await openRoute(vm.sources.find(s => s.id === route.id), subscriptionUI);
    if (another) openFlow();
    if (telegram) reminderDialog(() => refresh(true));
  });
}
const unavailableSystem = { available: false, proxies: {}, ports: [] };
let systemRequest;
function refreshSystem(redraw = false) {
  if (document.hidden || !['home', 'exits'].includes(vm.view)) return;
  if (systemRequest) return systemRequest;
  const request = api('system?view=' + vm.view)
    .then(({ system }) => {
      if (systemRequest === request) vm.system = system;
    })
    .catch(() => {
      if (systemRequest === request) vm.system = unavailableSystem;
    })
    .finally(() => {
      if (systemRequest !== request) return;
      systemRequest = null;
      if (redraw) render();
    });
  systemRequest = request;
  return request;
}
// Use only known labels. A hash can contain private identifiers or arbitrary input.
function pageTitle(view, path) {
  if (view === 'home') return 'SignalLoft · 观澜 | 本地网络管理中心';
  if (view === 'settings') {
    const section = path.split('/')[1];
    const label = Object.hasOwn(categories, section) ? categories[section][0] + ' · ' : '';
    return label + '设置 · SignalLoft';
  }
  if (path === 'usage/settings') return '用量设置 · SignalLoft';
  return (view === 'report' ? 'IP 报告' : pages[view]) + ' · SignalLoft';
}
let reportOrigin;
function move() {
  if (!leaveSettings()) return;
  if (flow) {
    flow();
    flow = null;
  }
  const path = location.hash.slice(1) || preferences().home;
  const hash = path === 'usage/settings' ? 'usage' : path.split('/')[0] === 'settings' ? 'settings' : path;
  const drawer = $('#ipDrawer');
  if (hash === 'settings' && vm.view !== 'settings') {
    reportOrigin = path.startsWith('settings/sources') && (vm.view === 'report' || drawer.open)
      ? { view: vm.view, key: drawer.open ? drawer.dataset.ref : '', scroll: scrollY, offset: drawer.scrollTop }
      : null;
  }
  vm.view = hash === 'settings' || Object.hasOwn(views, hash) ? hash : 'home';
  // Invalidate even on home → exits → home. Only the newest request may update the panel.
  systemRequest = null;
  vm.system = unavailableSystem;
  if (vm.status || vm.loading.has('refresh')) refreshSystem(true);
  document.title = pageTitle(vm.view, path);
  $('#resetEditor').close();
  $('#fetchDialog').close();
  $('#dialog').close();
  $('#ipDrawer').close();
  $('#tgDialog').close();
  $('#exitConnections').close();
  render();
  if (vm.status && !vm.ipJob) refreshArchive(render).then((changed) => {
    if (changed) {
      project();
      if (vm.view === 'nodes' || vm.view === 'report' || vm.view === 'exits') render();
    }
  });
  if (vm.view === 'usage' && vm.status) loadUsage(path === 'usage/settings');
  scrollTo(0, reportOrigin?.view === hash ? reportOrigin.scroll : 0);
  if (reportOrigin?.view === hash && reportOrigin.key) {
    showDrawer(reportOrigin.key);
    drawer.scrollTop = reportOrigin.offset;
  }
  if (hash !== 'settings') reportOrigin = null;
  updateTraffic();
}
function renderChrome() {
  $('#nav').innerHTML = header();
  $('#footer').textContent = `v${vm.status.version}　·　更新于 ${stamp(vm.status.now, true)}`;
}
function render() {
  if (!vm.status || flow) return;
  const scroll = vm.view === 'nodes' && $('#rows') ? scrollY : null;
  const hash = vm.view;
  renderChrome();
  if (hash === 'settings') {
    $('#page').className = 'settingsUI';
    mountSettings(reportOrigin?.view);
    return;
  }
  $('#page').className = hash === 'nodes' ? 'nodeReview' : ['report', 'diagnostics', 'subscriptions'].includes(hash) ? 'B' : '';
  const page = $('#page');
  if (hash === 'exits' && $('.exitFlow')) {
    // Periodic status refresh should not restart a pulse or steal keyboard focus.
    const template = document.createElement('template');
    template.innerHTML = exits();
    if (page.childNodes.length !== template.content.childNodes.length ||
        [...page.childNodes].some((node, i) => !node.isEqualNode(template.content.childNodes[i]))) {
      page.replaceChildren(template.content);
    }
  } else page.innerHTML = views[hash]();
  if (hash === 'nodes') {
    showRows();
    if (scroll !== null && scrollY !== scroll) scrollTo(0, scroll);
    updateNodeTop();
  }
  refreshNodeDetail();
  if (hash === 'exits') refreshExitConnections();
  if (hash === 'report') updateSourceSummary();
}
function warning(msg) {
  const el = $('#error');
  el.textContent = msg;
  el.hidden = !msg;
}
let refreshTimer, refreshAgain = false;
async function refresh(force = false) {
  if (flow) return;
  if (vm.loading.has('refresh')) {
    refreshAgain ||= force;
    return;
  }
  if (
    !force &&
    (document.hidden ||
      $('#dialog').open ||
      $('#resetEditor').open ||
      $('#fetchDialog').open ||
      $('#ipDrawer').open ||
      $('#tgDialog').open ||
      vm.ipJob ||
      vm.ipBatch ||
      vm.batch ||
      vm.latencyPending.size ||
      vm.diagnosticRun ||
      vm.retesting.size ||
      (vm.view === 'report' && $('#ipPicker[open]')) ||
      (vm.view === 'nodes' && $('#rows') && document.activeElement.matches('input,select')))
  ) {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => refresh(), 5000);
    return;
  }
  vm.loading.add('refresh');
  try {
    const [status, net, , siteDiagnostics] = await Promise.all([
      api('status'),
      api('network?system=none'),
      refreshSystem(),
      api('site-diagnostics'),
    ]);
    // A new subscription may reuse a name for a different node.
    const changed = vm.net && (vm.net.profile_version !== net.profile_version ||
      vm.net.nodes.some((n, i) => n.node_ref !== net.nodes[i]?.node_ref));
    if (changed) {
      vm.probes.clear();
      // A late request must not unlock a new test of the same node.
      vm.latencyPending = new Set();
      if (vm.batch) vm.batch.stale = vm.batch.cancelled = true;
    }
    const retain =
      !force &&
      !changed &&
      vm.view === 'report' &&
      $('#lookup') &&
      vm.nodes.length === net.nodes.length &&
      net.nodes.every((n, i) => n.node_ref === vm.nodes[i].node_ref && n.loaded === vm.nodes[i].loaded);
    const firstLoad = !vm.status;
    vm.status = status;
    vm.net = net;
    applyDiagnostics(siteDiagnostics);
    if (firstLoad) await restoreTab();
    reconcileReports(changed);
    const archiveChanged = await refreshArchive(render);
    project();
    resumeRefresh(subscriptionUI, firstLoad);
    if (vm.view === 'usage') loadUsage(firstLoad && location.hash === '#usage/settings');
    const notes = [];
    if (status.profile.last_error) notes.push(status.profile.last_error);
    if (status.sources.some((s) => s.stale || !s.ok)) notes.push('部分订阅待更新，请查看订阅与规则');
    if (status.profile.pending_clash_update) notes.push('快照已生成，等待 Clash Verge 拉取');
    if (!net.connected) notes.push('连接不到 Clash，节点选择和实时流量暂不可用');
    warning(notes.join('　·　'));
    if (
      !offered &&
      !location.hash &&
      !flow &&
      (status.config.setup_pending || (!status.sources.length && !status.profile.hash))
    ) {
      renderChrome();
      openFlow({ setup: true });
    }
    if (flow) return;
    if (retain && !archiveChanged) renderChrome();
    else render();
  } catch (e) {
    warning(e.message + ' · ' + (vm.status ? '保留上次数据' : '请稍后重试'));
    if (!vm.status)
      $('#page').innerHTML = '<section class="card empty">' + btn('重试', 'reload', 'refresh') + '</section>';
    console.error('页面状态加载失败', e.name);
  } finally {
    vm.loading.delete('refresh');
    clearTimeout(refreshTimer);
    if (refreshAgain) {
      refreshAgain = false;
      refreshTimer = setTimeout(() => refresh(true), 0);
    } else refreshTimer = setTimeout(() => refresh(), vm.status?.checking || vm.status?.refreshing ||
      (vm.view === 'nodes' && vm.nodes.some(n => n.exit?.queued === 2)) ? 2400 : 20000);
  }
}
function navigate(name) {
  $('#dialog').close();
  if (vm.view === name) render();
  else location.hash = name;
}
async function run(action) {
  if (action.startsWith('quota:')) return quotaAction(action, refresh);
  if (action.startsWith('sub:')) return subscriptionAction(action, subscriptionUI);
  if (action === 'ip:fast-exits') {
    await reportAction(action, render);
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => refresh(), 2400);
    return;
  }
  if (action.startsWith('ip:')) return reportAction(action, render);
  if (action.startsWith('diag:')) return diagnosticAction(action, render, refresh);
  if (action.startsWith('node:')) return nodeAction(action);
  if (action.startsWith('probe:')) return probeAction(action, render, refresh);
  if (action.startsWith('exitconn:')) return exitConnectionAction(action);
  const [key, val] = action.split('-'),
    n = vm.nodes[Number(val)];
  switch (key) {
    case 'reload':
      if (vm.view === 'settings') reloadSettings();
      await refresh(true);
      return updateTraffic();
    case 'close':
      return $('#dialog').close();
    case 'diagnostics':
    case 'report':
      return navigate(key);
    case 'origin':
      vm.focus = +val;
      render();
      $(`.origin[data-act="origin-${vm.focus}"]`)?.focus({ preventScroll: true });
      return;
    case 'chart':
      vm.chart = +val;
      $('.traffic').outerHTML = traffic();
      return;
    case 'system': {
      if (systemRequest) await systemRequest;
      if (vm.view !== 'home') return;
      const sys = vm.system;
      const modes = Object.entries(sys.proxies).map(([k, p]) => [
        k,
        !sys.available ? '状态未知' : p.enabled ? text(p.address) + ' · 已开启' : '未开启',
      ]);
      return popup(
        '本机网络',
        pairs([
          ...modes,
          ['网络接口', text(sys.interface)],
          ['局域网 IP', text(sys.local)],
          ['默认网关', text(sys.gateway)],
          ['订阅 DNS', text(vm.net.dns.mode)],
          ['上游服务器', text(vm.net.dns.servers.join(' / '))],
        ]),
      );
    }
    case 'connections':
      return listConnections();
    case 'dest': {
      const r = scenes()[+val],
        node = nodeFor(r.target);
      if (node) return nodeDetail(node);
      return popup(
        '代理出口',
        pairs([
          ['策略', text(r.name)],
          ['路径', text(r.path.join(' → '))],
          ['出口', text(r.target)],
        ]),
      );
    }
    case 'policies':
      return groupDialog();
    case 'add':
      return openFlow();
    case 'wizard':
      return openFlow({ setup: true });
    case 'connect':
      return openFlow({ check: true });
    case 'copySub':
      return copySubscription();
    case 'reminders':
      return reminderDialog(() => refresh(true));
    case 'refresh':
      return subscriptionAction('sub:refresh', subscriptionUI);
    case 'reset':
      resetNodeFilters();
      return render();
    case 'nodeTop':
      return scrollTo(0, 0);
    case 'filters':
      filt.filtersOpen = !filt.filtersOpen;
      $('.nodeFilters').setAttribute('aria-expanded', filt.filtersOpen);
      return;
    case 'active':
    case 'tested':
      filt[key] = !filt[key];
      filt.page = 0;
      return render();
    case 'view':
      filt.view = val;
      return render();
    case 'node':
      return nodeDetail(n);
    case 'speed':
      return confirmProbe('connectivity', [n], 'single');
    case 'connectivity':
    case 'latency':
      return confirmProbe(key);
    case 'testExits':
      return confirmProbe(
        'connectivity',
        scenes().map((r) => nodeFor(r.target)),
        'exits',
      );
    case 'query':
      return openQuery();
    case 'history':
      return openQuery(vm.status.history[+val]);
    case 'webQuery':
      return openQuery(last('web'));
  }
}
function updateNodeTop() {
  if (vm.view !== 'nodes') return;
  const button = $('.nodeTop');
  if (button) button.hidden = scrollY < 580;
}
addEventListener('scroll', updateNodeTop, { passive: true });
document.addEventListener('input', (e) => {
  if (e.target.id === 'search') {
    filt.q = e.target.value;
    showRows(true);
  }
});
document.addEventListener('change', (e) => {
  if (e.target.dataset.ipChange) return run('ip:' + e.target.dataset.ipChange + ':' + e.target.value);
  const k = e.target.dataset.pick;
  if (!k) return;
  filt[k] = k === 'limit' ? Number(e.target.value) : e.target.value;
  showRows(true);
  if (k === 'limit') $('.nodeTable').scrollIntoView();
});
document.addEventListener('pointerdown', e => {
  if (!e.target.closest('.sourceLedger .more')) dismissMenu();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') dismissMenu();
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('[role="button"][data-act]')) {
    e.preventDefault();
    e.target.click();
    return;
  }
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
  const direction = e.key === 'ArrowRight' ? 'next' : 'prev';
  $('#dialog.nodeDetail[open] [data-act="node:' + direction + '"]')?.click();
});
document.addEventListener('click', (e) => {
  const outlet = e.target.closest('a.outlet[data-scene]');
  if (outlet) vm.focus = +outlet.dataset.scene;
  let b = e.target.closest('button');
  if (!b && !e.defaultPrevented && !e.target.closest('a,input,select,label,[role=button]') &&
      !window.getSelection()?.toString()) {
    b = e.target.closest('#rows tr[data-id]')?.querySelector('.nname');
    b?.focus({ preventScroll: true });
  }
  if (!b) b = e.target.closest('[role="button"][data-act]');
  if (!b || b.disabled) return;
  const a = b.dataset;
  if (a.page !== undefined) {
    filt.page = +a.page;
    showRows();
    $('.nodeTable').scrollIntoView();
    return;
  }
  if (a.area) {
    Object.assign(filt, { area: a.area, q: '', src: '', type: '', service: '', tested: false, active: false, page: 0 });
    navigate('nodes');
    return;
  }
  if (a.act) {
    const job = run(a.act);
    if (['refresh', 'reload'].includes(a.act)) b.disabled = true;
    job
      .catch((err) => toast(err.message))
      .finally(() => {
        b.disabled = false;
      });
  }
});
document.addEventListener('submit', (e) => {
  e.preventDefault();
  if (e.target.id === 'lookup') return submitReport(render);
});
addEventListener('hashchange', move);
document.addEventListener('visibilitychange', () => {
  document.documentElement.classList.toggle('pageHidden', document.hidden);
  if (!document.hidden) {
    refresh();
    updateTraffic();
  }
});
let trafficTimer, recall;
function applyPreferences() {
  const p = preferences();
  document.documentElement.classList.toggle('reduceMotion', p.reduce);
  if (!p.recall) forgetReports();
  if (recall !== undefined && p.recall !== recall) resetRecall(render);
  recall = p.recall;
  if (vm.trafficInterval === p.interval) return;
  vm.trafficInterval = p.interval;
  clearInterval(trafficTimer);
  trafficTimer = setInterval(updateTraffic, p.interval * 1000);
}
document.addEventListener('signalloft-reminders', () => run('reminders').catch(e => toast(e.message)));
addEventListener('storage', e => { if (e.key === prefKey || e.key === null) applyPreferences(); });
addEventListener('signalloft-preferences', applyPreferences);
applyPreferences();
move();
refresh(true);
