import { vm, $, h, quotaGiB, I, btn, api, toast, remainingPercent } from './ui.js';
import { resetLine } from './quota-ui.js';
import { reminderButton, quotaLabel, expiryLabel } from './reminders.js';
import { modeLabel, when, mark } from './source-controls.js';
import { modePill, routeResultDialog, selectRoute, wireMode } from './fetch-route.js';
let menu, removal, job, summary = '', saving = false;
const ticketKey = 'signalloft.refresh';
const active = () => job || vm.status?.refresh_job;
const busy = () => !!active() || vm.status?.refreshing || saving;
const act = (key, s) => `data-act="sub:${key}:${h(encodeURIComponent(s.id))}"`;
const route = { proxy: '代理', direct: '直连', node: '指定节点' };
const stage = { queued: '等待拉取', node: '正通过指定节点拉取', direct: '正在直连', proxy: '正在通过代理拉取', validate: '正在校验并生成' };
const closeButton = (action) => `<button class="icoBtn" aria-label="关闭" data-act="${action}">${I('x')}</button>`;

function routeResult(row) {
  const path = row.attempts || [];
  const used = route[path.at(-1)?.mode];
  if (path[0]?.mode === 'node') return path.length === 2 ? '本机代理成功' : '节点拉取成功';
  if (path.length === 2) return route[path[0].mode] + '失败，' + used + '成功';
  return used ? used + '成功' : '刷新成功 · 途径未知';
}

