import { mark, modeLabel, when } from './source-controls.js';
import { changeLabels, impact, lostPins, original, reviewTab, selectionReview } from './selection-review.js';
import { importFields, profileRoute, selectRoute, wireMode } from './fetch-route.js';
import { brandImage } from './brands.js';
import { api, vm, h, flag, iconError, withoutFlag, brand, ic, icons, mapPath, toast } from './ui.js';
export const tg = (n = 42) => brandImage('telegram', n);
const steps = ['准备客户端', '添加来源', '选择节点', '接入 Verge'];
const post = (name, body = {}) => api('setup/' + name, body);
const btn = (label, act, style = '', icon = '', attrs = '') =>
  `<button type="button" class="btn ${style}" data-do="${act}" ${attrs}>${icon ? ic(icon, 17) : ''}${label}</button>`;
const textBtn = (label, act, i = '', c = '') =>
  `<button type="button" class="link ${c}" data-do="${act}">${i ? ic(i, 16) : ''}${label}</button>`;
const iconBtn = (name, act, title) =>
  `<button type="button" class="iconBtn" aria-label="${title}" title="${title}" data-do="${act}">${ic(name, 18)}</button>`;
const badge = (s, c = '') => `<span class="tag ${c}">${s}</span>`;
const dot = (color = 'var(--mint)') => `<i class="dot" style="background:${color}"></i>`;
const online = (s, c = '') => `<span class="online ${c}">${dot()}${s}</span>`;
const trow = (name, val, i = '') =>
  `<div class="tr"><span>${i ? ic(i, 17) : ''}${name}</span><b>${val}</b></div>`;
export function world(dark = false) {
  return `<svg aria-hidden="true" class="map" viewBox="0 0 568 311"><path d="${mapPath}" fill="none" stroke="${dark ? '#496284' : '#cfdefc'}" stroke-linecap="round" stroke-width="2.6"/>
  <g stroke="${dark ? '#64d6c6' : '#4e77ef'}" fill="none" stroke-width="1.9"><path d="M149 142Q240 7 419 99M149 142Q90 128 137 190M149 142Q147 34 214 99M149 142Q115 91 33 104"/></g>
  ${[
    [149, 142, 7],
    [419, 99, 4.5],
    [137, 190, 4.5],
    [214, 99, 4.5],
    [33, 104, 4.5],
  ]
    .map(
      ([x, y, r]) =>
        `<circle cx="${x}" cy="${y}" r="${r * 2.25}" opacity=".18" fill="${dark ? '#7eeedd' : '#2254e8'}"/><circle cx="${x}" cy="${y}" r="${r}" fill="${dark ? '#6ee7d1' : '#2159de'}" stroke="${dark ? '#193457' : 'white'}" stroke-width="2"/>`,
    )
    .join('')}</svg>`;
}
function drawing(success = false) {
  return `<div class="drawing">${world()}<svg viewBox="0 0 330 220" class="route" aria-hidden="true">
  <defs><linearGradient id="face" x2=".6" y2="1"><stop stop-color="#477dff"/><stop offset="1" stop-color="#1647dc"/></linearGradient><linearGradient id="paper" x2=".6" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#e6f0ff"/></linearGradient><filter id="shadow"><feDropShadow dx="0" dy="8" stdDeviation="7" flood-color="#264ca8" flood-opacity=".13"/></filter></defs>
  <g fill="none" stroke="#7d9dfa" stroke-width="2.4"><path d="M62 43H92Q107 43 107 58V93Q107 110 123 110H155M62 110H155M62 177H92Q107 177 107 162V126Q107 110 123 110H155"/></g>
  <g fill="#fff" stroke="#3f74f2" stroke-width="2"><circle cx="107" cy="69" r="4"/><circle cx="88" cy="110" r="4"/><circle cx="107" cy="158" r="4"/></g>
  <g filter="url(#shadow)" fill="url(#paper)" stroke="#a9c2f9">${[20, 87, 154].map((y) => `<rect x="18" y="${y}" width="46" height="46" rx="14"/>`).join('')}<rect x="138" y="34" width="171" height="133" rx="14"/><rect x="123" y="158" width="201" height="14" rx="7"/></g>
  <rect x="146" y="42" width="155" height="110" rx="8" fill="url(#face)"/><path d="M202 159h43" stroke="#92ade9" stroke-width="4" stroke-linecap="round"/>
  <g fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${['link2', 'doc', 'nodes'].map((n, i) => `<g transform="translate(29 ${31 + i * 67})" stroke="${i === 1 ? '#0b967f' : '#315ad8'}">${icons[n]}</g>`).join('')}</g>
  <g stroke="white" fill="none" stroke-width="4.8" stroke-linecap="round" stroke-linejoin="round">${success ? '<circle cx="223" cy="97" r="28"/><path d="M210 98l9 9 17-20"/>' : '<path d="M194 112l28-38 33 27"/><g fill="#3467f6"><circle cx="194" cy="112" r="8"/><circle cx="222" cy="74" r="9"/><circle cx="255" cy="101" r="8"/></g>'}</g>
  <g filter="url(#shadow)"><circle cx="291" cy="148" r="23" fill="#0aa98e" stroke="#fff" stroke-width="4"/><g fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" transform="translate(279 136)">${icons[success ? 'check' : 'download']}</g></g></svg></div>`;
}

export async function copySubscription() {
  const data = await post('copy');
  try {
    await navigator.clipboard.writeText(data.url);
  } catch {
    throw new Error('请允许本机面板写入剪贴板后重试');
  }
  toast('已复制私密聚合地址，请仅在本机使用');
}

