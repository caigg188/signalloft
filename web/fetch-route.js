import { $, I, api, flag, h, palette, point, vm, withoutFlag } from './ui.js';
import { modeLabel, modes, when } from './source-controls.js';

const fallbackLabel = '连接失败时改用本机代理';
const trigger = (key, text, cls = '', disabled = false) =>
  `<button class="rt-btn ${cls}" data-route="${key}"${disabled?' disabled':''}>${text}</button>`;
const close = `<button class="rt-icon" data-route="cancel" aria-label="关闭">${I('x',18)}</button>`;
const heading = (title, label) => `<div class="rt-head"><div class="rt-line"><h2>${title}</h2><span class="rt-subject">${h(label)}</span></div>${close}</div>`;
const way = mode => modes.find(([key]) => key === mode);
const symbol = mode => I(way(mode)?.[3] || 'routes',16);

// Send only the opaque keyed identity. Names and connection details are never accepted as a route.
function wireMode(draft) {
  if (draft.mode !== 'node') return draft.mode;
  if (!draft.node?.ref) throw new Error('请先选择拉取节点');
  return { ref: draft.node.ref, fallback: !!draft.fallback };
}

function nodeCaption(node, source = true) {
  if (!node) return '<span class="muting">选择节点</span>';
  const name = node.country ? withoutFlag(node.name) || node.name : node.name;
  return `${flag(node.country)}<b title="${h(node.name)}">${h(name)}</b>${source ? `<span class="rt-from">${h(node.label)}</span>` : ''}`;
}

function modePill(s, attrs) {
  const pinned = s.mode === 'node', node = s.fetch_node;
  const sub = pinned ? (node ? nodeCaption(node,false) : '需重新选择') :
    ({'direct,proxy':'直连优先','proxy,direct':'失败转直连',direct:'直连网站',proxy:'本机代理'})[s.mode] || '检查配置';
  return `<button ${attrs} class="modePill ${pinned?'using':''}" aria-haspopup="dialog" aria-expanded="false"
    aria-label="${h(s.label)}拉取方式 · ${modeLabel(s.mode)}${node?' · '+h(node.name):''}">
    ${symbol(s.mode)}<span>${modeLabel(s.mode)}</span>${pinned?`<span class="narrow-node">${sub}</span>`:''}${I('down',14)}</button>
    <small class="rt-under ${pinned&&!node?'amber':''}">${sub}</small>`;
}
const fallbackSwitch = enabled => `<button class="rt-switch" role="switch" aria-label="${fallbackLabel}" aria-checked="${!!enabled}" data-route="toggle"><span></span></button>`;

function importFields(draft) {
  const pinned = draft.mode === 'node';
  return `<div class="via routeInput"><div class="rt-fields"><div><div class="label"><b>拉取方式</b></div>
    <button class="rt-drop large" data-edit-route="mode">${symbol(draft.mode)}${modeLabel(draft.mode)}${I('down',16)}</button></div>
    ${pinned?`<div><div class="label"><b>拉取节点</b></div>
      <button class="rt-drop large" data-edit-route="node">${nodeCaption(draft.node)}${I('down',16)}</button></div>`:''}</div>
    ${pinned?`<div class="rt-optional">${fallbackSwitch(draft.fallback)}${fallbackLabel}</div>`:''}</div>`;
}

function profileRoute(draft, uid) {
  const pinned = draft.mode === 'node';
  return `<button class="rt-drop ${pinned?'set':''}" data-edit-route="single" data-uid="${h(uid)}">
    ${pinned?nodeCaption(draft.node,false):symbol(draft.mode)+modeLabel(draft.mode)}${I('down',14)}</button>`;
}

function position(dialog, anchor) {
  if (!dialog.classList.contains('float')) return;
  const box = (anchor.closest('.routeCol') || anchor).getBoundingClientRect();
  const w = dialog.offsetWidth, height = dialog.offsetHeight;
  const clamp = (n, limit) => Math.max(12, Math.min(n,limit-12));
  let y = box.bottom + 7;
  if (y + height > innerHeight - 12 && box.top > innerHeight - box.bottom) y = box.top - height - 7;
  const x = innerWidth < 560 && w > 260 ? (innerWidth-w)/2 :
    box.left + w > innerWidth - 12 ? box.right - w : box.left;
  dialog.style.top = clamp(y, innerHeight-height) + 'px';
  dialog.style.left = clamp(x, innerWidth-w) + 'px';
}

