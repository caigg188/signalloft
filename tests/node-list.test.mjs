import test from 'node:test';
import assert from 'node:assert/strict';
import { project, scenes, vm } from '../web/ui.js';
import { exits, home } from '../web/gateway.js';
import { diagnosticAction } from '../web/diagnostics.js';
import { filt, nodeDetail, resetNodeFilters, showRows } from '../web/nodes.js';
import { facts } from '../web/ip-facts.js';
import { products } from '../web/ip-score.js';

const initialFilters = { ...filt };

function fixture(t) {
  const dialog = { showModal() { this.open = true; } };
  const elements = {
    '#rows': {}, '#pager': {}, '#filtercount': {}, '#latestScan': {}, '#activeNodes': {}, '.nodeReset': {},
    '#dialog': dialog, '#dialogTitle': { focus() {} },
  };
  globalThis.document = { querySelector: (s) => elements[s] };
  t.after(() => { delete globalThis.document; });
  t.mock.method(globalThis, 'fetch', () => assert.fail('node views must not start network probes'));
  const nodes = Array.from({ length: 53 }, (_, i) => ({
    name: '节点 <' + i + '>', node_ref: 'ref' + i, delay: i + 1,
    protocol: 'vless', loaded: i !== 50, source: '订阅', country: 'JP', region: '日本',
  }));
  const groups = [
    { name: '自选 AI', target: nodes[52].name },
    { name: '🚀 节点选择', target: nodes[51].name },
    { name: '📱 通讯 / 社交', target: 'DIRECT' },
    { name: '🎬 流媒体', target: nodes[52].name },
    { name: '🍎 Apple', target: nodes[50].name },
    { name: '未使用的组', target: nodes[49].name },
  ];
  Object.assign(vm, {
    view: 'nodes', status: { sources: [], ai: { group: '自选 AI' }, history: [], check: {} },
    net: { nodes, groups, connected: true, mode: 'rule' }, probes: new Map(),
    ipSelected: new Set(['ref30']), ipRecords: new Map(), exits: new Map(),
  });
  Object.assign(filt, initialFilters);
  function rows() {
    project();
    showRows();
    return [...elements['#rows'].innerHTML.matchAll(/<tr data-id="(\d+)"/g)].map((m) => +m[1]);
  }
  function detail(category) {
    rows();
    nodeDetail(vm.nodes[52], category);
    return dialog.innerHTML;
  }
  return { rows, detail, elements };
}

test('default order keeps published order within each pin group, recent checks remain opt-in', (t) => {
  const { rows, elements } = fixture(t);
  for (const id of [52, 25]) {
    const node_ref = 'ref' + id;
    const observation = { node_ref, binding: 'stable', observed_at: new Date().toISOString() };
    const report = { ip: '192.0.2.' + id, asns: [], providers: [], observation };
    vm.ipRecords.set(node_ref, { key: node_ref, report, facts: facts(report) });
  }
  assert.equal(filt.sort, '');
  const original = rows();
  assert.deepEqual(original.slice(0, 4), [51, 52, 0, 1]);
  assert.equal(elements['.nodeReset'].disabled, true);
  filt.sort = '最近检测';
  assert.deepEqual(rows().slice(0, 4), [52, 51, 25, 0]);
  assert.equal(elements['.nodeReset'].disabled, false);
  resetNodeFilters();
  assert.deepEqual(rows(), original);
  assert.equal(elements['.nodeReset'].disabled, true);
});

