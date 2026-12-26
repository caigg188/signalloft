import { test } from 'node:test';
import assert from 'node:assert/strict';
import { vm } from '../web/ui.js';
import { sourceList } from '../web/subscription-ui.js';
import { menuContent, filterNodes, importFields, profileRoute, wireMode, resultContent } from '../web/fetch-route.js';
import { modeLabel, when } from '../web/source-controls.js';
import { selectionReview, reviewTab, lostPins } from '../web/selection-review.js';
function render(overrides, progress) {
  vm.status = { now: new Date().toISOString(), refresh_job: progress };
  vm.sources = [{
    id: 'sample-x', label: '<示例>', kind: 'remote', ok: true, nodes: 5, available: 6,
    last_success_at: '2026-01-03T10:26:12+08:00', color: '#555555', mode: 'direct,proxy',
    ...overrides,
  }];
  return sourceList({ remaining: 0 });
}

test('show the committed success time and report the actual route separately from the preference', () => {
  const html = render({ attempts: [{mode: 'direct', error:'timeout'}, {mode: 'proxy'}] });
  assert.ok(html.includes(when(vm.sources[0].last_success_at)));
  assert.match(html, /直连失败，代理成功/);
  assert.match(html, /直连优先/);
  assert.match(html, /data-act="sub:refresh:sample-x"/);
  assert.doesNotMatch(html, /<示例>/);
  assert.match(render({}), /途径未知/);
});

test('show stale data as a failure and preserve the original timestamp', () => {
  const html = render({ok: false, error: '代理 <失败>', stale: true, last_attempt_at: new Date().toISOString()});
  assert.match(html, /刷新失败/);
  assert.match(html, /已保留上次的 5 个节点/);
  assert.match(html, /代理 &lt;失败&gt;/);
  assert.ok(html.includes(when(vm.sources[0].last_success_at)));
  assert.match(render({last_success_at: null, ok: false}), /从未成功/);
});

test('show progress only for a running row and hide remote controls on manual sources', () => {
  const html = render({}, {rows: {'sample-x': {stage: 'proxy', fallback: 'direct'}}});
  assert.match(html, /直连失败，正在尝试代理/);
  assert.match(html, /refreshBtn [^>]*disabled/);
  assert.doesNotMatch(render({kind:'manual'}), /sub:refresh:|sub:route:/);
  assert.match(render({kind:'manual'}), /sub:nodes:sample-x/);
});

const own = {name: '<香港>', label: '来源一', source: 'sample-x', country: 'HK', ref: 'a'.repeat(64)};

test('review uses the server classification and keeps new, excluded and filtered rows separate', () => {
  const changes = ['client-fingerprint','server','udp-over-tcp'];
  const nodes = ['suggested','new','excluded'].map((match,id) =>
    ({id, name:'<日本>', country:'JP', region:'日本', protocol:'anytls', match, changes:id ? [] : changes}));
  const view = {
    skipped:[{row:4, reason:'<证书校验>'}], groups:['<策略组>'],
    review:{suggested:1, fields:changes, previous:1, available_before:2, available:3, new:1, excluded:1},
  };
  const input = {source:{label:'<示例>', color:'#555555'}, index:0, view, nodes, selected:new Set([0]),
    notice:'', tab:'original', rows:[nodes[0]], query:'', filter:'全部', regions:[], page:0, checkbox:() => ''};
  const quick = selectionReview(input);
  assert.match(quick, /逐项核对/);
  assert.match(quick, /沿用原选的 1 个/);
  assert.match(quick, /多出 1 个可选节点/);
  assert.doesNotMatch(quick, /id="remember"|<示例>|<策略组>|<证书校验>/);
  assert.deepEqual(nodes.map(reviewTab), ['original','new','excluded']);
  view.review.can_remember = true;
  const detail = selectionReview({...input, details:true, remember:true});
  assert.match(detail, /id="remember" type="checkbox" checked/);
  assert.match(detail, /&lt;日本&gt;/);
  assert.match(detail, /确认并更新订阅/);
  assert.match(detail, /已过滤/);
  assert.equal(lostPins(view, [{...nodes[0], pinned:true}], new Set()), 1);
  assert.equal(lostPins(view, [{...nodes[0], pinned:true}], input.selected), 0);
});

