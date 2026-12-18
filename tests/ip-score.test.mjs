import { test } from 'node:test';
import assert from 'node:assert/strict';
import { facts } from '../web/ip-facts.js';
import { assess, band, purity, trackMissing } from '../web/ip-score.js';
import { score } from '../web/ip-panels.js';
import { policyDate } from '../web/ip-regions.js';

const now = Date.parse(policyDate) + 3600000;
const row = (id, signals = {}, usage = 'residential', code = 'US') => ({
  id,
  name: id,
  state: 'ok',
  usage,
  signals,
  geo: { code },
});
const clean = [row('a', { proxy: false, abuser: false }), row('b', { proxy: false })];
const sample = (
  providers = clean,
  states = { gpt: 'normal', claude: 'login', gemini: 'normal' },
  binding = 'stable',
) => {
  const checks = Object.entries(states).map(([id, state]) => ({ id, state }));
  const report = { providers, observation: { node_ref: 'selected', binding, checks }, asns: [123] };
  return { report, facts: facts(report) };
};
const quality = (providers) => purity(sample(providers).facts, now);

test('shared colors including 0, thresholds and missing score across all surfaces', () => {
  for (const [v, tone] of [
    [null, 'empty'],
    [0, 'poor'],
    [49, 'poor'],
    [50, 'watch'],
    [69, 'watch'],
    [70, 'good'],
    [84, 'good'],
    [85, 'excellent'],
    [100, 'excellent'],
  ]) {
    assert.equal(band(v)[1], tone);
    for (const shape of ['number', 'line', 'rail']) {
      const html = score(v, shape);
      assert.ok(html.includes('is-' + tone));
      assert.ok(html.includes('<strong>' + (v ?? '—') + '</strong>'));
      if (shape === 'rail') assert.ok(html.includes('<small>/ 100</small>'));
      if (['line', 'rail'].includes(shape)) assert.ok(html.includes('width:' + (v ?? 0) + '%'));
    }
  }
});
test('one vote per source, missing fields and incompatible signals abstain', () => {
  assert.equal(quality(clean).value, 100);
  assert.equal(quality(clean).label, '初评');
  assert.equal(quality([clean[0], clean[0]]).value, null);
  assert.equal(quality([clean[0], row('b', { public_proxy: false })]).value, null);
  assert.equal(quality([clean[0], row('b', { proxy: false }, 'isp')]).value, null);
  assert.equal(quality([{ ...clean[0], signals: { proxy: false }, score: 0 }, clean[1]]).value, null);
  assert.equal(quality([clean[0], { ...clean[1], state: 'timeout' }]).value, null);
  assert.equal(
    quality([clean[0], { ...clean[1], classification: 'datacenter_proxy', usage: '' }]).value,
    null,
  );
});
test('deduct most serious signal once, ignore provider scores and ASN bot ratio', () => {
  const providers = [
    { ...row('a', { abuser: false, public_proxy: true, anonymous: true }, 'datacenter'), score: 99 },
    { ...row('b', { public_proxy: false }, 'hosting'), score: 0 },
    row('c'),
    { id: 'radar', state: 'ok', bot: 100 },
  ];
  const q = quality(providers);
  assert.equal(q.value, 74);
  assert.equal(q.conflict, true);
  assert.deepEqual(
    q.reasons.map((r) => r[1]),
    [0, 18, 8],
  );
  assert.equal(quality([clean[0], row('b', { proxy: false, relay: true })]).value, 90);
  assert.equal(
    quality([
      row('a', { proxy: true, vpn: true, abuser: true, fraud: true }),
      row('b', { proxy: true, vpn: true }),
    ]).value,
    58,
  );
});
test('strong corroborated risk caps, dates and independent records', () => {
  const abuse = {
    ...row('abuse', { abuser: true }, ''),
    reports: 3,
    reporters: 2,
    confidence: 88,
    last_report: policyDate,
  };
  const high = [abuse, row('b', { abuser: true, proxy: false }), clean[0]];
  assert.equal(quality(high).value, 49);
  assert.equal(assess(sample(high), ['gpt'], now).ai.value, null);
  assert.equal(quality([abuse, ...clean]).value, 72);
  assert.equal(quality([{ ...abuse, last_report: '2000-01-01' }, ...clean]).value, 88);
  assert.equal(quality([row('a', { tor: true, abuser: false }), row('b', { tor: true })]).value, 49);
});
test('prior flags survive multiple retries and partial responses only for that address', () => {
  const carry = (previous, signals, state = 'ok', ip = '1.1.1.1') =>
    trackMissing(previous, { ip, providers: [{ ...row('a', signals), state }] });
  let prior = carry(null, { proxy: true, abuser: true });
  assert.deepEqual(prior.missing, []);
  prior = carry(prior, {}, 'timeout');
  assert.deepEqual(prior.missing, ['a']);
  prior = carry(prior, { proxy: false });
  assert.deepEqual(prior.missing, ['a']);
  assert.equal(purity({ ...sample().facts, missing: prior.missing }, now).value, null);
  assert.deepEqual(carry(prior, { abuser: false }).missing, []);
  assert.deepEqual(carry(prior, {}, 'timeout', '9.9.9.9').missing, []);
});
test('required products, rounding, route binding, region and stale support lists', () => {
  const web = ['gpt', 'claude', 'gemini'];
  const result = assess(sample(), web, now);
  assert.equal(result.ai.value, 90);
  assert.equal(result.results.claude.value, 70);
  const partial = sample(clean, { gpt: 'challenge', claude: 'auth', router: 'directory' });
  assert.equal(assess(partial, web, now).ai.value, null);
  assert.equal(assess(partial, ['router'], now).ai.value, 100);
  assert.equal(assess(partial, ['claude', 'router'], now).ai.value, 85);
  for (const binding of ['unconfirmed', 'multiple'])
    assert.equal(assess(sample(clean, undefined, binding), web, now).ai.value, null);
  for (const state of ['region', 'challenge', 'limited', 'denied', 'timeout', 'server', 'unexpected']) {
    assert.equal(assess(sample(clean, { gpt: state }), ['gpt'], now).ai.value, null);
  }
  const hk = assess(sample(clean.map((p) => ({ ...p, geo: { code: 'HK' } }))), web, now);
  assert.equal(hk.ai.value, null);
  assert.equal(hk.results.gpt.state, 'policy');
  assert.equal(hk.results.gpt.actual, 'normal');
  assert.equal(hk.results.gemini.value, 100);
  assert.equal(assess(sample(), web, now + 91 * 86400000).ai.value, null);
  const manual = sample();
  delete manual.report.observation;
  assert.equal(assess(manual, web, now).ai.value, null);
});
