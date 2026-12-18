import { I, h, pages } from './ui.js';
import { destinations } from './preferences.js';
import { series } from './resource-samples.js';
export const categories = {
  general: ['常规', 'dial', '常规'],
  resources: ['资源占用', 'pulse', '资源'],
  logs: ['日志管理', 'receipt', '日志'],
  sources: ['IP 数据源', 'db', '数据源'],
  privacy: ['数据与隐私', 'shield', '隐私'],
};
export function action(text, act, cls = 'btn', icon = '', other = '') {
  return `<button type="button" class="${cls}" data-setting="${act}" ${other}>${icon ? I(icon, 16) : ''}${text}</button>`;
}
const note = (s, icon = 'info') => `<div class="settingsNote">${I(icon, 15)}<span>${s}</span></div>`;
const dot = (t, c = '') => `<span class="signal ${c}"><i></i>${t}</span>`;
const head = (t, end = '', tag = 'h2') =>
  `<div class="between sectionTitle"><${tag}>${t}</${tag}>${end}</div>`;
const chip = (t, cl = '') => `<span class="chip ${cl}">${t}</span>`;
const field = (t, s = '') => `<div class="field"><b>${t}</b>${s ? `<p>${s}</p>` : ''}</div>`;
const tile = (id, color = 'blue', n = 18) => `<span class="tile ${color}">${I(id, n)}</span>`;
const row = (t, s, ctrl, icon = '', x = '') =>
  `<div class="row ${x}">${icon}${field(t, s)}<div class="control">${ctrl}</div></div>`;
function categoriesUI(part) {
  return `<div class="catlist">${Object.entries(categories)
    .map(([k, [l, i, s]]) =>
      action(
        `${I(i, 18)}<span class="fullLabel">${l}</span><span class="short">${s}</span>`,
        'go:' + k,
        k === part ? 'selected' : '',
        '',
        k === part ? 'aria-current="page"' : '',
      ),
    )
    .join('')}</div>`;
}
const introFor = (k) =>
  ({
    resources: '仅在本页采样',
    general: '当前浏览器',
    logs: '本机服务',
    sources: '密钥仅存本机',
    privacy: '本机数据',
  })[k];
