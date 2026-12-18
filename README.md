![SignalLoft · 观澜，本地网络管理中心](docs/banner.svg)

# SignalLoft · 观澜

在 Mac 上管理日常网络。在同一个面板里看**用了多少流量、各订阅还剩多少、应用走哪个出口**，也能查看出口 IP 的质量、风险线索和服务可用性。

SignalLoft 在本机运行，把多份订阅和单条代理聚合成一份固定地址的订阅。Clash Verge Rev 负责转发流量。增删来源和调整节点后，无需在客户端重新导入。

[安装与启动](#安装与启动) · [导入订阅](docs/subscription-import.md) · [用量与诊断](docs/dashboard.md) · [IP 报告](docs/ip-quality.md) · [配置与隐私](docs/configuration.md) · [许可证](#许可证)

![网络概览，展示本机代理、出口、三个示例订阅的剩余额度与实时流量](docs/screenshots/overview.png)

> 所有截图均来自隔离运行的面板，订阅、节点、地址、用量与连接记录均为虚构示例。

## 安装与启动

需要 **macOS、Python 3.11 或更新版本**。首次安装依赖需要联网。完整的线路、统计和检测功能需要本机 Clash Verge Rev 和你自己的订阅或节点。仓库不提供代理服务或预设账号。

```sh
git clone https://github.com/caigg188/signalloft.git
cd signalloft
./scripts/start
```

也可以下载并解压源码，在根目录运行 `./scripts/start`。脚本会在项目内创建独立 Python 环境，并打开 [本机面板](http://127.0.0.1:7910/)。只启动服务可用 `./scripts/start --no-open`。

1. **确认客户端**　在自动打开的[本机面板](http://127.0.0.1:7910/)检查 Clash Verge Rev。尚未安装时，可以在向导中查看并确认安装官方稳定版。
2. **预览节点**　粘贴公网 HTTPS 订阅地址、Clash YAML 或代理链接，点「验证并预览」。可按地区、协议或名称筛选。
3. **生成订阅**　勾选需要的节点，点「生成并导入 Verge」。如果已有其他配置，在 Verge 里选中「本机聚合」，使用规则模式，保留原配置以便切回。
4. **核对接入**　在「订阅与规则」点「查看接入状态」。如果只显示「已拉取」，继续确认 Verge 是否选中并加载了这份订阅。

默认每 6 小时刷新远程来源，建议 Verge 每 60 分钟拉取一次。要立即生效，先在 SignalLoft 刷新来源，再在 Verge 更新「本机聚合」。[格式、选择策略与常见问题](docs/subscription-import.md) · [升级兼容与回退](docs/core-compatibility.md)

**关闭网页后请保持服务运行。** 需要登录自启时，先用 Ctrl+C 停止前台服务，再运行 `./scripts/install_launchagent.sh`。停用时先在 Verge 切回原配置，再运行 `./scripts/uninstall_launchagent.sh`。[启动参数与数据恢复](docs/configuration.md)

## 订阅与分流

从「订阅与规则」管理来源、查看余量和到期时间。示例中「海风」自动接收新增节点，「星河」仅同步已选节点，「云帆」剩余 8%。

![订阅与规则，展示三份示例订阅、两种节点同步方式、规则集更新和地区分布](docs/screenshots/subscriptions.png)

在 Clash Verge 中可以给 AI 和 Google [分别选线路](docs/routing.md#分组选择)。下图中 AI 固定使用美国 07，Google 自动选择了日本 03。Gemini 和 AI Studio 跟随 Google，YouTube 仍走流媒体。要核对某次请求实际经过的线路，可在「网络诊断」运行分流核验。

![代理出口，展示应用场景、策略组与所选节点的对应关系](docs/screenshots/routing.png)

## 使用指南

| 想做什么 | 查看文档 |
| --- | --- |
| 从现有 Verge 配置导入、调整节点或排查接入问题 | [订阅导入](docs/subscription-import.md) |
| 调整自动选择、故障转移、DNS 或 STUN 规则 | [分组与分流](docs/routing.md) |
| 测试节点延迟、查看用量、核对网站线路或管理日志 | [面板与网络诊断](docs/dashboard.md) |
| 比较出口、了解评分依据或配置可选密钥 | [IP 质量与数据源](docs/ip-quality.md) |
| 接收到期、余量和异常通知 | [Telegram 提醒](docs/telegram.md) |
| 查找数据文件、配置独立端口或指定外置卷 | [运行与本机配置](docs/configuration.md) |

## 数据与隐私

首次启动会在 `~/Library/Application Support/signalloft/` 创建属于本机的 `config.yaml`，分别生成面板令牌和订阅令牌。默认没有订阅来源，Telegram 通知关闭。无需复制他人的配置、外置卷或登录项。端口占用、数据备份和自定义设置见[运行指南](docs/configuration.md)。

- 默认面板只在本机回环地址提供服务。**聚合订阅地址含私密令牌**，请勿公开、上传在线转换工具或转发给他人。
- 订阅在本机解析。刷新会访问订阅服务商和规则集上游。手动测速、IP 查询和可选通知会访问对应外部服务，IP 查询会向数据源提供待查地址。
- 基础用量统计默认开启，网站和应用排行默认关闭。可在「设置 → 数据与隐私」暂停采集或清除历史。DNS 和分流规则仅覆盖进入 Mihomo 的流量。

## 项目结构

| 位置 | 内容 |
| --- | --- |
| [signalloft/](signalloft/) · [web/](web/) | Python 服务和本地面板 |
| [base.yaml](base.yaml) · [rules.yaml](rules.yaml) | 公共 DNS、分组与路由模板 |
| [data/](data/) · [web/icons/](web/icons/README.md) | 地区数据、[规则快照及许可](data/ai-mirrors/README.md)、图标与来源说明 |
| [scripts/](scripts/) · [tests/](tests/) | 启动、导入、自启脚本与自动化测试 |
| [docs/](docs/) | 使用指南与示例截图 |

个人配置、开发记录和原始截图放在 Git 忽略的 `.local/` 目录。运行数据默认保存在项目外。提交问题和补丁前，请检查[公开文件与私有资料](docs/configuration.md#公开文件与私有资料)。报告安全问题请参阅[安全说明](SECURITY.md)。

## 许可证

Copyright © 2026 SignalLoft contributors

除另有标注的第三方资源外，SignalLoft 以 [GNU Affero General Public License 第 3 版](LICENSE)（`AGPL-3.0-only`）发布。

你可以自行部署、修改和商用。对外分发受本协议约束的程序时，请保留适用声明并按协议提供对应源码。若修改后通过网络提供交互服务，请在界面中显著提供免费获取该运行版本对应源码的方式，包括构建、安装和运行所需的脚本。请使用示例配置，勿公开实际订阅、令牌和运行数据。

### 第三方资源

内置的[规则快照](data/ai-mirrors/README.md)保留上游 GPL-2.0 许可。[图标和地区数据](web/icons/README.md)保留原有来源、署名和许可。项目不打包 Clash Verge Rev 或 Mihomo。