test('reset clears filters and returns to page one without changing the view, page size or comparison', (t) => {
  const { rows, elements } = fixture(t);
  Object.assign(filt, { limit: 20, page: 1, view: 'services' });
  assert.equal(rows().length, 20);
  assert.equal(elements['.nodeReset'].disabled, false);
  Object.assign(filt, {
    q: 'missing', src: '订阅', area: '日本', type: '住宅宽带', service: 'ChatGPT',
    tested: true, active: true, sort: '延迟优先', filtersOpen: true,
  });
  assert.deepEqual(rows(), []);
  assert.match(elements['#rows'].innerHTML, /data-act="reset"/);
  resetNodeFilters();
  assert.deepEqual(filt, { ...initialFilters, limit: 20, view: 'services' });
  assert.deepEqual(rows().slice(0, 3), [51, 52, 0]);
  assert.equal(elements['.nodeReset'].disabled, true);
  assert.deepEqual([...vm.ipSelected], ['ref30']);
});

test('selected routes pin once before sort and pagination in both views, independently of comparison', (t) => {
  const { rows, elements } = fixture(t);
  const first = rows();
  assert.equal(first.length, 50);
  assert.deepEqual(first.slice(0, 4), [51, 52, 0, 1]);
  assert.match(elements['#rows'].innerHTML, /AI \/ Google \+1/);
  assert.match(elements['#activeNodes'].innerHTML, /<b>2<\/b>/);
  assert.deepEqual(vm.nodes[52].scenes, ['AI / Google', '流媒体']);
  filt.page = 1;
  const last = rows();
  assert.deepEqual(last, [48, 49, 50]);
  assert.equal(new Set([...first, ...last]).size, 53);
  Object.assign(filt, { sort: '延迟优先', view: 'services', page: 0 });
  assert.deepEqual(rows(), first);
  filt.active = true;
  assert.deepEqual(rows(), [51, 52]);
  filt.q = '<52>';
  assert.deepEqual(rows(), [52]);
  assert.deepEqual(vm.ipOrder, ['ref52']);
  vm.net.groups.forEach((g) => { g.target = 'DIRECT'; });
  assert.deepEqual(rows(), []);
  assert.equal(elements['#activeNodes'].hidden, false);
});

test('global, direct and offline modes do not pin inactive rule groups or change diagnostic defaults', (t) => {
  const { rows, elements } = fixture(t);
  filt.active = true;
  Object.assign(vm.net, { mode: 'global', global_target: vm.net.nodes[3].name });
  assert.deepEqual(rows(), [3]);
  assert.deepEqual(vm.nodes[3].scenes, ['全局代理']);
  assert.equal(vm.nodes[52].role, 'AI / Google');
  vm.net.mode = 'direct';
  assert.deepEqual(rows(), []);
  Object.assign(vm.net, { mode: 'rule', connected: false });
  assert.deepEqual(rows(), []);
  filt.active = false;
  assert.equal(rows()[0], 0);
  assert.equal(elements['#activeNodes'].hidden, true);
});

test('AI and Google have separate pins, paths and diagnostic targets, even when sharing an exit', async (t) => {
  const { rows, elements } = fixture(t);
  const ai = vm.net.groups[0];
  const google = { name: '🔍 Google', target: vm.net.nodes[49].name };
  vm.net.groups.push(google);
  for (const g of vm.net.groups) g.path = [g.name, g.target];
  ai.path = [ai.name, '⚡ 美国自动选择', ai.target];
  Object.assign(vm.status, { google: { group: google.name }, config: {}, profile: { name: '聚合' } });
  Object.assign(vm, { focus: 1, system: { ports: [], proxies: {} } });
  vm.net.dns = {};
  filt.active = true;
  assert.deepEqual(rows(), [49, 51, 52]);
  assert.deepEqual(vm.nodes[49].scenes, ['Google']);
  assert.deepEqual(vm.nodes[52].scenes, ['AI', '流媒体']);
  assert.equal(vm.nodes[52].role, 'AI');
  assert.equal(vm.nodes[49].role, '');
  assert.match(home(), /AI · 自动选择.*Google · 固定节点.*默认出口/s);
  assert.equal(scenes().length, 7);
  const flow = exits();
  assert.match(flow, /class="card exitFlow"/);
  assert.match(flow, /class="ef-chain"/);
  assert.match(flow, /data-act="exitconn:scene:/);
  assert.match(flow, /data-act="exitconn:group:/);
  assert.match(flow, /class="ef-gname">美国自动选择</);
  assert.equal((flow.match(/class="ef-exit(?=[ "])/g) || []).length, 5);
  await diagnosticAction('diag:google');
  assert.match(elements['#dialog'].innerHTML, /当前选择.*Google.*节点 &lt;49&gt;/);
  assert.doesNotMatch(elements['#dialog'].innerHTML, /节点 &lt;52&gt;/);

  google.target = ai.target;
  google.path = [google.name, ai.target];
  assert.deepEqual(rows(), [51, 52]);
  assert.deepEqual(vm.nodes[52].scenes, ['AI', 'Google', '流媒体']);
  const map = exits();
  assert.match(map, /自动选择/);
  assert.match(map, /固定节点/);
  assert.equal((map.match(/class="ef-exit(?=[ "])/g) || []).length, 4);

  vm.status.google.group = ai.name;
  assert.equal(scenes().length, 6);
  assert.equal((exits().match(/class="ef-exit(?=[ "])/g) || []).length, 4);
  assert.match(home(), /AI \/ Google · 自动选择.*默认出口/s);
});