export function settingsShell(part, fromReport) {
  const report = part === 'sources'
    ? action((fromReport ? '返回' : '查看') + ' IP 报告' + I('arrow', 15), 'go:report', 'link')
    : '';
  return `<div class="between pageTitle"><h1>设置</h1><div class="settingsScope"><span class="scope">${I(part === 'general' ? 'monitor' : part === 'resources' ? 'clock' : 'lock', 15)}${introFor(part)}</span>${report}</div></div>${categoriesUI(part)}<div id="settingsBody"></div>`;
}
const MiB = 1024 ** 2;
const fixed = (n) => Number(n).toFixed(1);
const colors = ['#3469e9', '#74a4ff', '#15ae99', '#9a8adf', '#efae53'];
function size(bytes) {
  if (bytes == null) return '—';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < MiB) return fixed(bytes / 1024) + ' KiB';
  return fixed(bytes / MiB) + ' MiB';
}
function band(data, amount) {
  return `<div class="band">${data.map(([t, v], i) => `<span style="background:${colors[i]};width:${amount ? (v / amount) * 100 : 0}%" title="${t} ${size(v)}"></span>`).join('')}</div>`;
}
function ring(amount, parts, center, fill = '#e9eff8') {
  let sum = 0;
  return `<div class="ring"><svg viewBox="0 0 160 160" aria-hidden="true" fill="none" stroke-width="13"><circle cx="80" cy="80" r="70" stroke="${fill}"/>${parts
    .map(([name, v], i) => {
      if (!v) return '';
      let n = (100 * v) / amount;
      let el = `<circle cx="80" cy="80" r="70" pathLength="100" stroke="${colors[i]}" stroke-dasharray="${Math.max(0.1, n - 0.65)} 100" stroke-dashoffset="${-sum}" transform="rotate(-90 80 80)"/>`;
      sum += n;
      return el;
    })
    .join('')}</svg><div>${center}</div></div>`;
}
function controls(draft, dirty, group) {
  const label = (key, v) =>
    ({
      home: pages[v],
      interval: v + ' 秒',
      reduce: v ? '始终减少' : '跟随系统',
      days: v + ' 天',
      batch: v + ' 个',
      level: v === 'info' ? '常规' : '仅警告和错误',
    })[key];
  function seg(k, values, title) {
    return `<div class="seg" role="group" aria-label="${title}">${values.map((v) => `<button data-option="${k}" data-value="${v}" aria-pressed="${draft[k] === v}">${label(k, v)}</button>`).join('')}</div>`;
  }
  function select(k, values, title) {
    return `<label class="select"><select data-sel="${k}" aria-label="${title}">${values.map((v) => `<option value="${v}" ${draft[k] === v ? 'selected' : ''}>${label(k, v)}</option>`).join('')}</select>${I('down', 15)}</label>`;
  }
  function toggle(k, label, disabled = false) {
    return `<button role="switch" aria-checked="${!!draft[k]}" aria-label="${label}" data-setting="toggle:${k}" class="switch" ${disabled ? 'disabled' : ''}><i></i></button>`;
  }
  function save(reset = false, initial = {}) {
    return `<div class="savebar">${reset ? action('恢复默认', 'reset', 'link', 'refresh') : ''}<span></span>${dirty ? action('取消', 'undo', 'btn') : ''}${action(dirty ? (group === 'logs' && (draft.limit < initial.limit || draft.days < initial.days) ? '预览变更' : '保存更改') : '已保存', 'save', 'btn primary', dirty ? '' : 'check', dirty ? '' : 'disabled')}</div>`;
  }
  return { seg, select, toggle, save };
}
export function general({ draft, dirty }) {
  const { select, seg, save } = controls(draft, dirty, 'general');
  const choices = destinations;
  const homePick = select('home', choices, '默认首页');
  const updateRow = row(
    '实时速率刷新',
    '仅影响网络概览和代理出口的前台显示',
    seg('interval', [2, 5, 10], '实时速率刷新'),
    '',
    'stackSm',
  );
  const motionRow = row(
    '减少动态效果',
    '减少图表过渡和扫描动画',
    seg('reduce', [false, true], '减少动态效果'),
    '',
    'stackSm',
  );
  const extra = [
    ['用量统计', '网站与应用排行、历史记录', 'pie', 'teal', 'go:privacy'],
    ['Telegram 通知', '连接机器人，管理提醒', 'anchor', 'blue', 'reminders'],
    ['订阅与规则', '管理订阅来源和刷新状态', 'doc', 'purple', 'subscriptions'],
  ];
  const jumps = extra
    .map(([l, s, i, c, target]) => action(tile(i, c) + field(l, s) + I('next', 16), target, 'settingsJump'))
    .join('');
  const thumbs = choices
    .slice(0, 3)
    .map(
      (item, i) =>
        `<button class="choice" aria-pressed="${draft.home === item}" data-option="home" data-value="${item}">${miniPage(i)}<span><i></i>${pages[item]}</span></button>`,
    )
    .join('');
  return `<div class="dual generalGrid"><section class="panel">${head('默认首页', homePick)}<div class="choices">${thumbs}</div><div class="settingsRows">${updateRow}${motionRow}</div>${save(true)}</section><section class="panel altRelated">${head('关联设置')}${jumps}<div class="access">${I('monitor', 18)}<div><b>本机服务</b><p>${h(location.host)} · macOS</p></div></div></section></div>`;
}
function miniPage(i) {
  const chart =
    i === 0
      ? `<rect x="10" y="24" width="76" height="62" rx="5" fill="#e8f1ff"/><path d="M10 71 20 65 28 69 37 51 44 58 52 35 59 61 68 56 75 65 86 58V86H10" fill="#c7ddff"/><path d="M10 71 20 65 28 69 37 51 44 58 52 35 59 61 68 56 75 65 86 58" stroke="#3575ff" stroke-width="2.2" fill="none"/><circle cx="116" cy="49" r="17" fill="none" stroke="#edf2f9" stroke-width="6"/><circle cx="116" cy="49" r="17" fill="none" stroke="#2bb9ab" stroke-width="6" stroke-dasharray="70 110" transform="rotate(-90 116 49)"/><rect x="96" y="76" height="4" width="40" rx="2" fill="#e0e8f5"/>`
      : i === 1
        ? [16, 34, 23, 40, 29, 51, 34, 42, 33, 56, 43]
            .map(
              (v, x) =>
                `<rect x="${13 + 12 * x}" y="${84 - v}" width="7" height="${v}" rx="2" fill="${x === 9 ? '#3676ee' : '#a6c8fb'}"/><rect x="${13 + 12 * x}" y="${84 - v * 0.4}" width="7" height="${v * 0.4}" rx="2" fill="#3cbaad"/>`,
            )
            .join('')
        : [0, 1, 2, 3]
            .map(
              (x) =>
                `<g transform="translate(12 ${27 + x * 16})"><rect width="9" height="9" rx="2" fill="${['#809bf1', '#43c3b8', '#809bf1', '#8cbcff'][x]}"/><rect x="16" width="${38 + (x % 2) * 14}" y="2" height="5" rx="2.5" fill="#c6d6ee"/><rect x="80" width="20" height="5" y="2" rx="2.5" fill="#dfe7f4"/><rect x="110" width="16" height="5" y="2" rx="2.5" fill="#65c6b6"/></g>`,
            )
            .join('');
  return `<svg viewBox="0 0 150 98" fill="none"><rect width="150" height="98" fill="white" rx="7"/><path d="M0 17h150" stroke="#ecf1f8"/><rect x="9" y="6" width="18" height="5" rx="2" fill="#5285ef"/>${[0, 1, 2, 3, 4].map((x) => `<rect x="${37 + 18 * x}" y="7" width="12" height="3" rx="1.5" fill="${x === i ? '#5385f6' : '#d6e0f0'}"/>`).join('')}${chart}</svg>`;
}
export function logs({ logs: log, initial: state, draft, dirty }) {
  const { select, seg, save } = controls(draft, dirty, 'logs');
  const totalSize = log.active + log.archived,
    frac = (100 * totalSize) / (state.limit * MiB);
  const sizeLine = `<div class="logCount"><b>${size(totalSize)}</b><span> / ${state.limit} MiB</span></div>`;
  const logValues = [
    ['当前文件', log.active],
    ['已归档', log.archived],
  ];
  const legend = logValues
    .map(
      ([t, v], idx) =>
        `<span><i style="background:${colors[idx]}"></i>${t}${idx ? ` ${log.count} 份` : ''}<b>${size(v)}</b></span>`,
    )
    .join('');
  const clean = action('清理归档', 'clean', 'btn', 'bin', log.count && !dirty ? '' : 'disabled');
  const budget = [10, 50, 100, 200];
  const warning = log.error
    ? '日志维护失败，请检查文件权限和磁盘空间'
    : log.redirected
      ? '旧版启动日志仍在写入，请重新安装启动服务'
      : dirty && (draft.limit < state.limit || draft.days < state.days)
        ? '若需删除旧归档，会先显示清理范围供你确认'
        : '';
  const preview = warning ? `<div class="warn">${I('info', 17)}${warning}</div>` : '';
  const days = [3, 7, 14, 30];
  const rule =
    row(
      '保留时间',
      '容量和时间任一达到上限，先清理最旧的归档',
      select('days', days, '保留时间'),
      '',
      'stackSm',
    ) +
    row(
      '记录级别',
      '常规包含运行信息、警告和错误',
      seg('level', ['info', 'warning'], '记录级别'),
      '',
      'stackSm',
    );
  const launch = [
    ['旧版启动日志', log.launch],
    ['旧版服务日志', log.legacy],
  ]
    .map(([name, n]) =>
      n
        ? `<div class="launch">${I('info', 16)}<div><b>${name}　${size(n)}</b><p>已计入本机存储，单独保留，不随服务日志清理</p></div></div>`
        : '',
    )
    .join('');
  const choices = budget
    .map(
      (n) =>
        `<button class="budget" aria-pressed="${draft.limit === n}" data-option="limit" data-value="${n}"><b>${n}<small>MiB</small></b><span>${n === 50 ? '默认' : n === 10 ? '精简' : n === 100 ? '扩展' : '长期排查'}</span></button>`,
    )
    .join('');
  return `<div class="dual logsGrid"><section class="panel statusB">${head('服务日志')}${ring(state.limit * MiB, logValues, `<b>${fixed(frac)}<small>%</small></b><small>已用比例</small>`)}${sizeLine}<div class="legend">${legend}</div>${clean}</section>
 <section class="panel policyB">${head('容量上限', chip('当前 ' + state.limit + ' MiB'))}<div class="budgetGrid">${choices}</div>${preview}${rule}${launch}${save(true, state)}</section></div>`;
}
export function privacy({ draft, dirty }) {
  const { toggle, save, seg } = controls(draft, dirty, 'privacy');
  const toggles = [
    ['enabled', '后台用量统计', '关闭页面后继续按小时汇总流量', 'pulse'],
    ['sites', '网站排行', '只保存可注册域名', 'globe'],
    ['apps', '应用排行', '按应用或进程名汇总', 'grid'],
    ['helper', '本机端口辅助识别', '需先开启应用排行', 'routes'],
  ];
  const options = toggles
    .map(([k, l, s, i]) =>
      row(l, s, toggle(k, l, k === 'helper' && !draft.apps), tile(i, k === 'enabled' ? 'teal' : 'blue')),
    )
    .join('');
  const item = row('自动显示节点报告', '仅影响当前浏览器', toggle('recall', '自动显示节点报告'));
  const archive = `<section class="panel archiveSettings">
    ${head('IP 质量报告', action('查看记录' + I('next', 14), 'go:report', 'link'))}
    <div class="ageRules">
      <div><span>${I('nodes',15)}节点基础信息</span><strong>随节点保留</strong></div>
      <div><span>${I('doc',15)}完整报告</span><strong>15 天</strong></div>
    </div>${item}</section>`;
  const batch = draft.batch === 10 ? 10 : 5;
  const ticks = Array.from({ length: batch }, (_, i) => `<i title="+${i * 30} 秒"></i>`);
  const update = `<section class="panel updatePanel">
    ${head('节点更新', `<a class="link" href="#nodes">节点列表${I('next', 14)}</a>`)}
    <div class="exitOption"><strong>自动更新出口</strong>${toggle('auto','自动更新出口')}</div>
    <div class="exitOption">更新周期<b>每 48 小时</b></div>
    <div class="exitOption">每批节点${seg('batch', [5, 10], '每批节点')}</div>
    <div class="exitInterval ${draft.auto ? '' : 'paused'}">
      <div>${I('clock',15)}<b>新节点补齐</b><span>间隔 30 秒</span></div>
      <div class="exitSlots">${ticks.join('')}</div>
      <div><small>首个节点</small><small>${batch === 5 ? '+2 分钟' : '+4 分 30 秒'}</small></div>
    </div>
    <div class="exitFeed">${I('globe',16)}IP.SB · ipify<span>出口与组织</span></div>
    <div class="exitFeed">${I('routes',16)}RIPEstat<span>路由 ASN 与登记地</span></div>
    <div class="exitFeed">${I('network',16)}Layer3 · IPFastcheck<span>接入类型</span></div>
    <div class="exitFeed">${I('globe',16)}IP2Location.io<span>使用地补充</span></div>
    ${note('仅核对出口与网络资料，不自动运行完整检测', 'lock')}</section>`;
  const time = [
    ['网站与应用', '35 天'],
    ['其他用量', '90 天'],
  ];
  const quick = action('管理历史' + I('next', 15), 'history', 'link');
  return `<div class="dual privacyGrid"><div class="settingsStack"><section class="panel usageOptions">${head('用量采集')}${options}</section><section class="panel">${head('用量保留期限', quick)}
 <div class="retention">${time.map(([t, n], idx) => `<div><div class="between"><b>${t}</b><strong>${n}</strong></div><div class="band"><span style="background:${colors[idx ? 0 : 2]};width:${idx ? 100 : 38.89}%"></span></div></div>`).join('')}</div></section>
</div><div class="settingsStack exitSettings">${update}${archive}</div><section class="bothSave">${save()}</section></div>`;
}

