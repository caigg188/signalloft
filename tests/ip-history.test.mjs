import test from 'node:test';
import assert from 'node:assert/strict';
import { vm } from '../web/ui.js';
import { usage } from '../web/ip-facts.js';
import { accessBadge, originBadge } from '../web/ip-panels.js';
import { assess, products } from '../web/ip-score.js';
import { applyArchive, applyBasics, dayLabel, expireReports, readArchive } from '../web/ip-history.js';
import { filteredHistory, recentFilter, recentPanel } from '../web/ip-recent.js';
import { fullReport } from '../web/ip-view.js';

const now = Date.parse('2026-12-17T11:00:00+08:00');
const ref = (key) => ({ node_ref: key, name: '来源-' + key, display: '东京 <' + key + '>' });
function setup() {
  vm.nodes = [ref('a'), ref('b'), ref('c')];
  vm.net = { nodes: vm.nodes };
  vm.ipHistory = new Map();
  vm.ipRecords = new Map();
  Object.assign(recentFilter, { q: '', kind: 'all', limit: 50 });
}
function sample() {
  const nodes = ['a', 'b', 'missing'].map((key, i) => ({
    expires: now / 1000 + 10 * (i + 1),
    observation: {
      node_ref: key, echoes: [{ ip: '192.0.2.1' }], binding: 'stable',
      observed_at: new Date(now - 86400000 + i * 10000).toISOString(),
      checks: Object.keys(products).map((id) => ({ id, state: i ? 'login' : 'normal' })),
    },
  }));
  return {
    id: 'recent', kind: 'manual', expires: now / 1000 + 90, nodes,
    report: {
      ip: '192.0.2.1', checked_at: new Date(now).toISOString(), asns: [64496],
      providers: [
        ...['ipapi', 'ipquery'].map((id) => ({
          id, name: id, state: 'ok', usage: 'business', geo: { code: 'JP', city: '东京' },
          signals: { abuser: false, proxy: false, hosting: false },
        })),
        { id: 'ripe', name: 'RIPEstat', state: 'ok', asns: [64496] },
        { id: 'rir', name: 'RIR', state: 'ok', registered_code: 'JP' },
        { id: 'radar', name: 'Radar', state: 'unconfigured' },
        { id: 'ipfast', name: 'IPfastcheck', state: 'timeout' },
      ],
    },
  };
}

test('manual overwrite keeps measured nodes separate and honors both expiry clocks', () => {
  setup();
  const row = sample();
  applyArchive(vm, [row], true, now);
  const saved = vm.ipHistory.get('past-recent');
  const a = vm.ipRecords.get('a'), b = vm.ipRecords.get('b');
  assert.deepEqual([...vm.ipRecords.keys()], ['a', 'b']);
  assert.equal(saved.members.length, 2);
  assert.equal(assess(saved).node, false);
  assert.equal(assess(a).results.claude.actual, 'normal');
  assert.equal(assess(b).results.claude.actual, 'login');
  assert.equal(a.report.checked_at, row.report.checked_at);
  assert.equal(a.report.observation.observed_at, row.nodes[0].observation.observed_at);
  assert.ok(expireReports(vm, now + 10000));
  assert.deepEqual([...vm.ipRecords.keys()], ['b']);
  assert.equal(saved.members.length, 1);
  assert.ok(expireReports(vm, now + 90000));
  assert.equal(vm.ipHistory.size + vm.ipRecords.size, 0);
});

test('reload respects recall, removes stale refs and never sends retries from archived reports', () => {
  setup();
  const row = sample();
  row.pending = { ipfast: ['proxy'] };
  applyArchive(vm, [row], false, now);
  assert.equal(vm.ipRecords.size, 0);
  assert.equal(vm.ipHistory.size, 1);
  const item = vm.ipHistory.get('past-recent');
  assert.deepEqual(item.facts.missing, ['IPfastcheck']);
  for (const tab of ['attr', 'db', 'sources', 'services']) {
    item.tab = tab;
    const html = fullReport(item, true);
    assert.doesNotMatch(html, /ip:retry|ip:scope|ip:single/);
  }
  applyArchive(vm, [row], true, now);
  assert.equal(vm.ipRecords.size, 2);
  applyArchive(vm, [row], false, now);
  assert.equal(vm.ipRecords.size, 0);
  row.kind = 'node';
  row.report.observation = { ...row.nodes[0].observation, node_ref: null };
  row.nodes = [];
  applyArchive(vm, [row], true, now);
  assert.equal(vm.ipRecords.size, 0);
  const gone = vm.ipHistory.get('past-recent');
  gone.tab = 'services';
  gone.expanded = 'claude';
  const html = fullReport(gone, true);
  assert.match(html, /服务检测/);
  assert.doesNotMatch(html, /ip:scope|ip:single/);
});

