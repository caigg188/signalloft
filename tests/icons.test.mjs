import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { appBrand, brandImage, catalog, identityIcon, serviceImage, siteBrand } from '../web/brands.js';
import { codes } from '../web/regions.js';
import { I, flag, project, vm } from '../web/ui.js';
import { clearAppIcons, groupIcon, loadAppIcons, logo } from '../web/usage-icons.js';
import { mark } from '../web/probe-ui.js';
import { products } from '../web/ip-score.js';
import { product } from '../web/ip-panels.js';

const files = (folder) => readdirSync(new URL('../web/icons/' + folder, import.meta.url))
  .filter((file) => !file.startsWith('.')).sort();

test('all aliases and suffixes resolve to their own local asset, without collisions', () => {
  assert.deepEqual(files('brands'), catalog.filter(row => row[3] !== 'initial').map(([id]) => id + '.svg').sort());
  assert.equal(new Set(catalog.map(([id]) => id)).size, catalog.length);
  for (const [id, hosts, apps, ext = 'svg'] of catalog) {
    assert.match(id, /^[a-z0-9-]+$/);
    assert.ok(hosts || apps, id);
    if (ext === 'initial') {
      assert.match(brandImage(id), /class="brandInitial /, id);
      assert.doesNotMatch(brandImage(id), /src=|<img/, id);
    } else {
      assert.equal(ext, 'svg', id);
      assert.ok(brandImage(id).includes('src="/static/icons/brands/' + id + '.svg"'), id);
    }
    if (hosts) for (const host of hosts.split(' ')) {
      assert.equal(siteBrand(host), id, host);
      assert.equal(siteBrand('media.' + host.toUpperCase() + '.:443'), id, host);
      assert.equal(siteBrand(host + '.example.org'), undefined, host);
    }
    if (apps) for (const app of apps.split('|')) assert.equal(appBrand(app), id, app);
  }
});

test('AI sites, regional services and common assets use the most specific known identity', () => {
  for (const [host, brand] of Object.entries({
    'claude.ai': 'claude-ai', 'code.claude.com': 'claudecode', 'codex.openai.com': 'codex',
    'sora.chatgpt.com': 'sora', 'cursorapi.com': 'cursor', 'www.antigravity.google': 'antigravity',
    'notebook.google': 'notebooklm', 'www.genspark.ai': 'genspark', 'app.manus.im': 'manus',
    'perplexity.ai': 'perplexity', 'openrouter.ai': 'openrouter', 'opencode.ai': 'opencode',
    'yuanbao.tencent.com': 'yuanbao', 'qianwen.com': 'qwen', 'www.quark.cn': 'quark',
    'jimeng.jianying.com': 'jimeng', 'jianying.com': 'jianying', 'codebuddy.cn': 'codebuddy',
    'pan.baidu.com': 'baidupan', 'work.weixin.qq.com': 'wecom', 'v.qq.com': 'tencent-video',
    'y.qq.com': 'qqmusic', 'qq.com': 'tencent', 'i.ytimg.com': 'youtube',
    'www.amazon.co.jp': 'amazon', 'www.google.com.br': 'google', 'news.yahoo.co.jp': 'yahoojp',
    'www.naver.com': 'naver', 'www.canva.com': 'canva', 'www.temu.com': 'temu',
  })) {
    assert.equal(siteBrand(host), brand, host);
    assert.equal(identityIcon('site', host), brandImage(brand), host);
  }
  assert.match(logo('site', 'v.qq.com'), /brandInitial[^>]+>T<\/span>/);
  for (const [name, brand] of Object.entries({
    'cn.trae.app': 'trae', 'CodeBuddy Helper (GPU)': 'codebuddy', 'Cherry Studio.exe': 'cherrystudio',
    'com.tencent.mm': 'wechat', 'com.citrolabs.ego.lite': 'ego-lite', 'Kiro.app': 'kiro',
    'Claude Code': 'claudecode', 'Gemini CLI': 'geminicli', 'QQ音乐': 'qqmusic', '腾讯元宝': 'yuanbao',
  })) assert.equal(appBrand(name), brand, name);
});

test('unknown identities get stable local initials without pretending to match a brand', () => {
  assert.equal(siteBrand('www.orbit.example'), undefined);
  assert.equal(identityIcon('site', 'WWW.orbit.example.:443'), identityIcon('site', 'orbit.example'));
  assert.match(logo('site', 'www.orbit.example'), /brandInitial[^>]+>O<\/span>/);
  assert.match(logo('app', '临时应用'), /brandInitial[^>]+>临<\/span>/);
  for (const name of ['unknown', 'Electron', 'Helper', '图片<img src=x>', '\u0000', '@other', null, ''])
    assert.equal(identityIcon('app', name), '', name);
  for (const host of ['127.0.0.1', 'box.lan', 'admin.local', 'example.org/path', '//example.org', null])
    assert.equal(identityIcon('site', host), '', host);
  assert.equal(identityIcon('node', 'tokyo'), '');
  assert.doesNotMatch(logo('app', 'Unknown Tool'), /<img|src=/);
});

test('a particular product wins only with a host identifying that service', () => {
  for (const [host, brand] of Object.entries({
    'music.youtube.com': 'youtube-music', 'youtube.com': 'youtube',
    'rr3.googlevideo.com': 'youtube', 'i.nflxvideo.net': 'netflix', 'i.scdn.co': 'spotify',
    'mail.google.com': 'gmail', 'google.com': 'google', 'gemini.google.com': 'google-gemini',
    'api.github.com': 'github', 'copilot.github.com': 'githubcopilot',
    'music.apple.com': 'apple-music', 'api.tv.apple.com': 'apple-tv-plus',
    'weixin.qq.com': 'wechat', 'www.qq.com': 'tencent', 'im.qq.com': 'qq',
    'music.163.com': 'neteasecloudmusic', 'www.bilibili.com': 'bilibili',
    'api.openai.com': 'openai', 'api.anthropic.com': 'anthropic',
  })) assert.equal(siteBrand(host), brand, host);
});

test('Chinese service domains identify the product or the shared provider, without inferring the client', () => {
  for (const [host, brand] of Object.entries({
    'douyincdn.com': 'douyin', 'v3.douyinliving.com': 'douyin', 'douyinliving.com': 'douyin',
    'bytefcdnrd.com': 'bytedance', 'zijieapi.com': 'bytedance', 'log.zijieapi.com': 'bytedance',
    'doubaocdn.com': 'doubao', 'cozecdn.com': 'coze', 'tiktokcdn.com': 'tiktok',
    'bitiful.net': 'bitiful', 'example.s3.bitiful.net': 'bitiful', 'docs.bitiful.com': 'bitiful',
    'workbuddy.ai': 'workbuddy', 'usemagpie.ai': 'magpie', 'www.WorkBuddy.AI.:443': 'workbuddy',
  })) {
    assert.equal(siteBrand(host), brand, host);
    assert.ok(logo('site', host).includes(brandImage(brand)), host);
  }
  for (const name of ['douyincdn.com.invalid', 'notzijieapi.com', 'fakeworkbuddy.ai', 'magpie.ai',
    'workbuddy.ai.example.org', 'usemagpie.ai.github.io', 'douyin.example.com', 'bitiful.net.example.com'])
    assert.equal(siteBrand(name), undefined, name);
  for (const [name, brand] of Object.entries({
    '抖音': 'douyin', 'Douyin.exe': 'douyin', 'WorkBuddy Helper (Renderer)': 'workbuddy',
    'com.tencent.workbuddy.mac': 'workbuddy', 'magpie.app': 'magpie', 'com.yetone.magpie': 'magpie',
  })) assert.equal(appBrand(name), brand, name);
  for (const name of ['Electron', 'Magpie Tools', 'WorkBuddy Backup', 'bitiful.net', '抖音下载器'])
    assert.equal(appBrand(name), undefined, name);
});

test('CDN, cloud and research endpoints work for both usage roots and connection hosts', () => {
  for (const [brand, domains] of Object.entries({
    alibabacloud: ['aliyuncs.com', 'bucket.oss-cn-hangzhou.aliyuncs.com', 'tbcache.com', 'aliyuncdn.net'],
    cloudflare: ['cloudflarestorage.com', 'id.r2.cloudflarestorage.com', 'imagedelivery.net', 'pub-example.r2.dev'],
    tencentcloud: ['smtcdns.com', 'smtcdns.net', 'cdn.smtcdns.net', 'tencentcos.cn', 'myqcloud.com'],
    baiducloud: ['bcebos.com', 'bj.bcebos.com', 'jomodns.com'],
    apple: ['cdn-apple.com', 'assets.cdn-apple.com'],
    trae: ['mchost.guru'], tsinghua: ['tsinghua.edu.cn', 'mirrors.tuna.tsinghua.edu.cn'],
    netease: ['netease.com', '127.net'], meta: ['fbaipublicfiles.com', 'dl.fbaipublicfiles.com'],
    'models-dev': ['models.dev'], qwen: ['qwenwork.cn', 'tongyi.aliyun.com'],
    'google-cloud': ['storage.googleapis.com'], 'neteasecloudmusic': ['music.163.com'],
    bailian: ['bailian.console.aliyun.com'],
  })) {
    for (const domain of domains) {
      assert.equal(siteBrand(domain), brand, domain);
      assert.ok(logo('site', domain).includes('/static/icons/brands/' + brand + '.svg'), domain);
      assert.equal(identityIcon('site', domain.toUpperCase() + '.:443', 18), brandImage(brand, 18));
    }
  }
  assert.equal(siteBrand('fe-static.ima.myqcloud.com'), 'ima');
  const distribution = 'd111111abcdef8.cloudfront.net';
  assert.equal(siteBrand(distribution), undefined);
  assert.match(logo('site', distribution), /Amazon CloudFront.*brands\/amazon-web-services\.svg/);
  for (const host of ['fakealiyuncs.com', 'cloudflarestorage.com.example.org', 'notsmtcdns.net',
    'cloudflare.example.org', 'tenant.pages.dev', 'tenant.workers.dev', distribution + '.invalid',
    'extra.' + distribution, 'example.edu.cn', 'models.dev.example.com']) {
    assert.equal(siteBrand(host), undefined, host);
    assert.doesNotMatch(logo('site', host), /<img/, host);
  }
});

test('untrusted hosts, public hosting, malformed DNS, IPs and shared origins stay neutral', () => {
  for (const host of [
    'notnetflix.com', 'github.com.evil.invalid', 'evilgithub.com', 'google.com@x.com', 'https://github.com',
    'foo.github.io', 'app.vercel.app', 'user.cloudfront.net', 'tenant.amazonaws.com', 'foo.googleapis.com',
    'youtube.com/', 'github..com', 'a..github.com', '-a.github.com', 'ytimg.com:0', 'x.com:65536',
    'gοogle.com', 'music.youtube.com::84', '127.0.0.1', '[::1]', 'github.com" onerror="1', null, undefined,
  ]) {
    assert.equal(siteBrand(host), undefined, host);
    assert.doesNotMatch(logo('site', host), /<img|onerror/);
  }
  assert.equal(brandImage('../flags/US'), '');
  assert.equal(serviceImage('__proto__'), '');
  assert.match(mark('unlisted'), /<svg/);
});

test('exact app names, localized aliases, bundle IDs and bounded helper names', () => {
  for (const [name, brand] of Object.entries({
    'Google Chrome Helper (Renderer)': 'google-chrome', ' Google  Chrome.app ': 'google-chrome',
    'msedge.exe': 'microsoft-edge', 'com.apple.Safari': 'safari', 'com.microsoft.VSCode': 'visual-studio-code',
    'Visual Studio Code': 'visual-studio-code', 'Cursor Helper (GPU)': 'cursor', '微信': 'wechat',
    '小红书': 'xiaohongshu', '网易云音乐': 'neteasecloudmusic', 'Spotify Helper': 'spotify',
    'com.docker.backend': 'docker', 'com.openai.codex': 'codex', 'Telegram Desktop': 'telegram',
  })) assert.equal(appBrand(name), brand, name);
  for (const name of ['Code', 'Code Helper', 'Web Helper', 'Music', 'X', 'Netflix Downloader',
    'Notion Backup', 'Discord Helper (Unrelated)', '/private/path/Chrome', 'youtube.com', 'unknown', null])
    assert.equal(appBrand(name), undefined, name);
});

test('macOS helper variants, terminal emulators and versioned tools use precise identities', () => {
  for (const [name, expected] of Object.entries({
    'Brave Browser Helper (Aperitif)': 'brave', 'Codex (Aperitif)': 'codex',
    'Codex (Aperitif Renderer)': 'codex', 'ego Helper (Aperitif)': 'ego-lite',
    'ego Helper (Aperitif Alerts)': 'ego-lite', 'magpie-bun': 'magpie',
    'Google Chrome Helper (Aperitif Renderer)': 'google-chrome', 'Claude Helper (Aperitif)': 'claude-ai',
    'python3.14': 'python', 'python3.12': 'python', 'pip3.14': 'pypi', curl: 'curl',
    'com.apple.Terminal': 'terminal', 'iTerm2': 'iterm2', 'Ghostty': 'ghostty', Warp: 'warp',
    'wezterm-gui': 'wezterm', 'Alacritty': 'alacritty', kitty: 'kitty', Hyper: 'hyper',
    'Tabby': 'tabby', Termius: 'termius', bash: 'gnubash', zsh: 'zsh', tmux: 'tmux',
  })) {
    assert.equal(appBrand(name), expected, name);
    assert.ok(logo('app', name).includes(brandImage(expected)), name);
  }
  for (const n of ['Muse', 'Muse AI', 'Magpie Tools', 'magpie-bun-dev', 'python3.14evil', 'python3.14.1',
    'Fake Codex (Aperitif)', 'Codex (Team)', 'ego Helper (Unknown)', 'Brave Browser Helper (Aperitif Backup)'])
    assert.equal(appBrand(n), undefined, n);
  assert.match(logo('app', 'helpd'), /data-service="question"/);
  assert.match(logo('app', 'com.apple.WebKit.Networking'), /data-service="globe"/);
  assert.doesNotMatch(logo('app', 'com.apple.WebKit.Networking'), /safari|brandInitial/);
  for (const n of ['', '@other', 'unknown', 'bad"/path', '<img>']) assert.doesNotMatch(logo('app', n), /data-mac-app/);
});

test('CLI aliases and system services only match exact process names', () => {
  for (const [name, brand] of Object.entries({
    uv: 'uv', UVX: 'uv', 'uv.exe': 'uv', gh: 'github', 'warp-svc': 'cloudflare',
    'Warp': 'warp', 'go': 'go', 'ossutil': 'alibabacloud', 'tccli': 'tencentcloud',
    'wecom-agent': 'wecom', GoogleUpdater: 'google', 'ChatGPT Dot': 'openai',
  })) assert.ok(logo('app', name).includes('/static/icons/brands/' + brand + '.svg'), name);
  assert.match(logo('app', 'EgoUpdater'), /data-mac-app="EgoUpdater"/);
  assert.match(logo('app', 'PasswordBreachAgent'), /data-service="shield"/);
  assert.match(logo('app', 'com.apple.geod'), /data-service="pin"/);
  assert.match(logo('app', 'AppStoreAgent'), /data-service="download"/);
  for (const name of ['uvicorn', 'uv-test', 'uv tool', 'gh-proxy', 'accountsd-backup', 'com.apple.unknown'])
    assert.doesNotMatch(logo('app', name), /<img|data-service=/, name);
  assert.doesNotMatch(logo('app', ''), /brandInitial|data-mac-app|<img/);
});

test('only authorized rank results can replace app glyphs and a late batch cannot undo clear', async t => {
  const png = readFileSync(new URL('../web/brand/touch.png', import.meta.url)).toString('base64');
  const target = { dataset: { macApp: 'Muse' } };
  globalThis.document = { querySelector: () => ({ content: 'test' }), querySelectorAll: () => [target] };
  t.after(() => {
    delete globalThis.document;
    clearAppIcons();
  });
  const request = t.mock.method(globalThis, 'fetch', async () => ({
    ok: true, json: async () => ({ ok: true, icons: { Muse: png, Safari: 'data:image/svg+xml,x', Other: png } }),
  }));
  const rows = [{ name: 'Muse' }, { name: 'Safari' }];
  const query = new URLSearchParams('range=week&by=app&limit=25&offset=25&route=s%3Aa');
  await loadAppIcons(rows, query);
  assert.equal(request.mock.calls[0].arguments[0], '/api/usage/app-icons?range=week&limit=25&offset=25&route=s%3Aa');
  assert.equal(query.get('by'), 'app');
  assert.match(target.outerHTML, /macIcon.*data:image\/png;base64,/);
  assert.match(logo('app', 'Safari'), /brands\/safari.svg/);
  assert.doesNotMatch(logo('app', 'Other'), /macIcon/);
  assert.doesNotMatch(logo('site', 'muse.ai'), /macIcon/);
  await loadAppIcons(rows, query);
  assert.equal(request.mock.callCount(), 1);
  clearAppIcons();
  const stale = loadAppIcons(rows, query);
  clearAppIcons();
  await stale;
  assert.match(logo('app', 'Muse'), /brandInitial/);
  request.mock.mockImplementation(async () => { throw new Error('offline'); });
  await loadAppIcons(rows, query);
  assert.match(logo('app', 'Safari'), /brands\/safari.svg/);
});

test('distinct catalogs share assets, including all current IP report and diagnostic services', () => {
  for (const id of Object.keys(products)) assert.match(product(id), /<img class="brandIcon"/, id);
  for (const id of 'baidu qq bili deepseek kimi qw gpt claude gemini tg discord x yt netflix spotify google cf git'.split(' '))
    assert.match(mark(id), /<img class="brandIcon"/, id);
  for (const id of 'google.com google-204 gstatic-204 google-search accounts myaccount gmail drive youtube gemini aistudio play maps'.split(' '))
    assert.match(mark(id, 16, 'monitor'), /<img class="brandIcon"/, id);
  assert.match(mark('google'), /brands\/google\.svg/);
  assert.match(product('google'), /brands\/google-gemini\.svg/);
  assert.match(product('claudeApi'), /brands\/anthropic\.svg/);
  assert.match(mark('qq'), /brands\/tencent\.svg/);
  assert.match(logo('app', 'QQ'), /brands\/qq\.svg/);
});

test('flags match server allowlist, including independently rendered IP locations and groups', () => {
  const regions = JSON.parse(readFileSync(new URL('../data/regions.json', import.meta.url), 'utf8'));
  assert.deepEqual([...codes].sort(), Object.keys(regions).sort());
  assert.deepEqual(files('flags'), [...codes].map((code) => code + '.svg').sort());
  for (const code of codes) assert.ok(flag(code).includes('/flags/' + code + '.svg'), code);
  assert.match(groupIcon('🇯🇵 日本'), /flags\/JP\.svg/);
  assert.equal(groupIcon('⚡ 日本自动选择', 15), I('zap', 15));
  assert.equal(groupIcon('⚡ 自动选择'), I('zap', 17));
  assert.equal(groupIcon('🤖 AI'), I('spark', 17));
  assert.equal(groupIcon('🔍 Google'), I('google', 17));
  for (const code of ['UK', 'ZZ', '', 'unknown', '../brands/google', '" onerror="1', null])
    assert.doesNotMatch(flag(code), /<img|onerror/);
  assert.equal(I('toString'), I('question'));
});

test('project shows published regions and marks conflicting labels only once', () => {
  vm.status = { sources: [], check: {}, history: [], ai: {} };
  const nodes = [
    { name: '线路-香港|ss|HK01', source: '线路', protocol: 'ss', region: '香港', country: 'HK', area: '香港' },
    { name: '🇫🇷 Paris', source: '', protocol: 'ss', region: '法国', country: 'FR' },
    { name: '线路-待确认|ss|日本|美国中转', source: '线路', protocol: 'ss', region: '待确认', country: '' },
  ];
  vm.net = { nodes, groups: [] };
  project();
  assert.deepEqual(vm.nodes.map((n) => n.name), nodes.map((n) => n.name));
  assert.deepEqual(vm.nodes.map((n) => n.display), ['香港 HK01', 'Paris', '待确认 · 日本 美国中转']);
  assert.equal(vm.nodes[0].area, '香港');
  assert.match(logo('node', nodes[0].name), /flags\/HK\.svg/);
  assert.doesNotMatch(logo('node', nodes[2].name), /<img/);
});