test('source row routes a pending review to the editor independently of the error wording', () => {
  const row = render({ok:false, stale:true, error:'变更', needs_review:true,
    review:{suggested:5, new:1}, incident:{count:3}});
  assert.match(row, /等待确认/);
  assert.match(row, /可沿用 5 个/);
  assert.match(row, /累计 3 次/);
  assert.match(row, /sub:nodes:sample-x/);
  assert.match(render({authorized:true, pending_recovery:true}), /通知回执待核对/);
});
const draft = {mode: 'node', node: own};

test('four route choices open outside the source row and keep legacy labels', () => {
  assert.equal(modeLabel('proxy,direct'), '代理优先');
  const menu = menuContent({mode:'direct,proxy'}, 'source');
  assert.equal(menu.match(/data-route="mode:/g).length, 4);
  assert.match(menu, /data-route="mode:direct,proxy" aria-pressed="true"/);
  assert.match(menuContent(draft,'source'), /aria-checked="false"/);
  assert.match(menuContent({mode:''},'batch'), /data-route="save" disabled/);
  const row = render({mode:'node', fetch_node:own, attempts:[{mode:'proxy'}]});
  assert.match(row, /代理成功/);
  assert.match(row, /指定节点/);
  assert.match(row, /&lt;香港&gt;/);
  assert.doesNotMatch(row, /<香港>|data-route="mode:|rt-editor/);
  assert.match(render({mode:'node'}), /需重新选择/);
});

test('node selection filters own, other and manual separately by name, region or source', () => {
  const other = {label:'来源二', source:'second', name:'01', region:'日本', country:'JP'};
  const manual = {label:'手动', source:'manual', name:'家', manual:true};
  const nodes = [own, other, manual];
  const search = (filter, term) => filterNodes(nodes,'sample-x',filter,term);
  assert.deepEqual(search('own','香港'), [own]);
  assert.deepEqual(search('other',' 日本 '), [other]);
  assert.deepEqual(search('manual',''), [manual]);
  assert.deepEqual(search('all','来源'), [own, other]);
  assert.deepEqual(filterNodes(nodes,'','other','jp'), [other]);
});

test('single and batch import send only a node reference and explicit fallback', () => {
  assert.deepEqual(wireMode(draft), {ref:own.ref, fallback:false});
  assert.deepEqual(wireMode({...draft, fallback:true}), {ref:own.ref, fallback:true});
  assert.equal(wireMode({...draft, mode:'proxy'}), 'proxy');
  assert.throws(()=>wireMode({mode:'node'}), /选择/);
  assert.match(importFields(draft), /data-edit-route="node"/);
  assert.doesNotMatch(importFields({mode:'direct'}), /拉取节点|role="switch"/);
  assert.match(profileRoute(draft,'<u>'), /data-uid="&lt;u&gt;"/);
  assert.doesNotMatch(profileRoute(draft,'<u>'), /<香港>|<u>/);
});

test('receipt records actual attempts, duration, stale data and recovery actions', () => {
  const result = resultContent({ok:true, label:'示例', nodes:2, attempts:[
    {mode:'node', node:own, elapsed_ms:1000, error:'<连接超时>'}, {mode:'proxy', elapsed_ms:200}
  ]});
  assert.match(result, /已通过本机代理拉取/);
  assert.match(result, /1\.2 秒/);
  assert.match(result, /&lt;连接超时&gt;/);
  assert.doesNotMatch(result, /<香港>|<连接超时>/);
  const stale = {ok:false, label:'示例', error:'指定节点已失效', stale:true, nodes:3, attempts:[{mode:'node',missing:true,error:'失效'}]};
  assert.match(resultContent(stale), /保留上次的 3 个节点/);
  assert.match(resultContent(stale), /data-route="change"/);
  assert.match(render(stale), /sub:change:sample-x/);
});
