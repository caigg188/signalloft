import { flag, h, I, withoutFlag } from './ui.js';
import { mark } from './source-controls.js';

const fields = {
  server: '服务器地址', type: '协议', port: '端口', auth: '认证信息', sni: 'SNI',
  'skip-cert-verify': '证书校验', alpn: 'ALPN', udp: 'UDP', 'udp-over-tcp': 'udp-over-tcp',
  'client-fingerprint': '客户端指纹', 'ip-version': 'IP 偏好', 'region-rate': '地区或倍率', other: '其他参数',
};
export const changeLabels = node => (node.changes || []).map(k => fields[k] || '其他参数').join('、');
export const original = n => n.match === 'suggested' || n.match === 'retained';
export const reviewTab = n => original(n) ? 'original' : ['new','excluded'].includes(n.match) ? n.match : 'review';
const names = {original:'原选节点', new:'新增可选', excluded:'上次未选', review:'待核对', skips:'已过滤'};
const pageSize = 9;
const diagram = `<svg class="bridge" viewBox="0 0 180 76" fill="none"><g stroke-width="1.8" stroke-linecap="round"><path d="M7 16H37C60 16 51 38 77 38H102C127 38 121 16 145 16H172M7 60H37C60 60 51 38 77 38H102C127 38 121 60 145 60H172M7 38H172" stroke="#a2bbfa"/>${[16,38,60].map(y=>`<circle cx="9" cy="${y}" r="4" fill="white" stroke="#4578ee"/><circle cx="170" cy="${y}" r="4" fill="#d1f6ec" stroke="#15ac94"/>`).join('')}</g><circle cx="90" cy="38" r="24" fill="#e4edff"/><circle cx="90" cy="38" r="17.5" fill="#295dec"/><path d="M82.5 38l5.5 5.5 10-11" stroke="white" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const transitions = [
  ['server','globe','旧域名前缀','新域名前缀'],
  ['client-fingerprint','spark','未设置','chrome'],
  ['udp-over-tcp','routes','true','未设置'],
];
function delta(changes) {
  return transitions.filter(([key]) => changes.includes(key)).map(([key,icon,before,after]) =>
    `<div class="drow"><div>${I(icon,16)}${fields[key]}</div><span>${before}</span>${I('arrow',16)}<strong>${after}</strong></div>`).join('');
}

export const lostPins = (view, nodes, selected) =>
  (view.review?.pinned || 0) + nodes.filter(n => n.pinned && !selected.has(n.id)).length;

export function impact(view, nodes, selected, confirmed) {
  const pins = lostPins(view, nodes, selected);
  const groups = view.groups || [];
  return (pins ? `<label class="pinWarning"><input type="checkbox" id="confirmPins" ${confirmed ? 'checked' : ''}>
    我已了解更新后 ${pins} 个指定拉取节点将失效，需要重新指定</label>` : '') +
    (groups.length ? `<details class="affected"><summary>原选择涉及 ${groups.length} 个策略组</summary>${groups.map(h).join(' · ')}</details>` : '');
}

export function selectionReview({source, index, view, nodes, selected, notice, details, remember, future, confirmed,
                                 tab, rows, query, filter, regions, page, activeId, checkbox}) {
  const r = view.review;
  const suggestions = nodes.filter(n => n.match === 'suggested');
  const kept = nodes.filter(n => original(n) && selected.has(n.id)).length;
  const extra = selected.size - kept;
  const initial = kept === r.previous && !extra;
  const common = r.fields.filter(k => suggestions.every(n => n.changes.includes(k)));
  const title = `<div class="headingL">${mark(source.color,index)}<b>${h(source.label)}</b><span class="splitline"></span>
    <span>AnyTLS</span><span class="smart">${I('spark',15)} 智能匹配</span></div>`;
  const consent = r.can_remember ? `<label class="consent"><input id="remember" type="checkbox" ${remember ? 'checked' : ''}
    ${suggestions.some(n => selected.has(n.id)) ? '' : 'disabled'}>今后自动接受${h(source.label)}的同类参数变化</label>
    <small class="grantHelp">仅限同一地址池和相同参数变化。新增或缺少节点仍需核对，可在来源菜单关闭。</small>`
    : '<small class="grantHelp">本次仅确认一次，样本不足以授权自动沿用。</small>';
  const safety = `<div class="fine">${I('shield',17)}协议、端口、认证信息与 SNI 均未变化</div>`;
  const skipped = view.skipped.length;
  const reasons = [...new Set(view.skipped.map(s => s.reason))];
  const additions = nodes.filter(n => n.match === 'new' && selected.has(n.id)).length;
  const rest = nodes.filter(n => reviewTab(n) === 'review').length;
  const stats = [
    r.excluded ? `上次未选 ${r.excluded} 个` : '',
    rest ? `另有 ${rest} 个待核对` : '',
    skipped ? `过滤 ${skipped} 项${reasons.length === 1 ? '（' + h(reasons[0]) + '）' : ''}` : '',
  ].filter(Boolean).join('，');
  const affected = impact(view, nodes, selected, confirmed);
  const commit = label => `<button class="btn primary" data-do="commit" ${selected.size ? '' : 'disabled'}>${I('check',17)}${label}</button>`;
  const later = '<button data-do="home">稍后处理</button>';
  if (!details) return `<dialog class="dim" aria-labelledby="reviewTitle">
    <section class="reviewSheet"><div class="inner">
      <div class="horiz">${title}<button class="closeX" data-do="home" aria-label="关闭">${I('x',20)}</button></div>
      <div class="reviewIntro"><div><h1 id="reviewTitle">原选的 <em>${r.previous}</em> 个节点都已找到</h1>
        <p>${r.suggested} 个节点的连接参数已变更，确认后可沿用原选择</p></div>${diagram}</div>
      ${notice}
      <div class="fieldCard"><div class="dhead"><b>共同变更</b><span>上次配置</span><i></i><span>本次配置</span></div>${delta(common)}</div>
      ${safety}
      ${r.new ? `<div class="extra"><div>${I('plus',16)}多出 ${r.new} 个可选节点<span>${additions ? '已勾选 ' + additions + ' 个' : '本次暂不加入'}</span></div>
        <button data-do="showNew">查看节点 ${I('next',14)}</button></div>` : ''}
      <div class="noteLine">可选 ${r.available_before} → ${r.available}${stats ? '，' + stats : ''}</div>
      ${!initial ? `<p class="diffCount">已调整为原选 ${kept} 个、其他 ${extra} 个</p>` : ''}
      ${affected}${consent}
    </div><div class="barfoot">${later}<div><button class="btn white" data-do="details">逐项核对</button>
      ${commit(initial ? `沿用原选的 ${kept} 个` : `更新 ${selected.size} 个`)}</div></div></section>
  </dialog>`;

  const counts = {original:r.previous, new:r.new, excluded:r.excluded, review:rest, skips:skipped};
  const tabs = Object.entries(counts).filter(([,n]) => n).map(([key,n]) =>
    `<button data-tab="${key}" class="${key === tab ? 'sel' : ''}" aria-pressed="${key === tab}">${names[key]} <span>${n}</span></button>`).join('');
  const skips = tab === 'skips';
  const all = skips ? view.skipped : rows;
  const pages = Math.max(1, Math.ceil(all.length / pageSize));
  const current = Math.min(page, pages - 1);
  const slice = all.slice(current * pageSize, (current + 1) * pageSize);
  const active = !skips && (slice.find(n => n.id === activeId) || slice[0]);
  const lines = skips ? slice.map(s => `<div class="checkRow skipRow">第 ${s.row} 项　${h(s.reason)}</div>`).join('') :
    slice.map(n => {
      const name = n.country ? withoutFlag(n.name) || n.region : n.name;
      const status = {suggested:'可沿用', retained:'已匹配', new:'新增', excluded:'上次未选'}[n.match] || '待核对';
      return `<div class="checkRow ${active === n ? 'hot' : ''}">${checkbox([n.id], n.id, n.name)}
        <button class="rowName" data-inspect="${n.id}" title="${h(n.name)}">${flag(n.country)}<b>${h(name)}</b></button>
        <span>${n.protocol === 'anytls' ? 'AnyTLS' : h(n.protocol)}</span><span>${h(n.rate)}</span>
        <span class="${original(n) ? 'ret' : ''}">${original(n) ? I('good',15) : ''}${status}</span>
        <button data-inspect="${n.id}" aria-label="核对 ${h(n.name)}">${I('next',15)}</button></div>`;
    }).join('');
  const start = Math.max(0, Math.min(current - 1, pages - 4));
  const navigation = Array.from({length:Math.min(pages,4)}, (_,i) =>
    `<button data-page="${start+i}" class="${start+i === current ? 'curr' : ''}">${start+i+1}</button>`).join('');
  const same = active && suggestions.filter(n => n.changes.join() === active.changes.join()).length - 1;
  const detail = active ? `<div class="horiz subhead"><b>${h(active.name)}</b>
    <span>${same > 0 && active.match === 'suggested' ? `另有 ${same} 个相同变更` : names[tab]}</span></div>
    ${active.match === 'suggested' ? delta(active.changes) + safety :
      h(changeLabels(active) || (active.pinned ? '已指定为拉取节点' : original(active) ? '按原有规则匹配' : '仅在本次勾选后加入'))}`
    : `<p>${skips ? '未通过校验的节点无法导入' : '未找到符合条件的节点'}</p>`;
  return `<div class="audit wrap"><div class="crumb"><button data-do="overview">${I('prev',15)}返回概览</button><i>/</i>${h(source.label)}</div>
    <div class="horiz headingB"><div><h1>核对节点变更</h1><span class="still">${I('clock',15)}继续使用上次的 ${r.previous} 个节点</span></div>
      <button class="btn white" data-do="restore">${I('reset',16)}还原选择</button></div>${notice}
    <div class="work"><section class="tbl"><div class="reviewTabs">${tabs}</div>
      ${skips ? '' : `<div class="toolbar"><div>${I('search',16)}<input type="search" placeholder="搜索节点名称" aria-label="搜索节点" value="${h(query)}"></div>
        <select id="region" aria-label="地区筛选"><option value="全部">全部地区</option>
        ${regions.map(([,name]) => `<option ${name === filter ? 'selected' : ''}>${h(name)}</option>`).join('')}</select></div>
        <div class="checkRow columnHead">${checkbox(rows.map(n => n.id), 'all', '全选当前筛选结果')}<span>节点名称</span><span>协议</span><span>倍率</span><span>匹配结果</span></div>`}
      <div class="lines">${lines || '<div class="empty">没有符合条件的节点</div>'}</div>
      <div class="pagi">共 ${all.length} 项<div><button data-page="${current-1}" aria-label="上一页" ${current ? '' : 'disabled'}>${I('prev',15)}</button>
        ${navigation}<button data-page="${current+1}" aria-label="下一页" ${current+1 < pages ? '' : 'disabled'}>${I('next',15)}</button></div></div>
    </section>
    <section class="aside">${title}<div class="caps"><div><b>${kept} / ${r.previous}</b> 个原选节点已勾选</div>
      <div class="matchedSegments">${Array.from({length:Math.min(42,r.previous)}, (_,i) => `<i class="${i < kept / r.previous * Math.min(42,r.previous) ? '' : 'off'}"></i>`).join('')}</div>
      <p>新增可选 ${r.new} 个，已勾选 ${additions} 个</p></div>
      ${detail}${affected}
      <div class="tiny">${I('info',16)}<p>地址或参数变化后，出口 IP 和 Google 可用性需重新检测。原有流量记录保留。</p></div>
      ${consent}
    </section></div>
    <div class="barfoot bfoot"><div><b>已选 <em>${selected.size}</em> 个节点</b><span>原选 ${kept}　·　其他 ${extra}</span>
      <label class="future"><input type="checkbox" id="future" ${future ? 'checked' : ''}>自动纳入后续新增</label></div>
      <div>${later}${commit('确认并更新订阅')}</div></div>
  </div>`;
}
