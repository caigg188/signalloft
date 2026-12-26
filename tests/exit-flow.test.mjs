import test from 'node:test';
import assert from 'node:assert/strict';
import { project, vm } from '../web/ui.js';
import { exits } from '../web/gateway.js';
import { exitConnectionsHtml, updateCounts } from '../web/exits.js';

function setup() {
  const nodes = [
    { name: '订阅-美国|vless|01', node_ref: 'ref-us1', source: '订阅', protocol: 'vless', region: '美国', country: 'US', delay: 100, loaded: true },
    { name: '订阅-美国|vless|02', node_ref: 'ref-us2', source: '订阅', protocol: 'vless', region: '美国', country: 'US', delay: 120, loaded: true },
    { name: '订阅-香港|vless|04', node_ref: 'ref-hk4', source: '订阅', protocol: 'vless', region: '香港', country: 'HK', delay: 60, loaded: true },
  ];
  const groups = [
    { name: '🤖 AI', kind: 'select', path: ['🤖 AI', nodes[0].name], target: nodes[0].name, members: 2 },
    { name: '🔍 Google', kind: 'select', path: ['🔍 Google', '⚡ Google 美国自动选择', nodes[0].name], target: nodes[0].name, members: 2 },
    { name: '🚀 节点选择', kind: 'select', path: ['🚀 节点选择', nodes[2].name], target: nodes[2].name, members: 1 },
    { name: '📱 通讯 / 社交', kind: 'select', path: ['📱 通讯 / 社交', '🇺🇸 美国', nodes[0].name], target: nodes[0].name, members: 1 },
    { name: '🎬 流媒体', kind: 'select', path: ['🎬 流媒体', nodes[0].name], target: nodes[0].name, members: 1 },
    { name: '💻 开发 / 技术', kind: 'select', path: ['💻 开发 / 技术', '🚀 节点选择', nodes[2].name], target: nodes[2].name, members: 1 },
    { name: '🍎 Apple', kind: 'select', path: ['🍎 Apple', 'DIRECT'], target: 'DIRECT', members: 1 },
    { name: '🇺🇸 美国', kind: 'select', path: ['🇺🇸 美国', nodes[0].name], target: nodes[0].name, members: 1 },
  ];
  const hidden_groups = [{
    name: '⚡ Google 美国自动选择', kind: 'url-test', path: ['⚡ Google 美国自动选择', nodes[0].name],
    target: nodes[0].name, members: 2, hidden: true,
  }];
  const items = [
    { host: 'old.google.com', chains: [nodes[1].name, '⚡ Google 美国自动选择', '🔍 Google'], down: 9000, up: 1000 },
    { host: 'google.com', chains: [nodes[0].name, '⚡ Google 美国自动选择', '🔍 Google'], down: 200, up: 100 },
    { host: 'www.google.com', chains: [nodes[0].name, '⚡ Google 美国自动选择', '🔍 Google'], down: 50, up: 50 },
    { host: 'chatgpt.com', chains: [nodes[0].name, '🤖 AI'], down: 400, up: 200 },
    { host: 'api.telegram.org', chains: [nodes[0].name, '🇺🇸 美国', '📱 通讯 / 社交'], down: 100, up: 100 },
    { host: 'example.com', chains: [nodes[2].name, '🚀 节点选择'], down: 100, up: 100 },
    { host: 'apple.com', chains: ['DIRECT', '🍎 Apple'], down: 10, up: 10 },
    { host: 'baidu.com', chains: ['DIRECT'], down: 10, up: 10 },
  ];
  Object.assign(vm, {
    view: 'exits',
    status: { sources: [{ id: 's', label: '订阅' }], ai: { group: '🤖 AI' }, google: { group: '🔍 Google' }, history: [], check: {} },
    net: { nodes, groups, hidden_groups, connected: true, mode: 'rule' },
    probes: new Map(), exits: new Map(), ipRecords: new Map(), ipSelected: new Set(), ipHistory: new Map(),
    traffic: { connected: true, items, at: 1, down: 0, up: 0 },
    system: { ports: [], proxies: {} },
    samples: [],
  });
  project();
}