export const providers = {
  abuse: {
    name: 'AbuseIPDB',
    mark: 'shield',
    color: 'purple',
    desc: '滥用举报与置信分 · 30 天',
    url: 'https://www.abuseipdb.com/account/api',
    steps: [
      ['注册或登录 AbuseIPDB', '选择免费账户，按提示完成邮箱验证'],
      ['创建个人密钥', '进入账户的 API 页面，创建一个名为 SignalLoft 的密钥'],
      ['复制 API Key', '填入密钥，仅用于查询举报记录'],
    ],
  },
  radar: {
    name: 'Cloudflare Radar',
    mark: 'pulse',
    color: 'orange',
    desc: '人类与机器人流量 · 7 天',
    url: 'https://dash.cloudflare.com/profile/api-tokens',
    steps: [
      ['登录 Cloudflare', '进入个人资料的 API Tokens，选择 Create Token'],
      ['创建只读令牌', '选择 Custom Token，仅授予下列权限'],
      ['复制令牌', '创建后立即复制，勿使用 Global API Key'],
    ],
  },
  ipapi: {
    name: 'ipapi.is',
    mark: 'globe',
    color: 'blue',
    desc: 'VPN、代理与机房识别',
    url: 'https://ipapi.is/app/signup',
    steps: [
      ['注册免费账户', '按官网提示注册，完成验证后登录'],
      ['选择查询密钥', '在 Dashboard 里创建仅限查询的 lookup-only 密钥'],
      ['复制 API Key', '保留密钥前缀，无需添加 Bearer'],
    ],
    anon: true,
  },
  proxycheck: {
    name: 'proxycheck.io',
    mark: 'routes',
    color: 'teal',
    desc: '仅手动查询 · 按匿名额度',
    url: 'https://proxycheck.io/',
    steps: [
      ['使用邮箱注册', '在首页填写邮箱并选择 Sign up'],
      ['进入控制台', '按邮件提示登录，在 Dashboard 找到个人 API Key'],
      ['复制 API Key', '无需开启 Dashboard API'],
    ],
    anon: true,
  },
};
const builtin = {
  ipquery: { name: 'IPQuery', mark: 'search', color: 'blue', desc: '归属地、运营商与风险评分' },
  ip2location: { name: 'IP2Location.io', mark: 'pin', color: 'teal', desc: '地理位置、ASN 与公共代理' },
  ipfast: { name: 'IPfastcheck', mark: 'zap', color: 'orange', desc: '网络类型与欺诈风险' },
  layer3: { name: 'Layer3 Intel', mark: 'shield', color: 'purple', desc: '网络分类与滥用标记 · 仅 IPv4' },
  iplocate: { name: 'IPLocate', mark: 'globe', color: 'blue', desc: '地理位置、托管与匿名网络' },
  ripe: { name: 'RIPEstat BGP', mark: 'network', color: 'teal', desc: '路由前缀与起源 ASN' },
  rir: { name: 'RIPEstat RIR', mark: 'db', color: 'purple', desc: '地址登记地与注册机构' },
};
function pIcon(k) {
  const p = providers[k] || builtin[k];
  return `<span class="tile service ${p.color}">${k === 'radar' ? '<img alt="" width="26" src="/static/icons/brands/cloudflare.svg">' : I(p.mark, 21)}</span>`;
}
const outcomes = {
  ok: ['成功', 'passed'],
  connected: ['连接正常', 'passed'],
  ambiguous: ['登记地有分歧', 'warning'],
  unsupported: ['不支持', 'warning'],
  empty: ['无样本', 'quiet'],
  denied: ['授权被拒', 'rejected'],
  limited: ['触发限流', 'warning'],
  timeout: ['超时', 'warning'],
  tls: ['TLS 异常', 'warning'],
  offline: ['连接失败', 'warning'],
  failed: ['请求失败', 'warning'],
  invalid: ['响应异常', 'warning'],
  unconfirmed: ['授权未确认', 'warning'],
};
function keyLabel(k, info) {
  if (info.state === 'builtin') return ['免密', '', 'globe'];
  if (info.state === 'unsafe') return ['需检查', 'bad', 'error'];
  if (info.state !== 'configured') {
    return providers[k].anon ? [info.retry_after ? '匿名' : '匿名可用', '', 'globe'] : ['未配置', '', 'minus'];
  }
  if (info.denied_at || (info.last === 'denied' && info.reason !== 'restricted' && !info.primary_error))
    return [info.last === 'denied' ? '需检查' : '授权被拒', 'bad', 'error'];
  if (k === 'proxycheck') return ['已保存', 'blue', 'key'];
  if (info.verified_at || info.last === 'ok') return ['已验证', 'green', 'good'];
  return ['已保存', 'blue', 'key'];
}
function moment(value) {
  const date = new Date(value);
  if (!Number.isFinite(+date)) return '';
  const label = date.toLocaleDateString('sv-SE');
  const today = label === new Date().toLocaleDateString('sv-SE');
  return `<time datetime="${date.toISOString()}" title="${date.toLocaleString('zh-CN')}">${today ? '今天' : label.slice(5)} ${date.toTimeString().slice(0, 5)}</time>`;
}
function resultLabel(info) {
  if (info.reason === 'restricted') return '访问受限';
  if (info.reason === 'anonymous_quota') return '匿名额度用尽';
  if (info.reason === 'daily_quota') return '今日额度用尽';
  const text = outcomes[info.last]?.[0] || '请求失败';
  if (!info.primary_error) return text;
  if (['tls', 'timeout', 'offline'].includes(info.last)) return '主备均连接失败';
  return text + ' · 新加坡备用';
}
function recent(info) {
  if (info.state === 'unsafe') return info.issue === 'legacy' ? '旧文件异常' : '存储异常';
  if (info.storage_error) return `<span class="warning">记录未保存</span>`;
  if (info.retry_after) {
    return `<span class="warning">${I('clock', 14)}${info.reason ? resultLabel(info) : '限流中'}</span><small>${moment(info.retryAt ?? Date.now() + info.retry_after * 1000)} 可重试</small>`;
  }
  if (!info.last) return '暂无记录';
  const [, css] = outcomes[info.last] || outcomes.failed;
  const ms = Number.isInteger(info.elapsed_ms) ? info.elapsed_ms + ' ms' : '';
  return `<span class="${css}"><i></i>${resultLabel(info)}</span><small>${[ms, moment(info.checked_at)].filter(Boolean).join(' · ')}</small>`;
}
const sample = (k) => (k === 'radar' ? 'AS13335' : '1.1.1.1');
export function checkFeedback(k, info) {
  if (info.storage_error) return '验证记录未保存';
  if (info.retry_after) return info.reason ? resultLabel(info) : '限流中';
  if (info.last === 'ok' || (k === 'radar' && info.last === 'empty'))
    return info.primary_error ? '验证通过 · 新加坡备用' : '验证通过';
  return info.last ? resultLabel(info) : '验证未完成';
}

