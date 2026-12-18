import { test } from 'node:test';
import assert from 'node:assert/strict';
import { beijingDate, quota } from '../web/quota.js';
import { vm, totals } from '../web/ui.js';
import { homeQuota, quotaFacts, resetLine, statsQuota } from '../web/quota-ui.js';
import { sourceList } from '../web/subscription-ui.js';

const now = '2026-12-17T09:30:00+08:00';
const source = {
  id: 'x:y', label: '<示例>', ok: true, remaining: 82 * 1024 ** 3, total: 100 * 1024 ** 3,
  last_success_at: now, usage: {}, color: '#456',
};
const month = day => ({ mode: 'month', day });
const cycle = (anchor, interval) => ({ mode: 'cycle', anchor, interval });
const until = s => ({ expire: Date.parse(s + 'T12:00:00+08:00') / 1000 });

test('midnight Beijing, short months, leap day and year rollover', () => {
  assert.equal(beijingDate(Date.parse('2026-12-31T16:00:00Z')), '2027-01-01');
  for (const [t, day, expected] of [
    ['2026-12-31T16:00:00Z', 1, '2027-02-01'],
    ['2026-12-31T15:59:59Z', 1, '2027-01-01'],
    ['2028-02-03', 31, '2028-02-29'],
    ['2027-02-03', 0, '2027-02-28'],
    ['2027-02-28', 31, '2027-03-31'],
  ]) assert.equal(quota(source, t, month(day)).reset, expected);
  assert.equal(quota(source, now, month(32)).invalid, true);
});

test('fixed days start on anchor, advance on reset and reject invalid input', () => {
  assert.equal(quota(source, now, cycle('2026-12-25', 7)).days, 8);
  assert.equal(quota(source, now, cycle('2026-12-10', 7)).days, 7);
  assert.equal(quota(source, now, cycle('2026-11-20', 30)).days, 3);
  for (const rule of [cycle('2026-02-29', 4), cycle('', 30), cycle('2026-01-01',0), cycle('2026-01-01',1.2), cycle('2026-01-01',1e20)])
    assert.ok(quota(source, now, rule).invalid);
});

test('explicit auto hints stay anchored and never turn into a monthly rule', () => {
  const s = {...source, reset_date:'2026-12-25', usage:until('2027-01-22')};
  assert.equal(quota(s, now).days, 8);
  assert.equal(quota(s, '2026-12-18').days, 7);
  assert.equal(quota(s, '2026-12-25').reset, null);
  assert.equal(quota(s, now, month(28)).days, 11);
  assert.equal(quota(s, now, {mode:'unset'}).reset, null);
  assert.equal(quota({...s, reset_date:null}, now).reset, null);
  assert.equal(quota({...s, kind:'manual'}, now).reset, null);
});

test('distinguish earlier expiry, manual-only sources and one-off packages', () => {
  const s = {...source, usage:until('2026-12-19')};
  const q = quota(s, now, month(25));
  assert.ok(q.early);
  assert.equal(q.reset, '2026-12-25');
  assert.equal(q.days, 8);
  assert.equal(q.expiry, '2026-12-19');
  assert.equal(quota(s, now, {mode:'never'}).reset, null);
  assert.equal(quota(s, now, month(19)).early, false);
  assert.ok(quota(s, '2026-12-20', month(25)).expired);
  vm.status = {now};
  assert.match(resetLine({...s, reset_rule:month(25)}), /到期前不重置/);
  assert.doesNotMatch(resetLine({...s, kind:'manual'}), /quota:edit/);
});

test('suppress stale hints, allow explicit rules without a balance', () => {
  for (const data of [{stale:true}, {ok:false}, {next_refresh_at:now}]) {
    const s = {...source, reset_date:'2026-12-25', ...data};
    assert.equal(quota(s, now).reset, null);
    assert.equal(quota(s, now, month(25)).days, 8);
  }
  assert.equal(quota({...source,remaining:null,total:null},now,month(25)).days, 8);
});

