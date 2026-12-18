import test from 'node:test';
import assert from 'node:assert/strict';
import { applyDiagnostics, nodePathName, siteStatus } from '../web/diagnostics.js';
import { vm } from '../web/ui.js';

test('server history replaces the in-memory site lists without touching web and dns', () => {
  const old = { state: 'timeout', checked_at: '2026-12-18T10:00:00+08:00' };
  const latest = { state: 'normal', checked_at: '2026-12-18T12:00:00+08:00', trigger: 'auto' };
  vm.diagnoses = { web: [{ state: 'normal' }], dns: [], baidu: [old], removed: [old] };
  const snapshot = {
    ok: true,
    settings: { enabled: true, interval_minutes: 60, interval_options: [30, 60, 120, 360], next_at: null },
    sites: [{ id: 'baidu', name: '百度', group: '中国大陆', host: 'www.baidu.com', quick: true, auto: true, custom: false }],
    history: { baidu: [latest] },
  };
  applyDiagnostics(snapshot);
  assert.equal(vm.siteDiagnostics, snapshot);
  assert.deepEqual(vm.diagnoses.baidu, [latest]);
  assert.equal(vm.diagnoses.web.length, 1);
  assert.deepEqual(vm.diagnoses.dns, []);
  assert.equal('removed' in vm.diagnoses, false);

  const broken = { ...snapshot, sites: null };
  applyDiagnostics(broken);
  assert.equal(vm.siteDiagnostics, snapshot);
  assert.deepEqual(vm.diagnoses.baidu, [latest]);
});

test('login and verification are usable, and a node label includes its source', () => {
  assert.equal(siteStatus({ state: 'normal' })[1], 'good');
  assert.equal(siteStatus({ state: 'login' })[1], 'good');
  assert.equal(siteStatus({ state: 'challenge' })[1], 'good');
  assert.equal(siteStatus({ state: 'region' })[1], 'warm');
  assert.equal(siteStatus({ state: 'timeout' })[1], 'bad');
  const oldNodes = vm.nodes;
  vm.nodes = [{ name: 'example-node', source: '示例机场', display: '美国 07', country: 'US' }];
  try {
    assert.equal(nodePathName('example-node'), '示例机场-美国 07');
  } finally {
    vm.nodes = oldNodes;
  }
});
