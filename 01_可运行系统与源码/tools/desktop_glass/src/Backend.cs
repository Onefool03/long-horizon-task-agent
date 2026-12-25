using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;

// 受限适配：桌面玻璃壳启动前确认本机 FastAPI 服务（127.0.0.1:8000）在线；
// 不在线时用项目自带的便携运行时静默拉起 tools/service_guard.py，不弹黑窗口。
// 服务与调度器独立于窗口运行：关闭窗口不会停掉定时任务。
internal static class Backend {
    const string Host = "127.0.0.1";
    const int Port = 8000;

    internal static bool Online() {
        try {
            using (var client = new TcpClient()) {
                var ar = client.BeginConnect(Host, Port, null, null);
                bool ok = ar.AsyncWaitHandle.WaitOne(350);
                if (!ok) return false;
                client.EndConnect(ar);
                return client.Connected;
            }
        } catch { return false; }
    }

    static bool LooksLikeProject(string dir) {
        return File.Exists(Path.Combine(dir, "app", "main.py")) &&
               File.Exists(Path.Combine(dir, "tools", "service_guard.py"));
    }

    internal static string FindProject() {
        var roots = new System.Collections.Generic.List<string>();
        try { roots.Add(AppDomain.CurrentDomain.BaseDirectory); } catch {}
        try { roots.Add(Environment.CurrentDirectory); } catch {}
        var env = Environment.GetEnvironmentVariable("SCHEDULER_PROJECT_ROOT");
        if (!String.IsNullOrEmpty(env)) roots.Add(env);
        foreach (var start in roots) {
            if (String.IsNullOrEmpty(start)) continue;
            DirectoryInfo d;
            try { d = new DirectoryInfo(start); } catch { continue; }
            for (int i = 0; i < 8 && d != null; i++, d = d.Parent) {
                foreach (var cand in new[] { d.FullName, Path.Combine(d.FullName, "01_可运行系统与源码") }) {
                    if (LooksLikeProject(cand)) return cand;
                }
            }
        }
        return null;
    }

    internal static void EnsureRunning() {
        if (Online()) return;
        var root = FindProject();
        if (root == null)
            throw new InvalidOperationException(
                "未找到「01_可运行系统与源码」服务目录。\n请保持桌面客户端位于毕业设计项目文件夹内（或设置 SCHEDULER_PROJECT_ROOT 环境变量），再重新打开。");
        var runtime = Path.Combine(root, ".venv_runtime");
        var py = Path.Combine(runtime, "pythonw.exe");
        if (!File.Exists(py)) py = Path.Combine(runtime, "python.exe");
        if (!File.Exists(py))
            throw new InvalidOperationException("缺少便携运行时 .venv_runtime\\python.exe，请先按 README 恢复运行环境。");
        var info = new ProcessStartInfo(py, "tools\\service_guard.py");
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        Process.Start(info);
        var until = DateTime.UtcNow.AddSeconds(30);
        while (DateTime.UtcNow < until) {
            if (Online()) return;
            Thread.Sleep(300);
        }
        throw new TimeoutException("本地服务未能在 30 秒内就绪（127.0.0.1:8000）。请查看 01_可运行系统与源码\\data\\service.log。");
    }
}
