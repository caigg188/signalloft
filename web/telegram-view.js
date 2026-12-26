import { brand, I, h, stamp } from './ui.js';
import { tg } from './flow.js';

const flight = () =>
  `<svg class="flight" aria-hidden="true" viewBox="0 0 220 116"><g fill="none" stroke="#8fafef" stroke-linecap="round" stroke-width="1.8"><circle cx="14" cy="88" r="4"/><path stroke-dasharray="3 6" d="M18 88C62 112 101 48 63 50C36 52 56 120 138 62"/></g><g transform="translate(95 20) rotate(-6 45 45)"><path fill="#3166ef" d="M7 25 110 0 72 78 42 50Z"/><path fill="#92b9ff" d="M7 25 110 0 42 40Z"/><path fill="#183fb4" d="M42 40 110 0 54 49 47 70Z"/><path fill="#5d94fd" d="M47 70 54 49 62 58Z"/><path fill="#477ffa" d="M54 49 110 0 72 78Z"/></g></svg>`;
const control = (label, key, cls = 'link', icon = '', after = '', extra = '') =>
  `<button type="button" class="${cls}" data-go="${key}" ${extra}>${icon ? I(icon, 16) : ''}${label}${after ? I(after, 16) : ''}</button>`;
const action = (t, k, ic = '', end = '', extra = '') => control(t, k, 'btn primary', ic, end, extra);
const sub = (t, k, ic = '') => control(t, k, 'btn', ic);
const smallLink = (t, k, ic = '') => control(t, k, 'link muted', ic);
const row = (t, r) => `<div class="line"><span>${t}</span>${r}</div>`;
const badge = (t, c = 'cool') => `<span class="chip ${c}">${t}</span>`;
const hint = (t, ico = 'lock') => `<div class="smallnote">${I(ico, 15)}<span>${t}</span></div>`;
const warn = (title, ex) =>
  `<div class="caution" role="alert">${I('info', 18)}<div><b>${title}</b><p>${ex}</p></div></div>`;
const closeBtn = () => control('', 'dismiss', 'tclose', 'x', '', 'aria-label="关闭设置"');
const labels = ['连接机器人', '验证收件人', '设置提醒'];
const tgTop = (t, exit) =>
  `<header class="top ttop"><div class="wrap">${brand}<span class="divider"></span><b>${t}</b><div class="flex"></div>${exit}</div></header>`;
function progress(arr, n) {
  return `<div class="tsteps">${arr.map((title, i) => `<div class="tstep ${i < n ? 'passed' : i === n ? 'now' : ''}"><span>${i < n ? I('check', 16) : i + 1}</span><b>${title}</b></div>`).join('')}</div>`;
}

const states = { sent: 'Telegram 已接受', retry: '待重试', failed: '发送失败', unknown: '发送结果未知' };
function qr(matrix) {
  if (!matrix) return '';
  const path = matrix
    .flatMap((line, y) => Array.from(line, (bit, x) => (bit === '1' ? `M${x} ${y}h1v1h-1Z` : '')))
    .join('');
  return `<svg class="qrcode" role="img" aria-label="本次配对二维码" shape-rendering="crispEdges" viewBox="-4 -4 ${matrix.length + 8} ${matrix.length + 8}"><path fill="#122e50" d="${path}"/></svg>`;
}

export function contactProfile(p, botChannel = null) {
  const named = p.name && !/^私聊账号(?: [12])?$/.test(p.name);
  const fallback = named ? h([...p.name][0]) : botChannel ? tg(26) : I('person', 19);
  const photo = /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/.test(p.avatar)
    ? `<img alt="" src="${p.avatar}">`
    : '';
  const portrait = `<span class="portrait" aria-hidden="true">${fallback}${photo}</span>`;
  const mode = botChannel?.source === 'managed'
    ? `<span class="botMode">${botChannel.dedicated ? '专用' : '仅发送'}</span>`
    : '';
  const label = p.name || (botChannel ? 'Telegram 机器人' : '私聊账号');
  return `${botChannel ? `<span class="botPortrait">${portrait}${named || photo ? tg(18) : ''}</span>` : portrait}
<div class="primaryInfo"><h3 dir="auto">${h(label)}</h3>${mode}
${p.username ? `<span class="handle" dir="ltr">@${h(p.username)}</span>` : ''}</div>`;
}