function badge(k, info) {
  const [label, color, icon] = keyLabel(k, info);
  return `<span class="credential">${chip(I(icon, 15) + label, color)}</span>`;
}

function sourceRow(k, { keys, testing }) {
  const p = providers[k] || builtin[k], info = keys[k] || { state: 'builtin' };
  const stored = info.state === 'configured', unsafe = info.state === 'unsafe';
  const free = Object.hasOwn(builtin, k), busy = testing === k;
  const label = unsafe ? '查看' : stored ? '管理' : '添加密钥';
  const manage = free ? '' : action(
    `<span>${label}</span>${I('next', 15)}`,
    'manage:' + k, 'sourceToggle', '',
    `aria-label="${label} ${p.name}" aria-haspopup="dialog"`,
  );
  const onlyConnect = !free && !p.anon && !stored;
  const hint = stored ? '验证 ' + p.name + ' 密钥'
    : onlyConnect ? '仅测试 ' + p.name + ' 的 HTTPS 连接' : '测试 ' + p.name + ' 查询 1.1.1.1';
  const check = unsafe ? '' : action(
    busy ? '测试中' : onlyConnect ? '测连接' : '测试', (stored ? 'check:' : 'test:') + k, 'btn thin verifyKey', 'pulse',
    `aria-label="${hint}" title="${hint}" ${stored ? 'aria-haspopup="dialog"' : ''} ${busy ? 'aria-busy="true"' : ''} ${testing || !keys[k] || info.retry_after ? 'disabled' : ''}`,
  );
  const unused = !info.last && !info.retry_after && !unsafe && !info.storage_error;
  return `<div class="sourceGrid sourceRow${free ? ' builtinRow' : ''}${busy ? ' testing' : ''}">
    <div class="providerName">${pIcon(k)}${field(p.name, p.desc)}</div>
    ${badge(k, info)}
    <div class="keyRecent${unused && !busy ? ' unused' : ''}" aria-label="最近请求">${busy ? '<span class="pending">正在连接…</span>' : recent(info)}</div>
    <div class="sourceActions">${manage}${check}</div>
  </div>`;
}

