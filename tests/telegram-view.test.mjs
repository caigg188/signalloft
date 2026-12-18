import { test } from 'node:test';
import assert from 'node:assert/strict';
import { renderTelegram } from '../web/telegram-view.js';

// The fallback and the corner badge may only reference the bundled icon.
function assertOnlyBotLogo(html, size) {
  assert.deepEqual(html.match(/<img\b[^>]*>/gi), [
    `<img class="brandIcon" src="/static/icons/brands/telegram.svg" width="${size}" height="${size}" alt="" draggable="false">`,
  ]);
}

function render(screen, options = {}) {
  return renderTelegram({
    screen,
    info: {
      channel: {
        source: 'managed',
        private: true,
        username: 'demo_preview_bot',
        people: [{ name: '小林', suffix: '4821' }],
      },
      last: [null],
    },
    days: [7, 3],
    pct: 5,
    switches: [true, true, false, false],
    ...options,
  });
}

test('first connection keeps the setup wizard, connected accounts open management', () => {
  const setup = render('start', { first: true, mode: 'auto' });
  assert.match(setup, /class="wizard"/);
  assert.doesNotMatch(setup, /class="tgModal"/);
  const manage = render('manage');
  assert.match(manage, /class="tgModal"/);
  assert.match(manage, /data-go="add"/);
  assert.match(manage, /data-go="edit"/);
  assert.doesNotMatch(manage, /class="wizard"/);
});

test('each management step has a single heading, a close control and its own action', () => {
  for (const [screen, returning, heading, action] of [
    ['rules', 'edit', '调整提醒规则', '保存修改'],
    ['rules', 'resume', '恢复通知', '确认恢复'],
    ['rules', 'add', '确认收件人与规则', '确认添加'],
    ['rotate', 'rotate', 'Telegram 通知', '验证 Token'],
    ['test', '', '发送测试消息？', '确认发送 1 条'],
    ['disconnect', '', '断开 Telegram 连接？', '确认断开'],
    ['discard', 'edit', '放弃本次设置？', '继续设置'],
  ]) {
    const html = render(screen, { returning });
    assert.deepEqual([...html.matchAll(/<h1\b[^>]*>(.*?)<\/h1>/g)].map((m) => m[1]), [heading]);
    assert.match(html, /aria-label="关闭设置"/);
    assert.ok(html.includes(action));
  }
});

test('managed recipients use full IDs and the same identity on test, result and removal screens', () => {
  const contacts = [
    { name: '小林', username: 'lin_a', id: '11114821', avatar: 'data:image/jpeg;base64,/9j/' },
    { name: '小林', username: 'lin_b', id: '22224821' },
  ];
  const options = {
    contacts,
    info: {
      channel: {
        source: 'managed',
        private: true,
        username: 'demo_notify_bot',
        people: contacts.map(() => ({ name: '林', suffix: '4821' })),
      },
      last: [{ updated: 1, state: 'sent' }, null],
    },
    results: ['sent', 'failed'],
  };
  for (const screen of ['manage', 'test', 'testresult']) {
    const html = render(screen, options);
    for (const [i, person] of contacts.entries()) {
      assert.ok(html.includes('@' + person.username));
      assert.ok(html.includes('复制收件人 ID ' + person.id));
      assert.ok(html.includes('data-go="copy' + i + '"'));
    }
    assert.match(html, /<img alt="" src="data:image\/jpeg;base64,\/9j\/"/);
    assert.doesNotMatch(html, /••••/);
    if (screen === 'manage') assert.match(html, /accountState.*Telegram 已接受/);
    if (screen === 'testresult') assert.match(html, /发送失败/);
  }
  const remove = render('remove', { ...options, removeIndex: 1 });
  assert.match(remove, /@lin_b/);
  assert.match(remove, /22224821/);
  assert.doesNotMatch(remove, /@lin_a|11114821|<img/);
});

test('external contacts retain ID without an avatar or handle and render untrusted text literally', () => {
  const html = render('manage', {
    contacts: [
      { id: '11114821', name: '林 <script>🌱', username: 'a"><script>', avatar: 'https://example.invalid/path' },
      { id: '22224821', name: '私聊账号 2', avatar: 'data:image/svg+xml;base64,YQ==' },
    ],
    info: {
      channel: { source: 'external', private: true, people: [{}, {}] },
      last: [null, null],
    },
  });
  assert.match(html, /林 &lt;script&gt;🌱/);
  assert.match(html, /@a&quot;&gt;&lt;script&gt;/);
  assert.equal(html.match(/class="handle"/g).length, 1);
  assert.equal(html.match(/外部管理/g).length, 1);
  assert.match(html, /22224821/);
  assertOnlyBotLogo(html, 26);
  assert.doesNotMatch(html, /<script|example\.invalid|data:image|data-go="remove/);
});

test('bot card shares the recipient display and keeps management actions specific to the source', () => {
  const bot = { name: '星云 🌙', username: 'nebula_alert_bot', avatar: 'data:image/jpeg;base64,/9j/' };
  for (const source of ['external', 'managed']) {
    const channel = { source, dedicated: true, private: true, people: [{ name: '林', suffix: '4821' }] };
    const info = { channel, last: [null], ready: true };
    const html = render('manage', { bot, info });
    assert.match(html, /botIdentity[^]*botPortrait[^]*<img alt="" src="data:image\/jpeg;base64,\/9j\/"/);
    assert.match(html, /星云 🌙[^]*@nebula_alert_bot/);
    assert.match(html, /aria-label="刷新资料"/);
    assert.doesNotMatch(html, /来自外部配置|保留原发送方式/);
    if (source === 'external') {
      assert.match(html, /外部管理/);
      assert.doesNotMatch(html, />更换<\/button>/);
      assert.match(html, /data-go="rotate"[^>]*>改用面板管理/);
    } else {
      assert.match(html, /data-go="rotate"[^>]*>更换<\/button>/);
      assert.match(html, /botMode">专用/);
    }
    assert.match(render('manage', { info, loadingProfiles: true }), /aria-disabled="true"/);
    assert.doesNotMatch(render('test', { bot, info }), /botIdentity|syncProfiles|nebula_alert_bot/);
  }
});

test('bot profile has a safe fallback when offline or missing a photo', () => {
  const html = render('manage', {
    bot: { name: '星<script>', username: 'demo"><script>', avatar: 'https://example.invalid/photo' },
  });
  assert.match(html, /星&lt;script&gt;/);
  assert.match(html, /@demo&quot;&gt;&lt;script&gt;/);
  assert.match(html, /aria-hidden="true">星<\/span>/);
  assertOnlyBotLogo(html, 18);
  assert.doesNotMatch(html, /data:image|example\.invalid|<script/);
  const setup = render('start', { first: true, mode: 'auto' });
  assert.doesNotMatch(setup, /botIdentity|syncProfiles/);
});
