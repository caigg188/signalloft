import { facts, usage as providerUsage } from './ip-facts.js';
import { trackMissing } from './ip-score.js';

export function evidenceFor(report, prior) {
  if (report.history?.pending) {
    const flags = Object.entries(report.history.pending).map(([k, v]) => [k, new Set(v)]);
    prior = { ip: report.ip, pending: new Map(flags) };
  }
  return trackMissing(prior, report);
}

export async function readArchive(request) {
  const entries = [];
  let before, revision, summary;
  do {
    const page = await request('ip-history', before ? { before } : {}, 6000);
    if (revision && revision !== page.revision) throw new Error('报告已更新，请重新加载');
    revision = page.revision;
    if (!before) summary = page.summary;
    entries.push(...page.entries);
    before = page.before;
  } while (before);
  return { entries, revision, summary };
}

// Old full-report providers should not outvote newer online results indefinitely.
// Keep the last known values when nobody has refreshed that specific field.
function currentFields(data) {
  const fields = { usage: 'type', classification: 'type', signals: 'type', geo: 'geo', org: 'org' };
  const latest = {};
  for (const p of data.providers) {
    for (const [k, group] of Object.entries(fields)) {
      if (group === 'type' && !providerUsage(p)) continue;
      latest[group] = Math.max(latest[group] || 0, p.times?.[k] || 0);
    }
  }
  const providers = data.providers.map((p) => {
    const row = { ...p };
    for (const [k, group] of Object.entries(fields)) {
      if (latest[group] - (p.times?.[k] || 0) > 48 * 3600) delete row[k];
    }
    return row;
  });
  return { ...data, providers };
}

export function applyBasics(vm, summary) {
  const profiles = new Map();
  const basics = new Map();
  for (const [ip, data] of Object.entries(summary?.networks || {})) {
    const active = currentFields(data);
    const f = facts(active);
    // Network summaries never restore a score or the results of a service test.
    const { code, location, alignment, usage, org, network, registered, used } = f;
    const typeAt = Math.max(0, ...active.providers.filter(providerUsage).map((p) =>
      p.times?.[p.usage ? 'usage' : p.classification ? 'classification' : 'signals'] || 0));
    profiles.set(ip, { code, location, alignment, usage, org, network, registered, used, typeAt });
  }
  for (const [ref, row] of Object.entries(summary?.exits || {})) {
    basics.set(ref, { ...row, facts: profiles.get(row.ip), at: row.observed ? row.observed * 1000 : null });
  }
  vm.exits = basics;
  vm.autoExits = !!summary?.auto;
}

export function applyArchive(vm, entries, recall, now = Date.now()) {
  const refs = new Set(vm.net.nodes.map((n) => n.node_ref));
  const recent = new Map(), nodes = new Map();
  entries.sort((a, b) => Date.parse(b.report.checked_at) - Date.parse(a.report.checked_at));
  for (const { id, report, kind, expires, pending, nodes: checks } of entries) {
    if (expires * 1000 <= now) continue;
    const key = 'past-' + id;
    const snapshot = { ...report, history: { id, expires, pending } };
    const evidence = evidenceFor(snapshot);
    const common = {
      restored: true, ip: report.ip, evidence, facts: { ...facts(report), missing: evidence.missing },
    };
    const members = checks.filter((c) => refs.has(c.observation.node_ref) && c.expires * 1000 > now);
    recent.set(key, { ...common, key, report: snapshot, kind, expires, members });
    for (const { observation, expires: until } of members) {
      const ref = observation.node_ref;
      nodes.set(ref, { ...common, key: ref, report: { ...snapshot, observation }, expires: until });
    }
  }
  vm.ipHistory = recent;
  for (const [key, old] of vm.ipRecords) {
    if (old.phase || old.options || !old.report) continue;
    if (refs.has(key)) {
      if ((old.restored && !recall) || (!nodes.has(key) && (old.restored || old.report.history)))
        vm.ipRecords.delete(key);
    } else if (old.report.history && !recent.has('past-' + old.report.history.id)) {
      vm.ipRecords.delete(key);
    }
  }
  for (const [key, item] of nodes) {
    const old = vm.ipRecords.get(key);
    if (old?.phase || old?.options || (!recall && !old)) continue;
    if (old?.report?.history?.id === item.report.history.id && !old.error) {
      old.expires = item.expires;
      continue;
    }
    vm.ipRecords.set(key, item);
  }
}

export function expireReports(vm, now = Date.now()) {
  let changed = false;
  for (const map of [vm.ipHistory, vm.ipRecords]) {
    for (const [key, item] of map) {
      if (item.expires * 1000 <= now && !item.phase) {
        map.delete(key);
        changed = true;
      } else if (item.members?.some((m) => m.expires * 1000 <= now)) {
        item.members = item.members.filter((m) => m.expires * 1000 > now);
        changed = true;
      }
    }
  }
  return changed;
}

export function dayLabel(ts, now = new Date()) {
  const d = new Date(ts);
  const day = (v) => Date.UTC(v.getFullYear(), v.getMonth(), v.getDate());
  return ['今天', '昨天', '前天'][(day(now) - day(d)) / 86400000] || (d.getMonth() + 1) + '/' + d.getDate();
}
