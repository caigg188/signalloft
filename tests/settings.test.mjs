import assert from 'node:assert/strict';
import test from 'node:test';
import { defaults, preferences, prefKey, savePreferences } from '../web/preferences.js';
import { nextFrame, series } from '../web/resource-samples.js';
import { rememberReports, restoreReports } from '../web/ip-session.js';
import { providers, sources, sourceDialog, confirmContent, checkFeedback, logs, resources, privacy, general } from '../web/settings-view.js';

test('browser preferences allow only known values and protect newer edits', () => {
  let value = JSON.stringify({ home: 'bad', interval: -1, recall: 0, reduce: 1, unknown: 1 });
  globalThis.localStorage = {
    getItem: (k) => (k === prefKey ? value : null),
    setItem: (_, s) => {
      value = s;
    },
  };
  globalThis.window = { dispatchEvent: () => {} };
  assert.deepEqual(preferences(), defaults);
  savePreferences({ home: 'usage', interval: 10 }, defaults);
  assert.throws(() => savePreferences({ home: 'nodes' }, defaults), { status: 409 });
  savePreferences({ recall: false }, defaults);
  assert.deepEqual(JSON.parse(value), { home: 'usage', interval: 10, reduce: false, recall: false });
});
test('disabling recovery clears current tab and never contacts the service', async () => {
  globalThis.localStorage = { getItem: () => JSON.stringify({ recall: false }) };
  let cleared = 0;
  globalThis.sessionStorage = { removeItem: () => cleared++ };
  rememberReports({});
  await restoreReports({}, () => assert.fail('unexpected request'));
  assert.equal(cleared, 2);
});
test('per-process CPU uses the same process generation and the monotonic clock', () => {
  const sample = (at, id, seconds) => ({ at, processes: [{ id, seconds, rss: 1024 }] });
  const first = sample(1, 'a', 0);
  assert.equal(nextFrame(null, first).cpu, null);
  assert.equal(nextFrame(first, sample(6, 'a', 6)).cpu, 120);
  assert.equal(nextFrame(first, sample(6, 'b', 8)).cpu, null);
  assert.equal(nextFrame(first, sample(120, 'a', 80)).cpu, null);
  const combined = sample(6, 'a', 6);
  combined.processes.push({ id: 'b', seconds: 10, rss: 2048 });
  assert.equal(nextFrame(first, combined).rss, 3072);
  assert.equal(nextFrame(first, combined).cpu, null);
  const frame = (time, cpu, partial = false) => ({ time, cpu, partial });
  const { paths } = series(
    [frame(1, 0), frame(5001, 1), frame(10001, 2, true), frame(15001, 0), frame(40001, 1)],
    'cpu',
  );
  assert.deepEqual(
    paths.map((p) => p.length),
    [2, 1, 1],
  );
});
test('four official tutorials and grouped sources render with no stored key values', () => {
  const keys = Object.fromEntries(Object.keys(providers).map((k) => [k, { state: 'missing' }]));
  const list = sources({ keys });
  assert.equal((list.match(/未配置<\/span>/g) || []).length, 2);
  assert.equal((list.match(/匿名可用<\/span>/g) || []).length, 2);
  for (const provider of Object.keys(keys)) {
    const html = sourceDialog({ provider, keys });
    const guide = confirmContent({kind: 'guide'}, {provider});
    assert.ok(guide.includes('https://'));
    assert.ok(html.includes('https://'));
    assert.equal((guide.match(/class="guideStep"/g) || []).length, 3);
    assert.ok(html.includes('type="' + 'pass' + 'word"'));
    assert.doesNotMatch(html, /id="personalKey"[^>]+value=/);
  }
  assert.match(sourceDialog({ provider: 'radar', keys: { ...keys, radar: { state: 'unsafe' } } }), /0600/);
});
test('credentials are managed in dialogs and never shown on the page', () => {
  const keys = Object.fromEntries(Object.keys(providers).map((k) => [k, { state: 'missing' }]));
  const verified_at = '2026-12-01T11:23:00Z', checked_at = '2026-12-02T12:34:00Z';
  keys.abuse = { state: 'configured', verified_at, checked_at, last: 'timeout', secret: 'private-value' };
  keys.radar = { state: 'configured' };
  keys.proxycheck = { state: 'configured', denied_at: checked_at, checked_at, last: 'denied' };
  const model = { provider: 'abuse', keys };
  const list = sources(model);
  assert.doesNotMatch(list, /private-value|personalKey|guideStep|<details|待验证/);
  assert.match(list, /已验证/);
  assert.match(list, /已保存/);
  assert.match(list, /超时/);
  assert.equal((list.match(/授权被拒/g) || []).length, 1);
  assert.match(list, /aria-haspopup="dialog"/);
  assert.doesNotMatch(sourceDialog(model), /personalKey|private-value/);
  assert.match(sourceDialog(model), /上次验证通过/);
  assert.match(sourceDialog({ ...model, editing: true }), /确认更换/);
  assert.match(sourceDialog({ ...model, provider: 'radar', checkOnly: true }), /AS13335/);
  assert.doesNotMatch(sourceDialog({ ...model, checkOnly: true }), /移除/);
  assert.match(list, /RIPEstat BGP/);
  keys.abuse.retry_after = 100;
  assert.match(sourceDialog(model), /data-setting="verify" disabled/);
  assert.match(checkFeedback('abuse', keys.abuse), /限流/);
  keys.abuse.storage_error = true;
  assert.match(sourceDialog(model), /记录未保存/);
});
test('all seven public sources appear below the key rows, with tests and no key editor', () => {
  const keys = Object.fromEntries(Object.keys(providers).map((k) => [k, { state: 'missing' }]));
  const ids = ['ipquery', 'ip2location', 'ipfast', 'layer3', 'iplocate', 'ripe', 'rir'];
  for (const id of ids) keys[id] = { state: 'builtin', revision: 'absent' };
  keys.ipquery = { ...keys.ipquery, last: 'ok', elapsed_ms: 183, checked_at: '2026-12-01T10:11:12Z' };
  keys.abuse = { ...keys.abuse, last: 'connected' };
  keys.ripe.retry_after = 45;
  const html = sources({ keys });
  assert.equal((html.match(/class="sourceGrid sourceRow/g) || []).length, 11);
  assert.equal((html.match(/data-setting="test:/g) || []).length, 11);
  assert.match(html, /仅测试 AbuseIPDB 的 HTTPS 连接/);
  assert.match(html, /连接正常/);
  assert.match(html, /测试 ipapi.is 查询 1.1.1.1/);
  const bottom = html.split('免密数据源').pop();
  assert.doesNotMatch(bottom, /添加密钥|manage:|personalKey|data-setting="bases"/);
  for (const id of ids) assert.ok(bottom.includes('data-setting="test:' + id + '"'));
  assert.match(bottom, /183 ms/);
  assert.match(bottom, /data-setting="test:ripe"[^>]+disabled/);
  assert.match(sources({ keys, testing: 'ipquery' }), /正在连接/);
});
test('proxycheck anonymous exhaustion or an access policy never verifies a key', () => {
  const info = { state: 'configured', last: 'limited', retry_after: 900, reason: 'anonymous_quota' };
  const html = sources({ keys: { proxycheck: info } });
  assert.match(html, /匿名额度用尽/);
  assert.doesNotMatch(html, /已验证/);
  assert.equal(checkFeedback('proxycheck', info), '匿名额度用尽');
  assert.equal(checkFeedback('proxycheck', { last: 'denied', reason: 'restricted' }), '访问受限');
});
test('the backup label is independent of the last confirmed authorization', () => {
  const info = { state: 'configured', last: 'ok', primary_error: 'tls', verified_at: '2026-12-01T10:12:00Z' };
  const model = { keys: { ipapi: info }, provider: 'ipapi' };
  assert.match(sourceDialog(model), /成功 · 新加坡备用/);
  assert.match(checkFeedback('ipapi', info), /验证通过 · 新加坡备用/);
  info.last = 'timeout';
  assert.match(sourceDialog(model), /主备均连接失败/);
  assert.match(sourceDialog(model), /新加坡备用 · 超时/);
  info.last = 'denied';
  assert.match(sourceDialog(model), /已验证/);
  assert.match(checkFeedback('ipapi', info), /授权被拒/);
});
test('settings render defaults, partial samples and read-only files without invented data', () => {
  globalThis.location = { host: 'localhost' };
  assert.match(general({ draft: defaults }), /10 秒/);
  const policy = { limit: 50, days: 14, level: 'info' };
  const html = logs({
    draft: policy,
    initial: policy,
    logs: { active: 0, archived: 0, count: 0, launch: 200, legacy: 0 },
  });
  assert.match(html, /旧版启动日志/);
  assert.doesNotMatch(html, /NaN|Infinity/);
  assert.match(privacy({ draft: defaults }), /35 天/);
  const frame = { time: 1, rows: [], partial: true, cpu: null, rss: null };
  const graph = resources({
    frames: [frame],
    sizes: { history: 5, logs: 0, other: 0, cache: 0, program: null },
  });
  assert.match(graph, /已知合计 5 B/);
  assert.match(graph, /采样不完整/);
  assert.doesNotMatch(graph, /NaN|Infinity/);
});
