import { $, api, h, toast } from './ui.js';
import * as view from './settings-view.js';
import { defaults, preferences, savePreferences } from './preferences.js';
import { nextFrame } from './resource-samples.js';
const dialog = $('#settingsDialog');
const source = $('#sourceDialog');
const body = () => $('#settingsBody');
const fields = ['enabled', 'sites', 'apps', 'helper'];
const privacyValues = (data) => Object.fromEntries(fields.map((key) => [key, data[key]]));
const exitValues = ({ auto, batch }) => ({ auto, batch });
const generalValues = ({ home, interval, reduce }) => ({ home, interval, reduce });
const defaultLog = { limit: 50, days: 14, level: 'info' };
let active, confirmation;
function dirty() {
  return Boolean(
    $('#personalKey')?.value ||
      (active?.initial && Object.keys(active.initial).some((k) => active.initial[k] !== active.draft[k])),
  );
}
function ask(info) {
  confirmation = info;
  dialog.classList.toggle('keyConfirm', active.part === 'sources');
  dialog.innerHTML = view.confirmContent(info, active);
  if (!dialog.open) dialog.showModal();
}
function leaveSettings() {
  if (!active) return true;
  if (active.saving || dirty()) {
    const next = location.hash;
    history.replaceState(null, '', active.hash);
    if (active.saving) toast(active.testing ? '正在测试数据源，请稍候' : '正在保存，请稍候');
    else ask({ kind: 'leave', next });
    return false;
  }
  clearTimeout(active.timer);
  dialog.close();
  source.close();
  source.replaceChildren();
  active = null;
  return true;
}
function paint() {
  const m = active;
  const focus = document.activeElement;
  const selector = ['setting', 'option', 'sel'].find((k) => focus?.dataset[k]);
  body().innerHTML = view[m.part]({ ...m, dirty: dirty() });
  if (selector) {
    const match = [...body().querySelectorAll('button,select')].find(
      (el) => el.dataset[selector] === focus.dataset[selector] && el.dataset.value === focus.dataset.value,
    );
    match?.focus({ preventScroll: true });
  }
}
function fail(error) {
  body().innerHTML = `<div class="panel empty">${h(error.message)} ${view.action('重新载入', 'retry', 'btn thin', 'refresh')}</div>`;
}
async function sample(m, manual = false) {
  clearTimeout(m.timer);
  if (m.request || document.hidden || (!manual && m.paused)) return;
  const version = m.generation;
  m.request = true;
  try {
    const { sample, sizes } = await api('settings/resources' + (manual ? '?refresh=1' : ''));
    if (m !== active || m.generation !== version) return;
    const frame = nextFrame(m.previous, sample);
    m.frames = m.frames.filter((x) => frame.time - x.time <= 300000).slice(-119);
    m.frames.push(frame);
    m.previous = sample;
    m.sizes = sizes;
    m.failed = false;
    paint();
  } catch (error) {
    if (m !== active || version !== m.generation) return;
    m.failed = true;
    m.previous = null;
    if (m.frames.length) paint();
    else fail(error);
  } finally {
    m.request = false;
    if (m === active && !m.paused && !document.hidden)
      m.timer = setTimeout(() => sample(m), version === m.generation ? 5000 : 0);
  }
}
function pause(paused) {
  const m = active;
  m.generation++;
  m.previous = null;
  clearTimeout(m.timer);
  if (!paused && !document.hidden) sample(m);
}
document.addEventListener('visibilitychange', () => {
  if (active?.part === 'resources') pause(active.paused);
  if (!document.hidden && active?.part === 'sources' && !active.editing && !dirty()) reloadSettings();
});
function receiveKeys(m, { keys: personal, builtin }) {
  const keys = { ...personal, ...builtin };
  m.keys = keys;
  for (const info of Object.values(keys)) {
    if (info.retry_after) info.retryAt = Date.now() + info.retry_after * 1000;
  }
  clearTimeout(m.timer);
  const waits = Object.values(keys).map((item) => item.retry_after).filter((n) => n > 0);
  if (waits.length) {
    m.timer = setTimeout(() => {
      if (active === m && !document.hidden && !dirty() && !m.editing) reloadSettings();
    }, Math.min(...waits) * 1000);
  }
}
function paintSource() {
  source.innerHTML = view.sourceDialog(active);
  if (!source.open) source.showModal();
  source.scrollTop = 0;
}
function openSource(provider, checkOnly = false) {
  const m = active;
  if (!source.open) m.trigger = document.activeElement?.dataset.setting;
  Object.assign(m, { provider, checkOnly, editing: false, feedback: '' });
  if (provider) {
    m.hash = '#settings/sources/' + provider;
    history.replaceState(null, '', m.hash);
  }
  paintSource();
}
function closeSource(discard = false) {
  if (!active || active.saving) return;
  if (!discard && dirty()) return ask({ kind: 'leave', next: 'dismiss' });
  const trigger = active.trigger;
  source.close();
  source.replaceChildren();
  Object.assign(active, { provider: null, checkOnly: false, editing: false, feedback: '', hash: '#settings/sources' });
  history.replaceState(null, '', active.hash);
  const button = [...body().querySelectorAll('[data-setting]')].find((el) => el.dataset.setting === trigger);
  button?.focus({ preventScroll: true });
  if (Object.values(active.keys).some((item) => item.retryAt <= Date.now())) reloadSettings();
}
source.addEventListener('cancel', (e) => {
  e.preventDefault();
  closeSource();
});
source.addEventListener('click', (e) => {
  if (e.target !== source) return;
  const r = source.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closeSource();
});
function keyError(message) {
  const feedback = $('#keyFeedback');
  if (!feedback) return toast(message);
  feedback.classList.add('warning');
  feedback.textContent = message;
}
async function load(m) {
  if (m.part === 'resources') return sample(m, true);
  const request = (m.loadId = (m.loadId || 0) + 1);
  try {
    if (m.part === 'general') m.initial = generalValues(preferences());
    else {
      const data = await api('settings/' + (m.part === 'sources' ? 'keys' : m.part));
      if (active !== m || m.loadId !== request || (!m.saving && dirty())) return;
      if (m.part === 'sources') {
        const changed = m.keys?.[m.provider]?.revision !== data.keys[m.provider]?.revision;
        if (changed) m.editing = false;
        m.feedback = '';
        receiveKeys(m, data);
        paint();
        // A busy lookup also returns 409. Keep the draft if the key hasn't changed.
        if (m.provider && (changed || !dirty())) paintSource();
        return;
      }
      if (m.part === 'logs') {
        m.logs = data.logs;
        m.initial = data.logs.policy;
      }
      if (m.part === 'privacy') m.initial = { ...data.settings, ...data.updates, recall: preferences().recall };
    }
    m.draft = { ...m.initial };
    paint();
  } catch (error) {
    if (active === m && m.loadId === request && !dirty()) fail(error);
  }
}
function mountSettings(back) {
  if (active) return;
  const [, part, id] = location.hash.split('/');
  active = {
    hash: location.hash,
    part: Object.hasOwn(view.categories, part) ? part : 'general',
    provider: part === 'sources' && Object.hasOwn(view.providers, id) ? id : null,
    fromReport: !!back,
    back,
    frames: [],
    generation: 0,
  };
  $('#page').innerHTML = view.settingsShell(active.part, active.fromReport);
  body().innerHTML = '<div role="status" class="panel empty">正在读取本机设置…</div>';
  load(active);
}
function reloadSettings() {
  if (!active || active.saving || dialog.open) return;
  if (dirty()) return toast('已保留尚未保存的更改');
  load(active);
}
function change(key, value) {
  active.draft[key] = ['limit', 'days', 'interval', 'batch'].includes(key)
    ? Number(value)
    : key === 'reduce'
      ? String(value) === 'true'
      : value;
  if (key === 'apps' && !value) active.draft.helper = false;
  paint();
}
function saveSuccess(m, text) {
  m.initial = { ...m.draft };
  paint();
  toast(text);
}
async function submit(kind, payload) {
  const m = active;
  if (!m || m.saving) return;
  let closeSourceAfterSave = false;
  m.saving = true;
  m.loadId++;
  body().inert = true;
  if (source.open) source.inert = true;
  try {
    if (kind === 'test') {
      m.testing = payload;
      paint();
      const revision = m.keys[payload].revision;
      receiveKeys(m, await api('settings/keys', { source: payload, revision, check: true }));
      return;
    }
    if (kind === 'verify' || kind === 'key' || kind === 'remove') {
      const input = $('#personalKey'), id = m.provider;
      const command = { source: id, revision: m.keys[id].revision };
      if (kind === 'verify') {
        command.verify = true;
        const button = source.querySelector('[data-setting="verify"]');
        button.setAttribute('aria-busy', 'true');
        button.lastChild.textContent = '验证中';
      } else if (kind === 'remove') command.remove = true;
      else command.key = input.value.trim();
      const data = await api('settings/keys', command);
      if (input) input.value = '';
      m.editing = false;
      receiveKeys(m, data);
      paint();
      if (kind === 'remove') {
        closeSourceAfterSave = true;
        return toast('已移除本机密钥');
      }
      m.feedback = kind === 'verify' ? view.checkFeedback(id, m.keys[id]) : '密钥已保存';
      return paintSource();
    }
    if (m.part === 'general') {
      savePreferences(m.draft, m.initial);
    } else if (m.part === 'privacy') {
      const serviceChange = fields.some((k) => m.initial[k] !== m.draft[k]);
      if (serviceChange) {
        const result = await api('settings/privacy', {
          expected: privacyValues(m.initial),
          settings: privacyValues(m.draft),
        });
        Object.assign(m.initial, result.settings);
      }
      if (m.initial.auto !== m.draft.auto || m.initial.batch !== m.draft.batch) {
        const { updates } = await api('settings/exits', {
          expected: exitValues(m.initial), settings: exitValues(m.draft),
        });
        Object.assign(m.initial, updates);
      }
      if (m.initial.recall !== m.draft.recall) {
        try {
          savePreferences({ recall: m.draft.recall }, m.initial);
        } catch (error) {
          paint();
          if (serviceChange) error.message = '用量设置已保存。' + error.message;
          throw error;
        }
      }
    } else if (m.part === 'logs') {
      const command = payload ?? { action: kind, revision: m.logs.revision, policy: m.draft };
      const data = await api('settings/logs', command);
      if (data.preview) return ask({ kind: 'logs', preview: data.preview, payload: command });
      m.logs = data.logs;
      m.draft = { ...m.logs.policy };
    }
    saveSuccess(m, kind === 'clean' ? '归档已清理' : '设置已保存');
  } catch (error) {
    if (error.status === 409) await load(m);
    if (kind === 'verify' && source.open) paintSource();
    keyError(error.message);
  } finally {
    m.saving = false;
    body().inert = false;
    source.inert = false;
    if (kind === 'test') {
      m.testing = null;
      paint();
      body().querySelector(`[data-setting="test:${payload}"]:enabled`)?.focus({ preventScroll: true });
    } else if (closeSourceAfterSave) closeSource(true);
    else if (source.open) {
      const target = source.querySelector('#personalKey, [data-setting="verify"]:enabled')
        || source.querySelector('.iconBtn');
      target?.focus({ preventScroll: true });
    }
  }
}
function go(dest) {
  if (dest === 'report') location.hash = active.back || 'report';
  else location.hash = 'settings/' + dest;
}
document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-setting],[data-option]');
  if (!el || !active || active.saving || el.disabled) return;
  if (el.dataset.option) return change(el.dataset.option, el.dataset.value);
  const [kind, dest] = el.dataset.setting.split(':');
  switch (kind) {
    case 'go':
      return go(dest);
    case 'subscriptions':
      return (location.hash = 'subscriptions');
    case 'history':
      return (location.hash = 'usage/settings');
    case 'reminders':
      return document.dispatchEvent(new Event('signalloft-reminders'));
    case 'pause':
      active.paused = !active.paused;
      pause(active.paused);
      return paint();
    case 'retry':
      return reloadSettings();
    case 'reset':
      active.draft = active.part === 'logs' ? { ...defaultLog } : generalValues(defaults);
      return paint();
    case 'toggle':
      return change(dest, !active.draft[dest]);
    case 'undo':
      active.draft = { ...active.initial };
      return paint();
    case 'save':
    case 'clean':
      return submit(kind);
    case 'test':
      return submit(kind, dest);
    case 'check':
    case 'manage':
      return openSource(dest, kind === 'check');
    case 'closeSource':
      return closeSource();
    case 'guide':
      return ask({ kind });
    case 'verify':
      return submit(kind);
    case 'replace':
    case 'cancelReplace':
      active.editing = kind === 'replace';
      active.feedback = '';
      paintSource();
      if (active.editing) $('#personalKey').focus();
      else $('[data-setting="replace"]').focus();
      return;
    case 'remove':
      return ask({ kind });
    case 'cancel':
      return dialog.close();
    case 'confirm': {
      const { kind: action, next, payload, preview } = confirmation;
      dialog.close();
      if (action === 'leave') {
        if (next === 'dismiss') return closeSource(true);
        if ($('#personalKey')) $('#personalKey').value = '';
        active.draft = { ...active.initial };
        location.hash = next;
      } else if (action === 'logs') submit(payload.action, { ...payload, confirm: preview.confirm });
      else submit('remove');
    }
  }
});
document.addEventListener('change', (e) => {
  if (e.target.dataset.sel && active) change(e.target.dataset.sel, e.target.value);
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'personalKey')
    e.target.form.querySelector('[type=submit]').disabled = !e.target.value.trim();
});
document.addEventListener('submit', (e) => {
  if (e.target.id !== 'settingsKeyForm') return;
  e.preventDefault();
  if (!/^[A-Za-z0-9._~+=/-]{8,256}$/.test($('#personalKey').value.trim()))
    return keyError('请输入 8–256 位密钥，不含空格或 Bearer 前缀');
  submit('key');
});
window.addEventListener('beforeunload', (event) => {
  if (active && (dirty() || active.saving)) {
    event.preventDefault();
    event.returnValue = true;
  }
});
window.addEventListener('pagehide', () => {
  if ($('#personalKey')) $('#personalKey').value = '';
});

export { mountSettings, leaveSettings, reloadSettings };
