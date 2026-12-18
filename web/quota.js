// Work with calendar dates in Beijing. UTC midnight below only represents a day number.
const day = 86400000;
const iso = (t) => new Date(t).toISOString().slice(0, 10);
const maxDate = Date.UTC(9999, 11, 31);
export function beijingDate(ms) {
  const time = ms + 8 * 3600000;
  return Number.isFinite(time) && time >= 0 && time < maxDate + day ? iso(time) : null;
}
function midnight(s) {
  if (typeof s !== 'string' || !/^\d{4}-\d\d-\d\d$/.test(s) || s.startsWith('0000')) return NaN;
  const t = Date.parse(s + 'T00:00:00Z');
  return Number.isFinite(t) && iso(t) === s ? t : NaN;
}
function schedule(rule, today) {
  const { mode, day: chosen, anchor, interval } = rule;
  if (mode === 'month') {
    if (!Number.isInteger(chosen) || chosen < 0 || chosen > 31) return null;
    const d = new Date(today), year = d.getUTCFullYear(), month = d.getUTCMonth();
    const on = (m) => {
      const last = new Date(Date.UTC(year, m + 1, 0)).getUTCDate();
      return Date.UTC(year, m, Math.min(chosen || last, last));
    };
    const m = on(month) > today ? month : month + 1;
    return { next: on(m), label: chosen ? `每月 ${chosen} 日` : '每月月底' };
  }
  const start = midnight(anchor);
  if (!Number.isFinite(start) || !Number.isSafeInteger(interval) || interval < 1) return null;
  const step = interval * day;
  const n = Math.max(0, Math.floor((today - start) / step) + 1);
  return { next: start + n * step, label: `每 ${interval} 天` };
}

const names = { auto: '自动识别', never: '不重置', unset: '暂不设置' };
export function quota(s, now, rule = s.reset_rule || { mode: 'auto' }) {
  const time = Date.parse(now), today = midnight(beijingDate(time));
  const mode = s.kind === 'manual' ? 'unset' : rule.mode;
  const expired = s.usage?.expire > 0 && s.usage.expire * 1000 <= time;
  const expiry = beijingDate(s.usage?.expire > 0 ? s.usage.expire * 1000 : NaN);
  const stale = !s.ok || !!s.stale || Date.parse(s.next_refresh_at) <= time;
  const automatic = !stale && midnight(s.reset_date) > today ? s.reset_date : null;
  let reset = mode === 'auto' ? automatic : null, label = names[mode];
  if (mode === 'month' || mode === 'cycle') {
    const plan = schedule(rule, today);
    if (!plan || !(plan.next <= maxDate)) return { invalid: true };
    reset = iso(plan.next);
    label = plan.label;
  }
  const early = !!(reset && expiry && expiry < reset);
  const days = reset ? Math.round((midnight(reset) - today) / day) : null;
  return { mode, label, reset, expiry, early, days, stale, expired };
}
