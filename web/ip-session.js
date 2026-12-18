import { preferences } from './preferences.js';
import { facts } from './ip-facts.js';
import { aiKeys, preference, scenarios, trackMissing } from './ip-score.js';

// Keep raw exit addresses, route chains and provider data out of browser storage.
const slot = 'signalloft:ip:tab:v1';
const validHandle = (h) => typeof h === 'string' && /^[\w-]{22}$/.test(h);

export function forgetReports() {
  try { sessionStorage.removeItem(slot); } catch { /* Storage may be disabled. */ }
}

export function rememberReports(vm) {
  if (!preferences().recall) return forgetReports();
  try {
    const refs = [];
    for (const item of vm.ipRecords.values()) {
      if (!item.report?.observation?.node_ref || !validHandle(item.reportHandle)) continue;
      const pending = [...item.evidence.pending].map(([id, flags]) => [id, [...flags]]);
      refs.push({ id: item.reportHandle, pending, time: item.report.checked_at });
    }
    if (!vm.net.profile_version || !refs.length) return sessionStorage.removeItem(slot);
    refs.sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
    sessionStorage.setItem(
      slot,
      JSON.stringify({
        profile: vm.net.profile_version,
        refs: refs.slice(-128),
        preference,
      }),
    );
  } catch {
    // Storage may be disabled. Never break a successful check or silently use permanent storage.
  }
}

export async function restoreReports(vm, request) {
  if (!preferences().recall) return forgetReports();
  let saved;
  try {
    saved = JSON.parse(sessionStorage.getItem(slot));
    if (!saved) return;
    if (
      !vm.net.profile_version ||
      saved.profile !== vm.net.profile_version ||
      !Array.isArray(saved.refs) ||
      !saved.refs.length ||
      saved.refs.length > 128 ||
      !saved.refs.every((r) => validHandle(r?.id))
    )
      return sessionStorage.removeItem(slot);
  } catch {
    return;
  }
  const valid = new Set(vm.net.nodes.map((n) => n.node_ref));
  const handles = [...new Set(saved.refs.map((r) => r.id))];
  if (!handles.length) return;
  let reports;
  try {
    ({ reports } = await request('ip-recall', { handles }, 3000));
  } catch {
    return;
  }
  if (!preferences().recall) return forgetReports();
  let last;
  for (const { id, pending } of saved.refs) {
    const report = reports?.[id],
      key = report?.observation?.node_ref;
    if (!key || !valid.has(key) || vm.ipRecords.has(key)) continue;
    try {
      const previous = { ip: report.ip, pending: new Map(pending.map(([k, flags]) => [k, new Set(flags)])) };
      const evidence = trackMissing(previous, report);
      vm.ipRecords.set(key, {
        key,
        report,
        reportHandle: id,
        expires: report.history?.node_expires ?? report.history?.expires,
        ip: report.ip,
        evidence,
        facts: { ...facts(report), missing: evidence.missing },
        restored: true,
      });
      last = key;
    } catch {
      // Ignore malformed tab metadata without dropping other nodes.
    }
  }
  const prefs = saved.preference;
  if (
    last &&
    prefs &&
    (Object.hasOwn(scenarios, prefs.mode) || prefs.mode === '自选') &&
    Array.isArray(prefs.custom) &&
    prefs.custom.length &&
    prefs.custom.every((k) => aiKeys.includes(k))
  ) {
    preference.mode = prefs.mode;
    preference.custom = [...new Set(prefs.custom)];
  }
  rememberReports(vm);
  return last;
}
