# 运行与本机配置

首次安装见 [README](../README.md#安装与启动)。在项目根目录运行 `./scripts/start` 会检查 Python 环境和依赖，首次启动时创建独立的面板令牌与订阅令牌。若配置丢失但已有聚合文件、数据库或缓存，请先恢复原配置。

已有虚拟环境时可用 `.venv/bin/python -m pip install -r requirements.txt` 更新依赖。希望前台运行且不自动打开浏览器时，使用 `./scripts/start --no-open`。不要让多个进程共用同一数据目录。

## 文件位置

项目内的 [base.yaml](../base.yaml) 和 [rules.yaml](../rules.yaml) 是公共模板。个人订阅和凭据在项目外保存。默认配置文件为 `~/Library/Application Support/signalloft/config.yaml`，下表除日志外均相对于该数据目录。

| 文件或目录 | 内容 |
| --- | --- |
| `config.yaml` | 监听端口、令牌、已有来源、客户端与数据目录设置 |
| `sources.d/` | 通过面板或命令行添加的来源，可能含完整链接和节点凭据 |
| `cache/`、`current.yaml` | 各来源的最后成功快照与最近发布的聚合配置 |
| `state.json`、`.publishing`、`.writer` | 节点选择、刷新与接入状态、中断恢复信息、写入锁 |
| `rulesets/` | 校验成功的规则集镜像 |
| `history.db` 及其附属文件 | 用量、检测历史、提醒状态与联系人资料缓存 |
| `.telegram-private/` | 可选的 Telegram 凭据与收件人 |
| `ip-keys.db` | IP 数据源的个人密钥、验证与限流记录。本机明文 SQLite 数据库，权限 `0600`，随同备份妥善保管 |
| `log-policy.json` | 修改过的日志保留策略 |
| `~/Library/Logs/signalloft.log` | 服务日志，归档存放在同级的 `signalloft.log.archive/` |

要单独运行一个实例，使用 `SIGNALLOFT_CONFIG` 环境变量或 `.venv/bin/python -m signalloft --config "$HOME/.config/signalloft/config.yaml" serve`。使用独立的目录和空闲端口。登录项脚本使用默认配置。已有配置中的 `paths.rules` 和 `paths.base` 可指向项目外的私有模板。迁移项目时检查这些路径。

### 换端口或并行运行

默认面板使用 `127.0.0.1:7910`。如果端口被占用，首次启动时仍会先生成本机配置。停止当前启动的进程，在该配置的 `server` 下**仅修改** `port` 为其他空闲端口，保留两个自动生成的令牌。再次运行 `./scripts/start`，按新地址打开面板。请保留回环地址，不要暴露到公网。端口变化后需在客户端更新订阅地址。

若要隔离不同实例，可用下面的命令指定配置位置。不同实例应使用不同的端口和数据目录。登录自启脚本只管理默认实例。

```sh
SIGNALLOFT_CONFIG="$HOME/.config/signalloft-demo/config.yaml" ./scripts/start --no-open
```

## 本机专属设置

大多数安装可跳过本节。默认启动时，SignalLoft 在项目根目录读取可选的 `.local/settings.yaml`。指定其他配置文件时，改为读取该文件所在目录下的 `.local/settings.yaml`。两处设置互不合并。更改后重启服务，如有分流域名变更，随后在面板刷新来源，再在 Verge 更新订阅。

```yaml
# 以下仅演示格式，可删除不需要的字段
proxy_domains:
  - feed.example.invalid
proxy_ports: [18080, 18081]
```

- `proxy_domains` 仅填写需要代理访问的确切域名。生成聚合时，默认模板中的 `{{SIGNALLOFT_PROXY_DOMAINS}}` 会展开为指向「自动选择」的 DOMAIN 规则。未配置时省略该段。域名会出现在生成的私有订阅中，请勿填写完整 URL、参数或令牌。
- `proxy_ports` 只用于「代理出口」显示额外的本机 TCP 监听状态。默认不探查独立端口。端口为 1 到 65535 的整数，不能重复。
- 如需固定外置卷，在同一文件增加 `external_volume` 映射。填写 `mount`（绝对挂载路径）和 `uuid`（卷 UUID）。可选的 `runtime` 是卷内的相对目录，默认 `signalloft/runtime`。不需要外置卷时省略整段。

指定外置卷后，自动安装使用卷内的 `Applications`，指定节点检测在该卷的临时目录运行。写入前会核对挂载点、UUID、可写性和空间，核对失败时停止对应操作。未指定时，安装使用 `~/Applications`，节点检测使用系统临时目录。查看本机应用图标时，也会尝试在已核验的外置应用目录中匹配。

新安装的登录项标识为 `local.signalloft`。如果原部署使用自定义的 `local.<名称>.signalloft`，在运行安装或卸载脚本前，将旧标识单独写入项目下的 `.local/launchagent-label`，以便继续管理同一登录项。

## 公开文件与私有资料

- 公开的使用说明放在 `docs/`，示例域名使用 `.invalid`，地址使用文档保留网段。更新截图时，用隔离页面和合成响应替换所有运行数据，核对画面和文件元数据后再按文件名放行。
- 验收记录、调试输出、私有配置、迁移脚本和原始截图放在项目的 `.local/`。不要在公共模板、代码注释、测试、提交信息或问题报告中粘贴真实数据。
- [忽略规则](../.gitignore)只对未跟踪文件生效。发布前检查待提交文件、历史提交和旧分支。不要将整个工作目录压缩后上传。若凭据曾提交，先撤销或轮换，再处理历史副本。

## Clash Verge 接入

首次设置会尝试将聚合地址定向交给本机已验证的 Verge。若系统未唤起客户端，先检查 Verge 是否已有该订阅。也可在「订阅与规则」点击「复制订阅地址」，在 Verge 手动添加远程订阅。地址形如

```text
http://127.0.0.1:7910/sub/<server.sub_token>/clash.yaml
```

`server.sub_token` 在 `config.yaml`。建议将 Verge 自动更新设为 **60 分钟**。Clash Verge 2.6.0 把[订阅响应头的小时数换算成分钟](https://github.com/clash-verge-rev/clash-verge-rev/blob/v2.6.0/crates/clash-verge-subscription/src/lib.rs#L49-L52)，因此服务返回 `profile-update-interval: 1`。已导入的订阅会[优先沿用保存的间隔](https://github.com/clash-verge-rev/clash-verge-rev/blob/v2.6.0/src-tauri/src/config/prfitem.rs#L207)，旧值 3600 分钟需在「本机聚合」的编辑页改为 60 分钟并保存。

接入后在「查看接入状态」核对是否已保存、是否选中、当前版本和运行节点是否匹配。只看到「已拉取」时仍需确认 Verge 选择了这条订阅。地址含私密令牌，请勿发给别人或上传在线转换工具。

### 控制器与日常代理

默认端口不变。若 Verge 使用其他混合端口，先在 Verge 核对监听值，再在 SignalLoft 的 `config.yaml` 现有 `clash` 段中添加或修改对应字段，保存后重启 SignalLoft。以下示例只调整日常代理端口。

```yaml
clash:
  mixed_port: 8123
```

- `clash.mixed_port` 默认为 7897，仅连接 `127.0.0.1`。网站诊断、分流核验、Web 出口、IP 情报查询和用量端口匹配共用此项。端口必须是 1 到 65535 的整数。填错时这些功能会暂停，不会改走默认端口或直连。此设置不会修改 Verge 或指定节点检测的临时内核。
- 顶层 `fetch_proxy` 独立控制订阅下载等请求，默认为 `http://127.0.0.1:7897`。若希望下载也使用示例端口，另将它改为 `http://127.0.0.1:8123`。
- `clash.api` 是控制器地址，默认为 `http://127.0.0.1:9097`。使用 Unix socket 时仍会[优先连接该 socket](dashboard.md#google-检测)。HTTP 仅允许回环 IP 或 `localhost`，省略端口时仍用 9097。远程控制器请改用 HTTPS，默认端口为 443。HTTPS 校验证书和主机名，失败时不降级。地址只填写协议、主机和端口，不要附加登录信息、路径、查询参数或片段。控制器密钥单独填在 `clash.secret`。
- 使用私有分组模板时，`clash.ai_group` 和 `clash.google_group` 可分别填写模板中的完整组名，供面板和 Google 专项识别。这两个字段不会重命名模板中的代理组。默认模板无需填写，旧配置中的 `🤖 AI / Google` 会按已生成的分组识别。

## 保留与移除来源

订阅发布前后会检查 `sources.d/` 和已加载的内联来源。文件损坏或丢失时，先恢复原文件，保持 ID 不变。服务会在下一次调度检查时重试。修改内联配置后需重启服务。更多行为见[兼容策略](core-compatibility.md)。

日常删除请用「订阅与规则 → 更多操作 → 删除订阅」。确认后从主配置或独立文件移除该来源，并清除对应选择与缓存，停止后续刷新与提醒。其他来源用本机缓存重建，校验通过才发布。历史用量和聚合地址保留。删除后若无可用节点，先添加另一条来源。

仅在手动维护旧版时，备份后移走对应文件或删除内联条目，并在 `config.yaml` 顶层添加 `removed_source_ids: [old_source_id]`，填写需要移除的 ID。重启后确认剩余来源已成功发布，再去掉该授权项。保留至少一个可用来源。授权只允许清单中缺少该 ID，仍然存在的来源照常加载，旧缓存、选择和统计不会被清空。

## 刷新节奏

远程来源省略 `fetch_order` 时默认使用 `[direct, proxy]`。仅网络连接或传输失败会触发第二次尝试。旧配置的显式顺序会保留。面板中可分别设为自动、仅直连、仅代理或指定节点，无需重启。直连会向订阅网站暴露本机出口 IP。

指定节点请在面板选择。系统以来源和连接参数生成 `fetch_node` 标识，节点改名不影响绑定。默认仅用该节点 `[node]`，显式开启回退后为 `[node, proxy]`。更换订阅密钥、移除节点或更改连接参数后需要重新选择。

| 动作 | 频率 | 说明 |
|---|---|---|
| 服务刷新 | 远程来源默认每 6 小时、到期或手动刷新 | 按来源的 fetch_order 刷新节点和用量快照 |
| 本机模板变更 | 服务每 30 秒检查 | base.yaml 或 rules.yaml 修改后重建，未到刷新时间时复用缓存 |
| Clash 刷新 | 每 60 分钟、手动 | 从本机服务取快照并重载 profile |

面板刷新更新聚合快照，Clash Verge 按订阅间隔获取新版本。若想立即加载，在 Verge 里手动更新「本机聚合」。

- 手动来源只使用本机节点，不会向远端定时请求。大型 Clash YAML 只读取节点列表。
- 上游失败或锁定节点全部失配时保留该来源最近一次成功快照。其他可用来源仍可正常更新。
- 新配置先用 `verge-mihomo -t` 校验，失败不发布。

## 自动识别动态域名

已有和新添加的远程订阅都会自动识别，无需设置，也不会多下载一次。刷新和「调整节点」先匹配完整连接，再用同一来源上次成功发布的快照判断是否发生批量换址。

- 同一完整域名后缀下，至少 3 个节点同时更换最左侧的长随机前缀，且超过上次该组候选节点的一半，才考虑沿用选择。短编号、IP、公共后缀和共享平台后缀不参与。
- 每个节点的原名和地址都要能唯一对应。除前缀外，协议、端口、认证信息、SNI、传输参数等必须一致。重名或参数变化导致无法确认时，保留上次快照，请在「调整节点」中核对。
- 只选部分节点时，本机缓存会为其余候选保留带密钥的摘要，仅用于判断批量变化。旧缓存缺少足够依据时仍需确认。指定拉取节点始终绑定完整连接，地址变化后需重新指定。

旧配置的 `rotating_server_suffix` 仍可将识别范围限制在指定后缀。移除该字段即可使用默认自动识别。

## 添加新订阅

推荐用面板预览并勾选。重复使用同一链接时，请在原来源点击「调整节点」。远程新来源默认跟随新增节点。取消勾选后默认只同步当前选择，可重新开启「自动纳入后续新增节点」。手动来源首次只保存确认选中的条目。

命令行导入按预览结果全选。下面示例从本机 Verge 读取一个已保存的 HTTPS 来源，先预览再添加。

```sh
./scripts/add-source --id example --label 示例 --from-clash-verge "示例订阅" --dry-run
./scripts/add-source --id example --label 示例 --from-clash-verge "示例订阅"
```

脚本优先读取 `--config` 指定的配置，其次读取 `SIGNALLOFT_CONFIG`，未指定时使用默认配置。Verge 订阅列表取自该配置的 `clash.data_dir` 下的 `profiles.yaml`。名称相同的远程订阅不会自动选择。请在本机核对该文件中的 `uid`，改用 `--from-clash-verge-uid` 预览，确认后去掉 `--dry-run`。

```sh
./scripts/add-source --id example --label 示例 --from-clash-verge-uid "exampleUid" --dry-run
```

也支持 `--url`，真实令牌容易进入命令行历史，优先用面板。脚本默认先直连，网络失败后走本机代理，可指定 `--fetch-order proxy` 或 `--fetch-order direct`。`--force` 仅用于明确替换 `sources.d/<id>.yaml`，会按新来源重置选择。已有服务通过本机接口发布，离线时使用同一写锁。地区识别可在来源文件设置 `region_overrides`，独立分组可在 `rules.yaml` 使用 `include: source:<id>`。

## 停用与回滚

先在 Verge 切回原配置，再停止前台服务或运行 `./scripts/uninstall_launchagent.sh`。可在 Verge 删除「本机聚合」条目。需要恢复数据时先停服务，整套恢复同一恢复点的配置、来源、状态、缓存、聚合文件和历史库，保留私有权限。切勿把带真实凭据的文件提交到 Git。