function sourceRow(s, index) {
  const manual = s.kind === 'manual';
  const pending = active(), progress = pending?.rows[s.id];
  const running = !manual && (progress?.stage || (pending?.only === s.id && !progress));
  const fail = !manual && !running && !s.ok && (s.last_attempt_at || s.error);
  const failedAt = s.last_failure_at || s.last_attempt_at;
  const status = running
    ? `<span class="blue result spinning">${I('refresh',15)}${stage[progress?.stage] || '正在刷新'}</span>`
    : fail && s.needs_review ? `<button class="bad result" ${act('nodes',s)}>${I('clock',15)}等待确认${I('next',13)}</button>`
    : fail ? `<button class="bad result rt-status" ${act('result',s)} title="${h(failedAt)}">${I('error',15)}${when(failedAt,'').slice(-8)} 刷新失败${I('next',13)}</button>`
    : manual ? '<small>保存在本机</small>'
    : s.ok ? `<button class="mint result rt-status" ${act('result',s)}>${I('good',15)}${routeResult(s)}${I('next',13)}</button>` : '<small>等待首次刷新</small>';
  const format = manual ? '手动节点' : (s.format || '远程订阅');
  const available = s.available || s.nodes;
  const balance = remainingPercent(s);
  const detail = s.candidate || s;
  const reasons = Object.entries(detail.skip_reasons || {}).map(([name, count]) => `${name} ${count} 项`).join('，');
  const fallback = progress?.fallback && running;
  const issue = fail ? `<div class="reason">${I('error',16)}<span>${h(s.error || '拉取失败')}${s.stale ? `，已保留上次的 ${s.nodes} 个节点` : ''}</span>
      ${s.needs_review ? `<button class="quiet" ${act('nodes',s)}>核对节点${I('next',14)}</button>` :
        s.attempts?.at(-1)?.missing ?
        `<button class="quiet" ${act('change',s)}>更换节点${I('next',14)}</button>` :
        !s.attempts?.at(-1)?.error ?
        `<button class="quiet" ${act('nodes',s)}>核对节点${I('next',14)}</button>` :
        `<button class="quiet" ${act('route',s)}>调整拉取方式${I('next',14)}</button>`}</div>` : '';
  return `<div class="subscriptionRow"><div class="gridLine">
    <div class="lead">${mark(s.color,index)}<div><h3>${h(s.label)}</h3><small>${h(format)}</small></div></div>
    <div class="last"><b title="${h(s.last_success_at)}">${manual ? '本地来源' : `<span class="mob">上次成功　</span>${when(s.last_success_at)}`}</b>${status}</div>
    <div class="routeCol">${manual ? '' : modePill(s,act('route',s))}</div>
    <div class="nodeCount"><span><b>${s.nodes}</b><small> / ${available}</small></span><small>${manual ? '本地选择' : s.future ? '自动纳入新增' : '仅同步所选'}</small></div>
    <div class="balance"><div class="quota">${balance != null ? `<strong>${quotaGiB(s.remaining)} <small>/ ${quotaGiB(s.total)} GiB</small></strong><div class="meter"><i style="background:${s.color};width:${balance}%"></i></div>` : '—'}</div>
      <small class="sourceExpiry">${manual ? '本机来源' : expiryLabel(s,vm.status.now)}</small>${balance != null && vm.status.reminders?.settings?.enabled ? quotaLabel(s,vm.status.reminders) : ''}</div>
    ${resetLine(s)}
    <div class="rowControls">${manual ? '' : `<button ${act('refresh',s)} aria-label="刷新 · ${h(s.label)}" class="btn white refreshBtn ${running ? 'spinning' : ''}" ${busy() ? 'disabled' : ''}>${I('refresh',15)}<span>${running ? '刷新中' : '刷新'}</span></button>`}
      <button ${act('nodes',s)} class="quiet blue">调整节点</button>
      <div class="more"><button class="icoBtn" ${act('menu',s)} aria-expanded="${menu === s.id}" aria-label="更多操作 · ${h(s.label)}">${I('dot3',19)}</button>
        ${menu === s.id ? `<div class="popover">
          ${s.authorized ? `<button ${act('forget',s)} class="quiet">关闭同类自动沿用</button>` : ''}
          ${s.strategy ? `<button ${act('matching',s)} class="quiet">${s.strategy === 'strict' ? '启用智能匹配' : '仅精确匹配和换址'}</button>` : ''}
          <button ${act('delete',s)} class="quiet red">${I('bin',16)}删除订阅</button></div>` : ''}</div>
    </div></div>
    ${fallback ? `<div class="tipline">${I('clock',15)}${route[progress.fallback]}失败，正在尝试${route[progress.stage]}</div>` : issue}
    ${s.needs_review ? `<small class="skipNote">${s.review?.suggested ? `可沿用 ${s.review.suggested} 个　新增可选 ${s.review.new} 个　` : ''}累计 ${s.incident?.count || 1} 次 · ${when(s.next_refresh_at,'稍后')} 复查</small>` : ''}
    ${s.authorized ? `<small class="skipNote">已允许同类参数自动沿用${s.review?.auto ? ' · 本次已沿用' : ''}</small>` : ''}
    ${s.pending_recovery ? '<small class="skipNote">来源已恢复 · 通知回执待核对</small>' : ''}
    ${detail.skipped ? `<small class="skipNote">${s.candidate ? '本次候选' : '上次导入'}共 ${detail.raw_count} 项，跳过 ${detail.skipped} 项　${h(reasons)}</small>` : ''}
    </div>`;
}
function sourceList(total) {
  return `<section class="card sourceLedger">
    <div class="spread sec"><h2>订阅来源 <span class="counter">${vm.sources.length}</span></h2>
    <div class="legend"><small>${total.partial ? '已知' : '共'}剩余 ${total.remaining} GiB</small>${reminderButton(vm.status.reminders)}</div></div>
    ${summary ? `<div class="summaryline" role="status">${I('info',16)}${h(summary)}<button class="quiet blue" data-act="sub:clear">知道了</button></div>` : ''}
    <div class="gridLine colhead">${['来源','最近刷新成功','拉取方式','已选节点','剩余流量','流量重置','操作'].map(t => `<span>${t}</span>`).join('')}</div>
    ${vm.sources.map(sourceRow).join('')}</section>`;
}

