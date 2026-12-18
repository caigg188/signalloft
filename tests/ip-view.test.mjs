import test from 'node:test';
import assert from 'node:assert/strict';
import { fullReport } from '../web/ip-view.js';
import { vm } from '../web/ui.js';
import { facts } from '../web/ip-facts.js';
import { products } from '../web/ip-score.js';

const node = { protocol: 'vless', multiplier: 2, display: 'Node <&>', country: 'JP' };
const provider = (id, city) => ({
  id,
  name: id,
  state: 'ok',
  asn: 64496,
  org: 'Example <network>',
  usage: 'residential',
  geo: { code: 'JP', city },
  signals: { proxy: false, abuser: false, vpn: false, tor: false },
});
function fixture(measured = true) {
  const rows = [
    { id: 'ripe', state: 'ok', asns: [64496], prefix: '192.0.2.0/24' },
    { id: 'rir', state: 'ok', registered_code: 'JP' },
    { id: 'radar', state: 'ok', human: 61.4, bot: 38.6 },
    { id: 'abuse', state: 'ok', reports: 0, reporters: 0, confidence: 0 },
  ];
  if (measured) rows.push(provider('example1', 'Tokyo'), provider('example2', 'Osaka'));
  const ip = '192.0.2.1';
  const report = {
    ip,
    asns: [64496],
    providers: rows,
    observation: {
      node_ref: 'test',
      binding: 'stable',
      echoes: [{ ip }],
      after: [{ ip }],
      checks: Object.keys(products).map((id) => ({ id, state: 'normal' })),
    },
  };
  return { key: 'test', report, facts: facts(report), restored: true };
}
test('node and standalone reports show source votes, earned points and independent ASN data', () => {
  const item = fixture();
  assert.equal(item.facts.countries.winner, 'JP');
  assert.equal(item.facts.cityVotes.winner, '');
  assert.equal(item.facts.typeVotes.hits, 2);
  for (const drawer of [true, false]) {
    const html = fullReport(item, drawer, node);
    assert.match(html, /Example &lt;network&gt;/);
    assert.match(html, /存在分歧/);
    assert.match(html, /最高 1\/2/);
    assert.match(html, /原生 IP/);
    assert.match(html, /上次检测/);
    assert.match(html, /置信分 <b>0 \/ 100/);
    assert.match(html, /61\.4%/);
    for (const max of [45, 40, 15]) assert.ok(html.includes('>' + max + '<small> / ' + max));
    assert.doesNotMatch(html, /日常分流|分流核验|日常路径/);
    if (drawer) {
      assert.deepEqual(
        Array.from(html.matchAll(/aria-pressed="(true|false)">([^<]+)<\/button>/g), (m) => [m[1], m[2]]),
        [
          ['true', 'IP 属性'],
          ['false', '评分依据'],
          ['false', '数据库比对'],
          ['false', '服务检测'],
          ['false', '来源明细'],
        ],
      );
    }
  }
});
test('source details include ipapi.is fallback and distinguish two failed routes', () => {
  const item = fixture();
  const ipapi = { ...provider('ipapi', 'Tokyo'), primary_error: 'tls' };
  item.report.providers.push(ipapi);
  item.facts = facts(item.report);
  assert.match(fullReport(item), /新加坡备用成功/);
  ipapi.state = 'timeout';
  item.facts = facts(item.report);
  assert.match(fullReport(item), /主备均连接失败/);
  assert.match(fullReport(item), /新加坡备用请求超时/);
});
test('unknown evidence never earns a full score, manual reports have no service probes', () => {
  const item = fixture(false);
  delete item.report.observation;
  const html = fullReport(item);
  assert.match(html, /产品地区参考/);
  assert.match(html, /暂不出分/);
  assert.match(html, /—<small> \/ 45/);
  assert.doesNotMatch(html, /45<small> \/ 45|节点协议|ip:scope|class="entryLine"/);
});
test('all 18 public entries appear once, with service details independent from daily routing', () => {
  const item = fixture();
  item.tab = 'services';
  item.expanded = 'gpt';
  item.report.observation.checks[0].route = { chain: ['old-daily-node'] };
  const html = fullReport(item, true, node);
  const ids = Array.from(html.matchAll(/data-act="ip:row:(\w+)"/g), (m) => m[1]);
  assert.equal(ids.length, 18);
  assert.deepEqual(ids.sort(), Object.keys(products).sort());
  assert.match(html, /ip:single:gpt/);
  assert.doesNotMatch(html, /old-daily-node|日常|分流/);
  item.filter = '3';
  const media = fullReport(item, true, node);
  assert.match(media, /ip:row:premium/);
  assert.doesNotMatch(media, /ip:row:gpt/);
});
test('IP lookup notices use the configured daily port without exposing invalid values', (t) => {
  const status = vm.status;
  t.after(() => { vm.status = status; });
  const item = { facts: { rows: [] } };
  vm.status = { clash: {} };
  assert.match(fullReport(item), /本机 7897/);
  vm.status.clash.mixed_port = 8123;
  assert.match(fullReport(item), /本机 8123/);
  for (const bad of [null, 0, 65536, '<script>']) {
    vm.status.clash.mixed_port = bad;
    assert.match(fullReport(item), /端口配置无效/);
    assert.doesNotMatch(fullReport(item), /7897|<script>/);
  }
});
test('loading describes only requested services and never fabricates percentage completion', () => {
  const item = { key: 'test', phase: 'observe', started: performance.now(), count: 2 };
  let html = fullReport(item, true, node);
  assert.match(html, /双站回显 · 2 项预检/);
  assert.match(html, /Node &lt;&amp;&gt;/);
  assert.doesNotMatch(html, /分流|18 项|aria-valuenow/);
  item.phase = 'lookup';
  html = fullReport(item, false, node);
  assert.match(html, /正在汇总 IP 情报/);
  assert.match(html, /class="done"/);
  item.key = 'manual';
  item.count = 0;
  assert.doesNotMatch(fullReport(item), /双站回显|核对出口|项预检/);
});
