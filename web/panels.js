import { sourceList, busy } from './subscription-ui.js';
import { when } from './source-controls.js';
import {
  vm,
  h,
  popup,
  regions,
  regionGroups,
  flag,
  nodeFor,
  percent,
  stamp,
  readable,
  I,
  point,
  online,
  chip,
  link,
  btn,
  pairs,
  panel,
  pageTitle,
  totals,
} from './ui.js';
import { reminderButton } from './reminders.js';
import { world } from './flow.js';
import { brandImage } from './brands.js';
import { groupIcon } from './usage-icons.js';

function groupDialog() {
  popup(
    '代理分组',
    pairs(
      vm.net.groups.map((g) => [
        groupIcon(g.name) + h(readable(g.name)),
        selectedMember(g.path[1] || g.target) + ` <small> · ${g.members} 项</small>`,
      ]),
    ),
  );
}
function selectedMember(name) {
  if (!name) return '—';
  const n = nodeFor(name);
  return n ? flag(n.country) + ' ' + h(n.display) : groupIcon(name, 15) + ' ' + h(readable(name));
}
function policies() {
  const rows = [
    ['国内流量', 'cn'],
    ['国内 AI', 'category-ai-cn'],
    ['海外 AI', 'category-ai-!cn'],
    ['谷歌服务', 'google'],
    ['未匹配流量', 'MATCH'],
  ];
  return panel(
    '分流规则',
    `<div class="policies">${rows
      .map(([k, r]) => {
        const name = vm.net.policies[r];
        return `<div><small>${k}</small><b>${name ? groupIcon(name, 16) : ''} ${name === 'DIRECT' ? '直连' : h(readable(name))}</b></div>`;
      })
      .join('')}</div>`,
    `<button class="link" data-act="policies">查看 ${vm.net.groups.length} 个分组 ${I('next', 14)}</button>`,
  );
}
function distribution() {
  // Match the node filter, including aliases that do not change routing groups.
  const rows = new Map(regions.map((r) => [r, []]));
  for (const n of vm.nodes) rows.get(regionGroups.has(n.region) ? n.region : '其他').push(n);
  const max = Math.max(1, ...[...rows.values()].map((v) => v.length));
  return panel(
    '节点分布',
    `<div class="regionBox">${regions.map((r) => {
      const nodes = rows.get(r);
      const bars = vm.sources.map((s) => {
        const count = nodes.filter((n) => n.source === s.label).length;
        return `<b style="width:${percent(100 * count / max)}%;background:${s.color}" title="${h(s.label)} · ${count}"></b>`;
      }).join('');
      return `<button data-area="${r}" ${nodes.length ? '' : 'disabled'}>${flag(regionGroups.get(r))}${r}<span class="bar">${bars}</span><strong>${nodes.length}</strong></button>`;
    }).join('')}</div>`,
    link(vm.nodes.length + ' 个节点', 'nodes'),
    'distribution',
  );
}
function schedule() {
  const s = vm.status,
    cfg = s.config;
  const earliest = (items) =>
    items
      .map((x) => x.next_refresh_at)
      .filter(Boolean)
      .sort()[0];
  const monitor = new Date();
  const [hrs, mins] = (cfg.monitor_schedule || '00:00').split(':').map(Number);
  monitor.setHours(hrs, mins, 0, 0);
  if (monitor < Date.now()) monitor.setDate(monitor.getDate() + 1);
  const lastFetch = s.profile.last_clash_fetch;
  const rows = [
    ['订阅刷新', '下次', stamp(earliest(vm.sources))],
    [
      'Clash 拉取',
      `每 ${h(cfg.profile_update_minutes)} 分钟`,
      lastFetch ? '上次 ' + stamp(lastFetch, true) : '待拉取',
    ],
    ['Google 检测', cfg.monitor_schedule ? '每天' : '', cfg.monitor_schedule ? stamp(monitor) : '未启用'],
    ['规则集更新', '下次', stamp(earliest(s.rulesets))],
  ];
  return panel(
    '同步计划',
    `<div class="schedule">${rows.map(([k, t, v]) => `<div>${point()}<span>${k}</span><small>${t}</small><b>${v}</b></div>`).join('')}</div>`,
    I('clock', 18),
    'scheduleBox',
  );
}
function subscriptions() {
  const s = vm.status,
    rs = s.rulesets,
    total = totals();
  const card = sourceList(total);
  const names = {
    'ai-openai': ['OpenAI', 'openai'],
    'ai-claude': ['Claude', 'claude-ai'],
    'ai-gemini': ['Gemini', 'google-gemini'],
    'ai-copilot': ['Copilot', 'microsoft-copilot'],
  };
  const mirrors = panel(
    '自动规则集',
    `<div class="ruleBlocks">${rs.map((r) => `<div><div class="between"><h3>${Object.hasOwn(names, r.name) ? brandImage(names[r.name][1], 19) + names[r.name][0] : h(r.name)}</h3>${r.bundled ? chip('内置快照', 'cool') : r.stale ? chip('陈旧', 'warm') : r.ok ? online('正常') : chip('异常', 'bad')}</div><code>${h(r.name)}</code><div class="between"><b>${h(r.count)} 条</b><small>${stamp(r.last_success_at)}</small></div></div>`).join('')}</div>`,
    `<small>本地镜像 · ${rs.filter((r) => r.bundled || (r.ok && !r.stale)).length} / ${rs.length}</small>`,
    'rulesBox',
  );
  const profile = s.profile;
  const runtime = profile.hash && vm.net?.profile_version?.startsWith(profile.hash) && vm.net.runtime === 'active'
    ? '内核已加载' : '内核版本未确认';
  const hero = `<section class="subHero">
  <div>${world(true)}<h2>${h(profile.name)}</h2>
    <strong>${profile.nodes}</strong> 个节点<span class="sourceTotal">${vm.sources.length} 个来源</span></div>
  <div class="heroFact"><small>${I('clock')} 聚合生成时间</small><b>${when(profile.generated_at,'待生成')}</b></div>
  <div class="heroFact"><small>${I('monitor')} Clash Verge · ${runtime}</small><b>${profile.pending_clash_update ? '等待拉取' : profile.last_clash_fetch ? when(profile.last_clash_fetch) + ' 已拉取' : '尚未拉取'}</b></div>
  <div class="heroActions">${profile.hash ? btn('复制订阅地址', 'copySub', 'copy', 'white') + btn('查看接入状态', 'connect', 'monitor', 'white') : btn('继续设置', 'wizard', 'monitor', 'white guide')}</div>
  </section>`;
  return (
    pageTitle(
      (vm.sources.some((src) => src.kind !== 'manual')
        ? busy()
          ? '<button class="btn" disabled>刷新中…</button>'
          : btn('刷新全部', 'refresh', 'refresh', 'white')
        : '') +
        btn('接入向导', 'wizard', 'monitor', 'white guide') +
        btn('导入订阅源', 'add', 'plus'),
    ) +
    (!vm.sources.length
      ? `<div class="subEmpty"><div>${world(true)}<h2>本机聚合</h2><p>尚未添加来源</p></div><div><h2>继续首次设置</h2><p>从一条订阅链接或单条代理开始，聚合文件自带分流与防泄漏规则。</p><div class="actions">${btn('继续设置', 'wizard', 'arrow')}${reminderButton(s.reminders)}</div></div></div>`
      : `<div class="stack subs">${hero}${card}<div class="grid subAlt">${mirrors}${schedule()}</div><div class="grid two">${distribution()}${policies()}</div></div>`)
  );
}
export { subscriptions, groupDialog };
