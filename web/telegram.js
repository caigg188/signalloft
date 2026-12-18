import { $, vm, api, toast } from './ui.js';
import { contactId, contactProfile, renderTelegram } from './telegram-view.js';

const request = (action, body) => api('telegram/' + action, body, 60000);

export function reminderDialog(refresh) {
  const dialog = $('#tgDialog');
  const info = vm.status.reminders;
  if (!info?.channel) return toast('通知服务暂不可用，请稍后重试');
  if (dialog.open) return;
  const first = info.channel.source === 'off' && !info.channel.broken;
  const s = {
    info,
    first,
    screen: first ? 'start' : 'manage',
    mode: 'auto',
    returning: '',
    draft: null,
    results: [],
    custom: -1,
    plan: null,
    removeIndex: 0,
  };
  const root = document.createElement('div');
  root.className = 'tgRoot';
  dialog.replaceChildren(root);
  const find = (selector) => root.querySelector(selector);
  const ac = new AbortController(),
    { signal } = ac;
  let busy = false,
    pollTimer,
    previewTimer,
    serial = 0,
    expires = 0,
    cooldown = 0,
    previous = '',
    suspendedInput = null;
  const version = () => ({ revision: s.info.revision });
  const session = () => ({ session: s.draft?.session || '' });
  const draftRequest = (action, p = {}) => request(action, { ...session(), ...p });

  function resetRules() {
    const { settings: p, channel: c } = s.info;
    s.days = p.days.slice();
    s.pct = p.percent;
    s.switches = [(s.first || p.enabled) && p.expiry, (s.first || p.enabled) && p.traffic, c.refresh, c.google];
    if ((s.first || c.broken) && !s.switches.some(Boolean)) s.switches = [true, true, false, false];
    s.custom = -1;
  }
  function notice(text = '') {
    const dest = find('.tgError');
    if (!dest || signal.aborted) return;
    dest.hidden = !text;
    dest.textContent = text;
    if (text) dest.scrollIntoView({ block: 'nearest' });
  }
  function rules() {
    const [expiry, traffic, refresh, google] = s.switches;
    return {
      ...version(),
      ...session(),
      refresh,
      google,
      resume: s.returning === 'resume',
      settings: {
        enabled: expiry || traffic,
        expiry,
        traffic,
        days: s.days.length ? s.days : s.info.settings.days,
        percent: s.pct,
      },
    };
  }
  function preview() {
    const id = ++serial;
    clearTimeout(previewTimer);
    const save = find('[data-go=save]'),
      impact = find('#tgImpact');
    if (!save) return;
    save.disabled = true;
    s.plan = null;
    if (!s.switches.some(Boolean)) {
      impact.textContent = s.first ? '请至少选择一项提醒' : '请至少选择一项提醒，或返回管理页暂停全部通知';
      return;
    }
    if (s.switches[0] && !s.days.length) {
      impact.textContent = '请至少选择一个提前天数';
      return;
    }
    if (s.custom !== -1) {
      impact.textContent = '请确认自定义数值，或选择已有档位';
      return;
    }
    previewTimer = setTimeout(async () => {
      try {
        const plan = await request('preview', rules());
        if (signal.aborted || id !== serial) return;
        s.plan = plan;
        const counts = plan.counts,
          sum = counts.reduce((a, b) => a + b, 0);
        const note =
          s.info.channel.paused && !s.info.channel.broken && s.returning !== 'resume'
            ? '保持暂停，当前不会自动发送'
            : '预计立即发送 ' +
              sum +
              ' 条' +
              (sum && counts.length > 1 ? '（各账号 ' + counts.join('、') + ' 条）' : '');
        impact.textContent = [
          note,
          plan.next && s.switches[0] ? '下次到期提醒 ' + plan.next : '',
          ...plan.missing,
        ]
          .filter(Boolean)
          .join(' · ');
        save.disabled = false;
      } catch (err) {
        if (id === serial && !signal.aborted) {
          impact.textContent = '当前无法预估，保存前请重试';
          notice(err.message);
        }
      }
    }, 130);
  }
  function input() {
    const valid = {
      begin: !!find('#tgSecret')?.value.trim(),
      recipient: /^[1-9][0-9]{0,15}$/.test(find('#tgChat')?.value.trim() || ''),
      verify: /^\d{6}$/.test(find('#tgPin')?.value || ''),
    };
    for (const [key, ok] of Object.entries(valid)) {
      const b = find('[data-go=' + key + ']');
      if (b) b.disabled = !ok;
    }
  }
  function countdown() {
    const time = find('#tgTime');
    if (time) {
      const left = Math.max(0, Math.ceil((expires - Date.now()) / 1000));
      time.textContent = [Math.floor(left / 60), left % 60].map((x) => String(x).padStart(2, '0')).join(':');
      if (!left && !busy) {
        go('expired');
        return;
      }
    }
    const resend = find('[data-go=resend],[data-go=challenge]');
    if (resend) {
      const wait = Math.ceil((cooldown - Date.now()) / 1000);
      resend.disabled = wait > 0;
      if (!resend.dataset.label) resend.dataset.label = resend.textContent;
      if (wait > 0 || resend.dataset.waiting) {
        resend.textContent = wait > 0 ? '请等待 ' + wait + ' 秒' : resend.dataset.label;
        resend.dataset.waiting = wait > 0 ? '1' : '';
      }
    }
  }
  // Replace just the photo and name. Late results must not take focus from an ID or rule.
  function showProfile(index, entry) {
    const bot = index === null;
    const row = bot ? '.botIdentity' : `[data-contact="${index}"]`;
    if (bot) s.bot = entry;
    else {
      s.contacts[index] = entry;
      const id = find(row + ' span.identityId');
      if (id) id.outerHTML = contactId(entry, index);
    }
    const profile = find(row + ' .contactProfile');
    if (profile) profile.innerHTML = contactProfile(entry, bot ? s.info.channel : null);
  }

  async function loadContacts(proof, force = false) {
    if (s.contactProof !== proof) {
      s.contacts = s.bot = null;
      s.contactProof = proof;
    }
    s.loadingProfiles = true;
    const current = () => !signal.aborted && proof === s.info.testProof && proof === s.contactProof;
    const button = find('.syncProfiles');
    if (button) {
      button.setAttribute('aria-disabled', 'true');
      button.classList.remove('feedback');
      button.querySelector('span').textContent = '刷新中…';
    }
    let message = '暂未更新';
    try {
      const { bot, people } = await request('contacts', { proof });
      if (!current() || people.length !== s.info.channel.people.length) return;
      s.contacts = people;
      const tasks = [null, ...people.keys()].map(async (index) => {
        const isBot = index === null;
        const entry = isBot ? bot : people[index];
        showProfile(index, entry);
        if (!force && !entry.refresh) return true;
        const args = { proof, refresh: force };
        if (!isBot) args.index = index;
        const data = await request(isBot ? 'bot' : 'profile', args).catch(() => null);
        if (!data || !current() || s.contacts !== people || (!isBot && data.person.id !== entry.id)) return false;
        showProfile(index, isBot ? data.bot : data.person);
        return !data.incomplete;
      });
      const results = await Promise.all(tasks);
      if (results.every(Boolean)) message = '已刷新';
      else if (results.some(Boolean)) message = '部分未更新';
    } catch (err) {
      if (current() && s.screen === 'manage') notice(err.message);
    } finally {
      if (current()) {
        s.loadingProfiles = false;
        const refresh = find('.syncProfiles');
        if (refresh) {
          refresh.removeAttribute('aria-disabled');
          if (force) {
            const label = refresh.querySelector('span');
            label.textContent = message;
            refresh.classList.add('feedback');
            setTimeout(() => {
              if (label.textContent !== message) return;
              refresh.classList.remove('feedback');
              label.textContent = '刷新资料';
            }, 2400);
          }
        }
      }
    }
  }
  function draw(focus) {
    if (signal.aborted) return;
    if (s.screen === 'manage' && s.info.ready && s.info.testProof !== s.contactProof)
      loadContacts(s.info.testProof);
    clearTimeout(pollTimer);
    clearTimeout(previewTimer);
    serial++;
    dialog.classList.toggle('wide', s.first);
    dialog.setAttribute('closedby', s.first ? 'closerequest' : 'any');
    root.dataset.view = s.screen;
    const scroll = find('.tgBody')?.scrollTop || 0;
    root.innerHTML = renderTelegram(s);
    const body = find('.tgBody');
    if (body && focus) body.scrollTop = scroll;
    if (!focus) dialog.scrollTop = 0;
    if (s.screen === 'rules') preview();
    if (s.screen === 'pair') schedule(100);
    input();
    countdown();
    const el = focus ? find(focus) : find('h1,h2');
    if (el) {
      if (!focus) el.tabIndex = -1;
      el.focus({ preventScroll: true });
    }
  }
  function go(screen) {
    s.screen = screen;
    s.custom = -1;
    draw();
  }
  function receive(response) {
    if (signal.aborted) {
      if (response.session) request('cancel', { session: response.session }).catch(() => {});
      return;
    }
    s.draft = response;
    s.mode = response.dedicated ? 'auto' : 'manual';
    expires = Date.now() + response.seconds * 1000;
    if (response.cooldown) cooldown = Date.now() + response.cooldown * 1000;
    go(response.stage === 'verified' ? 'rules' : response.stage);
  }
  function schedule(ms) {
    const id = serial;
    pollTimer = setTimeout(async () => {
      if (signal.aborted || busy || s.screen !== 'pair' || id !== serial) return;
      try {
        const r = await draftRequest('poll');
        if (id !== serial || signal.aborted || s.screen !== 'pair') return;
        if (r.stage === 'waiting') schedule(r.delay * 1000);
        else receive(r);
      } catch (err) {
        if (id === serial && !signal.aborted) notice(err.message + '。请重新生成链接或手动填写私聊 ID。');
      }
    }, ms);
  }
  function cancel() {
    if (s.draft) draftRequest('cancel').catch(() => {});
    s.draft = null;
  }
  function manage() {
    s.first = false;
    s.returning = '';
    cancel();
    resetRules();
    go('manage');
  }
  function dismiss() {
    if (s.screen === 'discard') return resumeEditing();
    if (['manage', 'success'].includes(s.screen)) return dialog.close();
    if (['test', 'testresult', 'remove', 'disconnect'].includes(s.screen)) return manage();
    if (s.draft || find('#tgSecret')?.value || s.screen === 'rules') {
      previous = s.screen;
      suspendedInput = find('#tgSecret,#tgChat,#tgPin');
      return go('discard');
    }
    if (s.first) dialog.close();
    else manage();
  }
  function resumeEditing() {
    go(previous);
    if (suspendedInput) {
      const target = find('#' + suspendedInput.id);
      if (target) target.value = suspendedInput.value;
      suspendedInput = null;
      input();
    }
  }
  async function publish(action, params) {
    const data = await request(action, { ...version(), ...params });
    if (signal.aborted) return;
    // Keep the opener in the page until close. cleanup refreshes the subscription list.
    s.info = vm.status.reminders = data.reminders;
    s.draft = null;
    if (action === 'disconnect') {
      dialog.close();
      toast('已断开 Telegram 连接');
      return;
    }
    if (s.first) return go('success');
    manage();
  }
  function adjust(key) {
    if (key.startsWith('toggle')) {
      const i = +key.at(-1);
      s.switches[i] = !s.switches[i];
      s.custom = -1;
    } else if (key.startsWith('custom')) {
      s.custom = +key.at(-1);
      draw('#optval');
      return;
    } else {
      if (key === 'optok') {
        const n = Number(find('#optval').value);
        if (!Number.isInteger(n) || n < 1 || n > (s.custom ? 99 : 90)) return notice('请输入范围内的整数');
        key = (s.custom ? 'pct' : 'day') + n;
      }
      const value = +key.slice(3);
      if (key.startsWith('pct')) s.pct = value;
      else if (s.days.includes(value)) s.days = s.days.filter((d) => d !== value);
      else if (s.days.length === 3) return notice('最多可选 3 档，请先取消一档');
      else s.days.push(value);
      s.days.sort((a, b) => b - a);
      s.custom = -1;
    }
    draw('[data-go="' + key + '"]');
  }
  async function act(key) {
    if (key === 'dismiss') return dismiss();
    if (key === 'continue') return resumeEditing();
    if (key === 'abandon') {
      suspendedInput = null;
      if (s.first) return dialog.close();
      return manage();
    }
    if (key === 'manage') return manage();
    if (key === 'profiles') {
      if (!s.loadingProfiles) loadContacts(s.info.testProof, true);
      return;
    }
    if (key.startsWith('copy')) {
      const button = find('[data-go=' + key + ']');
      try {
        await navigator.clipboard.writeText(s.contacts[+key.at(-1)].id);
      } catch {
        return notice('无法写入剪贴板，请选中 ID 手动复制');
      }
      button.classList.add('copied');
      button.title = '已复制';
      setTimeout(() => {
        button.classList.remove('copied');
        button.title = '复制 ID';
      }, 1600);
      return;
    }
    if (key === 'command') {
      await navigator.clipboard.writeText('/newbot');
      return notice('已复制 /newbot');
    }
    if (key === 'paste') {
      const inputEl = find('#tgSecret');
      try {
        inputEl.value = (await navigator.clipboard.readText()).trim().slice(0, 185);
        input();
      } catch {
        notice('请在输入框中手动粘贴 Token');
      }
      return;
    }
    if (key === 'help')
      return notice('请重新打开本次链接并点「开始」。无法自动识别时，可手动填写个人私聊 ID。');
    if (key === 'idhelp') {
      find('#idhelp').hidden = !find('#idhelp').hidden;
      return;
    }
    if (key.startsWith('mode')) {
      const token = find('#tgSecret').value;
      s.mode = key === 'mode0' ? 'auto' : 'manual';
      draw();
      find('#tgSecret').value = token;
      return input();
    }
    if (key === 'begin' || key === 'add') {
      if (key === 'add') {
        s.returning = 'add';
        s.mode = s.info.channel.dedicated ? 'auto' : 'manual';
      }
      const params =
        key === 'add' ? { add: true } : { token: find('#tgSecret').value.trim(), dedicated: s.mode === 'auto' };
      if (find('#tgSecret')) find('#tgSecret').value = '';
      input();
      notice('正在验证机器人…');
      return receive(await request('begin', { ...version(), ...params }));
    }
    if (key === 'restart') {
      cancel();
      if (s.returning === 'add') return manage();
      go(s.first ? 'start' : 'rotate');
      return;
    }
    if (key === 'again') key = s.mode === 'auto' ? 'link' : 'manual';
    if (key === 'manual' || key === 'link') return receive(await draftRequest(key));
    if (key === 'recipient') {
      const chat = find('#tgChat').value.trim();
      return receive(await draftRequest(key, { chat }));
    }
    if (key === 'challenge' || key === 'resend') {
      notice('正在向此账号发送验证消息…');
      return receive(await draftRequest('challenge', { confirm: true }));
    }
    if (key === 'verify') return receive(await draftRequest('verify', { pin: find('#tgPin').value }));
    if (key === 'rotate') {
      s.returning = 'rotate';
      s.mode = 'auto';
      return go('rotate');
    }
    if (key === 'edit' || key === 'resume') {
      s.returning = key;
      return go('rules');
    }
    if (key === 'save') {
      if (!s.plan) return;
      return publish('save', { ...rules(), proof: s.plan.proof });
    }
    if (key === 'pause') return publish('pause', { confirm: true });
    if (key === 'disconnect' || key === 'test') return go(key);
    if (key.startsWith('remove')) {
      s.removeIndex = +key.at(-1);
      return go('remove');
    }
    if (key === 'yes' || key === 'retryone') {
      if (s.screen === 'disconnect' || s.screen === 'remove')
        return publish(s.screen, { confirm: true, ...(s.screen === 'remove' ? { index: s.removeIndex } : {}) });
      notice('正在发送测试消息…');
      s.results = (
        await request('test', {
          ...version(),
          proof: s.info.testProof,
          confirm: true,
          failedOnly: key === 'retryone',
        })
      ).results;
      return go('testresult');
    }
    adjust(key);
  }
  async function run(key) {
    if (busy || signal.aborted) return;
    busy = true;
    notice();
    const mutation = ['link', 'manual', 'again', 'restart', 'dismiss'].includes(key);
    if (mutation) {
      serial++;
      clearTimeout(pollTimer);
    }
    root.setAttribute('aria-busy', 'true');
    try {
      await act(key);
    } catch (err) {
      if (key === 'save' && s.screen === 'rules') preview();
      notice(err.message);
    } finally {
      busy = false;
      root.removeAttribute('aria-busy');
    }
  }
  const on = (type, fn) => dialog.addEventListener(type, fn, { signal });
  on('cancel', (e) => {
    e.preventDefault();
    run('dismiss');
  });
  on('input', input);
  dialog.addEventListener('error', (e) => {
    if (e.target.matches('.portrait img')) e.target.remove();
  }, { capture: true, signal });
  on('keydown', (e) => {
    if (e.key !== 'Enter' || e.isComposing) return;
    const key = { tgSecret: 'begin', tgChat: 'recipient', tgPin: 'verify', optval: 'optok' }[e.target.id];
    if (key) {
      e.preventDefault();
      find('[data-go=' + key + ']')?.click();
    }
  });
  on('click', (e) => {
    const button = e.target.closest('[data-go]');
    if (button && !button.disabled) run(button.dataset.go);
  });
  const ticker = setInterval(countdown, 1000);
  async function cleanup() {
    if (signal.aborted) return;
    ac.abort();
    suspendedInput = null;
    clearInterval(ticker);
    clearTimeout(pollTimer);
    clearTimeout(previewTimer);
    cancel();
    dialog.replaceChildren();
    const returnFocus = document.activeElement?.matches('[data-act="reminders"]');
    await refresh();
    if (returnFocus && !dialog.open && document.activeElement === document.body)
      $('[data-act="reminders"]')?.focus({ preventScroll: true });
  }
  on('close', cleanup);
  window.addEventListener(
    'pagehide',
    () => {
      dialog.close();
      cleanup();
    },
    { signal },
  );
  resetRules();
  draw();
  dialog.showModal();
}
