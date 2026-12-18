import { I } from './ui.js';
export const modes = [
  ['direct,proxy', '自动', '直连失败后改用本机代理', 'routes'],
  ['direct', '仅直连', '订阅网站将看到本机出口 IP', 'globe'],
  ['proxy', '仅代理', '仅使用本机 HTTP 代理拉取', 'monitor'],
  ['node', '指定节点', '不切换系统节点', 'pin'],
];
function modeLabel(mode) {
  return modes.find(([key]) => key === mode)?.[1] || (mode === 'proxy,direct' ? '代理优先' : '待设置');
}
function when(value, fallback = '从未成功') {
  if (!value || !Number.isFinite(Date.parse(value))) return fallback;
  const date = new Date(value);
  const day = date.toLocaleDateString('sv-SE');
  return (day === new Date().toLocaleDateString('sv-SE') ? '今天' : day.slice(5)) + ' ' + date.toTimeString().slice(0, 8);
}
function mark(color, index) {
  const lines = [
    '<path d="M3 8q2.2-3.2 5.9-1.3l5.4 2.6Q18 11 21 7.5M3 13q2.2-3.2 5.9-1.3l5.4 2.6Q18 16 21 12.5M3 18q2.2-3.2 5.9-1.3l5.4 2.6Q18 21 21 17.5"/>',
    '<path d="M10.6 4q.8 7.6 8.4 8.4-7.6.8-8.4 8.4-.8-7.6-8.4-8.4Q9.8 11.6 10.6 4Z" fill="currentColor" stroke="none"/><path d="M18 2v6m-3-3h6M5 17v4m-2-2h4"/>',
    '<path d="M6.3 17.7a4.6 4.6 0 1 1-.6-9.1 6.2 6.2 0 0 1 11.9 1.2 4 4 0 1 1 .4 7.9H12"/><path d="m5 21 6-8 2.5 3.5"/>'
  ];
  return `<span class="mark" style="color:${color};background:${color}15"><svg viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none">${lines[index % 3]}</svg></span>`;
}
export { modeLabel, when, mark };
