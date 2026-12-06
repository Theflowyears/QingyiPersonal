using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

internal static class QuickStart
{
    private const string AppName = "QingyiPersonal";
    private static readonly HashSet<string> ProtectedTopEntries = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        "config.env", "data", "logs", "memory", "personas", "share"
    };

    [STAThread]
    private static int Main(string[] args)
    {
        bool extractOnly = args.Length == 2 && args[0] == "--extract-only";
        try
        {
            if (!Environment.Is64BitOperatingSystem)
                throw new InvalidOperationException("这个安装包需要 64 位 Windows。");
            if (!extractOnly && args.Length != 0)
                return 2;

            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string target = Path.GetFullPath(extractOnly ? args[1] : Path.Combine(local, AppName, "app"));

            if (extractOnly)
            {
                using (Mutex mutex = new Mutex(false, "Local\\QingyiPersonalQuickStart"))
                {
                    bool locked;
                    try { locked = mutex.WaitOne(TimeSpan.FromSeconds(30)); }
                    catch (AbandonedMutexException) { locked = true; }
                    if (!locked)
                        throw new InvalidOperationException("另一个安装程序正在准备文件。");
                    try { ExtractFreshOnly(target, null); }
                    finally { mutex.ReleaseMutex(); }
                }
                return 0;
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var form = new SplashForm(target))
            {
                Application.Run(form);
                if (form.FatalError != null)
                {
                    MessageBox.Show(form.FatalError, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return 1;
                }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (!extractOnly)
                MessageBox.Show(error is InvalidOperationException ? error.Message
                    : "无法准备安装目录。请检查当前用户权限和可用磁盘空间。",
                    AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private sealed class SplashForm : Form
    {
        private readonly string _target;
        private readonly Label _statusLabel;
        private readonly Label _pctLabel;
        private readonly ProgressBar _bar;
        public string FatalError { get; private set; }

        public SplashForm(string target)
        {
            _target = target;
            Text = AppName + " · 快速安装与启动";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(468, 224);
            BackColor = Color.FromArgb(243, 247, 253);

            var header = new Panel { Dock = DockStyle.Top, Height = 68, BackColor = Color.FromArgb(11, 70, 190) };
            var tag = new Label
            {
                Text = "SANCTUM // 5-MIN QUICKSTART",
                ForeColor = Color.FromArgb(191, 219, 254),
                Font = new Font("Consolas", 8.5f, FontStyle.Bold),
                Location = new Point(22, 12),
                AutoSize = true
            };
            var title = new Label
            {
                Text = "QingyiPersonal",
                ForeColor = Color.White,
                Font = new Font("Microsoft YaHei UI", 16f, FontStyle.Bold),
                Location = new Point(20, 29),
                AutoSize = true
            };
            header.Controls.Add(tag);
            header.Controls.Add(title);

            _statusLabel = new Label
            {
                Text = "正在初始化安装环境...",
                ForeColor = Color.FromArgb(15, 23, 42),
                Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Bold),
                Location = new Point(22, 90),
                Size = new Size(360, 24)
            };
            _pctLabel = new Label
            {
                Text = "5%",
                ForeColor = Color.FromArgb(0, 85, 211),
                Font = new Font("Consolas", 9.5f, FontStyle.Bold),
                Location = new Point(388, 90),
                Size = new Size(58, 24),
                TextAlign = ContentAlignment.TopRight
            };
            _bar = new ProgressBar
            {
                Location = new Point(22, 122),
                Size = new Size(424, 14),
                Minimum = 0,
                Maximum = 100,
                Value = 5
            };
            var foot = new Label
            {
                Text = "安装目录：%LOCALAPPDATA%\\QingyiPersonal\\app · 所有密钥与数据仅存本机",
                ForeColor = Color.FromArgb(100, 116, 139),
                Font = new Font("Microsoft YaHei UI", 8.5f),
                Location = new Point(22, 154),
                Size = new Size(424, 42)
            };
            var border = new Panel
            {
                Dock = DockStyle.Fill,
                BorderStyle = BorderStyle.FixedSingle,
                BackColor = Color.Transparent
            };
            border.Controls.Add(header);
            border.Controls.Add(_statusLabel);
            border.Controls.Add(_pctLabel);
            border.Controls.Add(_bar);
            border.Controls.Add(foot);
            Controls.Add(border);

            Shown += (_, __) =>
            {
                var worker = new Thread(RunPipeline) { IsBackground = true };
                worker.Start();
            };
        }

        private void Report(int pct, string msg)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                BeginInvoke((Action)(() =>
                {
                    if (IsDisposed) return;
                    _bar.Value = Math.Max(0, Math.Min(100, pct));
                    _pctLabel.Text = _bar.Value + "%";
                    _statusLabel.Text = msg;
                }));
            }
            catch { }
        }

        private void RunPipeline()
        {
            try
            {
                using (Mutex mutex = new Mutex(false, "Local\\QingyiPersonalQuickStart"))
                {
                    bool locked;
                    try { locked = mutex.WaitOne(TimeSpan.FromSeconds(30)); }
                    catch (AbandonedMutexException) { locked = true; }
                    if (!locked)
                        throw new InvalidOperationException("另一个安装程序正在准备文件，请稍后再试。");
                    try
                    {
                        bool shouldLaunch = PrepareTarget(_target, Report, this);
                        if (!shouldLaunch)
                        {
                            BeginInvoke((Action)Close);
                            return;
                        }
                    }
                    finally { mutex.ReleaseMutex(); }
                }

                Report(85, "正在启动本机部署向导（首次启动约需数秒）...");
                CreateStartMenuShortcut(_target);
                LaunchWizard(_target, Report);
                Report(100, "向导已就绪，正在打开浏览器...");
                Thread.Sleep(650);
                BeginInvoke((Action)Close);
            }
            catch (Exception error)
            {
                FatalError = error is InvalidOperationException
                    ? error.Message
                    : "无法准备或启动安装目录：" + error.Message;
                BeginInvoke((Action)Close);
            }
        }
    }

    private static string ReadPayloadVersion(ZipArchive zip)
    {
        var entry = zip.GetEntry(".package-version");
        if (entry == null)
            throw new InvalidDataException("安装包缺少版本标识。");
        using (var reader = new StreamReader(entry.Open()))
            return reader.ReadToEnd().Trim();
    }

    private static bool PrepareTarget(string target, Action<int, string> report, IWin32Window owner)
    {
        using (var payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
        {
            string newVersion = ReadPayloadVersion(zip);
            string marker = Path.Combine(target, ".package-version");
            bool hasRuntime = File.Exists(Path.Combine(target, "runtime", "python.exe"))
                && File.Exists(Path.Combine(target, "setup.py"));

            if (Directory.Exists(target))
            {
                string oldVersion = File.Exists(marker) ? File.ReadAllText(marker).Trim() : "未知版本";
                if (oldVersion == newVersion && hasRuntime)
                {
                    report(75, "检测到版本 " + newVersion + " 已就绪，准备启动...");
                    return true;
                }

                DialogResult choice = DialogResult.No;
                ((Form)owner).Invoke((Action)(() =>
                {
                    string prompt = "检测到安装目录已有旧版本（" + oldVersion + "）：\n" + target + "\n\n"
                        + "【是(Y)】安全覆盖程序文件以升级到 " + newVersion + "（严格保留 config.env、data、logs 和记忆）\n"
                        + "【否(N)】不修改文件，直接尝试打开现有版本\n"
                        + "【取消】退出安装程序";
                    choice = MessageBox.Show(owner, prompt, AppName + " · 升级提示",
                        MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
                }));

                if (choice == DialogResult.Cancel) return false;
                if (choice == DialogResult.No)
                {
                    if (!hasRuntime)
                        throw new InvalidOperationException("现有目录文件不完整，请选择升级或先备份后清理：\n" + target);
                    report(75, "保留现有版本，准备启动...");
                    return true;
                }
                SafeUpgrade(zip, target, oldVersion, report);
                return true;
            }

            ExtractZipToTarget(zip, target, report);
            return true;
        }
    }

    private static void ExtractFreshOnly(string target, Action<int, string> report)
    {
        using (var payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
        {
            string version = ReadPayloadVersion(zip);
            string marker = Path.Combine(target, ".package-version");
            if (Directory.Exists(target))
            {
                if (File.Exists(marker) && File.ReadAllText(marker).Trim() == version
                    && File.Exists(Path.Combine(target, "runtime", "python.exe"))
                    && File.Exists(Path.Combine(target, "setup.py")))
                    return;
                throw new InvalidOperationException("安装目录已有其他版本或文件。请先备份现有实例。");
            }
            ExtractZipToTarget(zip, target, report);
        }
    }

    private static void ExtractZipToDirectory(ZipArchive zip, string stage, Action<int, string> report)
    {
        string prefix = stage + Path.DirectorySeparatorChar;
        int total = Math.Max(1, zip.Entries.Count);
        int index = 0;
        foreach (ZipArchiveEntry entry in zip.Entries)
        {
            index++;
            if (report != null && (index % 80 == 0 || index == total))
                report(10 + (int)(55.0 * index / total), "正在解压运行环境与界面资源...");
            if (entry.FullName.Contains(":") || Path.IsPathRooted(entry.FullName))
                throw new InvalidDataException("Invalid archive path.");
            string path = Path.GetFullPath(Path.Combine(stage, entry.FullName));
            if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Invalid archive path.");
            if (entry.Name.Length == 0)
                Directory.CreateDirectory(path);
            else
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path, true);
            }
        }
    }

    private static void ExtractZipToTarget(ZipArchive zip, string target, Action<int, string> report)
    {
        var parent = Directory.GetParent(target);
        if (parent == null)
            throw new InvalidOperationException("无法选用此安装目录。");
        Directory.CreateDirectory(parent.FullName);
        string stage = Path.Combine(parent.FullName, ".qingyi-stage-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try
        {
            ExtractZipToDirectory(zip, stage, report);
            Directory.Move(stage, target);
        }
        finally
        {
            if (Directory.Exists(stage))
                Directory.Delete(stage, true);
        }
    }

    private static void SafeUpgrade(ZipArchive zip, string target, string oldVersion, Action<int, string> report)
    {
        var parent = Directory.GetParent(target);
        string stage = Path.Combine(parent != null ? parent.FullName : target, ".qingyi-stage-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        string backup = Path.Combine(target, ".upgrade-backup-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        try
        {
            ExtractZipToDirectory(zip, stage, report);
            report(68, "正在备份旧程序并保留配置与数据...");
            Directory.CreateDirectory(backup);
            try
            {
                foreach (string entry in Directory.GetFileSystemEntries(target))
                {
                    string name = Path.GetFileName(entry);
                    if (ProtectedTopEntries.Contains(name) || name.StartsWith(".upgrade-backup-", StringComparison.OrdinalIgnoreCase))
                        continue;
                    string dest = Path.Combine(backup, name);
                    if (Directory.Exists(entry))
                        Directory.Move(entry, dest);
                    else
                        File.Move(entry, dest);
                }
            }
            catch (IOException)
            {
                throw new InvalidOperationException("部分旧版程序文件正被占用（请先停止正在运行的 QingyiPersonal 后台），然后再试。");
            }
            catch (UnauthorizedAccessException)
            {
                throw new InvalidOperationException("部分旧版程序文件无权覆盖（请先停止正在运行的 QingyiPersonal 后台），然后再试。");
            }

            report(78, "正在写入新版本文件...");
            foreach (string entry in Directory.GetFileSystemEntries(stage))
            {
                string name = Path.GetFileName(entry);
                string dest = Path.Combine(target, name);
                if (ProtectedTopEntries.Contains(name) && (Directory.Exists(dest) || File.Exists(dest)))
                    continue;
                if (Directory.Exists(entry))
                    Directory.Move(entry, dest);
                else
                    File.Move(entry, dest);
            }
        }
        finally
        {
            if (Directory.Exists(stage))
            {
                try { Directory.Delete(stage, true); } catch { }
            }
        }
    }

    private static void LaunchWizard(string target, Action<int, string> report)
    {
        var launch = new ProcessStartInfo(
            Path.Combine(target, "runtime", "python.exe"), "-X utf8 setup.py --gui --wizard-port 0");
        launch.WorkingDirectory = target;
        launch.CreateNoWindow = true;
        launch.UseShellExecute = false;

        var child = Process.Start(launch);
        if (child == null)
            throw new InvalidOperationException("本机部署向导启动失败。");

        for (int i = 0; i < 18; i++)
        {
            report(88 + (int)(i * 8.0 / 18.0), "正在拉起本机部署向导并打开浏览器...");
            if (child.HasExited)
                break;
            Thread.Sleep(100);
        }
        if (child.HasExited && child.ExitCode != 0)
            throw new InvalidOperationException("本机部署向导启动失败（退出码 " + child.ExitCode + "），请查看安装目录 logs\\。");
    }

    private static void CreateStartMenuShortcut(string target)
    {
        try
        {
            string startScript = Path.Combine(target, "start.bat");
            if (!File.Exists(startScript)) return;
            string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
            if (string.IsNullOrEmpty(programs)) return;
            string lnkPath = Path.Combine(programs, AppName + ".lnk");
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            object shell = Activator.CreateInstance(shellType);
            object shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
            Type scType = shortcut.GetType();
            scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { startScript });
            scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { target });
            scType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { "启动 QingyiPersonal 控制台与配置向导" });
            scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            Marshal.FinalReleaseComObject(shortcut);
            Marshal.FinalReleaseComObject(shell);
        }
        catch { }
    }
}
