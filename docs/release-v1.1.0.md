## AI 哨灯 1.1 · T88 独立驱动与 OpenRGB

Windows x64 用户下载 `T88-Agent-Light-1.1.0-win64.msi`。升级前先从托盘退出旧版。开始菜单入口仍叫 **T88 Agent Light**。安装包未经代码签名，可用 `SHA256SUMS.txt` 校验下载。

- **有线 T88** 默认继续走独立驱动，保留现有灯效和设置。无需安装 OpenRGB。
- **其他键盘** 在 [OpenRGB](https://openrgb.org/) 确认设备支持 Direct 或逐灯控制，启动本机 SDK 服务器（端口 6742）。在哨灯右上角点「选择键盘」，选中对应设备并试灯。
- OpenRGB 可分别设置各助手的常亮、呼吸、闪烁和脉冲。任务结束、切换键盘或正常退出时尝试恢复原来的逐键颜色和模式。
- 检测和切换不会清空工作队列。OpenRGB 断线后不会自动换到别的键盘。

OpenRGB 通过模拟 SDK 服务器和打包后的面板测试，尚未对具体第三方键盘做实机验证。支持范围和恢复限制详见 [使用说明](https://github.com/Hoshino-tyut/t88-agent-light/blob/v1.1.0/README.md)。
