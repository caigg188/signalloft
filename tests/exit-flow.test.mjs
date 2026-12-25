import test from 'node:test';
import assert from 'node:assert/strict';
import { project, vm } from '../web/ui.js';
import { exits, exitConnectionsHtml } from '../web/gateway.js';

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

test('exit flow renders the real group chain, hidden kinds, channels and old paths', () => {
  setup();
  const html = exits();
  assert.match(html, /class="card exitFlow"/);
  assert.match(html, /data-act="exitconn:scene:/);
  assert.match(html, /data-act="exitconn:group:/);
  assert.match(html, /Google 美国自动选择/);
  assert.match(html, /自动测速 · 2 项 · 全组 <span data-flow-group-count="[^"]*">3<\/span> 条连接/);
  assert.match(html, /4 个场景共用/);
  assert.match(html, /2 个场景共用/);
  assert.match(html, /1 条连接沿用旧路径（Google → 美国 02）/);
  assert.match(html, /class="ef-src"/);
  assert.equal((html.match(/class="ef-exit(?=[ "])/g) || []).length, 3);
  assert.doesNotMatch(html, /class="destination /);
});

test('scene connection drawer filters by chains.at(-1) and aggregates hosts by traffic', () => {
  setup();
  const html = exitConnectionsHtml('scene', '🔍 Google');
  assert.match(html, /场景 · 当前连接/);
  assert.match(html, /3 条活跃连接/);
  assert.match(html, /1 条连接仍沿用旧路径/);
  assert.match(html, /old\.google\.com/);
  assert.match(html, /google\.com/);
  assert.match(html, /www\.google\.com/);
  assert.match(html, /旧路径/);
  assert.match(html, /10 KB/);
  // By traffic: old.google.com (10000 B) comes before google.com (300 B) and www.google.com (100 B).
  assert.ok(html.indexOf('old.google.com') < html.indexOf('google.com'));
  assert.ok(html.indexOf('google.com') < html.indexOf('www.google.com'));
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
  assert.match(html, /3 条活跃连接/);

  const select = exitConnectionsHtml('group', '🚀 节点选择');
  assert.match(select, /默认流量/);
  assert.match(select, /开发 \/ 技术/);
  assert.match(select, /2<\/b> 个场景引用/);
  assert.match(select, /example\.com/);
  assert.doesNotMatch(select, /chatgpt\.com/);

  const empty = exitConnectionsHtml('scene', '🎬 流媒体');
  assert.match(empty, /当前没有活跃连接/);
});
