# 面板图标来源与维护

内置图标随面板发布。网站和应用收录于[品牌目录](../brand-catalog.js)，[匹配逻辑](../brands.js)供连接列表、用量排行和明细共用，地区识别在 [regions.py](../../signalloft/regions.py)。只有已收录的品牌键和地区代码用于拼接静态图片路径。

## macOS 应用图标

- 应用排行、分页列表、流量去向和用量明细共用[图标组件](../usage-icons.js)。先用内置图标显示，随后异步更新本机图标。仅在显示时处理已知的 Helper、Aperitif 角色、应用别名和 Python 版本号，原进程名、小时用量和分组不变。共享的 WebKit 网络进程使用网络图标，不推断具体浏览器。
- `GET /api/usage/app-icons` 需要本机面板认证，沿用应用排行的时段、路径和分页条件。服务端只为查询结果中的应用返回 64 × 64 PNG，不接受指定文件名、应用名或安装路径。暂停统计或关闭应用排行时不取图。清除记录或切换统计设置会丢弃缓存及尚未返回的取图结果。
- [本机匹配](../../signalloft/app_icons.py)在系统应用、用户应用、输入法目录和可选的[外置应用目录](../../docs/configuration.md#本机专属设置)内查找应用包，含一层子目录。按包名、Bundle ID、显示名和可执行文件名匹配。同名冲突时保留内置显示。仅对命中的应用包调用[系统脚本](../../signalloft/app_icons.jxa)，通过 macOS 自带的 `osascript` 和 [NSWorkspace](https://developer.apple.com/documentation/appkit/nsworkspace/icon%28forfile%3A%29) 批量读取。不运行目标应用，不把本机图标打包分发。
- 服务端的图标数据只缓存在内存中，上限 8 MiB，五分钟后按需重新索引。页面最多保留 128 个匹配结果。不写入用量数据库，不增加运行时依赖。遇到未安装的应用、取图失败或超时，仍可查看内置图标及统计。
- 部分辅助进程（如 `ChatterflyServices`、`EgoUpdater`、`wpscloudsvr`）用已核实的可执行文件名查找父应用的 Bundle ID。直接命中优先，父应用缺失或重名时保留回退图标。`uv`、`uvx`、`gh` 等命令行工具可直接使用内置图标。

## 云服务与共享域名

- [阿里云 OSS](https://help.aliyun.com/zh/oss/user-guide/access-oss-via-bucket-domain-name)、[Cloudflare R2](https://developers.cloudflare.com/r2/api/)、[百度云 BOS](https://cloud.baidu.com/doc/BOS/s/ok24dxv39) 和 [Apple CDN](https://support.apple.com/zh-cn/101555) 同时覆盖汇总域名和完整主机名。更具体的产品仍优先，例如 `tongyi.aliyun.com` 显示千问。
- 在 [V2Fly 4cd51a2](https://github.com/v2fly/domain-list-community/tree/4cd51a28285acfbbc095d6e1d92dd625b9e365f0/data) 的 [qcloud](https://github.com/v2fly/domain-list-community/blob/4cd51a28285acfbbc095d6e1d92dd625b9e365f0/data/qcloud)、[trae](https://github.com/v2fly/domain-list-community/blob/4cd51a28285acfbbc095d6e1d92dd625b9e365f0/data/trae) 等列表核对服务域名。`smtcdns.com` 和 `smtcdns.net` 显示腾讯云，不猜测视频平台。`mchost.guru` 属于 TRAE 的服务域名。
- [CloudFront 默认分发域名](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/LinkFormat.html)仅在匹配常见分发主机格式时显示 AWS 服务提示，`siteBrand` 保持未指定。其他共享托管站点如 `*.pages.dev`、`*.workers.dev` 和 `*.github.io` 保留独立标记。图标不参与流量归属、应用识别或分流。

## 数据与许可

| 资源 | 固定来源 | 本地处理 |
| --- | --- | --- |
| 国家和地区旗帜 | [country-flags · c09927e](https://github.com/hampusborgos/country-flags/tree/c09927e63705529bbf59ca6684cd9b23225dddad) | 采用上游 SVG 的比例，文件名改用大写代码。包含 249 个 ISO 3166-1 代码及用户分配的 XK。上游标注公有领域，并提示旗帜使用可能受其他规定限制。 |
| 地区名称 | [Unicode CLDR](https://cldr.unicode.org/) · [Unicode License v3](licenses/unicode.txt) | [regions.json](../../data/regions.json) 保存通过 Intl.DisplayNames 取得的简体中文、英语及有差异的繁体中文名称。 |
| 操作与导航 | [lucide-static 1.92.0](https://www.npmjs.com/package/lucide-static/v/1.92.0) · [ISC 和 MIT](licenses/lucide.txt) | [lucide.js](../lucide.js) 只保留使用的图形，统一描边与尺寸。 |
| 品牌彩标 | [Dashboard Icons · a3b1928](https://github.com/homarr-labs/dashboard-icons/tree/a3b1928ca23eb004d33577c7473474aeb0d58bef) · [Apache 2.0](licenses/dashboard-icons.txt) | 取自 svg 目录。 |
| AI 等品牌 | [Lobe Icons 1.107.0](https://www.npmjs.com/package/@lobehub/icons-static-svg/v/1.107.0) · [MIT](licenses/lobe-icons.txt) | 优先使用彩色版本，去掉文件名中的 `-color`。 |
| 中文品牌 | [SVGLOGO · 7f74ca1](https://github.com/HeyHuazi/SVGLOGO/tree/7f74ca16c86ada8a41265bd08335998f6f269452) · [项目许可](licenses/svglogo.txt) · [图形版权声明](https://github.com/HeyHuazi/SVGLOGO#版权声明) | 取自 static/library。抖音和 TikTok 分别使用各自标志。 |
| 应用与工具 | [selfh.st/icons · 0932d72](https://github.com/selfhst/icons/tree/0932d7275c8f0b12a8f07fcf699b0fa6a99ab251/svg) · [CC BY 4.0](licenses/selfhst.txt) | 由 selfh.st 收集和维护，文件名与处理方式见下文。 |
| 其他品牌 | [theSVG · 40fd198](https://github.com/glincker/thesvg/tree/40fd198022c74b79b51776d617622d10ee480dfd/public/icons) · [MIT](licenses/thesvg.txt) | 取自各图标目录中的 `default.svg`。 |
| 补充品牌 | [Simple Icons 16.41.0](https://www.npmjs.com/package/simple-icons/v/16.41.0) · [声明与许可](licenses/simple-icons.txt) | 参考品牌元数据设置填充色，过浅时使用深色。 |
| 域名参考 | [V2Fly domain-list-community · fbb87d2](https://github.com/v2fly/domain-list-community/tree/fbb87d2f0aae61a10d7c06287e97bf3ef120f701) · [MIT](licenses/v2fly.txt) | 仅选取可明确归属的域名，按 DNS 标签从最具体的主机名逐层匹配。图标表与分流表独立维护。 |

SVG 移除文档类型声明和行末空白，缺失 viewBox 时按图形尺寸补齐。优先选用和背景对比清楚的版本，对 Bolt 和 DAZN 调整了填充色，部分浅色图标由 CSS 衬以深色底。没有明确再分发许可的站点图标不随项目提供，面板使用本地品牌键生成首字标记，不请求第三方图标服务。上述许可对应各自项目，品牌图形和商标仍由各自权利人持有。图标仅用于标识对应服务。

## 更新与验证

- 从 [SVGLOGO 的 url](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/data/svgs.json) 和 [Lobe Icons 的 desc](https://github.com/lobehub/lobe-icons/blob/c71762f85b4eb965f369de91a1063cd5cebbd623/src/toc.json) 核对官网。多个产品共用主机或仅路径不同的记录需要单独复核，避免将项目托管站归给某个项目。
- 从 V2Fly 的产品文件中挑选专用域名。不要自动展开整个集团的 `include:`，也不要将地区、直连、关键词或正则规则转换成品牌。例如 `douyinliving.com` 归抖音，`zijieapi.com` 只显示字节跳动，`*.s3.bitiful.net` 只显示存储服务商。活跃连接可区分完整主机名，用量汇总按可注册域名识别，应用独立匹配进程。
- 增加品牌时，将有明确许可的 SVG 放入 `brands/`，同步更新[品牌目录](../brand-catalog.js)和下方索引。每条记录依次为文件名、空格分隔的主机名、可选的应用别名（用 `|` 分隔）和可选的显示方式（默认使用同名 SVG，填 `initial` 使用首字标记）。只填已核实的别名或应用包标识。避免根据共享托管后缀、任意进程子串或含混简称推断具体品牌。
- 应用先查完整名称，再处理 `.exe`、`.app` 和已知辅助进程。未收录的有效站点或应用优先显示稳定配色的首字标记。空项、IP、本地主机等保留通用图标。诊断、IP 报告、监控各自映射服务 ID，以免混淆同名服务。
- 增加地区时，同步检查 [地区数据](../../data/regions.json)、[前端支持代码](../regions.js) 和 `flags/`。常用城市、机场和协议标签的判定集中在 [regions.py](../../signalloft/regions.py)。不根据名称推断实测 IP 地理位置。
- [地区测试](../../tests/test_regions.py) 检查旗帜、标签冲突和所有 SVG 的静态内容。[图标测试](../../tests/icons.test.mjs) 检查文件、域名边界、应用别名、服务映射及回退行为。
- [本机取图测试](../../tests/test_app_icons.py) 使用临时应用包，检查重名、目录边界、缓存、超时和非 macOS 回退。[接口测试](../../tests/test_api.py) 和 [统计测试](../../tests/test_usage.py) 检查本地认证、分页、清除期间的结果失效和统计一致性。

## 品牌文件索引

以下是 `brands/` 下的本地文件名，省略扩展名。括号内为有差异的上游名称。链接指向上游文件或网站图标来源，仅用于核对。

### 独立来源与本地标记

- [`uv`](https://github.com/astral-sh/uv/blob/0.9.18/docs/assets/logo-letter.svg) 来自 Astral uv 0.9.18，附 [MIT 许可](licenses/uv.txt)。
- [`models-dev`](https://github.com/anomalyco/models.dev/blob/ec593eac14bb46d0c364e95b0178398b7ec53fa8/packages/web/public/favicon.svg) 来自 Models.dev，附 [MIT 许可](licenses/models-dev.txt)。
- [`tsinghua`](https://commons.wikimedia.org/wiki/File:Tsinghua_University_Logo.svg) 采用 Wikimedia Commons 标注为公有领域的清华大学校徽，使用 SVGO 4.0.0 移除未引用的图案并压缩坐标。
- `netease` 为本站绘制的红底 163 数字标记，仅供区分网易服务。网易云音乐仍用独立图标。

### Dashboard Icons

`1panel`、`1password`、`ableton`、`adobe-indesign`、`airtable`、`akamai`、
`aliexpress`、`amazon`、`amazon-web-services`、`amd`、`anaconda`、`android`、
`ansible`、`anydesk`、`anytype`、`apache`、`apple`、`apple-maps`、
`apple-music`、`apple-podcasts`、`apple-tv-plus`、`asana`、`atlassian`、`audacity`、
`authentik`、`backblaze`、`baidu`、`behance`、`bitbucket`、`bitwarden`、
`blender`、`blogger`、`bluesky`、`bootstrap`、`box`、`brave`、
`caddy`、`chromium`、`cisco`、`claude-ai`、`clickhouse`、`clickup`、
`cloudflare`、`codeberg`、`confluence`、`crunchyroll`、`dart`、`databricks`、
`datadog`、`datagrip`、`deepseek`、`deezer`、`dell`、`deno`、
`discord`、`disney-plus`、`docker`、`dotnet`、`drawio`（`draw-io`）、`dropbox`、
`duckduckgo`、`duolingo`、`ebay`、`elastic`、`element`、`emby`、
`epic-games`、`evernote`、`excalidraw`、`facebook`、`facebook-messenger`、`fastapi`、
`fastmail`、`fedora`、`figma`、`firebase`、`firefox`、`flathub`、
`fontawesome`、`framer`、`garmin`、`gimp`、`git`、`gitbook`、
`gitea`、`github`、`gitlab`、`gmail`、`go`、`godaddy`、
`goodreads`、`google`、`google-analytics`、`google-calendar`、`google-chat`、`google-chrome`、
`google-classroom`、`google-cloud`、`google-colab`、`google-contacts`、`google-docs`、`google-drive`、
`google-earth`、`google-fonts`、`google-forms`、`google-gemini`、`google-jules`、`google-keep`、
`google-lens`、`google-maps`、`google-meet`、`google-messages`、`google-news`、`google-one`、
`google-photos`、`google-play`、`google-play-games`、`google-scholar`、`google-sheets`、`google-slides`、
`google-tag-manager`、`google-tasks`、`google-translate`、`google-tv`、`google-voice`、`grafana`、
`hbo`、`hetzner`、`higgsfield`、`homeassistant`（`home-assistant`）、`homebrew`、`hp`、
`hulu`、`icloud`、`instagram`、`jellyfin`、`jenkins`、`jetbrains-toolbox`、
`jira`、`joplin`、`keepassxc`、`kick`、`kickstarter`、`kodi`、
`kotlin`、`kubernetes`、`lark`、`lastpass`、`leetcode`、`lenovo`、
`libreoffice`、`lichess`、`linear`、`linkedin`、`linode`、`linuxdo`、
`logitech`、`logseq`、`mailchimp`、`mariadb`、`mastodon`、`matrix`、
`mattermost`、`max`、`microsoft`、`microsoft-365`、`microsoft-azure`、`microsoft-bing`、
`microsoft-copilot`、`microsoft-defender`、`microsoft-edge`、`microsoft-excel`、`microsoft-exchange`、`microsoft-onedrive`、
`microsoft-onenote`、`microsoft-outlook`、`microsoft-powerpoint`、`microsoft-sharepoint`、`microsoft-teams`、`microsoft-to-do`、
`microsoft-windows`、`microsoft-word`、`minecraft`、`miro`、`misskey`、`mongodb`、
`mubi`、`mullvad-browser`、`mullvad-vpn`、`mysql`、`namecheap`、`neovim`、
`netflix`、`netlify`、`nextcloud`、`nginx`、`ngrok`（`ngrok-dark`）、`nodejs`、
`nordvpn`、`notion`、`npm`、`obsidian`、`onlyoffice`、`opensearch`、
`openstreetmap`、`opensuse`、`openvpn`、`openwrt`、`opera`、`oracle`、
`ovh`、`owncloud`、`paramount-plus`、`patreon`、`paypal`、`peacock`、
`php`、`pingdom`、`pinterest`、`playstation`、`plex`、`podman`、
`postgresql`、`posthog`、`postman`、`prime-video`、`proton`、`proton-docs`、
`proton-lumo`、`proton-mail`、`proton-meet`、`proton-pass`、`proton-vpn`、`proton-wallet`、
`proxmox`、`python`、`qbittorrent`、`qq`、`qwen`、`reddit`、
`redis`、`rocket-chat`、`ruby`、`rust`、`rustdesk`、`safari`、
`sentry`、`shopify`、`signal`、`sing-box`、`siyuan`、`skype`、
`slack`、`snapchat`、`soundcloud`、`spotify`、`sqlite`、`squarespace`、
`statuspage`、`steam`、`strava`、`stripe`、`supabase`、`surfshark`、
`syncthing`、`synology`、`tailscale`、`teamspeak`、`telegram`、`terminal`、`terraform`、
`threads`、`thunderbird`、`tidal`、`tiktok`、`todoist`、`traefik`、
`transmission`、`tumblr`、`tuta`、`twilio`、`twitch`、`typescript`、
`ubiquiti`、`udemy`、`unity`、`unraid`、`uptimerobot`、`upwork`、
`viber`、`vim`、`visual-studio-code`、`vite`、`vivaldi`、`vultr`、
`webex`、`webflow`、`wechat`、`weibo`、`whatsapp`、`wikidata`、
`wikimedia`、`wikipedia`、`wireguard`、`wordpress`、`x`、`xbox`、
`yahoo`、`ycombinator`、`youtube`、`youtube-music`、`yt-dlp`、`zabbix`、
`zerotier`、`zoom`

### Lobe Icons

`adobe`（`adobe-color`）、`adobefirefly`（`adobefirefly-color`）、`agentvoice`（`agentvoice-color`）、`agnesai`、`agui`、`ai2`（`ai2-color`）、
`ai21`、`ai302`（`ai302-color`）、`ai360`（`ai360-color`）、`aihubmix`（`aihubmix-color`）、`aimlapi`、`aionlabs`（`aionlabs-color`）、
`aistudio`、`akashchat`（`akashchat-color`）、`alephalpha`、`alibaba`（`alibaba-color`）、`alibabacloud`（`alibabacloud-color`）、`amp`（`amp-color`）、
`anspire`（`anspire-color`）、`antgroup`（`antgroup-color`）、`anthropic`、`antigravity`（`antigravity-color`）、`anyscale`（`anyscale-color`）、`apertis`（`apertis-color`）、
`appwrite`（`appwrite-color`）、`arcee`（`arcee-color`）、`askverdict`（`askverdict-color`）、`assemblyai`（`assemblyai-color`）、`atlascloud`、`azureai`（`azureai-color`）、
`baai`、`baichuan`（`baichuan-color`）、`baiducloud`（`baiducloud-color`）、`bailian`（`bailian-color`）、`baseten`、`bfl`、
`bilibili`（`bilibili-color`）、`bocha`（`bocha-color`）、`briaai`（`briaai-color`）、`burncloud`（`burncloud-color`）、`bytedance`（`bytedance-color`）、`capcut`、
`celestoai`（`celestoai-color`）、`centml`（`centml-color`）、`cerebras`（`cerebras-color`）、`chatglm`（`chatglm-color`）、`cheaperinference`、`cherrystudio`（`cherrystudio-color`）、
`chutes`、`civitai`（`civitai-color`）、`claudecode`（`claudecode-color`）、`cline`、`clipdrop`、`codebuddy`（`codebuddy-color`）、
`codeflicker`（`codeflicker-color`）、`codegeex`（`codegeex-color`）、`codex`（`codex-color`）、`cohere`（`cohere-color`）、`cometapi`（`cometapi-color`）、`comfyui`、
`commandcode`、`copilotkit`（`copilotkit-color`）、`coqui`（`coqui-color`）、`coze`、`crewai`（`crewai-color`）、`crusoe`（`crusoe-color`）、
`cursor`、`cybercut`、`decart`（`decart-color`）、`deepai`、`deepcogito`（`deepcogito-color`）、`deepinfra`（`deepinfra-color`）、
`deepl`（`deepl-color`）、`deepmind`（`deepmind-color`）、`devin`（`devin-color`）、`dify`（`dify-color`）、`digitalocean`、`doc2x`（`doc2x-color`）、
`docsearch`（`docsearch-color`）、`dothoosh`（`dothoosh-color`）、`dotsstudio`、`doubao`（`doubao-color`）、`elevenlabs`、`elevenx`、
`empiriolabs`（`empiriolabs-color`）、`essentialai`（`essentialai-color`）、`exa`（`exa-color`）、`fal`（`fal-color`）、`fastgpt`（`fastgpt-color`）、`featherless`、
`firecrawl`（`firecrawl-color`）、`fireworks`（`fireworks-color`）、`fish-audio`（`fishaudio`）、`flexai`、`flora`、`flowith`、
`friendli`、`geminicli`（`geminicli-color`）、`giteeai`、`glama`、`glif`、`gmicloud`、
`goose`、`gradio`（`gradio-color`）、`greenpt`（`greenpt-color`）、`greptile`（`greptile-color`）、`grok`、`groq`、
`hailuo`（`hailuo-color`）、`haiper`、`happyhorse`、`hedra`、`hermesagent`、`higress`（`higress-color`）、
`huaweicloud`（`huaweicloud-color`）、`huggingface`（`huggingface-color`）、`hunyuan`（`hunyuan-color`）、`hyperbolic`（`hyperbolic-color`）、`ibm`、`ideogram`、
`iflytekcloud`（`iflytekcloud-color`）、`inception`、`inceptron`（`inceptron-color`）、`inference`、`infermatic`（`infermatic-color`）、`infinigence`（`infinigence-color`）、
`inflection`、`internlm`（`internlm-color`）、`ionet`、`jimeng`（`jimeng-color`）、`jina`、`junie`（`junie-color`）、
`kagi`、`kilocode`、`kimi`（`kimi-color`）、`kiro`（`kiro-color`）、`kling`（`kling-color`）、`kluster`（`kluster-color`）、
`kolors`、`krea`、`kwaipilot`（`kwaipilot-color`）、`lambda`、`langchain`（`langchain-color`）、`langfuse`（`langfuse-color`）、
`leptonai`（`leptonai-color`）、`lg`（`lg-color`）、`lightricks`、`ling`（`ling-color`）、`liquid`、`livekit`（`livekit-color`）、
`llamaindex`（`llamaindex-color`）、`llmapi`（`llmapi-color`）、`llmgateway`、`lmstudio`、`lobebase`（`lobebase-color`）、`lobehub`（`lobehub-color`）、
`lobot`、`longcat`（`longcat-color`）、`lovable`（`lovable-color`）、`lovart`、`luma`（`luma-color`）、`magic`、
`magpie`、`make`（`make-color`）、`manus`、`mastra`、`mcp`、`mcpso`（`mcpso-color`）、
`menlo`（`menlo-color`）、`meshy`（`meshy-color`）、`meta`（`meta-color`）、`metaai`（`metaai-color`）、`midjourney`、`minimax`（`minimax-color`）、
`mistral`（`mistral-color`）、`modelscope`（`modelscope-color`）、`monica`（`monica-color`）、`moonshot`、`morph`（`morph-color`）、`moxt`（`moxt-color`）、
`muse`（`muse-color`）、`myshell`（`myshell-color`）、`n8n`（`n8n-color`）、`nebius`、`newapi`（`newapi-color`）、`nextbit`（`nextbit-color`）、
`notebooklm`、`nousresearch`、`nova`（`nova-color`）、`novelai`、`novita`（`novita-color`）、`nplcloud`（`nplcloud-color`）、
`nvidia`（`nvidia-color`）、`ollama`、`omlx`、`openai`、`openclaw`（`openclaw-color`）、`opencode`、
`openhands`（`openhands-color`）、`openrouter`、`openwebui`、`parasail`、`perceptron`、`perplexity`（`perplexity-color`）、
`phala`（`phala-color`）、`phidata`（`phidata-color`）、`phind`、`pi`、`pika`、`pixverse`（`pixverse-color`）、
`poe`、`pollinations`、`poolside`（`poolside-color`）、`ppio`（`ppio-color`）、`prunaai`（`prunaai-color`）、`pydanticai`（`pydanticai-color`）、
`qiniu`（`qiniu-color`）、`qoder`（`qoder-color`）、`railway`、`recraft`、`reflection`（`reflection-color`）、`reka`、
`relace`、`replicate`、`replit`（`replit-color`）、`reve`、`roocode`、`rsshub`（`rsshub-color`）、
`runway`、`sakana`（`sakana-color`）、`sambanova`（`sambanova-color`）、`search1api`（`search1api-color`）、`searchapi`、`searxng`（`searxng-color`）、
`sensenova`（`sensenova-color`）、`siliconcloud`（`siliconcloud-color`）、`sillytavern`（`sillytavern-color`）、`skywork`（`skywork-color`）、`smithery`（`smithery-color`）、`snowflake`（`snowflake-color`）、
`sophnet`（`sophnet-color`）、`sora`（`sora-color`）、`spark`（`spark-color`）、`speedai`（`speedai-color`）、`stability`、`stepfun`（`stepfun-color`）、
`straico`（`straico-color`）、`streamlake`（`streamlake-color`）、`sub2api`（`sub2api-color`）、`submodel`（`submodel-color`）、`suno`、`sync`、
`tabbit`（`tabbit-color`）、`targon`（`targon-color`）、`tavily`（`tavily-color`）、`tencent`（`tencent-color`）、`tencentcloud`（`tencentcloud-color`）、`tiangong`（`tiangong-color`）、
`tii`（`tii-color`）、`together`（`together-color`）、`topazlabs`、`trae`（`trae-color`）、`tripo`（`tripo-color`）、`turix`、
`typesafeai`、`udio`、`unsloth`（`unsloth-color`）、`unstructured`（`unstructured-color`）、`upstage`（`upstage-color`）、`v0`、
`vectorizerai`、`venice`（`venice-color`）、`vercel`、`vidu`（`vidu-color`）、`viggle`、`vllm`（`vllm-color`）、
`volcengine`（`volcengine-color`）、`voyage`（`voyage-color`）、`wafer`、`wandb`（`wandb-color`）、`wavespeed`、`wenxin`（`wenxin-color`）、
`windsurf`、`workbuddy`（`workbuddy-color`）、`worldrouter`、`xai`、`xiaomimimo`、`yandex`、
`youmind`、`yuanbao`（`yuanbao-color`）、`zai`、`zapier`（`zapier-color`）、`zeabur`（`zeabur-color`）、`zencoder`（`zencoder-color`）、
`zenmux`、`zeroone`（`zeroone-color`）、`zhipu`（`zhipu-color`）

### Simple Icons

`adguard`、`adidas`、`airbnb`、`alacritty`、`alfred`、`alipay`、`androidstudio`、
`apifox`、`applepay`、`appstore`、`arc`、`archlinux`、`arxiv`、
`audible`、`bandcamp`、`binance`、`bitdefender`、`bookingdotcom`、`bun`、
`bunnydotnet`、`calendly`、`chessdotcom`、`circleci`、`clion`、`cloudinary`、
`cnn`、`codeforces`、`codesandbox`、`coinbase`、`coinmarketcap`、`coursera`、
`csdn`、`curl`、`curseforge`、`dailymotion`、`dashlane`、`dazn`、`dbeaver`、
`debian`、`devdotto`、`deviantart`、`dji`、`doordash`、`douban`、
`dribbble`、`ea`、`etsy`、`expedia`、`f5`、`fandom`、
`fastlane`、`fastly`、`fdroid`、`fishshell`、`fitbit`、`fiverr`、`flickr`、
`flutter`、`folo`、`foursquare`、`freecodecamp`、`freepik`、`gandi`、
`geeksforgeeks`、`ghostty`、`giphy`、`gitee`、`githubcopilot`、`gitkraken`、
`glassdoor`、`gnome`、`gnubash`、`godotengine`、`gogdotcom`、`goland`、`google-ads`（`googleads`）、
`google-pay`（`googlepay`）、`grab`、`gradle`、`grammarly`、`hackerrank`、`hackthebox`、
`hashicorp`、`hashnode`、`huawei`、`hyper`、`ikea`、`imdb`、`imgur`、
`indeed`、`insomnia`、`intel`、`itchdotio`、`iterm2`、`jetbrains`、
`jsdelivr`、`juejin`、`kaggle`、`kakao`、`kakaotalk`、`khanacademy`、
`kitty`、`krita`、`kuaishou`、`lastfm`（`lastdotfm`）、`leagueoflegends`、`letsencrypt`、`letterboxd`、
`line`、`linux`、`lyft`、`macpaw`、`mastercard`、`mdnwebdocs`、
`medium`、`mega`、`meituan`、`mixpanel`、`mozilla`、`mpv`、
`naver`、`neon`、`neteasecloudmusic`、`newrelic`、`nextdoor`、`nextdotjs`、
`niconico`、`nike`、`notepadplusplus`、`nuget`、`nushell`、`obsstudio`、`okx`、
`opencollective`、`openjdk`、`opensea`、`packagist`、`pandora`、`pexels`、
`phpstorm`、`picsart`、`pixabay`、`pixiv`、`planetscale`、`pnpm`、
`pocketcasts`、`podcasts`（`podcastindex`）、`porkbun`、`processon`、`protoncalendar`、`protondrive`、
`pycharm`、`pypi`、`quora`、`rakuten`、`raspberrypi`、`raycast`、
`react`、`redhat`、`render`、`researchgate`、`revolut`、`rider`、
`riotgames`、`roblox`、`rockstargames`、`roku`、`rubyonrails`、`samsung`、
`shazam`、`shopee`、`sketch`、`sketchfab`、`snapcraft`、`sogou`、
`sony`、`sourceforge`、`sourcetree`、`speedtest`、`stackexchange`、`stackoverflow`、
`starz`、`steamdeck`、`sublimetext`、`substack`、`swift`、`tailwindcss`、
`taobao`、`teamviewer`、`termius`、`theguardian`、`themoviedatabase`、`theweatherchannel`、`ticktick`、
`tinder`、`tmux`、`torbrowser`、`tradingview`、`trello`、`tripadvisor`、`uber`、
`ubereats`、`ubisoft`、`ubuntu`、`unrealengine`、`unsplash`、`utorrent`、
`v2ex`、`valorant`、`vimeo`、`visa`、`vk`、`vlc`（`vlcmediaplayer`）、
`vscodium`、`vuedotjs`、`w3schools`、`warp`、`webstorm`、`wegame`、`wezterm`、`wire`、
`wireshark`、`wise`、`wix`、`xcode`、`xiaohongshu`、`yarn`、
`zedindustries`、`zenbrowser`、`zhihu`、`zotero`、`zsh`

### selfh.st/icons

`adobe-acrobat`、`adobe-after-effects`、`adobe-illustrator`、`adobe-lightroom`、`adobe-photoshop`、`adobe-premiere-pro`、
`codepen`、`heroku`、`nintendo`、`nordpass`、`plexamp`、`temu`

### theSVG

`authy`、`blizzard`（`blizzard-entertainment`）、`bolt`、`descript`、`granola`、`intellij-idea`、
`openssh`（`ssh`）、`tabby`

### SVGLOGO

- [`alipan.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/alipan.svg)
- [`baidupan.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/baiducould.svg)
- [`canva.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/Canva.svg)
- [`china-mobile.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/company/chinaMobile.svg)
- [`china-telecom.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/company/chinatelecom.svg)
- [`china-unicom.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/company/chinaunicom.svg)
- [`dingtalk.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/dingDing.svg)
- [`douyin.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/douYin.svg)
- [`douyu.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/douYu.svg)
- [`hupu.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/huPu.svg)
- [`huya.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/huYa.svg)
- [`iconfont.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/iconfont.svg)
- [`ixigua.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/xiGuaShiPing.svg)
- [`jike.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/jike.svg)
- [`jsdesign.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/jsdesign.svg)
- [`lofter.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/lofter.svg)
- [`maimai.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/maiMai.svg)
- [`mastergo.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/masterGo.svg)
- [`modao.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/Modao.svg)
- [`pixso.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/Pixso.svg)
- [`quarkpan.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/quarkpan.svg)
- [`toutiao.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/jinRiTouTiao.svg)
- [`wechat-channels.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/shiPingHao.svg)
- [`wecom.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/qiyeweixin.svg)
- [`xiaomi.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/company/xiaomi.svg)
- [`xiaoyuzhou.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/xiaoYuZhou.svg)
- [`ximalaya.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/xiMaLaYa.svg)
- [`youku.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/tools/youku.svg)
- [`zhishixingqiu.svg`](https://github.com/HeyHuazi/SVGLOGO/blob/7f74ca16c86ada8a41265bd08335998f6f269452/static/library/social/zhiShiXingQiu.svg)