export function sources(model) {
  const groups = [
    [['abuse', 'radar'], '需密钥启用'],
    [['ipapi', 'proxycheck'], '可选密钥增强'],
    [Object.keys(builtin), '免密数据源'],
  ];
  const rows = groups.map(([ids, title]) =>
    `<section class="panel sourceGroup">
       <div class="sourceGrid sourceHead"><h2>${title}<small>${ids.length}</small></h2><span>密钥状态</span><span>最近请求</span></div>
       ${ids.map((k) => sourceRow(k, model)).join('')}
    </section>`,
  ).join('');
  return `<div class="settingsStack sourceStack">${rows}</div>
    ${note('免密和匿名测试查询 1.1.1.1，每次最多 1 次请求。需密钥的服务未配置时仅测试连接。')}`;
}

function guide(k) {
  const p = providers[k], isRadar = k === 'radar';
  const permissions = `<div class="perm">Account ${I('next', 14)} Radar ${I('next', 14)} Read</div>`;
  const steps = p.steps.map(([t, s], i) =>
    `<div class="guideStep"><i>${i + 1}</i>${field(t, s)}${isRadar && i === 1 ? permissions : ''}</div>`,
  ).join('');
  return `<div class="guideSteps">${steps}</div>
    ${note(isRadar ? '报告仅发送 ASN · CC BY-NC 4.0' : '查询时向 ' + p.name + ' 发送待查 IP', 'info')}
    <a href="${p.url}" rel="noopener noreferrer" target="_blank" class="btn primary">官网申请${I('upRight', 15)}</a>`;
}