async function confirmDelete(s) {
  const dialog = $('#dialog');
  const request = removal = { id: s.id };
  dialog.innerHTML = '<p>正在检查删除影响…</p>' + btn('取消','close','x','white');
  if (!dialog.open) dialog.showModal();
  try {
    const impact = await api('sources/impact', {source:s.id});
    if (!dialog.open || request !== removal) return;
    request.revision = impact.revision;
    const last = !impact.remaining;
    dialog.innerHTML = `<div class="delUi">
      <div class="spread delHead"><span class="delIcon">${I(last ? 'error' : 'bin',22)}</span>${closeButton('close')}</div>
      <h2>${last ? '删除后将没有可用节点' : `从 SignalLoft 删除「${h(impact.label)}」？`}</h2>
      <div class="loss"><div class="lead">${mark(s.color,vm.sources.indexOf(s))}<div><h3>${h(impact.label)}</h3><small>${impact.nodes} 个节点</small></div></div>
        <div><small>本机聚合</small><div class="diff">${impact.nodes + impact.remaining} ${I('arrow',16)} <b>${impact.remaining} 个节点</b></div></div></div>
      ${last ? '<div class="reason">请先添加其他可用来源，再删除此订阅</div>' :
        `<div class="delNotes">${impact.groups.length ? `<p>${I('rules',16)}影响分组　${h(impact.groups.join('、'))}</p>` : ''}
         <p>${I('minus',16)}清除来源、缓存和选择，停止该订阅的刷新与提醒</p>
         <p>${I('check',16)}保留历史用量和 Clash Verge 中的原订阅</p>
         <p>${I('refresh',16)}聚合地址不变，Verge 下次拉取后生效</p></div>`}
      <p class="bad" role="alert"></p><div class="delFoot"><button class="btn white" data-act="close">取消</button>
      ${last ? btn('先添加来源','sub:add','plus') : btn('确认删除','sub:remove','bin','danger')}</div></div>`;
    dialog.querySelector('.delFoot button').focus();
  } catch (e) {
    if (request === removal) dialog.close();
    throw e;
  }
}

function remember(value) {
  try {
    if (value) sessionStorage.setItem(ticketKey,value);
    else sessionStorage.removeItem(ticketKey);
  } catch { /* A restricted tab can still follow the current job. */ }
}

function follow(ticket, ui, pending) {
  if (job?.id === ticket) return;
  remember(ticket);
  job = {id:ticket, only:pending?.only, rows:pending?.rows || {}};
  summary = '';
  let misses = 0;
  async function poll() {
    let current;
    try {
      current = (await api('refresh?ticket=' + encodeURIComponent(ticket))).job;
      misses = 0;
    } catch {
      if (++misses < 3) return setTimeout(poll,1500);
    }
    if (job?.id !== ticket) return;
    if (current && !current.done) {
      if (JSON.stringify(job.rows) !== JSON.stringify(current.rows)) {
        job = current;
        if (vm.view === 'subscriptions') ui.render();
      }
      return setTimeout(poll,750);
    }
    const rows = Object.values(current?.rows || {});
    const good = rows.filter(row => row.ok).length;
    const row = rows[0];
    if (!current || (!rows.length && !current.error)) summary = '未能确认本次刷新结果，请核对最近成功时间';
    else if (current.error) summary = '刷新失败 · ' + current.error;
    else if (!current.only) {
      const review = rows.filter(row => row.needs_review).length;
      summary = `聚合已生成　来源 ${good} 个成功，${review} 个待确认，${rows.length-good-review} 个失败`;
    }
    else if (!row.ok) summary = `刷新失败 · ${row.error}${row.stale ? '，已保留上次快照' : ''}`;
    else summary = `${routeResult(row)} · ${row.changed ? `${row.nodes} 个节点（${row.delta > 0 ? '+' : ''}${row.delta}）` : '内容未变'}`;
    if (current?.done && !current.error) {
      for (const src of vm.sources) {
        const result = current.rows[src.id];
        if (result && typeof result.ok === 'boolean') Object.assign(src,result);
      }
    }
    job = null;
    remember(null);
    if (vm.status.refresh_job?.id === ticket) {
      vm.status.refresh_job = null;
      vm.status.refreshing = false;
    }
    toast(summary);
    if (vm.view === 'subscriptions') ui.render();
    await ui.refresh(true);
  }
  poll();
}
function resumeRefresh(ui, firstLoad) {
  let ticket = vm.status.refresh_job?.id;
  if (!ticket && firstLoad) {
    try { ticket = sessionStorage.getItem(ticketKey); } catch { /* optional */ }
  }
  if (ticket && !job) follow(ticket,ui,vm.status.refresh_job);
}
async function openRoute(s, ui, choose = false) {
  if (!s || busy()) return toast('正在更新或来源已变化，请稍后重试');
  const anchor = [...document.querySelectorAll('.sourceLedger .modePill')].find(el =>
    el.dataset.act === 'sub:route:' + encodeURIComponent(s.id));
  if (!anchor) return;
  if (anchor.getBoundingClientRect().bottom > innerHeight || anchor.getBoundingClientRect().top < 0)
    anchor.scrollIntoView({block:'center'});
  const choice = await selectRoute(anchor, {
    mode: choose ? 'node' : s.mode, node:s.fetch_node, fallback:s.fallback,
  }, {source:s.id, label:s.label, choose});
  if (!choice) return;
  return submit(s,ui,choice);
}

