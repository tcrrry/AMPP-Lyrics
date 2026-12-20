# AM++ Lyrics

基于 [AM++](https://github.com/Zennmn/AM-plus-plus) 的 Apple Music Android 增强版，集成 [Tcrrry 歌词增强](https://github.com/tcrrry/Tcrrry-Lyrics-Plugin)。

当前版本 **v1.15**：AM++ 1.7.5（SDK v2）／Apple Music 7.1.0（1635），Android 12L+（API 32）、arm64。

[下载与发布说明](https://github.com/tcrrry/AMPP-Lyrics/releases/tag/v1.15) · [历史版本](https://github.com/tcrrry/AMPP-Lyrics/releases) · [独立歌词插件](https://github.com/tcrrry/Tcrrry-Lyrics-Plugin/releases/tag/plugin-v1.5.0)

## 下载

| 文件 | 用途 |
| --- | --- |
| [普通 APK](https://github.com/tcrrry/AMPP-Lyrics/releases/download/v1.15/AMPP-Lyrics-AppleMusic-7.1.0-arm64.apk) | 完整增强版，使用 Apple Music 原包名 |
| [共存 APK](https://github.com/tcrrry/AMPP-Lyrics/releases/download/v1.15/AMPP-Lyrics-AppleMusic-7.1.0-arm64-coexist.apk) | 与原包名安装共存，包名 `com.tcrrry.ampplyrics.coexist` |
| [APKS 分包](https://github.com/tcrrry/AMPP-Lyrics/releases/download/v1.15/AMPP-Lyrics-AppleMusic-7.1.0-arm64.apks) | 普通版分包形式，需用支持 APKS 的安装器完整安装 |
| [独立模块](https://github.com/tcrrry/AMPP-Lyrics/releases/download/v1.15/AMPP-Lyrics-module.apk) | 供兼容框架使用，不是音乐主程序 |

普通版与官方版包名相同、签名不同，不能直接覆盖官方版本。从 v1.14 等旧版升级沿用同一 NPatch 公共签名，请按原安装形式升级，不要为安装直接卸载应用以免丢失数据。

## 变化

- 同步上游 **AM++ 1.7.5**（含 **SDK v2**、Apple Music 7.1.0（1635）宿主适配、新版 Miuix 玻璃设置界面、宿主 AutoMix、逐字高亮时机与 `ec+3` 偏移校准），保留共存路由与共存版 vivo 媒体服务发现声明。
- 内置 **Tcrrry 歌词增强 1.5.0**（SDK v2）与 **离线翻译扩展 1.0.1**：包含内置实时人声分离（Sing）、LrcLib 兜底源、歌单插播／队尾增强、后台切歌歌词同步与视图独占修复、歌词菜单热复用液态玻璃去卡顿优化、平板切歌封面清晰度修复。详情见 [独立插件 1.5.0 发布说明](https://github.com/tcrrry/Tcrrry-Lyrics-Plugin/releases/tag/plugin-v1.5.0)。
- 保留 Apple Music 原生设置页中的「AM++」与「Tcrrry 歌词设置」直达入口；从旧版覆盖升级时自动将内置歌词插件升级至 1.5.0 并保留原有设置与缓存（已删除、已停用或已安装更高版本的插件保持用户选择）。

## 验证与边界

构建、模块单元测试、1635 宿主档案与玻璃契约校验通过；最终普通 APK、共存 APK、APKS 分包与独立模块均通过签名、包名身份、内嵌模块、原始 DEX、原生库与共存布局静态校验。

**v1.15 最终包仍需在目标设备上完成完整实机验收。**

项目依照 [GPL-3.0](LICENSE) 分发，第三方来源及许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
