import test from 'node:test';
import assert from 'node:assert/strict';
import { vm, project } from '../web/ui.js';
import { filt, probeAction, showRows } from '../web/nodes.js';

const version = 'a'.repeat(64);
const checked_at = '2026-12-16T08:00:00Z';
const sample = (state, delay = null) => ({ ok: true, kind: 'latency', state, delay, checked_at });

function fixture(t) {
  const elements = {
    '#rows': {}, '#pager': {}, '#filtercount': {}, '#latestScan': {},
    '#toast': { classList: { add() {}, remove() {} } },
    'meta[name=signalloft-token]': { content: 'mock-token' },
  };
  globalThis.document = { querySelector: (s) => elements[s], querySelectorAll: () => [] };
  t.after(() => { delete globalThis.document; });
  const requests = [];
  t.mock.method(globalThis, 'fetch', (url, options) => new Promise((resolve) => {
    requests.push({
      url, method: options.method, body: JSON.parse(options.body),
      reply: (data, status = 200) => resolve(Response.json(data, { status })),
    });
  }));
  const nodes = ['香港 <A>', '日本', '台湾', '新加坡', '离线', 'DIRECT', 'REJECT'].map((name, i) => ({
    name, node_ref: 'ref' + i, protocol: 'vless', loaded: i !== 4,
    alive: i === 0 ? false : null, delay: i === 2 ? 42 : null,
  }));
  Object.assign(vm, {
    view: 'nodes', status: { sources: [], ai: {}, history: [], check: {} },
    net: { nodes, groups: [], profile_version: version },
    probes: new Map(), latencyPending: new Set(), batch: null, diagnosticRun: null,
  });
  filt.sort = '最近检测';
  project();
  const run = (i, refresh) => probeAction('probe:latency:ref' + i, assert.fail, refresh);
  const rows = () => {
    showRows();
    return elements['#rows'].innerHTML;
  };
  return { requests, rows, run };
}

test('one click probes only the chosen node, deduplicates in flight and keeps connectivity results', async (t) => {
  const { requests, rows, run } = fixture(t);
  const name = vm.nodes[0].name;
  vm.probes.set(name, { cloudflare: { state: 'passed' } });
  assert.match(rows(), /重新测试延迟 · 香港 &lt;A&gt; · 失败/);
  assert.doesNotMatch(rows(), /probe:latency:ref[456]/);
  const job = run(0);
  await run(0);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/api/probe');
  assert.equal(requests[0].method, 'POST');
  assert.deepEqual(requests[0].body, { node: name, kind: 'latency', version });
  assert.equal((rows().match(/aria-busy="true"/g) || []).length, 1);
  assert.equal(vm.batch, null);
  filt.sort = '延迟优先';
  requests[0].reply(sample('passed', 18));
  await job;
  assert.equal(vm.nodes[0].delay, 18);
  assert.equal(vm.nodes[2].delay, 42);
  assert.equal(vm.nodes[0].connectivity.cloudflare.state, 'passed');
  assert.equal(vm.ipOrder[0], 'ref0');
  assert.equal(vm.latencyPending.size, 0);
});

test('only confirmed failures are red, busy responses keep the previous measurement', async (t) => {
  const { requests, rows, run } = fixture(t);
  const jobs = [run(0), run(1), run(2)];
  await run(3);
  assert.equal(requests.length, 3);
  requests[1].reply(sample('failed'));
  requests[0].reply(sample('unknown'));
  requests[2].reply({ ok: false, error: 'busy' }, 409);
  await Promise.all(jobs);
  assert.match(rows(), /香港 &lt;A&gt; · 未确认/);
  assert.match(rows(), /日本 · 失败/);
  assert.equal(rows().match(/bad latencyFailure/g)?.length, 1);
  assert.equal(vm.nodes[2].delay, 42);
  assert.equal(vm.latencyPending.size, 0);
  const retry = run(1);
  requests[3].reply(sample('passed', 38));
  await retry;
  assert.match(rows(), /日本 · 38 毫秒/);
});

test('a new profile owns its pending requests even if node names and refs are reused', async (t) => {
  const { requests, run } = fixture(t);
  const old = run(0);
  vm.net.profile_version = 'b'.repeat(64);
  vm.latencyPending = new Set();
  let refreshed = false;
  const current = run(0, (force) => { refreshed = force; });
  requests[0].reply(sample('passed', 12));
  await old;
  assert.equal(vm.probes.size, 0);
  assert.ok(vm.latencyPending.has('ref0'));
  requests[1].reply({ ok: false, error: 'stale' }, 412);
  await current;
  assert.ok(refreshed);
  assert.equal(vm.probes.size, 0);
  assert.equal(vm.latencyPending.size, 0);
});

test('unloaded nodes, built-ins and concurrent batches or diagnostics never start a row test', async (t) => {
  const { requests, run } = fixture(t);
  for (const index of [4, 5, 6, 7]) await run(index);
  vm.batch = {};
  await run(0);
  vm.batch = null;
  vm.diagnosticRun = {};
  await run(0);
  assert.equal(requests.length, 0);
});
