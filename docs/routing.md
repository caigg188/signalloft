# 分组、分流与 DNS

[规则模板](../rules.yaml)定义节点分组、匹配次序和规则集。[基础模板](../base.yaml)管理 DNS 与日志。订阅只提供节点，个人规则和订阅域名请放在[私有配置](configuration.md#本机专属设置)中。

## 节点名称

聚合名称依次包含来源、地区、协议和附加标签。例如，来源「示例」的 `[vless]日本|东京|x2` 会显示为 `示例-日本|vless|东京|x2`。其中 `x2` 是倍率。还支持 `美国 02 x2`、`2x`、`5×`、`1.5倍` 和 `倍率：3` 等明确标注，多个标注取较高值。未标注时沿用 1× 筛选，预览单独显示「未标注」。倍率来自名称，实际计费以服务商为准。协议前缀与节点类型相符时会被识别，其他方括号标签保留。

SignalLoft 根据节点原名中的旗帜、简繁中文、英文地名、常见城市和独立地区代码识别地区。导入预览、面板、聚合名称和分组共用该结果。线路编号仍保留，例如 `TW-Balancer-01` 会生成 `示例-台湾|anytls|TW-Balancer-01`，进入台湾组，并按倍率决定是否加入台湾自动选择。

香港、台湾、新加坡、美国、日本有独立地区组。其余地区在节点名中保留具体名称，归入「其他地区」。`HK → JP` 等线索冲突的名称标为「待确认」，`Download-02` 等缺少线索的名称标为「未知」，两者也归入「其他地区」。确认地区后可在对应来源的 `region_overrides` 下用完整原名指定地区，例如 `region_overrides: {"Download-02": "JP"}`。手动指定的地区优先，刷新后生效。

升级时会用已选节点的缓存原名重新生成配置，无需重新导入。节点更名后，在 Verge 更新「本机聚合」，如曾手动固定更名节点，请核对该组的选中项。

## 分组选择

- `🚀 节点选择` 默认使用 `⚡ 自动选择`。按原始顺序展示时，前面依次为自动选择、故障转移、香港、台湾、新加坡、美国、日本、其他地区和 DIRECT，后面列出全部代理节点，按地区组、倍率、来源名、节点名排序。选具体节点时不受地区组切换影响。
- `⚡ 自动选择` 默认只使用倍率 ≤1 的代理，阈值由 `ai.max_auto_multiplier` 配置。全部代理都超出上限时，全局自动仍使用已有代理，避免境外 DNS 回退到直连。
- `🛟 故障转移` 按香港、日本、美国、新加坡、台湾、其他地区的顺序回退，沿用各组的选择。有符合倍率上限的代理时，跳过只有高倍率节点的地区。
- 地区组默认使用本区的自动选择，也可手动固定本区任一节点。没有合格候选时只列出手动选项，没有节点时省略该组。其他地区可能跨国家和地区切换。各区自动组只在组内引用，在 Verge 规则模式和面板分组列表中隐藏。自动检测间隔 300 秒，切换容差 50 ms，开启懒检测，首次加载仍会测速。
- `🤖 AI` 覆盖 OpenAI、Claude、Copilot、Perplexity、Grok、Mistral、Hugging Face、Cursor、Midjourney、Poe、Muse、Meta AI 等。可直接固定美国节点。`ai.preferred` 指定的美国节点只影响 AI 的默认选择，保持在列表原位。
- `🔍 Google` 覆盖 Google 搜索、账号、Gmail、Drive、Gemini、AI Studio、NotebookLM 和 DeepMind 等。Google 的 AI 专属规则先于通用海外 AI 分类匹配，YouTube 仍走流媒体。Google 只保留三个自动选项：`⚡ Google 美国自动选择`、`⚡ Google 日本自动选择`、`⚡ Google 新加坡自动选择`。每个选项只收对应地区、倍率不高于上限且最近一次逐节点 Google 体检通过的节点：12 项 Google 服务可用、`google.com` 不被跳转到 CN/HK，且地理来源与地区一致。体检默认每 6 小时在后台执行（`google_auto.interval_hours`）；没有合格节点时省略该自动选项。自动选项后只列美国、日本、新加坡可手动固定的节点，不再列台湾。
- `📱 通讯 / 社交`　Telegram、Discord、X/Twitter、Reddit
- `🎬 流媒体`　YouTube、Netflix、Spotify
- `💻 开发 / 技术`　GitHub、npm、PyPI、Docker、Cloudflare、Vercel、Stack Overflow、JetBrains、Microsoft Dev
- `🍎 Apple`　默认 DIRECT

在 Clash Verge 的规则模式下，AI 仍先列出节点选择、自动选择、美国自动选择、美国、新加坡、日本、台湾，再列出可固定的节点。Google 只列出三个 Google 专用自动选项，再列美国、日本、新加坡可固定的节点。没有候选的选项会自动省略。

例如，某个美国节点能用 ChatGPT，但 Google 判断的地区不对，可以让 AI 继续用它，在 Google 组改选 `⚡ Google 日本自动选择` 或一个具体的日本节点。Google 专用自动组每 300 秒用 `www.gstatic.com/generate_204` 测速，在体检合格的本区节点里选延迟最低的，切换容差 50 ms，开启懒检测；体检失败的节点会在下一次重建时移出候选。

**从旧版升级**时，在 Verge 更新「本机聚合」后，请分别核对两个新组。旧 `🤖 AI / Google` 的手动选择不会自动复制。Google 默认使用 `⚡ Google 美国自动选择`（不可用时自动移除该默认项），没有可用首选节点的 AI 默认使用 `⚡ 美国自动选择`，缺少合格美国候选时跟随 `🚀 节点选择`。

通讯、流媒体和开发默认跟随 `🚀 节点选择`。AI 和其他场景组仍可单独选 `⚡ 自动选择`，继续使用全局自动策略。Google 使用上面的三个 Google 专用自动组。测速只反映检测目标的连通性和延迟，不能保证具体服务可用。

以上默认值用于首次选择或旧选项消失时。Verge 保留的有效选择优先。升级后仍固定在某个节点时，可直接点选相应的自动选择。手动固定的节点若暂时超时，不会自动改选其他节点。

国内 AI 优先直连。`GEOSITE,category-ai-cn,DIRECT` 在 AI 组规则之前，DeepSeek、通义、Kimi 等不会被送进美国 AI 组。

域名覆盖优先用 `geosite.dat` 内置分类（`category-ai-!cn`、`category-ai-chat-!cn`、`openai`、`anthropic`、`google-gemini`、`github-copilot`、`perplexity`、`discord`、`twitter`、`github`、`microsoft-dev`、`jetbrains`、`spotify` 等），再补少量未收录的新域名。

规则顺序、域名和 DNS 策略在 `rules.yaml` 与 `base.yaml`。模板校验失败时保留已发布版本，相同模板一小时后重试，修正后下个周期重建。若校验期间模板又发生变化，会放弃本次结果。服务发布后，在 Clash Verge 更新「本机聚合」即可立即加载。

## DNS 和 WebRTC

聚合只接收上游节点。DNS 与路由策略由两个模板维护，不依赖各原订阅的 Verge 增强脚本。使用规则模式，保持现有系统代理端口，不额外开放 DNS 监听端口。

| 查询或连接 | 处理方式 |
|---|---|
| DNS 上游的域名 | 先通过 IP 地址访问加密 DNS，避免明文引导 |
| 节点域名与普通直连目标 | 独立使用腾讯、阿里 DoH，节点解析不依赖代理可用 |
| 局域网及私有域名 | `geosite:private` 走本机解析器和直连 |
| 国内 AI、国内 CDN 与国内域名 | 国内 DoH，优先处理 `googleapis.cn` 等重叠域名 |
| 其他域名、国际 AI 和已识别的 STUN | Cloudflare DoH 固定经 `⚡ 自动选择`，无境内 fallback。DNS 节点可能不同于业务节点 |
| 进入内核且可识别域名的 STUN | `category-stun` 与 Cloudflare、Twilio 补充域名先走自动选择。节点不支持 UDP 时拒绝，保留 TURN 和其他 UDP 业务 |

四个 AI 规则集在路由引用处使用 `no-resolve`，避免 IP/ASN 项提前解析后续域名。DNS 策略复用这些集合的域名项，国际版 AI 分类先于通用 cn 分类。诊断域名 `whoami.akamai.net` 可能匹配 cn 分类，模板已专门指定境外解析，结果只代表该次递归查询。

保护范围限于进入 Mihomo 的流量。系统代理无法接管应用自行直发的 DNS、UDP，纯 IP 连接也不能依靠域名规则识别。浏览器的 WebRTC 策略与订阅独立，验收时需核对实际 ICE 候选地址。单看 Fake-IP 例外或浏览器偏好值无法判定是否泄露。

## 本地规则集镜像

`rules.yaml` 的四个 `rule-providers` 使用带令牌的本机地址。安装包中附带 [OpenAI、Claude、Gemini、Copilot 规则快照和许可](../data/ai-mirrors/README.md)。没有代理或还未同步时即可从本机读取。分流规则与 DNS 策略中的规则集引用保持完整。

默认每 24 小时通过本机代理更新镜像，校验通过后保存至私有的 `rulesets/`。失败时保留旧镜像或继续用内置快照，一小时后重试。面板自动规则集卡片显示当前来源、条数与上次成功时间。
