# 开发与验收

目标环境为 Windows x64、Python 3.13、Node.js 22。Python 的 HID 后端使用 Windows 原生接口。即使模拟模式也请在 Windows 运行。公开目录只包含独立灯控及其测试。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r studio/requirements.txt ruff==0.17.7
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
node --test integrations/dsh/test/sessions.test.js
npm ci --prefix studio
npm run build --prefix studio
git diff --exit-code -- studio/public
.\.venv\Scripts\python.exe tools/check_release.py
```

测试通过临时文件回放日志、通过随机回环端口发起 HTTP 请求、使用模拟输出校验灯控。不会主动连接键盘。发布检查读取 Git 索引，修改文件后请先检查并暂存拟发布文件，再执行检查。请另行人工检查隐私和第三方许可。

## 模块

- `studio/monitor.py` 和 `agent_light/adapters.py` 从日志提取状态。新增客户端时请提供不含真实对话的最小事件样本。
- `studio/tracking.py` 负责会话去重和排序。`studio/lighting.py` 处理试灯、灯光交接和完成提示。设备只由一个线程写入。
- `studio/server.py` 只提供本机 API，`studio/ui` 提供 React 源码，`studio/public` 为随项目分发的静态资源。
- `sentry/t88` 提供有线设备访问及官方日常灯效的只读导入。没有实物验证时，请勿放宽设备匹配范围。

## 发版前检查

1. 在干净目录安装依赖，完成上述检查。先用模拟模式运行 `python tools/demo_sessions.py`，检查三个会话依次交接。
2. 连接有线 T88，确认初次导入或选择日常灯效，执行一轮试灯，复核退出后能恢复。
3. 在同一客户端打开两个对话，令其中一个等待确认。结束另一个，确认等待灯继续亮。分别验证正常结束、中止和超时。
4. 若未完成某客户端的真实测试，在 README 的验证范围中标明。确认仓库和压缩包都不含个人设置、日志、抓包、厂商文件或私有插件配置。