function keyForm(k, stored) {
  const p = providers[k], token = k === 'radar' ? 'API Token' : 'API Key';
  return `<form id="settingsKeyForm" autocomplete="off">
    <div class="between"><label for="personalKey">${stored ? '新的 ' : ''}${token}</label>
      <a href="${p.url}" rel="noopener noreferrer" target="_blank" class="link">官网申请${I('upRight', 14)}</a></div>
    <div class="entryBox">${I('key', 18)}<input aria-label="${p.name} ${token}" type="password" id="personalKey" autocomplete="new-password" autocapitalize="none" spellcheck="false" placeholder="粘贴${stored ? '新的' : ''} ${token}" required></div>
    <div class="keyHelp">${I('lock', 14)}本机明文保存 · 不发起查询</div>
    <div class="actions">${action('取消', stored ? 'cancelReplace' : 'closeSource')}
      <button class="btn primary" type="submit" disabled>${stored ? '确认更换' : '保存密钥'}</button></div>
  </form>`;
}

export function sourceDialog({ provider: k, keys, editing, checkOnly, feedback }) {
  const close = action('', 'closeSource', 'iconBtn', 'x', 'aria-label="关闭"');
  const p = providers[k], info = keys[k], stored = info.state === 'configured';
  const header = `<div class="providerName">${pIcon(k)}<div class="field"><h2 id="sourceTitle">${p.name}</h2><p>${p.desc}</p></div>${close}</div>`;
  const help = action('申请教程' + I('next', 14), 'guide', 'link', 'doc', 'aria-haspopup="dialog"');
  let content;
  if (info.state === 'unsafe') {
    content = note(info.issue === 'legacy'
      ? '旧密钥文件未迁移，请检查文件冲突、所有者和 0600 权限后重启'
      : '请检查 ip-keys.db 的所有者、0600 权限和可用空间', 'error');
  } else if (!stored || editing) {
    content = keyForm(k, stored);
  } else {
    const at = info.verified_at || info.denied_at;
    const verified = at && at !== info.checked_at ? `<div>${info.verified_at ? '上次验证通过' : '上次授权被拒'}${moment(at)}</div>` : '';
    const route = info.primary_error && info.last !== 'ok'
      ? `<div>主接口${outcomes[info.primary_error]?.[0] || '连接失败'}<span>新加坡备用 · ${outcomes[info.last]?.[0] || '请求失败'}</span></div>`
      : '';
    const details = `<div class="keyFacts">
        <div>密钥状态${badge(k, info)}</div>
        <div>最近请求<div class="keyRecent">${recent(info)}</div></div>${route}${verified}
      </div>`;
    const controls = checkOnly ? '' : `<div class="keyStored">${action('更换密钥', 'replace', 'link', 'edit')}
      ${action('移除', 'remove', 'dangerLink', 'bin')}</div>`;
    const verify = action(info.retry_after ? '冷却中' : '验证密钥', 'verify', 'btn primary', 'pulse', info.retry_after ? 'disabled' : '');
    content = `${details}${controls}
      <div class="keyCheck"><span>${I('globe', 16)}${sample(k)} · 1 次请求</span>${verify}</div>
      ${k === 'ipapi' ? note('主接口连不上时，使用同一密钥向 sg.ipapi.is 查询') : ''}`;
  }
  const footer = checkOnly && stored ? action('管理密钥', 'manage:' + k, 'link', 'key') : help;
  return `${header}${content}
    <div class="sourceFoot">${footer}<span id="keyFeedback" role="status">${h(feedback || '')}</span></div>`;
}

