import { catalog } from './brand-catalog.js';

export { catalog };

const known = new Map();
const hosts = new Map();
const apps = new Map();
const normalizeApp = (name) => name.trim().replace(/\s+/g, ' ').toLowerCase();

for (const [key, domains, aliases, ext = 'svg'] of catalog) {
  known.set(key, ext === 'initial' ? null : '/static/icons/brands/' + key + '.svg');
  if (domains) for (const host of domains.split(' ')) hosts.set(host, key);
  if (aliases) for (const name of aliases.split('|')) apps.set(normalizeApp(name), key);
}

function hostname(value) {
  if (typeof value !== 'string' || value.length > 260) return;
  let host = value.toLowerCase();
  const port = host.match(/:(\d{1,5})$/);
  if (port && +port[1] > 0 && +port[1] <= 65535) host = host.slice(0, -port[0].length);
  host = host.replace(/\.$/, '');
  if (host.length > 253 || !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(host)) return;
  return host;
}

// Match full DNS labels from most specific to least. The usage view only has the
// registrable domain, while active connections can identify individual products.
function matchHost(host) {
  while (host?.includes('.')) {
    if (hosts.has(host)) return hosts.get(host);
    host = host.slice(host.indexOf('.') + 1);
  }
}

export function siteBrand(value) {
  return matchHost(hostname(value));
}

export function appBrand(value) {
  if (typeof value !== 'string' || value.length > 96) return;
  // A real bundle ID can itself end in ".app", e.g. cn.trae.app.
  const raw = normalizeApp(value);
  const name = raw.replace(/\.(?:app|exe)$/, '');
  if (name !== raw && apps.has(raw)) return apps.get(raw);
  if (apps.has(name)) return apps.get(name);
  // Only known macOS subprocess roles. In particular "Codex (Aperitif)"
  // omits Helper and "ego Helper (Aperitif)" belongs to the ego lite bundle.
  const parent = name.replace(/(?: helper)? \((?:aperitif(?: (?:alerts|renderer|gpu|plugin|utility))?|renderer|gpu|plugin|utility|alerts)\)$| helper$/, '');
  if (parent !== name) return apps.get(parent === 'ego' ? 'ego lite' : parent);
  if (/^python[23]\.\d{1,2}t?$/.test(name)) return 'python';
  if (/^pip[23]\.\d{1,2}$/.test(name)) return 'pypi';
}

// IDs are local to their catalog. In particular "google" means Google 204 in
// diagnostics but the Gemini API in an IP report.
const diagnostic = {
  baidu: 'baidu', qq: 'tencent', bili: 'bilibili', deepseek: 'deepseek', kimi: 'kimi', qw: 'qwen',
  gpt: 'openai', claude: 'claude-ai', gemini: 'google-gemini', tg: 'telegram', discord: 'discord',
  x: 'x', yt: 'youtube', netflix: 'netflix', spotify: 'spotify', google: 'google', cf: 'cloudflare', git: 'github',
};
const services = {
  ...diagnostic, openai: 'openai', claudeApi: 'anthropic', google: 'google-gemini', studio: 'aistudio',
  router: 'openrouter', vercel: 'vercel', premium: 'youtube', disney: 'disney-plus', tik: 'tiktok',
};
const monitor = {
  'google.com': 'google', 'google-204': 'google', 'gstatic-204': 'google', 'google-search': 'google',
  accounts: 'google', myaccount: 'google', gmail: 'gmail', drive: 'google-drive', youtube: 'youtube',
  gemini: 'google-gemini', aistudio: 'aistudio', play: 'google-play', maps: 'google-maps',
};

// Light marks need contrast on the panel's white background.
const darkTile = new Set([
  'arc', 'hackthebox', 'imdb', 'jike', 'kakao', 'kakaotalk', 'linux', 'meituan', 'nextdoor',
  'notepadplusplus', 'react', 'trae', 'walmart', 'wandb', 'wise',
]);

export function brandImage(key, size = 24) {
  const src = known.get(key);
  if (src === undefined || !Number.isFinite(size)) return '';
  if (src === null) return initial(key, size);
  return `<img class="brandIcon" src="${src}" width="${size}" height="${size}" alt="" draggable="false"${darkTile.has(key) ? ' data-dark-tile' : ''}>`;
}

// Initials distinguish unknown names visually, without treating a guess as a brand.
// Only a single safe letter or digit is rendered. Never use a host as a URL.
export function identityIcon(dim, value, size = 24) {
  if (typeof value !== 'string' || !Number.isFinite(size)) return '';
  let label;
  if (dim === 'site') {
    const host = hostname(value);
    if (!host || /\.(?:local|lan|internal|arpa)$/.test(host)) return '';
    const key = matchHost(host);
    if (key) return brandImage(key, size);
    // The generated CloudFront distribution hostname identifies a CDN only.
    // Keep siteBrand neutral for tenants and never infer the customer or app.
    if (/^d[a-z0-9]{12,14}\.cloudfront\.net$/.test(host))
      return `<span title="CDN · Amazon CloudFront">${brandImage('amazon-web-services', size)}</span>`;
    label = host.replace(/^(?:www\d*|m|api|cdn)\.(?=[^.]+\.)/, '');
    if (label.startsWith('xn--')) return '';
  } else if (dim === 'app') {
    const key = appBrand(value);
    if (key) return brandImage(key, size);
    if (!/^[\p{L}\d .+()_-]{1,96}$/u.test(value)) return '';
    label = normalizeApp(value);
    if (/^(?:unknown|null|helper|electron|system)$/.test(label)) return '';
  } else return '';
  return initial(label, size);
}

function initial(label, size) {
  const letter = label.match(/^[\p{L}\d]/u)?.[0];
  if (!letter) return '';
  let hash = 0;
  for (const c of label) hash = (hash * 31 + c.codePointAt(0)) >>> 0;
  return `<span aria-hidden="true" class="brandInitial tint${hash % 6}" style="--icon-size:${size}px">${letter.toUpperCase()}</span>`;
}

export function serviceImage(id, size, catalog = 'diagnostic') {
  const table = catalog === 'ip' ? services : catalog === 'monitor' ? monitor : diagnostic;
  return Object.hasOwn(table, id) ? brandImage(table[id], size) : '';
}