test('list sorts and searches shared nodes and escapes source names', () => {
  setup();
  const one = sample();
  one.kind = 'node';
  one.report.observation = one.nodes[0].observation;
  const two = sample();
  two.id = 'other';
  two.report.ip = '2001:db8::1';
  two.nodes = [];
  two.report.checked_at = new Date(now - 3600000).toISOString();
  applyArchive(vm, [two, one], true, now);
  assert.deepEqual(filteredHistory().map(({ item }) => item.ip), ['192.0.2.1', '2001:db8::1']);
  recentFilter.q = '东京 <b>';
  assert.equal(filteredHistory().length, 1);
  assert.match(recentPanel(), /东京 &lt;a&gt;/);
  assert.match(recentPanel(), /sharedHint/);
  recentFilter.kind = 'manual';
  assert.match(recentPanel(), /清除筛选/);
  recentFilter.q = '2001:db8';
  assert.equal(filteredHistory().length, 1);
  assert.match(recentPanel(), /accessBadge business/);
  assert.equal(dayLabel(new Date(2026, 11, 31, 23), new Date(2027, 0, 1, 1)), '昨天');
});

test('pages keep a consistent revision and pass only opaque cursors', async () => {
  const calls = [];
  const list = await readArchive(async (path, data) => {
    calls.push([path, data]);
    return { entries: [calls.length], before: data.before ? null : 'cursor', revision: 'same' };
  });
  assert.deepEqual(calls, [['ip-history', {}], ['ip-history', { before: 'cursor' }]]);
  assert.deepEqual(list.entries, [1, 2]);
  await assert.rejects(readArchive(async (_, { before }) => ({
    entries: [], before: before ? null : 'next', revision: before || 'first',
  })), /更新/);
});

test('access colors only use explicit categories, with a neutral fallback', () => {
  for (const [type, label] of [['residential', '住宅宽带'], ['business', '企业网络'],
    ['commercial', '商业带宽'], ['hosting', '机房托管']]) {
    assert.equal(usage({ usage: type }), label);
    assert.match(accessBadge(label), new RegExp('accessBadge ' + type));
  }
  assert.equal(usage({ usage: 'isp' }), '');
  assert.match(accessBadge('住宅有分歧'), /accessBadge unknown/);
  assert.match(accessBadge('倾向机房托管'), /accessBadge unknown/);
  assert.doesNotMatch(accessBadge('<script>'), /<script>/);
});

test('the lasting profile has two independent badges and no risk or service score', () => {
  setup();
  const row = sample();
  const { ip, providers, asns } = row.report;
  const exits = { a: { ip, observed: now / 1000, status: 'ok' } };
  applyArchive(vm, [row], true, now);
  const rir = providers.find((p) => p.id === 'rir');
  for (const [code, label] of [['JP', '原生 IP'], ['US', '广播 IP'], ['', '待确认']]) {
    const data = [{ id: 'rir', state: 'ok', registered_code: code }, ...providers.filter(p => p !== rir)];
    applyBasics(vm, { exits, networks: { [ip]: { asns, providers: data } } });
    const profile = vm.exits.get('a').facts;
    assert.equal(profile.usage, '企业网络');
    assert.ok(originBadge(profile).includes(label));
    assert.equal(profile.risk, undefined);
    assert.equal(profile.checks, undefined);
  }
  expireReports(vm, now + 16 * 86400000);
  assert.equal(vm.ipRecords.size, 0);
  assert.equal(vm.exits.get('a').ip, ip);
  assert.doesNotMatch(originBadge({ alignment: '一致', registered: '<script>' }), /<script>/);
});

test('two current country observations beat an old majority and a changed exit hides the previous evidence', () => {
  setup();
  const nowSeconds = now / 1000;
  const ip = '192.0.2.1';
  const exits = { a: { ip, observed: nowSeconds, status: 'ok' } };
  const providers = ['JP', 'JP', 'US', 'US', 'US'].map((code, i) => ({
    id: 'source' + i, state: 'ok', geo: { code }, times: { geo: nowSeconds - (i < 2 ? 0 : 86400 * 4) },
  }));
  providers.push({ id: 'rir', state: 'ok', registered_code: 'US' });
  applyBasics(vm, { exits, networks: { [ip]: { asns: [64496], providers } } });
  assert.equal(vm.exits.get('a').facts.alignment, '不一致');
  applyBasics(vm, { exits: { a: { ...exits.a, ip: '192.0.2.2' } }, networks: {} });
  assert.equal(vm.exits.get('a').facts, undefined);
});
