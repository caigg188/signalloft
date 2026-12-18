import test from 'node:test';
import assert from 'node:assert/strict';
import { rememberReports, restoreReports } from '../web/ip-session.js';
import { preference } from '../web/ip-score.js';

const ref = 'f'.repeat(64),
  id = 'a'.repeat(22);
const model = () => ({
  status: { profile: { hash: 'version' } },
  net: { profile_version: 'published-v1', nodes: [{ node_ref: ref }] },
  ipRecords: new Map(),
});
const report = {
  ip: '203.0.113.55',
  asns: [],
  checked_at: '2026-12-16T10:00:00Z',
  providers: [
    { id: 'ipfast', name: 'IPfast', state: 'timeout' },
    { id: 'ripe', state: 'offline' },
    { id: 'rir', state: 'offline' },
    { id: 'radar', state: 'unconfigured' },
  ],
  observation: { node_ref: ref, checks: [{ id: 'claude', route: { chain: ['Private node'] } }] },
};
function save(t) {
  const store = new Map();
  globalThis.sessionStorage = {
    setItem: (k, v) => store.set(k, v),
    getItem: (k) => store.get(k) || null,
    removeItem: (k) => store.delete(k),
  };
  t.after(() => {
    delete globalThis.sessionStorage;
    preference.mode = '网页对话';
  });
  const vm = model();
  vm.ipRecords.set(ref, {
    report,
    reportHandle: id,
    evidence: { pending: new Map([['ipfast', new Set(['proxy'])]]) },
  });
  vm.ipRecords.set('manual', { report: { ip: '1.1.1.1' } });
  vm.ipRecords.set('web', { report: { ip: '9.9.9.9', observation: { node_ref: null } } });
  preference.mode = 'API 开发';
  rememberReports(vm);
  return store;
}

test('only opaque node references, preferences and evidence IDs survive reload', async (t) => {
  const store = save(t);
  const saved = [...store.values()][0];
  assert.ok(saved.includes(id));
  for (const secret of [ref, report.ip, 'Private node', '1.1.1.1', '9.9.9.9'])
    assert.ok(!saved.includes(secret));
  preference.mode = '网页对话';
  const vm = model();
  const key = await restoreReports(vm, async (path, data) => {
    assert.equal(path, 'ip-recall');
    assert.deepEqual(data.handles, [id]);
    return { reports: { [id]: report } };
  });
  assert.equal(key, ref);
  assert.equal(vm.ipRecords.size, 1);
  assert.deepEqual(vm.ipRecords.get(ref).facts.missing, ['IPfast']);
  assert.equal(vm.ipRecords.get(ref).report.observation.checks.length, 1);
  assert.equal(preference.mode, 'API 开发');
});
test('changed profile or node must not inherit the last exit', async (t) => {
  const store = save(t);
  const vm = model();
  vm.net.nodes[0].node_ref = 'same-name-new-key';
  await restoreReports(vm, async () => ({ reports: { [id]: report } }));
  assert.equal(vm.ipRecords.size, 0);
  assert.equal(store.size, 0);
  const changed = model();
  save(t);
  changed.net.profile_version = 'new subscription';
  let calls = 0;
  await restoreReports(changed, () => calls++);
  assert.equal(calls, 0);
});
test('disabled storage and invalid snapshots leave the page usable', async () => {
  const vm = model();
  assert.doesNotThrow(() => rememberReports(vm));
  assert.equal(await restoreReports(vm, () => assert.fail()), undefined);
});

test('expired snapshots do not reapply preferences or trigger a new observation', async (t) => {
  const store = save(t);
  preference.mode = '网页对话';
  const vm = model();
  let calls = 0;
  await restoreReports(vm, async (path) => {
    calls++;
    assert.equal(path, 'ip-recall');
    return { reports: {} };
  });
  assert.equal(calls, 1);
  assert.equal(vm.ipRecords.size, 0);
  assert.equal(store.size, 0);
  assert.equal(preference.mode, '网页对话');
});

test('missing published profile cannot recover or store any previous node', async (t) => {
  const store = save(t);
  const vm = model();
  vm.net.profile_version = '';
  let calls = 0;
  await restoreReports(vm, () => calls++);
  assert.equal(calls, 0);
  assert.equal(store.size, 0);
});
