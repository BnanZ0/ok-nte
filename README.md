<div align="center">
  <img src="icons/icon.png" alt="icon" width="160"><br>
  <h1>ok-nte</h1>
  <p>一款基于图像识别的《异环》自动化工具，支持后台运行，基于 <a href="https://github.com/ok-oldking/ok-script">ok-script</a> 框架开发。</p>

[English](README_en.md) | 简体中文

  <p>
    <img src="https://img.shields.io/badge/platform-Windows-blue" alt="平台">
    <img src="https://img.shields.io/badge/python-3.12-skyblue" alt="Python版本">
    <a href="https://github.com/BnanZ0/ok-nte/releases"><img src="https://img.shields.io/github/downloads/BnanZ0/ok-nte/total" alt="总下载量"></a>
    <a href="https://github.com/BnanZ0/ok-nte/releases"><img src="https://img.shields.io/github/v/release/BnanZ0/ok-nte" alt="最新版本"></a>
    <a href="https://discord.gg/vVyCatEBgA"><img alt="Discord" src="https://img.shields.io/discord/296598043787132928?color=5865f2&label=%20Discord"></a>
  </p>

  <p>
    <a href="https://github.com/zzstar101/awesome-nte"><img src="https://raw.githubusercontent.com/zzstar101/awesome-nte/main/assets/badge-listed.svg" alt="已收录至 Awesome NTE"></a>
  </p>

  <p>
    <a href="docs/zh-CN/getting-started/installation.md">📥 下载最新版</a> ·
    <a href="docs/zh-CN/index.md">📖 使用文档</a> ·
    <a href="docs/zh-CN/guides/quick-start.md">🚀 快速上手</a> ·
    <a href="docs/zh-CN/guides/troubleshooting.md">🛠️ 常见问题与反馈</a>
  </p>

  <p>
    <a href="https://github.com/BnanZ0/ok-nte">点亮小星星⭐</a> &nbsp;|&nbsp; <a href="./SPONSOR.md">赞助开发者☕</a>
  </p>
</div>

<p align="center">
  <img width="950" alt="ok-nte-gif-cn" src="./assets/gif/ok-nte-gif-cn.gif" />
</p>

## ok-nte 是什么

ok-nte 是一款面向《异环》的 Windows 自动化工具，通过截图识别、OCR、系统音频反馈和普通键鼠输入与游戏交互；不读取游戏内存，也不修改游戏文件。

## ✨ 主要功能

- **自动任务**：日常、周常、钓鱼、音游、异象和其他副本任务。
- **自动战斗**：视觉识别战斗、角色中心、自定义出招表和特征管理。
- **常驻触发**：声音驱动闪避反击、跳过对话和快速传送。
- **独立辅助**：MIDI 自动弹琴等功能。
- **后台运行**：支持 PC 游戏在后台运行时进行自动化操作。

完整功能列表见[功能概览](docs/zh-CN/features/overview.md)。

## ⚠️ 免责声明

> [!CAUTION]
> **本软件为开源、免费的外部工具，仅供学习和交流使用，旨在通过模拟操作简化《异环》的游戏玩法。**
>
> - **工作原理**：程序仅通过识别现有用户界面与游戏进行交互，不修改任何游戏文件或代码。
> - **使用目的**：旨在为用户提供便利，无意破坏游戏平衡或提供任何不公平优势。
> - **法律责任**：使用本软件产生的所有问题及后果，均与本项目及开发者团队无关。开发者团队拥有对本项目的最终解释权。
> - **商业行为**：若您遇到商家使用本软件进行代练并收费，此行为可能涉及设备与时间成本，与本软件本身无关。