export function contactId(p, index) {
  if (!p.id) return `<span class="identityId">ID 尾号 ${h(p.suffix)}</span>`;
  const id = h(p.id);
  return `<button type="button" class="identityId" data-go="copy${index}"
    aria-label="复制收件人 ID ${id}" title="复制 ID">ID <b>${id}</b>${I('copy', 14)}${I('check', 14)}</button>`;
}

export function renderTelegram(s) {
  const { screen, mode, info, draft, days, pct, switches, returning, custom, plan, results, removeIndex } = s;
  const c = info.channel,
    legacy = c.source === 'external',
    paused = c.paused;
  const first = s.first,
    accountCount = draft?.people?.length ?? c.people.length;
  const bot = () => '@' + h(draft?.username || c.username);

  const actionLabels = {
    start: '连接 Telegram 机器人',
    rotate: '更换机器人',
    pair: '在 Telegram 中点「开始」',
    expired: '配对链接已过期',
    candidate: '确认收件人',
    code: '输入私聊中的验证码',
    manual: '手动填写私聊 ID',
    webhook: '用已有机器人接收提醒',
    conflict: '手动填写私聊 ID',
    blocked: '暂时无法发送验证消息',
    unknown: '请先检查 Telegram 私聊',
    rules: '选择要接收的提醒',
    disconnect: '断开 Telegram 连接？',
    remove: '移除这位收件人？',
    test: '发送测试消息？',
    testresult: '测试结果',
    discard: '放弃本次设置？',
  };
  const titleText = () => actionLabels[screen];
  const current = () =>
    ['start', 'rotate'].includes(screen)
      ? 0
      : [
            'pair',
            'candidate',
            'code',
            'manual',
            'conflict',
            'webhook',
            'expired',
            'blocked',
            'unknown',
          ].includes(screen)
        ? 1
        : screen === 'rules'
          ? 2
          : screen === 'success'
            ? 3
            : -1;

  const person = (p, side) => `<div class="person acct"><div class="avatar">${I('person', 18)}</div>
<div class="flex"><h3>${h(p.name)}</h3><small>私聊　•••• ${h(p.suffix)}</small></div>${side}</div>`;
  const contact = (index, side = '', detail = '') => {
    const p = s.contacts?.[index] || c.people[index];
    return `<div class="person acct contact" data-contact="${index}">
<div class="contactProfile">${contactProfile(p)}</div>${contactId(p, index)}
${side ? `<div class="side">${side}</div>` : ''}
${detail ? `<span class="accountState">${detail}</span>` : ''}</div>`;
  };
  const ok = (t) => `<span class="vok">${I('good', 16)} ${t}</span>`;
  const botrow = () => `<div class="person softrow">${tg(38)}<div class="flex">
<h3>${bot()}</h3><small>${mode === 'manual' || ['manual', 'conflict', 'webhook'].includes(screen) ? '仅发送消息' : 'SignalLoft 专用机器人'}</small></div>
${ok('已验证')}</div>`;
  const father = `<a href="https://t.me/BotFather" target="_blank" rel="noopener noreferrer" class="link">打开 @BotFather ${I('upRight', 15)}</a>`;
  function connect() {
    const isnew = mode === 'auto';
    return `${first ? `<div class="introhead"><div><h1>${titleText()}</h1><p class="lede">一个 Telegram 账号就能接收订阅提醒。</p></div>${flight()}</div>` : ''}
 ${returning === 'rotate' ? hint('保存后才会替换当前连接。换用不同机器人时，需重新验证收件人。', 'refresh') : ''}
 <div class="selectmode">${['新建专用 Bot', '复用已有 Bot'].map((v, i) => `<button data-go="mode${i}" aria-pressed="${i === 0 ? isnew : !isnew}">${v}</button>`).join('')}</div>
 ${
   isnew
     ? `<div class="how"><div class="howhead">${I('msg', 17)}<b>在 Telegram 创建专用机器人</b><div class="flex"></div>${father}</div>
 <ol><li>发送 <button data-go="command" class="cmd">/newbot ${I('copy', 13)}</button>，按提示填写名称，如「我的订阅助手」。</li>
 <li>取一个以 <code>bot</code> 结尾的用户名，如 <code>signalloft_demo_bot</code>。</li>
 <li>复制 <b>HTTP API Token</b>，粘贴到下方。</li></ol></div>
 ${hint('自动配对会临时读取消息，可能中断其他服务的轮询。共用机器人请选择「复用已有 Bot」。', 'info')}`
     : `<div class="how"><b>保留现有服务的消息接收方式</b><p>在 @BotFather 的 /mybots 中选中机器人，复制 API Token。复用模式只发送消息，需提供私聊 ID。</p>${father}</div>`
 }
 <div class="inputtitle"><label for="tgSecret">Bot Token</label>${control('粘贴', 'paste', 'link', 'copy')}</div>
 <div class="controlfield">${I('key', 18)}<input type="password" id="tgSecret" autocomplete="off" maxlength="185" spellcheck="false" placeholder="粘贴 @BotFather 提供的 Token"></div>
 ${hint('Token 仅保存在本机，请勿分享或提交到 GitHub。')}`;
  }
  function recipient() {
    const open = screen === 'pair',
      unknown = screen === 'unknown';
    const lead = {
      pair: '用接收提醒的账号打开机器人，完成后请回到这里。',
      expired: '本次配对已停止。重新生成后，请使用新链接。',
      manual: '先向机器人发送 /start，再填写你自己的数字 ID。',
      webhook: '检测到 Webhook。为保留原服务的消息，改用手动验证。',
      conflict: '机器人有其他接收程序或待处理消息，已停止读取。',
      candidate: '请核对昵称和 ID 尾号。验证消息不会包含任何订阅内容。',
      code: '查看机器人发来的验证消息，输入其中的 6 位数字。',
      unknown: '上次请求超时，消息可能已发送。系统不会自动重发。',
      blocked: '请检查本机网络，并确认已在 Telegram 中解除屏蔽并向机器人发送 /start。',
    }[screen];
    let body = first
      ? `<h1>${titleText()}</h1><p class="lede">${lead}</p>${botrow()}`
      : `<p class="bd">${lead}</p>`;
    if (open || screen === 'expired')
      return (
        body +
        `<div class="pairing"><div class="qrbox ${open ? '' : 'stale'}">${open ? qr(draft.qr) : I('clock', 56)}<span>${open ? '手机扫码' : '已失效'}</span></div>
 <div class="paircopy"><div class="offline">${open ? '<i></i>等待点击「开始」' : '链接已失效'}</div><p>${open ? '链接仅供本次使用，请勿转发。' : '旧链接无法再用于配对。'}</p>
 ${open ? `<a class="btn primary" target="_blank" rel="noreferrer noopener" href="${h(draft.url)}">${I('msg', 16)}打开 Telegram ${I('upRight', 16)}</a>` : action('生成新链接', 'link', 'refresh')}
 ${open ? `<small class="countdown">${I('clock', 14)} <b id="tgTime"></b> 后过期　${control('重新生成', 'link')}</small>` : ''}</div></div>
 ${hint('仅在配对时读取消息，验证后只发送通知。', 'shield')}`
      );
    if (['webhook', 'manual', 'conflict'].includes(screen))
      return (
        body +
        `${screen === 'webhook' ? warn('保留原有 Webhook', '不会删除回调，也不会读取这个机器人的消息。') : ''}
 <div class="inputtitle"><label for="tgChat">私聊 ID</label>${control('在哪里找？', 'idhelp', 'link', 'question')}</div>
 <div class="controlfield">${I('person', 17)}<input id="tgChat" inputmode="numeric" autocomplete="off" maxlength="16" placeholder="填写个人数字 ID"></div>
 <p id="idhelp" hidden>在你已信任的 Bot 服务中查看个人 Chat ID。没有 ID 时，可返回创建专用 Bot 自动识别。</p>
 ${hint('请先私聊机器人发送 /start。请勿填入群组 ID、手机号或用户名。', 'info')}`
      );
    body += `<div class="confirmrec">${person(draft.person, badge(screen === 'candidate' ? '待确认' : '待验证', 'warm'))}</div>`;
    if (screen === 'candidate')
      return (
        body +
        `<div class="mailpreview"><div class="line"><b>验证消息预览</b><small>仅发送 1 条</small></div>
 <div class="msgsample"><b>SignalLoft · 收件人验证</b><p>你的验证码是 <code>••••••</code>，5 分钟内有效。<br>仅在本机 SignalLoft 面板输入，请勿转发。</p></div></div>`
      );
    if (screen === 'blocked') return body + warn('未能发送验证消息', '只在你确认后重试。也可以更换收件人。');
    return (
      body +
      `${unknown ? warn('发送结果未知', '若已收到验证码，可直接填写。否则请在冷却结束后手动重发。') : ''}
 <div class="inputtitle"><label for="tgPin">6 位验证码</label>${control('重新发送', 'resend', 'link')}</div>
 <input id="tgPin" class="otpfield" maxlength="6" inputmode="numeric" autocomplete="one-time-code" placeholder="······">
 ${hint('5 分钟内有效，请勿填写 Telegram 登录验证码。', 'clock')}`
    );
  }

  const namesR = ['到期提醒', '流量提醒', '刷新失败与恢复', 'Google 检测异常与恢复'];
  const iconsR = ['calendar', 'gauge', 'refresh', 'pulse'];
  const toggler = (i) =>
    `<button aria-label="${namesR[i]}" aria-checked="${switches[i]}" class="flip" role="switch" data-go="toggle${i}"><span></span></button>`;
  const rlabel = (i) =>
    [
      days.length ? '提前 ' + days.join('、') + ' 天 · 北京时间 09:00' : '请至少选择 1 天',
      '剩余 ≤ ' + pct + '% · 刷新后判断',
      '需要核对时立即通知，其他失败连续 2 次后通知，恢复后提醒',
      '只通知检测结果，不会开启定时检测',
    ][i];
  function choices(i) {
    const d = i === 0,
      set = d
        ? [...new Set([7, 3, 1, ...days])].sort((a, b) => b - a)
        : [...new Set([5, 10, 20, pct])].sort((a, b) => a - b);
    return `<div class="opts">${set
      .map((n) => {
        const pressed = d ? days.includes(n) : n === pct;
        return `<button data-go="${d ? 'day' : 'pct'}${n}" aria-pressed="${pressed}">${pressed ? I('check', 14) : ''}${n}${d ? ' 天' : '%'}</button>`;
      })
      .join(
        '',
      )}${custom === i ? `<span class="optcustom"><input id="optval" inputmode="numeric" placeholder="${d ? '1–90' : '1–99'}" maxlength="2">${control('', 'optok', 'link', 'check', '', 'aria-label="确定"')}</span>` : control('自定义', 'custom' + i, 'more', 'plus')}</div>`;
  }
  function configRules() {
    return `${first ? `<div class="line"><h1>${titleText()}</h1><span class="vok">${I('good', 17)} ${accountCount} 位收件人已验证</span></div>` : ''}<div class="ruleslist">${namesR
      .map(
        (x, i) => `<div class="tgRule"><div class="line"><h3>${I(iconsR[i], 18)} ${x}</h3>${toggler(i)}</div>
${switches[i] && i < 2 ? choices(i) : ''}<p>${rlabel(i)}</p></div>`,
      )
      .join('')}</div>

<div class="impact" role="status">${I('bell', 17)}<div id="tgImpact">正在预估…</div></div>
${returning === 'rotate' ? warn('保存后将使用以下收件人', draft.people.map((p) => h(p.name) + ' · ' + h(p.suffix)).join('，') + '。未列出的原账号将停止接收提醒。') : ''}
${hint('通知可能包含订阅来源名称、到期时间和剩余流量。', 'info')}`;
  }
  function success() {
    const total = plan.counts.reduce((x, y) => x + y, 0);
    return `<div class="donehero"><div class="sentmark">${tg(54)}<i>${I('check', 15)}</i></div><h1>Telegram 提醒已开启</h1>
 <p class="lede">关闭面板后，请保持本机服务运行。</p></div>
 <div class="summarylist">${row('机器人', `<b>${bot()}</b>`)}${row('接收账号', `<b>${c.people.map((p) => h(p.name) + ' · ' + h(p.suffix)).join('，')}</b>`)}
 ${row('已开启', `<b>${namesR.filter((n, i) => switches[i]).join('、')}</b>`)}${row('正式提醒', `<b>${total ? '预计发送 ' + total + ' 条' : '当前无需发送'}</b>`)}</div>
 ${hint('随时可以在「订阅与规则」中调整通知或暂停发送。', 'bell')}`;
  }
  function management() {
    if (!c.private || c.broken)
      return (
        warn(
          '需要重新配置',
          c.broken
            ? '无法读取凭据，请检查文件或重新连接。'
            : '外部配置包含非私聊、重复账号或超过两位收件人。请创建独立的通知连接。',
        ) + `<div class="manageActions">${control('断开连接', 'disconnect', 'link red')}</div>`
      );
    return `<div class="person contact botIdentity" role="group" aria-label="通知机器人">
 <div class="contactProfile">${contactProfile(s.bot || { username: c.username }, c)}</div>
 ${legacy ? badge('外部管理', 'neutral') : control('更换', 'rotate')}</div>
 ${legacy ? hint('当前使用外部配置，切换前原有连接继续生效。', 'info') : ''}
 <div class="caption">收件人 <small>${accountCount}</small><div class="flex"></div>${!legacy && accountCount === 1 ? control('添加收件人', 'add', 'link', 'plus') : ''}</div>
 <div class="accounts">${c.people
   .map((_, i) => {
     const r = info.last[i];
     return contact(
       i,
       legacy ? '' : accountCount === 2 ? control('移除', 'remove' + i, 'link muted') : ok('已验证'),
       r
         ? stamp(r.updated * 1000) +
             ' · ' +
             states[r.state] +
             (r.state === 'retry' ? ' ' + stamp(r.retry_at * 1000) : '')
         : '',
     );
   })
   .join('')}</div>
 <div class="line manageReceipt"><small>${I('msg', 15)} ${info.last.some(Boolean) ? '以上为各账号最近发送结果' : '暂无正式发送记录'}</small>${control('发送测试', 'test')}</div>
 <div class="caption">通知内容<div class="flex"></div>${control('调整规则', 'edit', 'link', '', 'next')}</div>
 <div class="minirules">${namesR.map((n, i) => `<div class="line"><span>${I(iconsR[i], 16)} ${n}</span><b class="${switches[i] ? '' : 'subtle'}">${switches[i] ? (i === 0 ? '提前 ' + days.join('、') + ' 天' : i === 1 ? '剩余 ≤ ' + pct + '%' : '已开启') : '关闭'}</b></div>`).join('')}</div>
 <div class="manageActions">${smallLink(paused ? '恢复全部通知' : '暂停全部通知', paused ? 'resume' : 'pause', paused ? 'bell' : 'pause')}<div class="flex"></div>${control('断开连接', 'disconnect', 'link red')}</div>
 ${paused ? warn('全部通知已暂停', '保留收件人和规则。恢复前不会自动发送提醒。') : ''}`;
  }
  function confirmBox() {
    const t = {
      disconnect: legacy
        ? '将停止 SignalLoft 的全部 Telegram 通知。外部文件与机器人不受影响。'
        : '将停止所有 Telegram 通知，删除本机保存的 Token 和收件人。提醒阈值和历史记录会保留。',
      remove: '该账号将不再收到通知，其余账号保持不变。',
      test: '向下列每个账号各发送 1 条测试消息。测试不含订阅内容，不影响正式提醒。',
      testresult: 'Telegram 已接受不代表已读。结果未知时请先检查私聊，系统不会自动重发。',
      discard: '将丢弃本次更改并停止验证，已保存的连接保持不变。',
    }[screen];
    let recipients = '';
    if (screen === 'remove') recipients = contact(removeIndex);
    if (screen === 'test' || screen === 'testresult') {
      recipients = c.people.map((_, i) => {
        if (screen === 'test') return contact(i, '1 条');
        const result = results[i];
        return contact(i, badge(result === 'retry' ? '发送失败' : states[result], result === 'sent' ? 'good' : 'warm'));
      }).join('');
    }
    const body = recipients ? `<div class="accounts testlist">${recipients}</div>` : '';
    const heading = first ? `<div class="notehead">${I('info', 34)}</div><h1>${titleText()}</h1>` : '';
    return `${heading}<p class="lede">${t}</p>${body}`;
  }
  function footer() {
    let back = '',
      forward = '';
    switch (screen) {
      case 'rotate':
      case 'start':
        back = smallLink(first ? '稍后设置' : '取消', 'dismiss');
        forward = action('验证 Token', 'begin', '', 'arrow', 'disabled');
        break;
      case 'pair':
        back = smallLink('手动填写私聊 ID', 'manual');
        forward = smallLink('没有反应？', 'help', 'question');
        break;
      case 'expired':
        back = smallLink('手动填写私聊 ID', 'manual');
        forward = sub('返回上一步', 'restart');
        break;
      case 'webhook':
      case 'conflict':
      case 'manual':
        back = smallLink('返回上一步', 'restart', 'prev');
        forward = action('核对收件人', 'recipient', '', 'arrow', 'disabled');
        break;
      case 'candidate':
        back = smallLink('更换账号', 'again', 'prev');
        forward = action('发送 1 条验证码', 'challenge', 'msg');
        break;
      case 'unknown':
      case 'code':
        back = smallLink('更换账号', 'again', 'prev');
        forward = action('验证并继续', 'verify', '', 'arrow', 'disabled');
        break;
      case 'blocked':
        back = smallLink('更换账号', 'again', 'prev');
        forward = action('重新确认发送', 'resend', 'refresh');
        break;
      case 'rules':
        back = smallLink('取消', 'dismiss', 'prev');
        forward = action(
          returning === 'edit'
            ? '保存修改'
            : returning === 'resume'
              ? '确认恢复'
              : returning === 'add'
                ? '确认添加'
                : first
                  ? '保存并开启提醒'
                  : '确认替换',
          'save',
          'check',
          '',
          'disabled',
        );
        break;
      case 'success':
        back = control('管理通知', 'manage');
        forward = action('完成', 'dismiss', 'check');
        break;
      case 'manage':
        back = hint('仅本机管理');
        forward =
          legacy || c.broken
            ? action('改用面板管理', 'rotate', '', 'arrow')
            : action('完成', 'dismiss', 'check');
        break;
      case 'testresult': {
        const n = results.filter((x) => ['failed', 'retry'].includes(x)).length;
        back = smallLink('返回管理', 'manage');
        if (n) forward = action('仅重发失败的 ' + n + ' 条', 'retryone', 'refresh');
        break;
      }
      case 'discard':
        back = smallLink('继续设置', 'continue');
        forward = control('放弃设置', 'abandon', 'btn danger');
        break;
      default:
        back = smallLink('取消', 'manage');
        forward = control(
          { disconnect: '确认断开', remove: '确认移除', test: '确认发送 ' + accountCount + ' 条' }[screen],
          'yes',
          screen === 'test' ? 'btn primary' : 'btn danger',
        );
    }
    return `<div class="tgError" role="alert" hidden></div><div class="tfoot">${back}<div class="flex"></div>${forward}</div>`;
  }
  const n = current();
  const content =
    n === 0
      ? connect()
      : n === 1
        ? recipient()
        : n === 2
          ? configRules()
          : n === 3
            ? success()
            : screen === 'manage'
              ? management()
              : confirmBox();
  if (first)
    return (
      tgTop('Telegram 通知', smallLink('返回订阅与规则', 'dismiss', 'prev')) +
      `<main class="wizard">${progress(labels, n < 0 ? 0 : n)}<section class="tcard"><div class="inner">${content}</div>${footer()}</section></main>`
    );
  const wizard = returning === 'rotate' && n >= 0 && n < 3;
  const ruleTitles = { edit: '调整提醒规则', resume: '恢复通知', add: '确认收件人与规则' };
  const title = wizard || screen === 'manage' ? 'Telegram 通知' : (n === 2 && ruleTitles[returning]) || titleText();
  let status = '';
  if (screen === 'manage') {
    if (c.broken || !c.private) status = badge('需检查', 'warm');
    else if (paused) status = badge('已暂停', 'warm');
    else if (!switches.some(Boolean)) status = badge('未开启', 'neutral');
  }
  const refresh = screen === 'manage' && info.ready
    ? control('<span aria-live="polite">刷新资料</span>', 'profiles', 'link syncProfiles', 'refresh', '',
        'aria-label="刷新资料" title="刷新机器人和收件人资料"' + (s.loadingProfiles ? ' aria-disabled="true"' : ''))
    : '';
  const header = `<div class="tgHeading"><h1 tabindex="-1" autofocus>${title}</h1>${status}${refresh}${closeBtn()}</div>`;
  const stages = wizard
    ? labels
        .map((name, i) => {
          const active = n === i,
            done = n > i;
          const title = i === 0 ? '更换机器人' : i === 1 && active ? titleText() : name;
          return `<section class="dunit ${active ? 'isopen' : done ? 'itsdone' : 'todo'}"><div class="dbar"><i>${done ? I('check', 14) : i + 1}</i><h3>${title}</h3><div class="flex"></div>${done ? `<small>${i === 0 ? bot() : accountCount + ' 位收件人'}</small>` : active ? '' : I('lock', 15)}</div>${active ? `<div class="dcontent">${content}</div>` : ''}</section>`;
        })
        .join('')
    : content;
  return `<section class="tgModal">${header}<div class="tgBody">${stages}</div>${footer()}</section>`;
}
