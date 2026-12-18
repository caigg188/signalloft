import { I, h, $ } from './ui.js';
import { serviceImage } from './brands.js';

export function mark(id, size = 24, catalog = 'diagnostic') {
  const image = serviceImage(id, size, catalog) || I('globe', size);
  return `<span class="mark serviceMark" style="--mark-size:${size}px">${image}</span>`;
}
export const choice = (action, label, cls = '', extra = '') =>
  `<button class="${cls}" data-act="${h(action)}" ${extra}>${label}</button>`;
export const subline = (top, down) => `<span class="txt"><b>${top}</b><small>${down}</small></span>`;
export const note = (message) => `<div class="microcopy">${I('info', 15)}<span>${message}</span></div>`;
export const box = (on, part = false) =>
  `<span class="obox ${on || part ? 'on' : ''}" aria-hidden="true">${on ? I('check', 14) : part ? '−' : ''}</span>`;

// Keep keyboard focus and scroll position when a choice changes inside the dialog.
export function updateDialog(draw) {
  const d = $('#dialog'),
    scroll = d.scrollTop,
    key = document.activeElement?.dataset.act;
  draw();
  d.scrollTop = scroll;
  if (key)
    Array.from(d.querySelectorAll('button'))
      .find((b) => b.dataset.act === key)
      ?.focus({ preventScroll: true });
}