export function startFlow({ setup = false, source = null, check = false }, finish) {
  const host = document.createElement('div');
  const page = document.querySelector('#page');
  const backdrop = document.createElement('div');
  if (source) {
    backdrop.className = 'wrap';
    backdrop.inert = true;
    backdrop.hidden = true;
    backdrop.append(...page.childNodes);
  }
  page.replaceChildren(backdrop, host);
  const shadow = host.attachShadow({ mode: 'open' });
  shadow.addEventListener('error', iconError, true);
  shadow.innerHTML = '<link rel="stylesheet" href="/static/flow.css"><link rel="stylesheet" href="/static/selection-review.css"><div id="flow"></div>';
  const $ = (s) => shadow.querySelector(s),
    $$ = (s) => [...shadow.querySelectorAll(s)];
  const app = $('#flow');
  app.className = setup ? 'A setup' : 'B daily';
  document.body.classList.add(setup ? 'onboarding' : 'managing');
  const editing = !!source,
    A = setup;
  let idx = setup ? 0 : check ? 3 : 1,
    client = {},
    offer = null,
    preview = null,
    field = '',
    mode = 'text',
    profiles = [],
    canBatch = false,
    uids = new Set(),
    sourceFilter = -1,
    invalid = null;
  const vergeNames = new Map();
  const available = () => profiles.filter((item) => !item.imported);
  const picked = () => available().filter((item) => uids.has(item.uid));
  const inputName = () => mode === 'text' ? sourcename : vergeNames.get(picked()[0]?.uid) || '';
  let selected = new Set(),
    selPolicy = true,
    filter = '全部',
    query = '',
    protocol = '全部',
    skip = false;
  const overrides = new Map();
  let via = {mode:'direct,proxy'},
    one = false,
    sourcename = source?.label || '',
    fmt = '',
    sourceNodes = [],
    regions = [];
  let timer,
    busy = '',
    error = '',
    closed = false,
    polls = 0;
  const masked = () => (field ? '••••••••　内容已隐藏，点按可编辑' : '');
  const close = () => (setup ? '' : iconBtn('x', 'home', '取消导入'));
  const progress = () =>
    `<div class="steps">${steps.map((title, i) => `<div class="step ${i < idx || (client.stage === 'active' && idx === 3) ? 'passed' : i === idx ? 'active' : ''}"><span>${i < idx || (client.stage === 'active' && idx === 3) ? ic('check', 16) : i + 1}</span><b>${title}</b></div>`).join('')}</div>`;
  const header = () =>
    `<header><div class="wrap">${brand}<span class="separator"></span><b class="subtitle">首次设置</b><div class="grow"></div>${textBtn('稍后设置', 'home', '', 'muted')}</div></header>`;
  function onboarding() {
    const installed = client.installed,
      running = client.job?.running;
    const title = running ? '正在安装 Clash Verge' : installed ? '已找到 Clash Verge' : '准备好 Clash Verge';
    const version = installed || offer?.version;
    return `<div class="intro"><div class="introTop"><div><div class="kicker">${ic('monitor', 16)} 本机环境检测</div>
    <h1>${title}</h1><p>${installed ? '将使用已安装的版本。原有订阅和当前选择都会保留。' : 'SignalLoft 将所选节点合成一份订阅，交给 Clash Verge 使用。'}聚合文件自带分流、DNS 和 STUN 防泄漏规则。</p></div>${drawing(!!installed)}</div>
    <div class="client"><div class="appicon">${ic('box', 24)}</div><div class="grow"><h3>Clash Verge Rev ${installed ? badge('已安装', 'good') : offer ? badge('最新稳定版', 'blue') : ''}</h3><small>${version ? 'v' + h(version) + '　·　' : ''}macOS ${!installed && offer ? '　·　' + (offer.arch === 'aarch64' ? 'Apple Silicon' : 'Intel') + '　·　' + (offer.size / 1048576).toFixed(1) + ' MiB' : ''}</small></div>${installed ? online('内核可用') : running ? badge('下载中', 'blue') : textBtn('重新检测', 'detect', 'refresh')}</div>
    ${running ? `<div class="download"><div class="hrow between"><b>${h(client.job.phase)}</b><b>${client.job.percent}%</b></div><div class="bar"><i style="width:${client.job.percent}%"></i></div></div>` : `<div class="clientInfo">${installed ? trow('应用位置', h(client.directory), 'folder') : offer ? trow('安装位置', h(offer.directory), 'folder') : ''}${trow(installed ? '应用签名' : '下载来源', installed ? '已验证开发者签名' : '官方 GitHub Releases', 'shield')}</div>`}
    <div class="note">${ic('lock', 15)}${installed ? '只读检测，不会升级或覆盖现有应用。' : '确认后才会安装，macOS 可能要求你允许打开应用。'}</div></div>
    <div class="foot">${running ? textBtn('取消安装', 'cancel') : installed ? textBtn('重新检测', 'detect', 'refresh') : '<a class="link" href="https://github.com/clash-verge-rev/clash-verge-rev/releases/latest" target="_blank" rel="noreferrer">手动安装</a>'}
    ${running ? '' : installed ? btn(client.ready ? '检查聚合订阅' : '继续添加来源', client.ready ? 'result' : 'add', 'primary', 'arrow') : offer ? btn('安装并继续', 'install', 'primary', 'download') : btn('检查最新稳定版', 'release', 'primary', 'download')}</div>`;
  }
  const routeFor = uid => overrides.get(uid) || {mode:'direct,proxy'};
  function profileList() {
    const total = available().length;
    const toggle = canBatch && total ? textBtn(uids.size===total?'取消全选':'全选','allProfiles') : '';
    const batch = canBatch && total ? `<button class="rt-bulk" data-edit-route="batch" ${uids.size?'':'disabled'}>
      ${ic('routes',15)}批量设置拉取方式${ic('down',14)}</button>` : '';
    const rows = profiles.map((s,i) => {
      const included = !s.imported && uids.has(s.uid);
      const name = included && uids.size>1 && vergeNames.get(s.uid)?.trim() ? s.name+' → '+vergeNames.get(s.uid).trim() : s.name;
      return `<div class="rt-brow"><label class="rt-prof ${s.imported?'faded':''}">
        <input type="${canBatch?'checkbox':'radio'}" name="verge" value="${h(s.uid)}" ${s.imported?'disabled':included?'checked':''}>
        ${mark(['#409ab8','#9364d4','#bf8840','#2455e6'][i%4],i)}
        <span><b title="${h(name)}">${h(name)}</b>${s.updated?`<small>${when(new Date(s.updated*1000).toISOString()).slice(0,-3)}</small>`:''}</span></label>
        ${s.imported?'<small class="rt-exists">已导入</small>':included?profileRoute(routeFor(s.uid),s.uid):'<small class="rt-dash">—</small>'}
      </div>`;
    }).join('');
    return `<div class="rt-topbatch"><div class="hrow"><b>本机订阅</b><small>已选 ${uids.size} 个</small>${toggle}</div>${batch}</div>
      <div class="from rt-batch">${rows||'<p>没有可导入的远程 HTTPS 订阅</p>'}</div>`;
  }

  async function editRoute(el) {
    const kind = el.dataset.editRoute;
    const ids = kind === 'batch' ? picked().map(p=>p.uid) : kind === 'single' ? [el.dataset.uid] : [];
    const label = ids.length>1 ? `已选 ${ids.length} 个来源` :
      profiles.find(p=>p.uid===ids[0])?.name || inputName() || '新订阅';
    const initial = ids.length ? routeFor(ids[0]) : via;
    const mixed = ids.some(uid => JSON.stringify(wireMode(routeFor(uid))) !== JSON.stringify(wireMode(initial)));
    const result = await selectRoute(el,mixed?{mode:''}:initial,{kind,label});
    if (!result || closed) return;
    if (ids.length) {
      for (const uid of ids) overrides.set(uid,result.draft);
    } else via = result.draft;
    error = '';
    draw();
  }
  function inputPane() {
    const retry = !!error;
    const nameField = mode === 'text' || uids.size === 1;
    const placeholder = mode === 'verge' ? picked()[0]?.name : '根据来源自动命名';
    return `<div class="pane entry">
 <div class="heading"><h1>${setup ? '添加订阅来源' : '导入订阅源'}</h1>${close()}</div>

 <div class="tabs">${['粘贴链接或文本', '从 Clash Verge 导入'].map((label, i) => `<button data-do="${i ? 'modeV' : 'modeT'}" class="${mode === (i ? 'verge' : 'text') ? 'on' : ''}">${ic(i ? 'monitor' : 'link2', 16)}${label}</button>`).join('')}</div>
 ${
   mode === 'text'
     ? `<div class="label"><b>订阅链接或节点内容</b>${textBtn('清空', 'clear')}</div>
 <div class="paste"><textarea placeholder="https://… 或粘贴单条代理、多行节点、YAML" aria-label="订阅链接或节点内容" autocomplete="off" autocorrect="off" spellcheck="false">${masked()}</textarea>
 <div class="hrow between"><small class="hint">${ic('lock', 14)} 链接中的密钥会隐藏</small><button class="link" data-do="pasteClipboard">${ic('doc', 15)} 粘贴</button></div></div>
`
     : profileList()
 }
 ${nameField ? `<div class="label"><b>来源名称</b><small>可修改</small></div><input class="nameInput" maxlength="24" aria-label="来源名称" value="${h(inputName())}" placeholder="${h(placeholder)}">` : ''}
 ${mode === 'verge' ? '' : manualInput() ? `<div class="via">${ic('doc', 17)} 本地节点 · 仅保存在这台 Mac 上，无需定时刷新</div>` : importFields(via)}
 </div>
 <div class="foot">${setup ? textBtn('上一步', 'detect', 'prev') : btn('取消', 'home')}${btn(retry ? '重新验证' : '验证并预览', 'validate', 'primary', 'arrow', (mode === 'text' ? field.trim() : uids.size) ? '' : 'disabled')}</div>`;
  }
  function metrics() {
    const n = preview.skipped.length;
    return `<div class="counts"><b>${sourceNodes.length} 个可选</b>${n ? textBtn(skip ? '返回节点' : '跳过 ' + n + ' 项 ' + ic('next', 14), 'skip', '', 'orange') : ''}</div>`;
  }
  function visible() {
    return sourceNodes.filter(
      (n) =>
        (!editing || subset(n)) &&
        (sourceFilter === -1 || n.source === sourceFilter) &&
        (filter === '全部' || n.region === filter || (filter === '已选' && selected.has(n.id))) &&
        (protocol === '全部' || n.protocol === protocol) &&
        [n.name, n.region, n.protocol, n.country, preview.labels?.[n.source]]
          .join(' ')
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    );
  }
  function policy() {
    return preview.manual
      ? ''
      : `<label class="policy"><input type="checkbox" id="future" ${selPolicy ? 'checked' : ''}><span>自动纳入后续新增节点</span></label>`;
  }
  function sourceTabs() {
    if (!preview.labels) return '';
    const counts = preview.labels.map(() => ({ total: 0, selected: 0 }));
    for (const n of sourceNodes) {
      counts[n.source].total++;
      if (selected.has(n.id)) counts[n.source].selected++;
    }
    const tab = (index, label, count = '') =>
      `<button data-source="${index}" aria-pressed="${sourceFilter === index}"><span>${h(label)}</span>${count}</button>`;
    return `<div class="sourceTabs" role="group" aria-label="按来源筛选">${tab(-1, '全部来源')}
      ${preview.labels.map((label, i) => tab(i, label, `<small>${counts[i].selected}/${counts[i].total}</small>`)).join('')}</div>
      ${counts.some((c) => !c.selected) ? '<small class="formats">未勾选节点的来源不会保存</small>' : ''}`;
  }
  function search() {
    const names = ['全部', ...regions.map(([, name]) => name), '已选'];
    const protocols = ['全部', ...new Set(sourceNodes.map((n) => n.protocol))];
    const options = (values, current, all) => values.map((v) =>
      `<option value="${h(v)}" ${current === v ? 'selected' : ''}>${v === '全部' ? all : h(v)}</option>`
    ).join('');
    const regionFilter = one ? '' : names.length > 9
      ? `<select id="region" aria-label="地区筛选">${options(names, filter, '全部地区')}</select>`
      : `<div class="filter">${names.map((f) =>
          `<button data-region="${h(f)}" class="${filter === f ? 'sel' : ''}">${h(f)}</button>`
        ).join('')}</div>`;
    return `<div class="tools"><label class="search">${ic('search', 16)}<input type="search" aria-label="搜索节点" placeholder="搜索节点" value="${h(query)}"></label>
      <select id="proto" aria-label="协议筛选">${options(protocols, protocol, '全部协议')}</select>${regionFilter}</div>`;
  }
  function checkbox(ids, key, title) {
    const n = ids.filter((id) => selected.has(id)).length;
    return `<input type="checkbox" data-check="${key}" ${invalid?.id === key ? 'aria-invalid="true"' : ''} aria-label="${h(title)}" ${!ids.length ? 'disabled' : n === ids.length ? 'checked' : n ? 'data-some' : ''}>`;
  }
  const nodeLabel = (n) => {
    const title = n.country ? withoutFlag(n.name) || n.region : n.name;
    const detail = [preview.labels?.[n.source], n.area + '组', n.auto_eligible ? '符合自动倍率' : '超出自动倍率'].filter(Boolean).join(' · ');
    return `<b title="${h(n.name + ' · ' + detail)}">${h(title)}<small>${h(detail)}</small></b>`;
  };
  function list() {
    if (skip)
      return `<div class="skips"><h3>以下 ${preview.skipped.length} 项不会导入</h3>${preview.skipped.map((s) => trow((preview.labels ? h(preview.labels[s.source]) + ' · ' : '') + '第 ' + s.row + ' 项', h(s.reason), 'info')).join('')}${textBtn('返回可选节点', 'skip', 'prev')}</div>`;
    const rows = visible(),
      selectAll = checkbox(
        rows.map((n) => n.id),
        'all',
        '选择当前结果',
      );
    if (!rows.length)
      return `<div class="none">${ic('search', 23)}没有匹配的节点${textBtn('清除筛选', 'resetFilters')}</div>`;
    if (A || one || preview.labels) {
      const filtered = sourceFilter !== -1 || query || filter !== '全部' || protocol !== '全部';
      return `<div class="table"><div class="th">${selectAll}<span>${filtered ? '全选当前结果' : '全选'} · ${rows.length}</span><span>地区</span><span>协议</span><span>倍率</span></div>
        <div class="listbody">${rows.map((n) => {
          const title = preview.labels ? preview.labels[n.source] + ' · ' + n.name : n.name;
          return `<label class="node">${checkbox([n.id], n.id, title)}${nodeLabel(n)}
            <span>${flag(n.country)}${h(n.region)}</span><span class="protocol">${h(n.protocol)}</span>
            <span class="${!n.auto_eligible ? 'orange' : ''}">${h(n.rate)}</span></label>`;
        }).join('')}</div></div>`;
    }
    return `<div class="regions"><label class="headGroup">${selectAll} 全选当前结果 · ${rows.length}</label>${regions
      .map(([code, name]) => {
        const ns = rows.filter((n) => n.region === name);
        return ns.length
          ? `<div class="group"><label class="area">${checkbox(
              ns.map((n) => n.id),
              'r' + regions.findIndex((r) => r[1] === name),
              '全选' + name,
            )} ${flag(code)}<b>${h(name)}</b><small>${ns.filter((n) => selected.has(n.id)).length}/${ns.length}</small></label><div class="tiles">${ns.map((n) => `<label class="node ${selected.has(n.id) ? 'chosen' : ''}">${checkbox([n.id], n.id, n.name)}<span>${nodeLabel(n)}<small>${h(n.protocol)}　·　${h(n.rate)}</small></span></label>`).join('')}</div></div>`
          : '';
      })
      .join('')}</div>`;
  }
  function count() {
    return `<span class="selectNum">已选 <b>${selected.size}</b> / ${sourceNodes.length}</span>`;
  }
  function reviewPane() {
    const cta = setup ? '生成并导入 Verge' : `导入 ${selected.size} 个节点`;
    return `<div class="pane selection">
 <div class="heading"><div class="hrow"><h1>${one ? '确认代理节点' : '选择节点'}</h1>${badge(ic('check', 14) + ' 已解析', 'good')}</div>${close()}</div>
 <div class="summary"><span>${h(preview.label)}<i></i>${h(fmt)}<i></i>${preview.manual ? '手动来源' : '每 ' + preview.interval + ' 小时刷新'}</span>${metrics()}</div>
 ${!skip && !one ? sourceTabs() + search() : ''}
 <div class="results">${list()}</div>
 ${!skip ? '<div class="note">倍率取自节点名，未标注按 1× 筛选。全部超限时，仅全局自动组会放宽限制。</div>' : ''}
 ${preview.previous_count != null ? `<div class="note">原快照 ${preview.previous_count} 个节点，本次可选 ${preview.nodes.length} 个。确认后按本次选择同步。</div>` : ''}
 ${preview.reselect ? '<div class="note orange">无法核对原选择，已暂停自动纳新。请重新勾选要保留的节点。</div>' : preview.missing ? `<div class="note orange">${preview.missing} 个已选节点不再匹配，请核对新选择</div>` : ''}${preview.manual ? `<div class="note">${ic('lock', 16)} 手动节点仅保存在本机，未导入的条目需重新粘贴。</div>` : ''}
 </div><div class="foot choose"><div class="policybox">${count()}${policy()}</div><div class="hrow">${textBtn('上一步', 'add', '', 'muted')}${btn(cta, 'commit', 'primary', '', selected.size ? '' : 'disabled')}</div></div>`;
  }

  function resultPane() {
    const stage = client.stage,
      on = ['active', 'matched'].includes(stage),
      retry = ['send_failed', 'unconfirmed', 'sent'].includes(stage),
      saved = on || ['saved', 'current', 'outdated'].includes(stage);
    const status = {
      empty: ['尚未生成聚合订阅', '先添加订阅地址或节点，再生成聚合文件。'],
      ready: ['聚合订阅已生成', '可将本机聚合地址交给 Clash Verge，原有配置会保留。'],
      sent: ['已发送给 Clash Verge', '请在 Verge 中检查订阅列表。确认未添加后可重新发送，或复制地址手动导入。'],
      send_failed: ['未能打开 Clash Verge', '请检查客户端能否启动，然后重新发送或复制地址手动导入。'],
      unconfirmed: ['尚未确认发送结果', '请先检查 Verge 的订阅列表，确认未添加后再重新发送。'],
      saved: ['已导入，等待切换', `原有配置已保留。请在 Verge 的订阅页选中「${h(client.name)}」。`],
      current: ['已选中，等待内核确认', '请保持 Clash Verge 运行，稍后重新检测。'],
      outdated: ['等待 Verge 更新', '在 Verge 中更新这条聚合订阅，或等待自动刷新。'],
      conflict: ['存在同名订阅', '同名订阅的地址不同。请先在 Verge 中确认名称，原条目未被覆盖。'],
      unknown: ['尚未确认接入状态', '请在 Verge 中检查订阅列表，稍后重新检测。'],
      matched: ['节点与分组匹配', '当前订阅没有版本标记，无法核实内核中的连接参数。可继续使用，或在 Verge 中更新订阅。'],
      active: ['本机聚合已启用', '以后只需在 SignalLoft 中管理节点，Verge 会从同一地址获取更新。'],
    }[stage] || ['检查聚合订阅', ''];
    const row = (title, desc, yes) =>
      `<div class="receipt"><span class="${yes ? 'yes' : 'waiting'}">${ic(yes ? 'check' : 'clock', 17)}</span><div><h3>${title}</h3><small>${desc}</small></div></div>`;
    return `<div class="pane result"><div class="heading"><h1>${status[0]}</h1>${close()}</div><p class="sub">${status[1]}</p>
      ${
        client.ready
          ? `<div class="ticket"><div class="appicon">${ic('doc', 24)}</div><div class="grow"><h3>${h(client.name)}</h3><small>Clash YAML　·　${client.nodes} 个节点</small></div>${textBtn('复制地址', 'copy', 'copy')}</div>
      <div class="receipts">${row('已生成聚合文件', 'Mihomo 校验通过，已包含分流、DNS 和 STUN 规则', true)}
      ${row(saved ? 'Verge 已保存订阅' : '等待 Verge 保存', client.fetched ? '当前版本已被拉取' : '等待拉取本机聚合地址', saved)}
      ${row(stage === 'matched' ? '运行中的订阅版本未确认' : on ? '订阅版本标记与节点匹配' : '等待内核加载', '保留现有系统代理与 TUN 设置', stage === 'active')}</div>`
          : ''
      }${on && setup && !vm.status.reminders?.ready ? `<div class="optionalTg">${tg(37)}<div class="grow"><h3>Telegram 提醒 ${badge('可选','neutral')}</h3><small>订阅快到期或流量不足时，提前通知你。</small></div>${textBtn('现在设置','telegram','next')}</div>` : ''}</div>
      <div class="foot">${on ? textBtn('再添加一个来源', 'another', 'plus') : textBtn('返回订阅管理', 'home')}
      ${retry ? textBtn('重新发送', 'resend', 'arrow') : ''}
      ${stage === 'empty' ? btn('添加来源', 'add', 'primary', 'plus') : stage === 'ready' ? btn('导入 Verge', 'connect', 'primary', 'arrow') : on ? btn('完成', 'home', 'primary', 'check') : btn('重新检测', 'status', 'primary', 'refresh')}</div>`;
  }

  function rail() {
    const picking = idx === 2,
      local = picking ? preview.manual : manualInput();
    const name = idx === 3 ? client.name : preview?.label || (mode === 'verge' && uids.size > 1
      ? `${uids.size} 个来源` : inputName() || (mode === 'verge' && picked()[0]?.name) || '新订阅');
    if (idx === 1) return `<aside class="rail">
      <div class="railName"><span class="appicon">${ic(local ? 'nodes' : 'link2',22)}</span><div><h3>${h(name)}</h3><small>本机聚合</small></div></div>
      <div class="importSteps">${['添加来源','选择节点','生成聚合'].map((step,i) => `<b><span>${i+1}</span>${step}</b>`).join('')}</div>
      <div class="railTip">${ic('shield',17)}订阅内容只在本机解析</div>
      <div class="backmap">${world(true)}</div></aside>`;
    return `<aside class="rail"><h2>${idx === 3 ? '接入状态' : '本次导入'}</h2>
    <div class="railName"><span class="appicon">${ic(local ? 'nodes' : 'link2', 22)}</span><div><h3>${h(name)}</h3><small>${idx === 3 ? 'Clash YAML' : local ? '手动节点' : '订阅来源'}</small></div></div>
    ${idx === 3 ? '' : `<div class="railInfo">${trow('格式', picking ? h(fmt) : '自动识别')}${trow('更新', local ? '手动' : '每 ' + (preview?.interval || vm.status.config.refresh_hours) + ' 小时')}${!local ? trow('拉取方式', picking ? h(preview.mode.startsWith('指定节点') ? preview.mode : preview.mode.replace('proxy','代理').replace('direct','直连')) : modeLabel(via.mode)) : ''}${picking ? trow('选择范围', selPolicy ? '含新增节点' : '仅当前所选') : ''}</div>`}
    ${picking ? `<div class="railNumbers">${count()}<div class="bar"><i style="width:${(selected.size / sourceNodes.length) * 100}%"></i></div></div>` : `<div class="railTip">${ic('shield', 17)}<span>订阅内容只在本机解析</span></div>`}
    <div class="backmap">${world(true)}</div></aside>`;
  }
  function manualInput() {
    return mode === 'text' && !!field.trim() && !/^https?:\/\//i.test(field.trim());
  }
  let busyKey = '';
  let cached, showCache = false, tab = 'all', confirming = false;
  const review = n => ['changed','ambiguous','unknown'].includes(n.match);
  let details = false, remember = false, reviewPage = 0, activeId = null;
  let confirmed = false;
  const reviewing = () => editing && !!preview?.review?.suggested;
  const initialSelection = () => new Set(sourceNodes.filter(n => reviewing() ? original(n) : n.selected).map(n => n.id));
  const subset = n => reviewing() ? tab === reviewTab(n) : tab === 'all' || (tab === 'picked' && selected.has(n.id)) ||
    (tab === 'review' && review(n)) || (tab === 'new' && n.match === 'new');

  function editorRows() {
    const rows = visible();
    const recorded = {retained:'上次已选', returning:'恢复可用', excluded:'上次未选', new:'新节点'};
    const filterTabs = [
      ['all','全部',sourceNodes.length], ['picked','已选',selected.size],
      ['review','待确认',sourceNodes.filter(review).length],
      ['new','新增',sourceNodes.filter(n => n.match === 'new').length],
    ];
    const groups = new Map([['全部',[sourceNodes.length,selected.size]]]);
    for (const n of sourceNodes) {
      const counts = groups.get(n.region) || [0,0];
      counts[0]++;
      if (selected.has(n.id)) counts[1]++;
      groups.set(n.region,counts);
    }
    const areaButtons = [['','全部'],...regions].map(([country,name]) => {
      const [total,count] = groups.get(name);
      return `<button class="reg ${name === filter ? 'selected' : ''}" data-region="${h(name)}">
        ${name === '全部' ? ic('globe',16) : flag(country)}${h(name === '全部' ? '全部地区' : name)}<small>${count}/${total}</small></button>`;
    }).join('');
    return `<div class="ndTool">
      <div class="ndTabs">${filterTabs.map(([key,label,num]) =>
        `<button class="ntab ${key === tab ? 'on' : ''}" aria-pressed="${key === tab}" data-tab="${key}">${label}<span>${num}</span></button>`).join('')}</div>
      <label class="ndSearch">${ic('search',16)}<input type="search" aria-label="搜索节点" placeholder="搜索节点或协议" value="${h(query)}"></label>
    </div>
    <div class="ndGrid"><aside>${areaButtons}</aside><div class="ndBody">
      <label class="ndHead">${checkbox(rows.map(n => n.id),'all','全选当前结果')}<span>全选当前结果 · ${rows.length}</span><span>协议</span><span>倍率</span><span>选择记录</span></label>
      <div class="listbody nrows">${rows.map(n => {
        const checked = selected.has(n.id);
        const tag = changeLabels(n) || (n.match === 'changed' ? '参数变化' : n.match === 'ambiguous' ? '无法唯一匹配' : '待核对');
        const detail = review(n) ? `<em class="warnTag">${checked ? '已确认' : tag}</em>` : n.match === 'new' ? '<em>新增</em>' : '';
        const name = n.country ? withoutFlag(n.name) || n.region : n.name;
        return `<label class="ndRow ${checked ? 'tick' : ''}">
          ${checkbox([n.id],n.id,n.name)}<span class="ndName" title="${h(tag)}">${flag(n.country)}<b>${h(name)}</b>${detail}</span>
          <span class="ndProto">${h(n.protocol)}</span><span class="ndRate">${h(n.rate)}</span>
          <span class="ndState">${recorded[n.match] || (checked ? '已确认' : '待确认')}</span></label>`;
      }).join('') || `<div class="empty">没有符合条件的节点　${textBtn('清除筛选','resetFilters')}</div>`}</div>
    </div></div>`;
  }

  function oldSelection() {
    if (!cached) return '<div class="oldView">正在读取上次选择…</div>';
    if (!cached.nodes?.length) return '<div class="oldView">未找到可核对的本机记录</div>';
    return `<div class="oldView"><h3>上次成功 · ${when(cached.at,'时间未知')}　${cached.nodes.length} 个已选节点</h3>
      ${cached.nodes.map(n => `<div>${ic('good',16)}${h(n.name)}<small>${h(n.protocol)}</small></div>`).join('')}</div>`;
  }
  function editPane(notice) {
    if (reviewing()) {
      return selectionReview({source, index:vm.sources.findIndex(s => s.id === source.id), view:preview,
        nodes:sourceNodes, selected, notice, details, remember, confirmed, future:selPolicy, tab, rows:visible(),
        query, filter, regions, page:reviewPage, activeId, checkbox});
    }
    const manual = source.kind === 'manual';
    const title = `<div class="spread editorTitle"><div class="lead">${mark(source.color,vm.sources.findIndex(s => s.id === source.id))}
      <div><h2>调整节点 <span>· ${h(source.label)}</span></h2><small>${manual ? '手动节点' : modeLabel(source.mode) + '拉取'}　·　${preview ? sourceNodes.length + ' 个可选' : source.nodes + ' 个已选'}</small></div></div>
      ${iconBtn('x','home','取消调整')}</div>`;
    if (!preview) return title + notice + oldSelection() +
      `<div class="ndFoot"><div class="trailing">${manual ? '' : textBtn('调整拉取方式','route')}${btn('重新拉取','validate','primary','refresh')}</div></div>`;
    const {matched,missing,reselect,previous_count:previous} = preview;
    const count = sourceNodes.filter(n => review(n) && !selected.has(n.id)).length;
    const gone = Math.max(0, missing - sourceNodes.filter(n => n.match === 'changed').length);
    const cacheButton = textBtn(showCache ? '返回本次预览' : '查看原选择','cache','eye','amber');
    const lost = reselect || (previous && !matched);
    const recovery = lost ? `<div class="lost"><b>${ic('error',16)}${reselect ? '无法核验原选择，请重新确认' : `本次未匹配到原来选择的 ${previous} 个节点`}</b>
      <span>原选择已保留，核对后再使用新参数</span>${cacheButton}</div>`
      : `<div class="recovered"><span>${ic('good',17)}已自动勾选 ${matched} 个</span><small>上次已选 ${previous ?? source.nodes} 个</small>
        ${gone ? `<small>${gone} 个未找到</small>` : ''}${count ? textBtn(count + ' 个待确认','review','next','amber') : ''}${cacheButton}</div>`;
    const delta = (previous ?? source.nodes) - selected.size;
    const foot = confirming
      ? `<div class="ask" role="alert"><h3>确认这次调整</h3>
        <p>${missing ? `原选择中有 ${missing} 个无法精确匹配。` : ''}保存后保留 ${selected.size} 个节点${delta > 0 ? `，比上次减少 ${delta} 个` : ''}。</p>
        <div class="trailing">${btn('返回核对','cancelSave')}${btn('确认保存','commit','primary')}</div></div>`
      : `<div class="ndFoot"><div class="selCount">已选 <b>${selected.size}</b> / ${sourceNodes.length}</div>
        ${manual ? '' : `<label class="future"><input id="future" type="checkbox" ${selPolicy ? 'checked' : ''}>自动纳入新增节点</label>`}
        <div class="trailing">${textBtn('恢复初始选择','restore')}${btn('保存选择','saveChoice','primary','',selected.size ? '' : 'disabled')}</div></div>`;
    return title + recovery + impact(preview, sourceNodes, selected, confirmed) + notice + (showCache ? oldSelection() :
      (preview.skipped.length ? metrics() : '') + (skip ? list() : editorRows()) + foot);
  }

  function draw() {
    if (closed) return;
    const focus = shadow.activeElement,
      typing = focus?.type === 'search',
      pos = typing ? focus.selectionStart : null;
    const areaTop = $('.ndGrid aside')?.scrollTop || 0, areaLeft = $('.ndGrid aside')?.scrollLeft || 0;
    const listScroll = $('.listbody')?.scrollTop || 0,
      profileScroll = $('.from')?.scrollTop || 0,
      tabsScroll = $('.sourceTabs')?.scrollLeft || 0,
      reviewScroll = $('.reviewTabs')?.scrollLeft || 0,
      dialogScroll = $('.reviewSheet')?.scrollTop || 0,
      scroll = $('.results')?.scrollTop || 0;
    const msg = busy || error || client.job?.error;
    const problem = !busy && invalid ? [preview.labels?.[invalid.source], invalid.name].filter(Boolean).join(' · ') : '';
    const notice = msg
      ? `<div class="message ${busy ? 'progress' : ''}" role="${busy ? 'status' : 'alert'}">${ic(busy ? 'clock' : 'error', 16)}
          <span>${problem ? `<b>${h(problem)}</b>` : ''}${h(msg)}</span>${problem ? textBtn('取消勾选此节点', 'exclude') :
            editing && error && preview ? textBtn('重新预览', 'validate') : ''}</div>`
      : '';
    const panel = editing ? editPane(notice) : [onboarding, inputPane, reviewPane, resultPane][idx]();
    const content = panel.replace('<div class="foot', (match) => notice + match);
    backdrop.hidden = !reviewing() || details;
    document.body.classList.toggle('reviewOpen', !backdrop.hidden);
    app.innerHTML = reviewing() ? panel : editing
      ? `<div class="wrap workspace editWrap"><div class="breadcrumb">${textBtn('订阅与规则','home','prev')}</div><section class="editor">${panel}</section></div>`
      : setup
      ? `${header()}<div class="first">${progress()}<section class="sheet ${idx === 2 ? 'pick' : idx === 0 ? 'welcome' : ''}">${content}</section></div>`
      : `<div class="wrap workspace"><div class="breadcrumb">${textBtn('订阅与规则', 'home', 'prev')} ${ic('next', 14)} ${idx === 3 ? '接入状态' : '添加来源'}</div><section class="split ${idx === 2 ? 'pick' : ''}">${rail()}<div class="content">${content}</div></section></div>`;
    const dialog = $('dialog.dim');
    if (dialog) {
      dialog.addEventListener('cancel', event => { event.preventDefault(); perform('home'); });
      dialog.showModal();
      $('.reviewSheet').scrollTop = dialogScroll;
    }
    if ($('.reviewTabs')) $('.reviewTabs').scrollLeft = reviewScroll;
    $$('[data-some]').forEach((x) => (x.indeterminate = true));
    if (busy) $$('input,button,textarea,select').forEach(x => {
      if (!editing || busyKey !== 'validate' || x.dataset.do !== 'home') x.disabled = true;
    });
    if ($('.ndGrid aside')) $('.ndGrid aside').scrollTo(areaLeft,areaTop);
    if ($('.from')) $('.from').scrollTop = profileScroll;
    if ($('.sourceTabs')) $('.sourceTabs').scrollLeft = tabsScroll;
    if ($('.listbody')) $('.listbody').scrollTop = listScroll;
    if ($('.results')) $('.results').scrollTop = scroll;
    if (typing && $('input[type=search]')) {
      const el = $('input[type=search]');
      el.focus({ preventScroll: true });
      el.setSelectionRange(pos, pos);
    } else if (focus?.name === 'verge')
      $$('[name=verge]').find((x) => x.value === focus.value)?.focus({ preventScroll: true });
    else if (focus?.dataset.source)
      $('[data-source="' + focus.dataset.source + '"]')?.focus({ preventScroll: true });
    else if (focus?.dataset.check)
      $('[data-check="' + focus.dataset.check + '"]')?.focus({ preventScroll: true });
    else if (focus?.id === 'remember' || focus?.id === 'future')
      $('#' + focus.id)?.focus({ preventScroll: true });
  }
  function discard() {
    const ticket = preview?.ticket;
    preview = null;
    if (ticket) return api('imports/discard', { ticket }).catch(() => {});
  }
  function stop() {
    closed = true;
    clearTimeout(timer);
    discard();
    document.body.classList.remove('onboarding', 'managing', 'reviewOpen');
  }
  function schedule() {
    clearTimeout(timer);
    if (
      !closed &&
      (client.job?.running ||
        (idx === 3 && ['sent', 'unconfirmed', 'current', 'saved', 'outdated'].includes(client.stage) && polls < 12))
    ) {
      timer = setTimeout(
        async () => {
          if (closed) return;
          if (busy) return schedule();
          try {
            const installing = client.job?.running;
            client = await post('status');
            if (installing && !client.job.running && client.installed) idx = client.ready ? 3 : 1;
            if (!installing) polls++;
            draw();
            schedule();
          } catch (e) {
            error = e.message;
            draw();
          }
        },
        client.job?.running ? 1100 : 2500,
      );
    }
  }
  function filters() {
    tab = reviewing() ? 'original' : 'all';
    reviewPage = 0;
    activeId = null;
    confirming = false;
    sourceFilter = -1;
    query = '';
    filter = protocol = '全部';
    skip = false;
  }
  async function validate() {
    // The two endpoints share a non-blocking import lock.
    if (preview) await discard();
    if (closed) return;
    details = showCache = confirmed = false;
    const request = {mode: mode === 'text' && !manualInput() ? wireMode(via) : 'direct,proxy'};
    if (mode === 'verge' && canBatch && uids.size > 1) {
      request.uids = picked().map((p) => p.uid);
      request.modes = Object.fromEntries(request.uids.map(uid => [uid,wireMode(routeFor(uid))]));
      request.labels = Object.fromEntries(
        request.uids.filter((uid) => vergeNames.get(uid)?.trim()).map((uid) => [uid, vergeNames.get(uid).trim()])
      );
    } else {
      request.label = inputName().trim();
      if (mode === 'text') request.value = field;
      else {
        request.uid = picked()[0].uid;
        request.mode = wireMode(routeFor(request.uid));
      }
    }
    const timeout = Math.max(80000, Math.ceil((request.uids?.length || 1) / 4) * 65000 + 10000);
    preview = await api('imports/preview', editing ? { source: source.id } : request, timeout);
    if (closed) {
      discard();
      return;
    }
    fmt = preview.format;
    sourceNodes = preview.nodes.map((n, id) => ({
      ...n,
      id,
      rate: n.multiplier_known ? n.multiplier + '×' : '未标注',
    }));
    one = sourceNodes.length === 1;
    regions = Array.from(new Map(sourceNodes.map((n) => [n.region, n.country])), ([name, code]) => [code, name]);
    selected = initialSelection();
    selPolicy = preview.future;
    remember = !!preview.review?.approved;
    filters();
    idx = 2;
  }
  async function action(key) {
    if (key === 'details' || key === 'showNew' || key === 'overview') {
      details = key !== 'overview';
      if (key === 'showNew') {
        filters();
        tab = 'new';
      }
      window.scrollTo(0,0);
    }
    if (key === 'cache') showCache = !showCache;
    if (key === 'review') {
      filters();
      tab = 'review';
      showCache = false;
    }
    if (key === 'restore') {
      confirmed = false;
      selected = initialSelection();
      remember = !!preview.review?.approved;
      selPolicy = preview.future;
      filters();
    }
    if (key === 'route') {
      stop();
      finish(false,false,source);
      return;
    }
    if (key === 'home' || key === 'telegram') {
      if (setup && client.ready) await post('finish');
      stop();
      finish(false, key === 'telegram');
      return;
    }
    if (key === 'another') {
      stop();
      finish(true);
      return;
    }
    if (key === 'detect') {
      idx = 0;
      offer = null;
      client = await post('detect');
    }
    if (key === 'release') {
      offer = await post('release');
    }
    if (key === 'install') {
      client = await post('install', { offer: offer.offer });
    }
    if (key === 'cancel') {
      client = await post('cancel');
      offer = null;
    }
    if (key === 'modeT') mode = 'text';
    if (key === 'modeV') {
      mode = 'verge';
      const firstVisit = !profiles.length;
      // Static assets can update while the previous server process is still running.
      const listing = await api('imports/profiles', {});
      profiles = listing.profiles;
      canBatch = listing.batch === true;
      uids = new Set(picked().map((p) => p.uid));
      if (!canBatch && available().length) uids = new Set([picked()[0]?.uid || available()[0].uid]);
      else if (firstVisit && available().length === 1) uids.add(available()[0].uid);
    }
    if (key === 'allProfiles' && canBatch) {
      uids = new Set(uids.size === available().length ? [] : available().map((p) => p.uid));
    }
    if (key === 'clear') field = '';
    if (key === 'pasteClipboard') {
      try {
        field = await navigator.clipboard.readText();
      } catch {
        throw new Error('请点按输入框，用 ⌘V 粘贴');
      }
    }
    if (key === 'add') {
      discard();
      idx = 1;
    }
    if (key === 'validate') await validate();
    if (key === 'exclude' && invalid) {
      selected.delete(invalid.id);
      confirmed = false;
      if (!sourceNodes.some(n => n.match === 'suggested' && selected.has(n.id))) remember = false;
      selPolicy = false;
    }
    if (key === 'skip') skip = !skip;
    if (key === 'resetFilters') filters();
    if (key === 'copy') await copySubscription();
    if (key === 'commit') {
      const reply = await api(
        'imports/commit',
        { ticket: preview.ticket, selected: [...selected].map((i) => sourceNodes[i].ref), future: selPolicy,
          ...(confirmed ? {confirm_pins:true} : {}),
          ...(reviewing() && preview.review.can_remember ? {remember} : {}) },
        120000,
      );
      field = '';
      preview = null;
      if (closed) return;
      if (!setup && !check && vm.status.profile.hash) {
        stop();
        toast(`${reply.label} 已更新 · 已发布 ${reply.count} 个节点`);
        finish();
        return;
      }
      idx = 3;
      client = await post('status');
      if (client.stage === 'ready' && setup && !closed) client = await post('connect');
    }
    if (['result', 'status', 'connect', 'resend'].includes(key)) {
      idx = 3;
      polls = 0;
      client = key === 'resend' ? await post('connect', { retry: true }) : await post(key === 'connect' ? 'connect' : 'status');
    }
  }
  async function perform(key) {
    if (closed) return;
    if (editing && busyKey === 'validate' && key === 'home') {
      stop();
      finish();
      return;
    }
    if (busy) return;
    if (editing && ['saveChoice','commit'].includes(key) && !confirmed && lostPins(preview, sourceNodes, selected)) {
      $('#confirmPins').focus({preventScroll:true});
      $('#confirmPins').scrollIntoView({block:'center'});
      return;
    }
    if (key === 'saveChoice') {
      if (preview.reselect || preview.missing || selected.size < (preview.previous_count ?? source.nodes)
          || sourceNodes.some(n => n.pinned && !selected.has(n.id))) {
        confirming = true;
        draw();
        $('.ask').scrollIntoView({block:'nearest'});
        return;
      }
      key = 'commit';
    }
    confirming = false;
    busyKey = key;
    const old = idx;
    error = '';
    busy =
      {
        detect: '正在检测本机客户端…',
        validate: '正在验证并解析节点…',
        commit: '正在生成并校验聚合订阅…',
        release: '正在查询官方稳定版…',
        connect: '正在打开 Clash Verge…',
        resend: '正在重新检查订阅并发送…',
        status: '正在检查接入状态…',
        install: '准备安装…',
        modeV: '正在读取本机订阅…',
      }[key] || '';
    if (busy) draw();
    try {
      await action(key);
      invalid = null;
    } catch (e) {
      error = e.message;
      invalid = e.invalidRef && sourceNodes.find((n) => n.ref === e.invalidRef);
      if (invalid && (skip || !visible().includes(invalid))) filters();
      if (idx === 3 && (!client.ready || ['commit', 'connect', 'resend'].includes(key)))
        client = await post('status').catch(() => client);
    } finally {
      busyKey = busy = '';
      draw();
      schedule();
      if (old !== idx) window.scrollTo(0, 0);
      if (invalid) $('[aria-invalid=true]')?.closest('.node,.ndRow')?.scrollIntoView({ block: 'nearest' });
      if (error) $('.message')?.scrollIntoView({ block: 'nearest' });
    }
  }
  app.addEventListener('focusin', (e) => {
    if (e.target.matches('textarea')) e.target.value = field;
  });
  app.addEventListener('focusout', (e) => {
    if (e.target.matches('textarea')) e.target.value = masked();
  });
  app.addEventListener('input', (e) => {
    const x = e.target;
    if (x.matches('textarea')) {
      const old = manualInput();
      field = x.value;
      $('[data-do="validate"]').disabled = !field.trim();
      if (old !== manualInput()) {
        const tmp = document.createElement('div');
        tmp.innerHTML = inputPane();
        $('.via').replaceWith(tmp.querySelector('.via'));
        if (!setup) $('.rail').outerHTML = rail();
      }
    }
    if (x.matches('.nameInput')) {
      if (mode === 'text') sourcename = x.value;
      else vergeNames.set(picked()[0].uid, x.value);
      if (!setup) $('.railName h3').textContent = x.value || x.placeholder;
    }
    if (x.matches('input[type=search]')) {
      query = x.value;
      reviewPage = 0;
      draw();
    }
  });
  app.addEventListener('change', (e) => {
    const x = e.target;
    if (x.id === 'region') {
      filter = x.value;
      reviewPage = 0;
      draw();
    }
    if (x.id === 'proto') {
      protocol = x.value;
      draw();
    }
    if (x.name === 'verge') {
      if (!canBatch) uids = new Set([x.value]);
      else if (x.checked) uids.add(x.value);
      else uids.delete(x.value);
      error = '';
      draw();
    }
    confirming = false;
    if (x.id === 'remember') remember = x.checked;
    if (x.id === 'confirmPins') confirmed = x.checked;
    if (x.id === 'future') {
      selPolicy = x.checked;
      draw();
    }
    if (x.dataset.check) {
      confirmed = false;
      const key = x.dataset.check;
      const ids = visible()
        .filter(
          (n) =>
            key === 'all' ||
            String(n.id) === key ||
            (key.startsWith('r') && n.region === regions[+key.slice(1)][1]),
        )
        .map((n) => n.id);
      ids.forEach((id) => (x.checked ? selected.add(id) : selected.delete(id)));
      if (reviewing() && !sourceNodes.some(n => n.match === 'suggested' && selected.has(n.id))) remember = false;
      if (!x.checked && !editing) selPolicy = false;
      if (invalid && !selected.has(invalid.id)) {
        invalid = null;
        error = '';
      }
      draw();
    }
  });
  app.addEventListener('click', (e) => {
    const el = e.target.closest('button');
    if (!el || el.disabled) return;
    if (el.dataset.inspect || el.dataset.page) {
      if (el.dataset.inspect) activeId = Number(el.dataset.inspect);
      else reviewPage = Number(el.dataset.page);
      draw();
      if (el.dataset.inspect && matchMedia('(max-width:1000px)').matches)
        $('.aside')?.scrollIntoView({block:'start'});
      else if (el.dataset.page) $('.reviewTabs')?.scrollIntoView({block:'nearest'});
      return;
    }
    if (el.dataset.editRoute) {
      editRoute(el).catch(e => { error = e.message; draw(); });
      return;
    }
    if (el.dataset.route === 'toggle') {
      via.fallback = !via.fallback;
      el.setAttribute('aria-checked',String(via.fallback));
      return;
    }
    if (el.dataset.tab) {
      if (reviewing()) filters();
      tab = el.dataset.tab;
      if ($('.listbody')) $('.listbody').scrollTop = 0;
      draw();
      $('.reviewTabs .sel')?.scrollIntoView({block:'nearest',inline:'nearest'});
      return;
    }
    if (el.dataset.source) {
      sourceFilter = Number(el.dataset.source);
      if ($('.listbody')) $('.listbody').scrollTop = 0;
      draw();
      return;
    }
    if (el.dataset.region) {
      filter = el.dataset.region;
      draw();
      return;
    }
    perform(el.dataset.do);
  });
  window.scrollTo(0, 0);
  if (editing) api('sources/cached',{source:source.id})
    .then(result => { cached = result; })
    .catch(() => { cached = {}; })
    .finally(() => { if (!preview || showCache) draw(); });
  if (setup || editing || check) perform(setup ? 'detect' : editing ? 'validate' : 'status');
  else draw();
  return stop;
}