function chart(frames, kind) {
  const cpu = kind === 'cpu',
    tint = cpu ? '#2e66eb' : '#0ba58d';
  const { top, paths } = series(frames, kind);
  const marks = paths
    .map((points) => {
      const d = 'M' + points.map(([x, y]) => x + ',' + y).join('L');
      const [x, y] = points.at(-1);
      return `<path d="${d}V86H${points[0][0]}Z" fill="url(#g${kind})"/><path d="${d}" fill="none" stroke="${tint}" stroke-width="2.15" stroke-linejoin="round" vector-effect="non-scaling-stroke"/><circle cx="${x}" cy="${y}" r="4" fill="${tint}" stroke="white" stroke-width="1.5"/>`;
    })
    .join('');
  const clock = (dt) =>
    new Date(frames.at(-1).time - dt).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
  return `<div class="chart"><div class="ticks"><span>${cpu ? top + '%' : Math.ceil(top / MiB)}</span><span>0</span></div><div><svg width="100%" height="86" viewBox="0 0 410 86" preserveAspectRatio="none" role="img" aria-label="最近五分钟趋势"><defs><linearGradient id="g${kind}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${tint}" stop-opacity=".23"/><stop offset="1" stop-color="${tint}" stop-opacity=".012"/></linearGradient></defs>
 ${[4, 43, 82].map((y) => `<path d="M4 ${y}H406" stroke="#dde5f0" stroke-dasharray="3 3"/>`).join('')}${marks}</svg><div class="axis"><span>${clock(300000)}</span><span>${clock(0)}</span></div></div></div>`;
}
function resources({ frames, sizes, paused, failed }) {
  const current = frames.at(-1);
  const items = [
    ['历史数据库', sizes.history],
    ['程序与依赖', sizes.program],
    ['日志文件', sizes.logs],
    ['缓存与规则集', sizes.cache],
    ['配置与其他', sizes.other],
  ];
  const amount = items.reduce((n, [, v]) => n + v, 0);
  const metric = (k, l, v, u, help) =>
    `<div class="metric"><div class="between"><b>${I(k === 'rss' ? 'mem' : 'cpu', 18)}${l}</b><span>${help}</span></div><div class="value">${v == null ? '—' : fixed(v)}<small>${u}</small></div>${chart(frames, k)}</div>`;
  const metrics =
    metric('cpu', 'CPU', current.partial ? null : current.cpu, '%', '单核满载为 100%') +
    metric(
      'rss',
      '常驻内存',
      current.partial || current.rss == null ? null : current.rss / MiB,
      'MiB',
      '各进程 RSS 合计',
    );
  const names = { service: 'SignalLoft 主服务', ip: 'IP 检测内核', google: 'Google 检测内核', fetch: '订阅拉取内核' };
  const rows = current.rows
    .map(
      (r) =>
        `<div><span>${I(r.kind === 'service' ? 'nodes' : 'pulse', 16)}${names[r.kind]}</span><span>${r.cpu == null ? '—' : fixed(r.cpu) + '%'}</span><span>${size(r.rss)}</span></div>`,
    )
    .join('');
  const process = `<div class="process"><div><span>进程</span><span>CPU</span><span>常驻内存</span></div>${rows}</div>`;
  const list = items
    .map(
      ([t, v], i) =>
        `<div class="stock"><span><i style="background:${colors[i]}"></i>${t}</span><b>${size(v)}</b></div>`,
    )
    .join('');
  const info = `<div class="metricsInfo">${dot(paused ? '已暂停' : failed ? '刷新失败' : current.partial ? '采样不完整' : current.cpu == null ? '等待采样' : '每 5 秒刷新', paused || failed || current.partial ? 'dim' : '')}<span>最近 5 分钟</span></div>`;
  const diskTitle = head(
    `本机存储<em>${items.some(([, v]) => v == null) ? '已知合计 ' : ''}${size(amount)}</em>`,
    action('管理日志' + I('next', 15), 'go:logs', 'link'),
  );
  return `<div class="settingsStack"><section class="panel graphs">${head('运行资源', info + action(I(paused ? 'refresh' : 'pause', 15), 'pause', 'iconBtn', '', `aria-label="${paused ? '继续' : '暂停'}采样"`))}<div class="graphsInner">${metrics}</div>${process}</section>
 <section class="panel disk">${diskTitle}${band(items, amount)}<div class="stocks">${list}</div></section>${note('仅统计 SignalLoft 与临时检测进程，不含浏览器和常驻 Clash 内核。存储按文件大小估算，部分目录无法读取时显示 —。')}</div>`;
}
function confirmContent({ kind, preview, payload }, model) {
  if (kind === 'guide') return `<div class="between"><h2 id="settingsTitle">${providers[model.provider].name} · 申请教程</h2>
    ${action('', 'cancel', 'iconBtn', 'x', 'aria-label="关闭教程"')}</div>${guide(model.provider)}`;
  let title = '放弃未保存的更改？',
    body = '<p>离开后只会保留上一次保存的设置。</p>',
    label = '放弃更改',
    icon = 'info';
  if (kind === 'logs') {
    const clean = payload.action === 'clean';
    title = clean ? '清理全部归档日志？' : '清理旧归档并更新策略？';
    const used = preview.remaining + preview.bytes,
      limit = model.initial.limit * MiB;
    body = `<div class="compareBudget"><div class="between"><b>当前占用</b><span>${size(used)}</span></div>${band([['使用中', used]], limit)}<div class="between"><b>清理后占用</b><span>${size(preview.remaining)}</span></div>${band([['保留', preview.remaining]], limit)}</div>
   <p>将删除最早的 ${preview.count} 份归档，预计释放 ${size(preview.bytes)}。当前文件和旧版日志将保留。删除后无法恢复。</p>`;
    label = clean ? '确认清理' : '清理并应用';
    icon = 'bin';
  } else if (kind === 'remove') {
    const k = model.provider,
      p = providers[k];
    title = `移除 ${p.name} 的密钥？`;
    icon = 'key';
    body = `<div class="keyChange">${pIcon(k)}<b>${p.name}</b>${I('arrow', 15)}${chip(p.anon ? '匿名查询' : '未配置')}</div><p>后续报告将${p.anon ? '使用匿名查询' : '跳过此来源'}，已生成的报告不变。</p>`;
    label = '移除密钥';
  }
  return `<section class="confirm"><div class="confirmTitle">${tile(icon, 'orange', 20)}<h2 id="settingsTitle">${title}</h2></div>${body}<div class="actions">${action('取消', 'cancel')}${action(label, 'confirm', 'btn destructive')}</div></section>`;
}

export { resources, confirmContent };