> [!WARNING]
> **请注意：根据[《异环》公平游戏宣言](https://yh.wanmei.com/news/gamebroad/20260202/260701.html)：**
>
> 严禁使用任何第三方工具破坏游戏公平性。我们将严厉打击使用外挂、加速器、作弊软件、宏脚本等非法工具的行为，这些行为包括但不限于自动挂机、技能加速、无敌模式、瞬移、修改游戏数据等操作。一经查实，我们将视违规严重程度及违规次数，采取包括但不限于扣除违规收益、冻结游戏账号、永久封禁游戏账号等措施。
>
> **您应充分了解并自愿承担使用本工具可能带来的所有风险。**

## 🚀 下载与安装

国内用户推荐选择以 `-http-update.exe` 结尾的 China HTTP 安装包。可在应用内选择 GitHub 或 Mirror酱 更新，仅通过 Mirror酱 下载时需要 CDK。Global HTTP 安装包通过 GitHub 更新，普通安装包通过 Git 更新。

- **[GitHub](https://github.com/BnanZ0/ok-nte/releases)**: 官方发布页，全球访问速度快。
- **[Mirror酱](https://mirrorchyan.com/zh/projects?rid=ok-nte-zip&channel=stable)**: 国内镜像，下载可能需要购买其平台的 CD-KEY。
- **[百度网盘](https://pan.baidu.com/s/102Mh1djq2B1T-cIJhct9Gg?pwd=okww)**: 免费下载。
- **[夸克网盘](https://pan.quark.cn/s/24433f3febc1)**: 免费下载。

详细安装步骤和源码运行方式见[安装指南](docs/zh-CN/getting-started/installation.md)。

## 🖥️ 运行环境

- 操作系统：Windows。
- 游戏分辨率：1920x1080 或更高, 仅支持 16:9 比例。
- 游戏语言：简体中文或 English。

## 📚 使用文档

| 你要做什么 | 推荐入口 |
| --- | --- |
| 第一次使用 ok-nte | [安装](docs/zh-CN/getting-started/installation.md) → [使用前配置](docs/zh-CN/getting-started/configuration.md) → [快速上手](docs/zh-CN/guides/quick-start.md) |
| 了解项目功能 | [功能概览](docs/zh-CN/features/overview.md) |
| 更新卡住、识别或启动异常 | [常见问题与反馈](docs/zh-CN/guides/troubleshooting.md) |
| 从源码运行或参与开发 | [开发文档](docs/zh-CN/development/running-from-source.md) |
| 查看全部详细内容 | [中文文档站](https://ok-script.com/ok-nte/docs/) |

## 💬 社区与交流

- **QQ 群**: [一群](https://qm.qq.com/q/iUPCCWlSHC) · [二群](https://qm.qq.com/q/IoMBj66w0K) · [三群](https://qm.qq.com/q/om5Jel4Ll0)
- **QQ 开发者群**: [点击加入](https://qm.qq.com/q/JIjQ4q8L6O)
- **QQ 频道**: [点击加入](https://pd.qq.com/s/djmm6l44y)
- **Discord**: [点击加入](https://discord.gg/vVyCatEBgA)

## 🔗 使用[ok-script](https://github.com/ok-oldking/ok-script)开发的项目

- 鸣潮 [https://github.com/ok-oldking/ok-wuthering-wave](https://github.com/ok-oldking/ok-wuthering-waves)
- 明日方舟:终末地 [https://github.com/AliceJump/ok-end-field](https://github.com/AliceJump/ok-end-field)
- 原神(停止维护, 但是后台过剧情可用) [https://github.com/ok-oldking/ok-genshin-impact](https://github.com/ok-oldking/ok-genshin-impact)
- 少前2 [https://github.com/ok-oldking/ok-gf2](https://github.com/ok-oldking/ok-gf2)
- 星铁 [https://github.com/Shasnow/ok-starrailassistant](https://github.com/Shasnow/ok-starrailassistant)
- 星痕共鸣 [https://github.com/Sanheiii/ok-star-resonance](https://github.com/Sanheiii/ok-star-resonance)
- 二重螺旋 [https://github.com/BnanZ0/ok-duet-night-abyss](https://github.com/BnanZ0/ok-duet-night-abyss)
- 白荆回廊(停止更新) [https://github.com/ok-oldking/ok-baijing](https://github.com/ok-oldking/ok-baijing)

## ❤️ 赞助与致谢

### 贡献者

<a href="https://github.com/BnanZ0/ok-nte/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=BnanZ0/ok-nte" />
</a>

### 赞助商 (Sponsors)

- **EXE 签名**: Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

### 致谢

- [ok-oldking/OnnxOCR](https://github.com/ok-oldking/OnnxOCR)
- [zhiyiYo/PyQt-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets)
- [Toufool/AutoSplit](https://github.com/Toufool/AutoSplit)
- [ImLaoBJie/ZZZSoundTrigger](https://github.com/ImLaoBJie/ZZZSoundTrigger)
