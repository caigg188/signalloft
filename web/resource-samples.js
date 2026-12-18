// Align points to actual sample times. Never convert an unknown first reading into a zero.
export function nextFrame(previous, frame) {
  const dt = frame.at - previous?.at;
  const rows = frame.processes.map((p) => {
    const before = previous?.processes.find((item) => item.id === p.id);
    const delta = p.seconds - before?.seconds;
    return { ...p, cpu: dt > 0 && dt < 15 && delta >= 0 ? (100 * delta) / dt : null };
  });
  const total = (k) =>
    rows.length && rows.every((r) => Number.isFinite(r[k])) ? rows.reduce((sum, r) => sum + r[k], 0) : null;
  return { time: Date.now(), rows, cpu: total('cpu'), rss: total('rss'), partial: frame.partial };
}
export function series(frames, k) {
  const now = frames.at(-1).time;
  const max = Math.max(k === 'cpu' ? 1 : 1024 * 1024, ...frames.map((f) => f[k] ?? 0));
  const step = 10 ** Math.floor(Math.log10(max));
  const top = Math.ceil(max / step) * step;
  const paths = [];
  let last;
  for (const f of frames) {
    if (!Number.isFinite(f[k]) || f.partial) {
      last = null;
      continue;
    }
    if (!last || f.time - last > 15000) paths.push([]);
    const x = 406 - (402 * (now - f.time)) / 300000;
    paths.at(-1).push([+x.toFixed(2), +(82 - (78 * f[k]) / top).toFixed(2)]);
    last = f.time;
  }
  return { top, paths };
}
