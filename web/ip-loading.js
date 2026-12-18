import { h, flag, I, mapPath } from './ui.js';

function radar() {
  return `<div class="ipRadar" aria-hidden="true"><svg class="world" viewBox="0 0 564 267"><path d="${mapPath}" fill="none" stroke="currentColor" stroke-width="2.45" stroke-linecap="round"/></svg><div class="scope">
 <svg viewBox="0 0 260 260"><g stroke="#b4cdfa" fill="none"><circle cx="130" cy="130" r="108"/><circle cx="130" cy="130" r="89" stroke-dasharray="1 5"/><circle cx="130" cy="130" r="68"/><circle cx="130" cy="130" r="41"/><path d="M130 7V253 M7 130H253" stroke-dasharray="2 5"/></g>
 <path d="M130 14v16M130 230v16M14 130h16M230 130h16" stroke="#7aabfa" stroke-width="2"/>
 </svg><div class="beam"></div>${[
   [59, 95],
   [115, 52],
   [169, 81],
   [203, 158],
   [99, 184],
   [158, 200],
 ]
   .map(([x, y], i) => `<i style="left:${x / 2.6}%;top:${y / 2.6}%;--i:${i}"></i>`)
   .join('')}
 <strong>${I('shield', 31)}</strong></div></div>`;
}

function elapsed(start) {
  const seconds = Math.floor((performance.now() - start) / 1000);
  return [Math.floor(seconds / 60), seconds % 60].map((x) => String(x).padStart(2, '0')).join(':');
}

function steps(item, node) {
  const target = node ? flag(node.country) + h(node.display) : item.key === 'web' ? 'Web 出口' : '手动查询';
  const stages = [
    ...(item.key === 'manual'
      ? []
      : [
          [
            'network',
            item.key === 'web' ? '核对出口' : '核对出口与服务',
            item.key === 'web' ? '双站回显' : `双站回显 · ${item.count} 项预检`,
          ],
        ]),
    ['rules', '汇总 IP 情报', '归属地、接入与信誉'],
    ['shield', '生成报告', item.count ? '计算两项评分' : '汇总风险证据'],
  ];
  const index = item.phase === 'observe' ? 0 : stages.length - 2;
  return `<h2 role="status">正在${stages[index][1]}</h2><div class="scanTarget">${target} <i></i>
      <span class="ipTimer">已用 ${elapsed(item.started)}</span></div>
    <ol>${stages
      .map(
        ([icon, title, detail], i) => `<li class="${i === index ? 'active' : i < index ? 'done' : ''}">
      <span>${I(i < index ? 'check' : icon, 18)}</span><div><b>${title}</b><small>${detail}</small></div></li>`,
      )
      .join('')}</ol>`;
}

export function loading(item, node) {
  return `<section class="ipScan" data-scan="${h(item.key)}">${radar()}
    <div class="scanSteps">${steps(item, node)}</div></section>`;
}

// Keep the same radar running across the two API responses. Never infer progress from elapsed time.
export function progress(item, node) {
  const scan = document.querySelector('.ipScan');
  if (!scan || scan.dataset.scan !== item.key) return;
  scan.querySelector('.scanSteps').innerHTML = steps(item, node);
}

export function tick(item) {
  const timer = document.querySelector('.ipTimer');
  if (timer) timer.textContent = '已用 ' + elapsed(item.started);
}
