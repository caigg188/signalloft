import { vm, $, h, I, api, toast } from './ui.js';
import { quota } from './quota.js';
import { dateText, quotaDetail, quotaFacts } from './quota-ui.js';

const modes = { auto: '自动识别', month: '每月固定日', cycle: '固定天数', never: '不重置', unset: '暂不设置' };

function picker({ mode, day, anchor, interval }, q) {
  if (mode === 'month') {
    const days = Array.from({length: 32}, (_, i) => (i + 1) % 32);
    return `<div class="rx-fields">
      <div class="between rx-choose"><h3>每月重置日</h3></div>
      <div class="rx-days">${days.map(n => `<button data-day="${n}" aria-pressed="${day === n}">${n || '月底'}</button>`).join('')}</div>
      <small class="rx-under">当月没有该日期时按月底计算</small></div>`;
  }
  if (mode === 'cycle') {
    return `<div class="rx-fields"><div class="rx-period">
      <label class="rx-field"><span>基准日</span><input type="date" aria-label="基准日" value="${h(anchor)}" data-field="anchor" required></label>
      <label class="rx-field"><span>每隔</span><span class="rx-num"><input aria-label="周期天数" type="number" inputmode="numeric" min="1" value="${interval || ''}" data-field="interval" required> 天</span></label></div>
      <div class="rx-chips">${[7,14,30,90].map(n => `<button data-span="${n}" aria-pressed="${n === interval}">${n} 天</button>`).join('')}</div>
      <small class="rx-under">基准日选一次已知的重置日期</small></div>`;
  }
  const [icon, text] = {
    auto: ['spark', q.reset ? '日期来自订阅' : q.stale ? '订阅数据待刷新' : '订阅未提供重置日期'],
    unset: ['pause', '暂停自动识别'],
    never: ['minus', '一次性流量包，用完不恢复'],
  }[mode];
  return `<div class="rx-explain"><span>${I(icon,22)}</span>${text}</div>`;
}

function result(q) {
  if (q.invalid) return '<div class="rx-preview rx-invalid">请选择基准日并填写有效天数</div>';
  if (!q.reset) return '';
  const when = q.expired ? '套餐已到期' : q.early ? '套餐先到期' : `${q.days} 天后`;
  return `<section class="rx-preview ${q.early || q.expired ? 'rx-before' : ''}">
    <span>${I('calendar',17)}${dateText(q.reset)} 重置</span><b>${when}</b></section>`;
}

export function quotaAction(action, refresh) {
  const [, key, sid] = action.split(':');
  const s = vm.sources.find(row => row.id === decodeURIComponent(sid));
  if (!s || s.kind === 'manual') return;
  if (key === 'detail') return quotaDetail(s);

  const d = $('#resetEditor'), now = vm.status.now;
  const detail = $('#dialog[open] .rx-detailbox');
  const draft = { mode: 'auto', day: 1, interval: 30, anchor: '', ...s.reset_rule };
  let saving = false;
  function render(focus) {
    const q = quota(s, now, draft);
    const position = d.querySelector('.rx-editor-body')?.scrollTop || 0;
    const choices = Object.entries(modes).map(([k, label]) =>
      `<button data-mode="${k}" aria-pressed="${draft.mode === k}">${label}</button>`).join('');
    d.innerHTML = `<div class="rx-title"><div><h2 id="resetTitle">流量重置规则</h2>
      <p><i class="rx-dot" style="background:${s.color}"></i>${h(s.label)}${s.expiry === '—' ? '' : '　·　' + s.expiry + ' 到期'}</p></div>
      <button class="iconlink rx-close" data-cancel aria-label="关闭">${I('close',19)}</button></div>
      <div class="rx-editor-body"><div class="rx-group" role="group" aria-label="选择重置方式">${choices}</div>
      ${picker(draft,q)}<div id="rx-preview" aria-live="polite">${result(q)}</div></div>
      <div class="rx-commit"><small>${I('clock',14)}北京时间</small><div><button class="btn" data-cancel>取消</button>
      <button class="btn primary" data-save ${q.invalid ? 'disabled' : ''}>保存规则</button></div></div>`;
    d.querySelector('.rx-editor-body').scrollTop = position;
    if (focus) d.querySelector(focus)?.focus({preventScroll: true});
  }
  d.innerHTML = '';
  render();
  d.showModal();
  d.oncancel = e => { if (saving) e.preventDefault(); };
  d.oninput = e => {
    if (saving) return;
    const input = e.target;
    if (input.dataset.field === 'interval') draft.interval = input.valueAsNumber;
    if (input.dataset.field === 'anchor') draft.anchor = input.value;
    const q = quota(s, now, draft);
    d.querySelector('#rx-preview').innerHTML = result(q);
    d.querySelector('[data-save]').disabled = !!q.invalid;
    for (const b of d.querySelectorAll('[data-span]')) b.setAttribute('aria-pressed', +b.dataset.span === draft.interval);
  };
  d.onclick = async e => {
    const btn = e.target.closest('button');
    if (!btn || saving || btn.disabled) return;
    const a = btn.dataset;
    if ('cancel' in a) return d.close();
    if (a.mode) {
      draft.mode = a.mode;
      return render(`[data-mode="${a.mode}"]`);
    }
    if (a.day != null) {
      draft.day = +a.day;
      return render(`[data-day="${draft.day}"]`);
    }
    if (a.span) {
      draft.interval = +a.span;
      return render(`[data-span="${draft.interval}"]`);
    }
    if (!('save' in a)) return;
    const { mode, day, anchor, interval } = draft;
    const panel = d.querySelector('.rx-editor-body');
    const rule = mode === 'month' ? {mode, day} : mode === 'cycle' ? {mode, anchor, interval} : {mode};
    saving = true;
    panel.inert = true;
    btn.disabled = true;
    btn.textContent = '保存中…';
    try {
      await api('sources/reset', {source: s.id, revision: s.revision, rule});
    } catch (error) {
      saving = false;
      if (d.open && panel.isConnected) {
        render('[data-save]');
        const msg = document.createElement('div');
        msg.className = 'rx-error';
        msg.setAttribute('role', 'alert');
        msg.textContent = error.message;
        d.querySelector('.rx-commit').before(msg);
      }
      return;
    }
    if (panel.isConnected) d.close();
    if (detail?.isConnected) detail.innerHTML = quotaFacts({...s, reset_rule: rule});
    toast('流量重置规则已保存');
    await refresh(true);
  };
}