test('compact summaries, escaped source labels and actionable unknown dates', () => {
  vm.status = {now};
  const s = {...source, reset_rule:month(25)};
  const rows = [homeQuota(s), resetLine(s), statsQuota([{src:s,index:0}])];
  for (const html of rows) assert.match(html,/8 天后重置/);
  assert.match(quotaFacts(s), /2026-12-25/);
  for (const html of [...rows, quotaFacts(s)]) assert.doesNotMatch(html,/<示例>|NaN|undefined|日均/);
  assert.match(resetLine(s),/quota:edit:x%3Ay/);
  assert.match(resetLine(source),/设置重置日/);
});

test('overview, detail and subscription ledger agree on remaining bytes while stats show consumption', () => {
  vm.status = { now };
  const s = { ...source, remaining: 8 * 1024 ** 3, used: 92 * 1024 ** 3, ratio: 92 };
  vm.sources = [s];
  vm.view = 'home';
  const row = homeQuota(s);
  assert.match(row, /剩余 <strong>8<\/strong> \/ 100 GiB/);
  assert.match(row, /quota:detail:x%3Ay/);
  assert.match(row, /quota:edit:x%3Ay/);
  assert.doesNotMatch(row, /<示例>|92%/);
  for (const html of [row, quotaFacts(s), sourceList(totals())]) assert.match(html, /width:8%/);
  assert.match(row, /aria-valuetext="剩余 8%，8 GiB"/);
  vm.view = 'usage';
  for (const html of [statsQuota([{src:s,index:0}]), quotaFacts(s)]) {
    assert.match(html, /width:92%/);
    assert.match(html, /aria-valuetext="已用 92%"/);
  }
  vm.view = 'home';
});

test('low balance uses the active reminder threshold, with a visual fallback only on fresh data', () => {
  const s = { ...source, remaining: 3 * 1024 ** 3 };
  vm.status = { now, reminders: {settings: {enabled:true, traffic:true, percent:3}} };
  assert.match(homeQuota(s), /rx-percent low/);
  const above = { ...s, remaining: s.remaining + 1 };
  assert.doesNotMatch(homeQuota(above), /rx-percent low/);
  for (const patch of [{ok:false}, {stale:true}, {next_refresh_at:now}, {usage:until('2026-12-16')}]) {
    assert.doesNotMatch(homeQuota({...s,...patch}), /rx-percent low/);
  }
  assert.match(homeQuota({...s,stale:true}), /数据待刷新/);
  vm.status.reminders.settings.enabled = false;
  assert.match(homeQuota({...s, remaining:10 * 1024 ** 3}), /rx-percent low/);
  assert.doesNotMatch(homeQuota(source), /rx-percent low/);
});

test('a tiny positive balance is never presented as exhausted or rounded up to full', () => {
  vm.status = { now };
  const tiny = homeQuota({...source,remaining:1});
  assert.match(tiny, /&lt;0\.01/);
  assert.match(tiny, /&lt;0\.1%/);
  assert.doesNotMatch(tiny, /用尽/);
  assert.match(homeQuota({...source,remaining:0}), /用尽/);
  assert.match(homeQuota({...source,remaining:source.total-1}), /&gt;99\.9%/);
  assert.match(homeQuota({...source,remaining:source.total}), /width:100%/);
});

test('unknown balances and manual sources have no meter and do not contribute to known totals', () => {
  vm.status = { now };
  const manual = { ...source, kind:'manual' }, missing = { ...source, remaining:null };
  vm.sources = [source, manual, missing];
  assert.deepEqual(totals(), {remaining:82, total:100, partial:true});
  assert.match(homeQuota(manual), /本机节点/);
  assert.doesNotMatch(homeQuota(manual), /quota:|role="meter"/);
  for (const s of [missing, {...source,total:0}, {...source,total:undefined}]) {
    assert.match(homeQuota(s), /额度未知/);
    assert.doesNotMatch(homeQuota(s), /role="meter"|NaN|undefined|用尽/);
  }
  vm.sources = [missing];
  assert.equal(totals().remaining, '—');
});