// One native dialog owns focus and Escape for both the menu and its picker.
function surface(label, anchor, mount) {
  const dialog = $('#fetchDialog');
  if (dialog.open) return Promise.resolve(null);
  return new Promise(resolve => {
    let result = null;
    const resize = () => position(dialog,anchor);
    const finish = value => { result = value; dialog.close(); };
    const paint = (cls, html, title = label) => {
      dialog.className = cls;
      dialog.setAttribute('aria-label',title);
      dialog.style.cssText = '';
      dialog.innerHTML = html;
      if (!dialog.open) dialog.showModal();
      dialog.scrollTop = 0;
      resize();
    };
    dialog.onclose = () => {
      window.removeEventListener('resize',resize);
      dialog.onclick = dialog.oncancel = dialog.oninput = dialog.onclose = null;
      dialog.replaceChildren();
      anchor?.setAttribute('aria-expanded','false');
      anchor?.classList.remove('opened');
      resolve(result);
    };
    anchor?.setAttribute('aria-expanded','true');
    anchor?.classList.add('opened');
    window.addEventListener('resize',resize);
    const controls = mount(dialog,paint,finish);
    dialog.oncancel = e => { e.preventDefault(); controls.cancel(); };
    dialog.onclick = e => {
      if (e.target === dialog) {
        const r = dialog.getBoundingClientRect();
        if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) controls.cancel();
        return;
      }
      const button = e.target.closest('[data-route]');
      if (!button || button.disabled) return;
      if (button.dataset.route === 'cancel') controls.cancel();
      else controls.action(button.dataset.route,button);
    };
  });
}

function menuContent(draft, kind) {
  const rows = modes.map(([key,label,,icon]) => {
    const on = draft.mode === key;
    return `<button class="rt-opt ${on?'chosen':''}" data-route="mode:${key}" aria-pressed="${on}">
      <span class="rt-symbol">${I(icon,17)}</span><b>${label}</b>${on?I('check',17):''}</button>`;
  }).join('');
  const options = `<div class="rt-options">${rows}</div>`;
  if (kind === 'mode') return `<div class="rt-editor quick only">${options}</div>`;
  const needsMode = !way(draft.mode);
  const description = way(draft.mode)?.[2] || (kind === 'batch' ? '已选来源的拉取方式不同' : '请重新选择拉取方式');
  const settings = draft.mode === 'node' ? `<div class="rt-bind">
    <button data-route="picker" class="rt-choose" aria-label="选择拉取节点"><span class="rt-line">${nodeCaption(draft.node)}</span>${I('next',15)}</button>
    <div class="rt-back">${fallbackLabel}${fallbackSwitch(draft.fallback)}</div></div>` :
    `<div class="rt-disclaimer">${I('info',15)}${description}</div>`;
  return `<div class="rt-editor quick">${options}${settings}<div class="rt-buttons"><span></span>
    ${kind==='source' ? trigger('save','仅保存','',needsMode)+trigger('run',I('refresh',16)+'保存并刷新','main',needsMode) :
      trigger('cancel','取消','clear')+trigger('save','确定','main',needsMode)}</div></div>`;
}

function filterNodes(nodes, source, group, term) {
  const query = term.trim().toLowerCase();
  return nodes.filter(node => {
    if (group === 'own' && node.source !== source) return false;
    if (group === 'other' && (node.manual || node.source === source)) return false;
    if (group === 'manual' && !node.manual) return false;
    return [node.name,node.label,node.region,node.country].some(value => value?.toLowerCase().includes(query));
  });
}