async function submit(target, ui, choice) {
  if (busy()) return toast('正在更新，请稍后再试');
  saving = true;
  ui.render();
  try {
    const response = choice
      ? await api('sources/mode',{source:target.id, mode:wireMode(choice.draft), revision:target.revision, refresh:choice.refresh})
      : await api('refresh',target ? {source:target.id} : {});
    if (choice) {
      summary = '';
      toast('已保存拉取方式 · ' + modeLabel(choice.draft.mode));
    }
    if (response.ticket) follow(response.ticket,ui,{only:target?.id});
  } finally {
    saving = false;
    ui.render();
    if (choice || !job) await ui.refresh(true);
  }
}
async function subscriptionAction(action, ui) {
  const [,key,encoded] = action.split(':');
  const s = vm.sources.find(src => src.id === decodeURIComponent(encoded || ''));
  const popup = $('#dialog');
  if (encoded && !s) throw new Error('来源已变化，请重新加载');
  if (key !== 'menu') menu = null;
  switch (key) {
    case 'clear': summary = ''; break;
    case 'menu': menu = menu === s.id ? null : s.id; break;
    case 'forget':
    case 'matching': {
      if (busy()) return;
      saving = true;
      const strategy = key === 'forget' || s.strategy === 'strict' ? 'smart' : 'strict';
      try {
        await api('sources/matching', {source:s.id, revision:s.revision, strategy});
        toast(key === 'forget' ? '已关闭同类自动沿用' : strategy === 'strict' ? '仅沿用精确匹配和换址' : '已启用智能匹配，首次变化需确认');
      } finally {
        saving = false;
        await ui.refresh(true);
      }
      return;
    }
    case 'route':
    case 'change': return openRoute(s,ui,key === 'change');
    case 'result': {
      const next = await routeResultDialog(s);
      if (next === 'retry') return submit(s,ui);
      if (next) return openRoute(vm.sources.find(row => row.id === s.id),ui,next === 'change');
      return;
    }
    case 'nodes':
      summary = '';
      return ui.openFlow({source:s});
    case 'delete':
      ui.render();
      return confirmDelete(s);
    case 'add': popup.close(); return ui.openFlow();
    case 'remove': {
      if (saving || !removal?.revision) return;
      const {id,revision} = removal;
      saving = true;
      try {
        const confirm = popup.querySelector('[data-act="sub:remove"]');
        confirm.disabled = true;
        confirm.textContent = '正在校验…';
        await api('sources/remove',{source:id,revision},120000);
        popup.close();
        removal = null;
        summary = '已删除订阅，聚合地址不变';
        toast(summary);
      } catch (e) {
        if (!popup.open) throw e;
        if (e.message.includes('重新确认')) return confirmDelete(vm.sources.find(src => src.id === id));
        popup.querySelector('[role=alert]').textContent = e.message;
        const confirm = popup.querySelector('[data-act="sub:remove"]');
        confirm.disabled = false;
        confirm.textContent = '确认删除';
      } finally { saving = false; }
      await ui.refresh(true);
      return;
    }
    case 'refresh':
      if (!s && action !== 'sub:refresh') throw new Error('来源已变化，请重新加载');
      return submit(s,ui);
  }
  ui.render();
}
function dismissMenu() {
  if (!menu) return;
  menu = null;
  const popover = $('.sourceLedger .popover');
  popover?.previousElementSibling?.setAttribute('aria-expanded','false');
  popover?.remove();
}

export { sourceList, subscriptionAction, resumeRefresh, openRoute, busy, dismissMenu };
