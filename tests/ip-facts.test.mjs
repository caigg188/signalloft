import { test } from 'node:test';
import assert from 'node:assert/strict';
import { facts } from '../web/ip-facts.js';
import { fullReport } from '../web/ip-view.js';

const geo = (code, city, country) => ({ geo: { code, city, country } });
function sample(data, registered = 'US', human = 0) {
  const report = {
    ip: '1.1.1.1',
    asns: [13335],
    providers: [
      ...data.map((p, i) => ({ id: 'source' + i, name: '库' + i, state: 'ok', ...p })),
      { id: 'ripe', name: 'BGP', state: 'ok', asns: [13335] },
      { id: 'rir', name: 'RIR', state: 'ok', registered_code: registered },
      { id: 'radar', name: 'Radar', state: 'ok', asn: 13335, human, bot: 100 - human },
    ],
  };
  return { report, facts: facts(report) };
}

test('country and city use separate denominators, ignoring unrelated cities and order', () => {
  const rows = [
    geo('DE', 'Ottobrunn'),
    geo('US', 'Los Angeles'),
    geo('', 'Los Angeles', 'United States'),
    geo('US', 'los angeles'),
    geo('US', ''),
    { state: 'timeout' },
  ];
  for (const order of [rows, [...rows].reverse()]) {
    const f = sample(order).facts;
    assert.equal(f.code, 'US');
    assert.equal(f.countries.note, '4/5');
    assert.equal(f.cityVotes.note, '3/3');
    assert.equal(f.cityVotes.mixed, false);
    assert.equal(f.alignment, '一致');
    assert.match(f.location, /los angeles/i);
  }
  const diff = fullReport({ ...sample(rows), only: true });
  assert.match(diff, />国家\/地区<\/th>/);
  assert.doesNotMatch(diff, />城市<\/th>/);
});

test('no city winner on a tie, plurality or a single report', () => {
  for (const cities of [
    ['Dallas', 'Mission'],
    ['A', 'A', 'B', 'C'],
    ['Dallas', '', ''],
  ]) {
    const f = sample(
      cities.map((c) => geo('US', c)),
      'GB',
    ).facts;
    assert.equal(f.code, 'US');
    assert.equal(f.alignment, '不一致');
    assert.equal(f.cityVotes.winner, '');
    assert.match(f.location, /城市/);
  }
});

test('insufficient country evidence and unknown registration never imply origin', () => {
  for (const rows of [
    [],
    [geo('US', 'Dallas')],
    [geo('US', 'Dallas'), geo('DE', 'Berlin')],
    [geo('US', 'LA'), geo('US', 'LA'), geo('DE', 'Berlin'), geo('GB', 'London')],
  ]) {
    const f = sample(rows).facts;
    assert.equal(f.alignment, '待确认');
    assert.equal(f.cityVotes.total, 0);
    assert.equal(f.code, '');
  }
  assert.equal(sample([geo('US', 'LA'), geo('US', 'LA')], 'ZZ').facts.alignment, '待确认');
  const hk = sample([geo('HK', 'Hong Kong'), geo('', 'Hong Kong', 'Hong Kong')], 'HK');
  assert.equal(hk.facts.alignment, '一致');
  assert.equal(hk.facts.countries.hits, 2);
});

test('classification ignores ISP, negative flags and missing data, preserves residential disagreement', () => {
  const isp = { as_type: 'isp', classification: 'isp', signals: { hosting: false } };
  assert.equal(sample([isp]).facts.usage, '');
  const home = { usage: 'residential' };
  assert.equal(sample([home, isp]).facts.typeNote, '单源 · 库0');
  assert.equal(sample([home, { usage: 'Residential' }]).facts.typeNote, '2 家分类一致');
  const split = sample([home, { usage: 'Business' }, isp]).facts;
  assert.equal(split.usage, '住宅有分歧');
  assert.match(split.typeNote, /住宅宽带 1.*企业网络 1/);
  assert.equal(
    sample([{ usage: 'datacenter', signals: { hosting: true } }, { usage: 'Hosting' }]).facts.usage,
    '机房托管',
  );
});

test('Layer3 address type contributes one line classification and no paid proxy evidence', () => {
  const home = {
    id: 'layer3',
    classification: 'residential',
    as_type: 'access',
    signals: { hosting: false },
  };
  const f = sample([{ usage: 'Business' }, { usage: 'residential' }, home]).facts;
  assert.equal(f.usage, '倾向住宅宽带');
  assert.equal(f.typeMixed, true);
  assert.equal(f.typeNote, '企业网络 1 · 住宅宽带 2');
  assert.equal(f.proxy.total, 0);
  assert.equal(
    sample([home, { usage: 'Residential' }, { usage: 'residential' }]).facts.typeNote,
    '3 家分类一致',
  );
  const dc = { classification: 'datacenter_proxy', signals: { hosting: true, proxy: true } };
  const server = sample([{ usage: 'Business' }, { usage: 'datacenter' }, dc]).facts;
  assert.equal(server.usage, '倾向机房托管');
  assert.equal(server.typeNote, '企业网络 1 · 机房托管 2');
  assert.equal(server.proxy.hits, 1);
  assert.equal(sample([{ classification: 'isp_proxy', as_type: 'access' }]).facts.usage, '');
});

test('one zero score cannot mask open proxies, hosting and abuse; absent and negative differ', () => {
  const f = sample([
    { score: 0, signals: { proxy: false } },
    { score: 56, signals: { public_proxy: true, hosting: true, abuser: true } },
    { signals: { proxy: true } },
    { id: 'layer3', state: 'unsupported' },
  ]).facts;
  assert.equal(f.proxy.mixed, true);
  assert.equal(f.proxy.total, 2);
  assert.equal(f.pub.hits, 1);
  assert.equal(f.pub.total, 1);
  assert.equal(f.tor.label, '未知');
  assert.equal(f.coverage, '6 / 6');
  assert.match(f.risk.summary, /公共代理.*机房.*滥用/);
  assert.deepEqual(f.risk.scores, ['库0 0', '库1 56']);
  assert.equal(sample([{ score: 0 }]).facts.risk.known, false);
});

test('report and drawer traffic render both extremes, with escaped evidence', () => {
  for (const human of [0, 100]) {
    const item = sample([geo('JP', '<Tokyo>'), geo('JP', '<Tokyo>')], 'US', human);
    const report = fullReport(item);
    const drawer = fullReport({ ...item, tab: 'attr' }, true);
    for (const html of [report, drawer]) {
      assert.match(html, /var\(--human\)/);
      assert.match(html, /var\(--bot\)/);
      assert.match(html, /真人/);
      assert.match(html, /Bot/);
      assert.doesNotMatch(html, /<Tokyo>|undefined|NaN/);
      assert.match(html, /&lt;Tokyo&gt;/);
    }
    assert.match(drawer, new RegExp('width:' + human + '%'));
  }
});