function nodeGroups(nodes, selected, source, delays) {
  const groups = new Map();
  for (const n of nodes) {
    if (!groups.has(n.source)) groups.set(n.source,[]);
    groups.get(n.source).push(n);
  }
  return [...groups.values()].sort(([a],[b]) => Number(b.source===source)-Number(a.source===source)).map(list => {
    const first = list[0], own = first.source === source;
    const color = vm.sources.find(s=>s.id===first.source)?.color || palette[0];
    const title = `<div class="rt-group">${point(color)}<b>${h(first.label)}</b>
      ${own?'<small class="rt-own">当前订阅</small>':first.manual?'<small>手动节点</small>':''}<span></span></div>`;
    return `<div class="rt-unit">${title}${list.map(n => {
      const on = n.ref === selected?.ref, delay = delays.get(n.canonical);
      return `<button class="rt-option ${on?'on':''}" data-route="pick:${h(n.ref)}" aria-pressed="${on}">
        ${nodeCaption(n,false)}
        <span class="rt-ping ${delay>100?'slow':''}" title="上次测速">${delay?`${h(delay)}<small> ms</small>`:'—'}</span>
        <span class="rt-check">${I('check',13)}</span></button>`;
    }).join('')}</div>`;
  }).join('');
}
function selectRoute(anchor, initial, {kind='source', source='', label='', choose=false} = {}) {
  const draft = {...initial};
  return surface('拉取方式',anchor,(dialog,paint,finish) => {
    let picking = false, nodes, selected, group, request = 0;
    const find = s => dialog.querySelector(s);
    const delays = new Map(vm.nodes.map(n=>[n.name,n.delay]));
    const filters = [['all','全部'], ...(source?[['own','本订阅']]:[]), ['other',source?'其他订阅':'已导入订阅'], ['manual','手动节点']];
    function menu() {
      picking = false;
      paint('float',menuContent(draft,kind));
      find('.chosen')?.focus({preventScroll:true});
    }
    function cancel() {
      request++;
      if (picking && kind !== 'node' && kind !== 'mode') menu();
      else finish(null);
    }
    function renderList() {
      const scroller = find('.rt-scroller');
      const rows = filterNodes(nodes,source,group,find('input').value);
      scroller.innerHTML = nodeGroups(rows,selected,source,delays) || `<div class="rt-blank">${I(nodes.length?'search':'inbox',30)}
        <b>${nodes.length?'没有匹配的节点':'暂无可用节点'}</b>
        <small>${nodes.length?'试试其他地区、名称或来源':'先用其他方式导入订阅，或添加手动节点'}</small>
        ${nodes.length?trigger('reset','清除筛选','low'):trigger('cancel','返回','low')}</div>`;
      scroller.scrollTop = 0;
    }
    function footer() {
      find('.rt-buttons').innerHTML = `<div class="rt-line">${selected?nodeCaption(selected):'<small>尚未选择</small>'}</div>
        <span></span><button class="rt-btn main" data-route="use" ${selected?'':'disabled'}>确认选择</button>`;
    }
    async function picker() {
      picking = true;
      const ticket = ++request;
      const title = heading('选择拉取节点',label);
      paint('picklist',title+'<div class="rt-blank" role="status">正在读取可用节点…</div>','选择拉取节点');
      const active = () => ticket === request && dialog.open && dialog.oninput === search;
      try {
        const result = await api('sources/routes',{});
        if (!active()) return;
        nodes = result.nodes;
        selected = nodes.find(n => n.ref === draft.node?.ref);
        group = 'all';
        paint('picklist',`<div class="rt-picker by-src">${title}
          <div class="rt-find">${I('search',18)}<input type="search" placeholder="搜索节点、地区或来源" aria-label="搜索节点" autocomplete="off">
          <button class="rt-icon" data-route="reset" aria-label="清空搜索">${I('x',17)}</button></div>
          <div class="rt-filters">${filters.map(([k,v])=>`<button data-route="filter:${k}" class="${k==='all'?'on':''}">${v}</button>`).join('')}</div>
          <div class="rt-scroller"></div><div class="rt-buttons"></div></div>`,'选择拉取节点');
        renderList();
        footer();
        if (innerWidth > 560) find('input').focus({preventScroll:true});
      } catch (e) {
        if (active()) paint('picklist',title+`<div class="rt-blank" role="alert">${h(e.message)}${trigger('picker','重试','low')}</div>`);
      }
    }
    function action(key,button) {
      const [cmd,value] = key.split(':');
      if (cmd === 'picker') return picker();
      if (cmd === 'mode') {
        draft.mode = value;
        if (kind === 'mode') return draft.mode === 'node' && !draft.node ? picker() : finish({draft});
        return menu();
      }
      if (cmd === 'toggle') {
        draft.fallback = !draft.fallback;
        button.setAttribute('aria-checked',String(draft.fallback));
      }
      if (cmd === 'save' || cmd === 'run') {
        if (draft.mode === 'node' && !draft.node) return picker();
        if (way(draft.mode)) finish({draft,refresh:cmd==='run'});
      }
      if (cmd === 'filter' || cmd === 'reset') {
        if (cmd === 'reset') find('input').value = '';
        group = value || 'all';
        for (const b of dialog.querySelectorAll('.rt-filters button')) b.classList.toggle('on', b.dataset.route === 'filter:'+group);
        renderList();
      }
      if (cmd === 'pick') {
        selected = nodes.find(n=>n.ref===value);
        const last = find('.rt-option.on');
        last?.classList.remove('on');
        last?.setAttribute('aria-pressed','false');
        button.classList.add('on');
        button.setAttribute('aria-pressed','true');
        footer();
      }
      if (cmd === 'use' && selected) {
        draft.mode = 'node';
        draft.node = selected;
        if (kind === 'mode' || kind === 'node') return finish({draft});
        menu();
      }
    }
    const search = e => { if (e.target.type === 'search') renderList(); };
    dialog.oninput = search;
    if (choose || kind === 'node') picker();
    else menu();
    return {action,cancel};
  });
}

