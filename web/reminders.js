import { vm } from './ui.js';
import { brandImage } from './brands.js';

export function reminderButton(info) {
  const c = info?.channel,
    pending = !c || c.broken || !c.private;
  const enabled = info?.ready && !c?.paused && (info.settings.enabled || c.refresh || c.google);
  const issue = pending || (enabled && info.last.some((r) => r && r.state !== 'sent'));
  const label = issue
    ? '检查 Telegram 通知'
    : !info?.ready
      ? '设置 Telegram 提醒'
      : c.paused
        ? 'Telegram 已暂停'
        : 'Telegram 提醒';
  return `<button class="btn reminderButton ${issue ? 'issue' : enabled ? 'enabled' : 'soft'}" data-act="reminders" aria-haspopup="dialog">${brandImage('telegram', 17)}${label}${issue || enabled ? '<i></i>' : ''}</button>`;
}

// Match the server's calendar date even when the browser uses a different time zone.
export function expiryLabel(src, now) {
  const exp = src.usage?.expire * 1000;
  if (!(exp > 0) || !Number.isFinite(new Date(exp).getTime())) return '<b>—</b><small>到期时间未知</small>';
  const day = (ts) => new Date(ts + 8 * 3600000).toISOString().slice(0, 10);
  const current = Date.parse(now);
  const days = (Date.parse(day(exp)) - Date.parse(day(current))) / 86400000;
  const label = exp <= current ? '已到期' : days === 0 ? '今天到期' : days + ' 天后到期';
  return `<b data-date title="${label}">${day(exp)}</b><small>${label}</small>`;
}

export function quotaLabel(src, info) {
  const prefs = info?.settings;
  if (
    prefs?.enabled &&
    prefs.traffic &&
    src.ok &&
    !src.stale &&
    src.total > 0 &&
    src.remaining != null &&
    src.remaining * 100 <= prefs.percent * src.total &&
    (!src.next_refresh_at || Date.parse(src.next_refresh_at) > Date.parse(vm.status.now)) &&
    (!(src.usage?.expire > 0) || src.usage.expire * 1000 > Date.parse(vm.status.now))
  ) {
    const pct = (src.remaining * 100) / src.total;
    return `<small class="lowQuota">${pct === 0 ? '流量已用尽' : '剩余 ' + (pct < 0.1 ? '&lt;0.1' : +pct.toFixed(1)) + '%'}</small>`;
  }
  return '<small>剩余流量</small>';
}
