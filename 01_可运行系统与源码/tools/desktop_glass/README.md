# desktop_glass 构建源码（受限适配说明）

本目录是桌面玻璃版 EXE 的完整可复现构建源码，底座来自 `desktop-glass` 技能（MIT），
只做了「让 FastAPI 本地服务成为壳内应用」所需的最小改动。

## 文件

| 文件 | 来源 / 作用 |
| --- | --- |
| `build-glass.ps1` | 构建入口（PowerShell 5.1，UTF-8 BOM）：打包壳资源 → 调 `csc.exe` 编译 → 拷贝产物与许可 |
| `src/Window.cs` | 透明窗 / 合成材质 / 命中测试（原文来自 desktop-glass；改动：初始 1460×900、最小 1024×640、透光默认 100、只放行本机服务、外链交系统浏览器、允许本机导出下载、增 `OpenExternal`） |
| `src/Site.cs` | 内存静态源 + CSP（改动：仅拦截壳源请求；`frame-src` 增加 `http://127.0.0.1:8000`） |
| `src/Boot.cs` | 单实例、运行时/许可释放、`--verify` 入口（改动：诊断日志 `glass-error.log`；`DESKTOP_GLASS_HOME` 覆盖；LocalAppData 不可写时兜底 EXE 旁 `.desktop-glass`；启动前调用 `Backend.EnsureRunning()`） |
| `src/Backend.cs` | **新增**：探测 127.0.0.1:8000，离线时用项目便携运行时静默拉起 `tools/service_guard.py`；向上查找项目根，支持 `SCHEDULER_PROJECT_ROOT` |
| `src/Backdrop.cs` / `Optics.cs` | 原文：Windows.UI.Composition HostBackdropBrush 实时合成 + Acrylic / 实底降级 |
| `src/Verify.cs` | 原文的静态页自检（本适配不调用；见下） |
| `src/Web/*` | 壳页面：`shell.html / shell.css / shell.js / glass.css`（改动：iframe 指向本机服务；透光滑杆默认 100） |
| `src/app.manifest` | 原文（PerMonitorV2 DPI 等） |

## 构建

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-glass.ps1 -Offline -OutDir "..\..\..\..\06_桌面玻璃版"
```

- 需要：Windows 11 x64、.NET Framework 4.x `csc.exe`、WebView2 SDK 1.0.4402.50（脚本经 desktop-glass 的 `prepare.ps1` 定位；首次联网下载并按 SHA256 缓存）。
- 脚本内 `$skill` 默认指向 `C:\Users\admin01\.dsh\skills\desktop-glass`；换机器时把 `prepare.ps1` / `LICENSE` 放到任意位置并改 `$SdkDir` 参数，或提前执行技能自带的 `prepare.ps1` 后传 `-SdkDir <缓存目录>`。
- 产物：单文件 `长周期定时任务_桌面玻璃版.exe` + `licenses/`。

## 验收方式

标准 `verify.ps1` 假定 iframe 内容与壳同源并直接读 `iframe.contentDocument`；本适配的 iframe 是 `http://127.0.0.1:8000`，跨源，因此不能用它。改为：

1. 以环境变量 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333` 启动 EXE（仅验收时；正常双击不需要）。
2. 通过 CDP 连接壳页与 iframe 目标，读取 `window.DesktopGlass.state`：`engine=composition`、`material=clear-glass`、`transmission=100`、`blur=8`、`theme=light`、`title=长周期定时任务 · 光砚`。
3. 在 iframe 中切换视图/主题、打开新建任务/编辑任务/记录详情/归档预览弹窗，核对 DOM 与截图；真实桌面效果用整屏截图确认（窗口背后内容确实被模糊透出）。
4. 结果记录：`04_测试与验收/光砚界面与桌面玻璃版验收.md`。

## 安全边界

- 仅额外放行本机回环 `http://127.0.0.1:8000/`；不允许其它来源进 iframe，不允许新窗口在应用内打开，不允许设备权限与屏幕捕获。
- 不读取/上传桌面像素；透出与模糊由 Windows 系统合成完成。
- 壳页资源仍走内嵌 ZIP + CSP，`/api` 请求不发往外部网络（页面自身的真实在线数据源由 FastAPI 服务端发起，逻辑未改）。