const duration = ms => ms == null ? '' : ms<1000 ? ms+' ms' : (ms/1000).toFixed(1)+' 秒';
function resultContent(s) {
  const attempts = s.attempts || [], last = attempts.at(-1);
  const missing = last?.missing, failed = !s.ok;
  const label = missing ? '指定节点已失效' : failed ? '刷新失败' : last?.mode==='proxy' ? '已通过本机代理拉取' : '拉取成功';
  const time = when(failed?s.last_failure_at||s.last_attempt_at:s.last_success_at,'时间未知');
  const total = attempts.length && attempts.every(a=>Number.isFinite(a.elapsed_ms)) && !missing
    ? '　·　'+duration(attempts.reduce((n,a)=>n+a.elapsed_ms,0)) : '';
  const steps = attempts.map((a,i) => {
    const title = a.node ? nodeCaption(a.node,false) : symbol(a.mode)+(a.mode==='proxy'?'本机代理':modeLabel(a.mode));
    const desc = a.node ? h(a.node.label)+' · 指定节点' : i?'失败回退':'';
    return `<div class="rt-attempt ${a.error?'err':'fine'}"><span class="rt-signal">${I(a.error?'error':'good',17)}</span>
      <div><div class="rt-line">${title}</div>${desc?`<small>${desc}</small>`:''}</div>
      <span>${a.missing?'节点失效':h(a.error||'拉取成功')}</span><small>${a.missing?'':duration(a.elapsed_ms)}</small></div>`;
  }).join('');
  const fix = missing || (failed && last?.mode==='node' && last.error);
  return `<div class="rt-trace tall">${heading('拉取结果',s.label)}
    <div class="rt-checkpoint ${failed?'err':''}"><span class="rt-signal">${I(failed?'error':'good',20)}</span>
      <div><h3>${label}</h3><small>${time}${total}</small></div></div>
    <div class="rt-log">${steps}${failed && !last?.error?`<p>${h(s.error||'未能刷新')}</p>`:''}</div>
    <div class="rt-cached">${I(failed?'db':'nodes',16)}${failed?(s.stale?`保留上次的 ${s.nodes} 个节点`:'暂无可用快照'):`已同步 ${s.nodes} 个节点`}</div>
    <div class="rt-buttons">${trigger('edit','调整拉取方式','clear')}<span></span>
      ${fix?trigger('change','更换节点','main'):failed?trigger('retry','重试','main'):trigger('cancel','完成','main')}</div></div>`;
}

function routeResultDialog(s) {
  return surface('拉取结果',null,(_,paint,finish) => {
    paint('box',resultContent(s));
    return {action:finish,cancel:()=>finish(null)};
  });
}
export { wireMode, modePill, importFields, profileRoute, menuContent, filterNodes, selectRoute, resultContent, routeResultDialog };
