export const defaults = { home: 'home', interval: 2, reduce: false, recall: true };
export const prefKey = 'signalloft:panel:v1';
export const destinations = ['home', 'usage', 'nodes', 'report', 'exits', 'diagnostics', 'subscriptions'];
export function preferences() {
  let p;
  try {
    p = JSON.parse(localStorage.getItem(prefKey));
  } catch {}
  return {
    home: destinations.includes(p?.home) ? p.home : defaults.home,
    interval: [2, 5, 10].includes(p?.interval) ? p.interval : defaults.interval,
    reduce: p?.reduce === true,
    recall: p?.recall !== false,
  };
}
export function savePreferences(patch, expected) {
  const current = preferences();
  if (Object.keys(patch).some((k) => current[k] !== expected[k] && current[k] !== patch[k])) {
    throw Object.assign(new Error('另一标签页已更新偏好，请重新确认'), { status: 409 });
  }
  try {
    localStorage.setItem(prefKey, JSON.stringify({ ...current, ...patch }));
  } catch {
    throw new Error('浏览器未允许保存偏好，请检查站点存储权限');
  }
  window.dispatchEvent(new Event('signalloft-preferences'));
}