test('details use the matching observation, service categories and probe history without starting tests', (t) => {
  const { detail } = fixture(t);
  const ip = '192.0.2.1';
  const providers = ['one', 'two'].map((id) => ({
    id, name: id, state: 'ok', asn: 64496, org: 'Example <network>', usage: 'residential',
    geo: { code: 'JP', city: 'Tokyo' }, signals: { proxy: false, abuser: false, vpn: false, tor: false },
  }));
  const observation = {
    node_ref: 'ref52', binding: 'stable', observed_at: new Date().toISOString(),
    checks: Object.keys(products).map((id) => ({ id, state: id === 'netflix' ? 'region' : 'normal' })),
  };
  const report = { ip, asns: [64496], providers, observation };
  const record = { key: 'ref52', report, facts: facts(report) };
  vm.ipRecords.set(record.key, record);
  vm.probes.set(vm.net.nodes[52].name, { cloudflare: { state: 'passed', delay: 18 } });
  const html = detail();
  assert.match(html, /节点 &lt;52&gt;/);
  assert.match(html, /Example &lt;network&gt;/);
  assert.match(html, /<strong>100<\/strong>/);
  assert.match(html, /AI 适用度/);
  assert.match(html, /Cloudflare 204.*符合预期/);
  assert.match(html, /ip:drawer:ref52/);
  assert.match(html, /ip:site:ref52:netflix.*地区受限/);
  const keys = (s) => [...s.matchAll(/data-act="ip:site:ref52:(\w+)"/g)].map((m) => m[1]).sort();
  assert.deepEqual(keys(html), Object.keys(products).sort());
  assert.deepEqual(['AI', '流媒体', '社交通讯'].flatMap((c) => keys(detail(c))).sort(), keys(html));
  observation.binding = 'multiple';
  assert.match(detail(), /多出口/);
  observation.binding = 'stable';
  for (const state of [{ phase: 'checking' }, { options: [{}] }, { expires: 1 }]) {
    vm.ipRecords.set(record.key, { ...record, ...state });
    assert.doesNotMatch(detail(), /ip:site:|<strong>100<\/strong>/);
  }
  vm.ipRecords.set(record.key, record);
  vm.exits.set(record.key, { status: 'ok', ip: '192.0.2.2' });
  const changed = detail();
  assert.match(changed, /192\.0\.2\.2/);
  assert.match(changed, /ip:start:ref52/);
  assert.doesNotMatch(changed, /192\.0\.2\.1|ip:site:|<strong>100<\/strong>/);
  filt.tested = true;
  detail();
  assert.deepEqual(vm.ipOrder, []);
});