test('flow merges shared exits, summarizes the strategy and keeps group drill-down', () => {
  setup();
  const html = exits();
  assert.match(html, /class="card exitFlow"/);
  assert.match(html, /data-act="exitconn:scene:/);
  assert.match(html, /data-act="exitconn:group:/);
  assert.match(html, /Google 美国自动选择/);
  assert.match(html, /美国组 · 自动测速/);
  assert.match(html, /美国组 · 手动选择/);
  assert.match(html, /跟随默认流量/);
  assert.match(html, /本机直连/);
  assert.doesNotMatch(html, /data-flow-group-count|ef-arrow|ef-chev/);
  assert.match(html, /7 条场景连接/);
  assert.equal((html.match(/class="ef-track"/g) || []).length, 7);
  assert.equal((html.match(/class="ef-bundle"/g) || []).length, 3);
  assert.ok(html.includes('exitconn:group:' + encodeURIComponent('⚡ Google 美国自动选择')));
  assert.match(html, /4 个场景共用/);
  assert.match(html, /2 个场景共用/);
  assert.match(html, /1 条仍走美国 02/);
  assert.match(html, /订阅 · VLESS/);
  assert.equal((html.match(/class="ef-exit(?=[ "])/g) || []).length, 3);
  assert.doesNotMatch(html, /class="destination /);
});

test('fallback remains visible when the selected region has its own group', () => {
  setup();
  const route = vm.net.groups[2];
  const fallback = { name: '🛟 故障转移', kind: 'fallback', members: 2 };
  vm.net.groups.push(fallback, { name: '🇭🇰 香港', kind: 'select' });
  route.path = [route.name, fallback.name, '🇭🇰 香港', route.target];
  const html = exits();
  assert.match(html, /<span>故障转移<\/span>/);
  assert.ok(html.includes('exitconn:group:' + encodeURIComponent(fallback.name)));
  assert.doesNotMatch(html, /故障转移 · 故障转移/);
});

test('scene connection drawer filters by chains.at(-1) and aggregates hosts by traffic', () => {
  setup();
  const html = exitConnectionsHtml('scene', '🔍 Google');
  assert.match(html, /场景 · 当前连接/);
  assert.match(html, /<b>3<\/b> 条活跃连接/);
  assert.match(html, /1 条连接仍沿用旧路径/);
  assert.match(html, /old\.google\.com/);
  assert.match(html, /google\.com/);
  assert.match(html, /www\.google\.com/);
  assert.match(html, /旧路径/);
  assert.match(html, /10 KB/);
  // By traffic: old.google.com (10000 B) comes before google.com (300 B) and www.google.com (100 B).
  assert.ok(html.indexOf('>old.google.com<') < html.indexOf('>google.com<'));
  assert.ok(html.indexOf('>google.com<') < html.indexOf('>www.google.com<'));
  // Only the Google scene's chains: chatgpt.com (AI) must not appear.
  assert.doesNotMatch(html, /chatgpt\.com/);
});

test('group connection drawer includes nested chains, hidden metadata and scene references', () => {
  setup();
  const html = exitConnectionsHtml('group', '⚡ Google 美国自动选择');
  assert.match(html, /代理组 · 自动测速/);
  assert.match(html, /隐藏自动组 · 2 个选项/);
  assert.match(html, /被引用的场景/);
  assert.match(html, /Google/);
  assert.match(html, /<b>3<\/b> 条活跃连接/);

  const select = exitConnectionsHtml('group', '🚀 节点选择');
  assert.match(select, /默认流量/);
  assert.match(select, /开发 \/ 技术/);
  assert.match(select, /2<\/b> 个场景引用/);
  assert.match(select, /example\.com/);
  assert.doesNotMatch(select, /chatgpt\.com/);

  const empty = exitConnectionsHtml('scene', '🎬 流媒体');
  assert.match(empty, /当前没有活跃连接/);
});

test('a host retains all paths and a vanished exit filter stays clearable', () => {
  setup();
  const scene = '🔍 Google';
  const old = vm.net.nodes[1].name;
  vm.traffic.items[0].host = 'google.com';
  const html = exitConnectionsHtml('scene', scene);
  assert.match(html, /实际出口/);
  assert.match(html, /美国 01<b>2 条/);
  assert.match(html, /美国 02<b>1 条/);
  const host = html.split('class="ec-list"')[1].split('</button>')[0];
  assert.match(host, /× 2/);
  assert.match(host, /美国 01/);
  assert.match(host, /美国 02/);
  assert.match(host, /旧路径/);
  const selected = exitConnectionsHtml('scene', scene, { filter: old, single: true });
  const records = selected.split('class="ec-records"')[1];
  assert.match(records, /↓ 9 KB　↑ 1000 B/);
  assert.doesNotMatch(records, /美国 01|www.google.com/);
  vm.traffic.items.shift();
  const gone = exitConnectionsHtml('scene', scene, { filter: old });
  assert.match(gone, /没有符合筛选条件的连接/);
  assert.match(gone, /移除此筛选/);
  assert.doesNotMatch(gone, /旧路径/);
});

test('changing the current selection reclassifies paths without moving the exit filter', () => {
  setup();
  const scene = vm.net.groups[1];
  const filter = vm.net.nodes[1].name;
  const detail = () => exitConnectionsHtml('scene', scene.name, { filter, single: true });
  assert.match(detail(), /1 条连接仍沿用旧路径/);
  for (const group of [scene, vm.net.hidden_groups[0]]) {
    group.target = filter;
    group.path[group.path.length - 1] = filter;
  }
  const html = detail();
  assert.match(html, /2 条连接仍沿用旧路径/);
  const records = html.split('class="ec-records"')[1];
  assert.match(records, /old\.google\.com/);
  assert.doesNotMatch(records, /旧路径|美国 01/);
});

test('actual exit choices distinguish identical short names from different channels', () => {
  setup();
  const other = { ...vm.net.nodes[0], source: '其他', name: '其他-美国|vless|01', node_ref: 'other' };
  vm.net.nodes.push(other);
  vm.traffic.items[0].chains[0] = other.name;
  project();
  const html = exitConnectionsHtml('scene', '🔍 Google');
  assert.ok(html.includes(vm.net.nodes[0].name + '<b>2 条'));
  assert.ok(html.includes(other.name + '<b>1 条'));
});

test('an exit separates selected scenes from all connections actually using it', () => {
  setup();
  const html = exitConnectionsHtml('exit', vm.net.nodes[0].name);
  assert.ok(html.includes('<b>4</b> 个场景引用'));
  assert.match(html, /Google.*2 条经此出口/s);
  assert.match(html, /流媒体.*0 条经此出口/s);
  assert.match(html, /data-act="node-0"/);
  assert.match(html, /chatgpt.com/);
  assert.doesNotMatch(html, /old.google.com/);
  const direct = exitConnectionsHtml('exit', 'DIRECT');
  assert.match(direct, /apple.com/);
  assert.match(direct, /baidu.com/);
  assert.doesNotMatch(direct, /data-act="node-/);
});

test('polling updates warnings and counts in original scene order', (t) => {
  setup();
  const values = new Map();
  globalThis.document = { querySelector(selector) {
    if (!values.has(selector)) values.set(selector, {});
    return values.get(selector);
  } };
  t.after(() => { delete globalThis.document; });
  updateCounts();
  const value = (selector) => values.get(selector).textContent;
  assert.equal(value('[data-flow-old="1"]'), '1 条仍走美国 02');
  assert.equal(value('[data-flow-scene-count="3"]'), '1');
  assert.equal(value('[data-flow-scene-count="5"]'), '0');
  vm.traffic.items.shift();
  updateCounts();
  assert.equal(value('.ef-oldnote'), '');
  assert.equal(value('[data-flow-old="1"]'), '');
  assert.equal(value('#totalConns'), '6 条场景连接');
  vm.traffic.connected = false;
  updateCounts();
  assert.equal(value('[data-flow-scene-count="1"]'), '—');
  assert.equal(value('#totalConns'), '连接数据不可用');
  assert.doesNotMatch(exitConnectionsHtml('scene', '🔍 Google'), /google.com|旧路径/);
});

test('unresolved routes and rejection remain distinct, host names stay escaped', () => {
  setup();
  const g = vm.net.groups[0];
  g.path = [g.name];
  g.target = '';
  assert.match(exits(), /出口未解析/);
  assert.doesNotMatch(exitConnectionsHtml('scene', g.name), /旧路径/);
  g.target = 'REJECT';
  g.path.push('REJECT');
  assert.match(exits(), /拒绝连接/);
  vm.traffic.items[3].host = '<img src=x>';
  assert.match(exitConnectionsHtml('scene', g.name), /&lt;img src=x&gt;/);
});

test('individual connections are paged and scoped to a selected host', () => {
  setup();
  const row = vm.traffic.items[1];
  for (let i = 0; i < 41; i++) vm.traffic.items.push({ ...row, down: 400 + i });
  const state = { host: row.host, single: true };
  const first = exitConnectionsHtml('scene', '🔍 Google', state);
  assert.equal((first.match(/class="ec-row"/g) || []).length, 40);
  assert.ok(first.includes('1 / 2'));
  const last = exitConnectionsHtml('scene', '🔍 Google', { ...state, page: 1 });
  assert.equal((last.match(/class="ec-row"/g) || []).length, 2);
  assert.doesNotMatch(last, /www.google.com|old.google.com/);
});
