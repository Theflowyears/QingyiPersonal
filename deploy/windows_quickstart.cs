using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

internal static class QuickStart
{
    private const string AppName = "QingyiPersonal";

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
            using (Mutex mutex = new Mutex(false, "Local\\QingyiPersonalQuickStart"))
            {
                bool locked;
                try { locked = mutex.WaitOne(TimeSpan.FromSeconds(30)); }
                catch (AbandonedMutexException) { locked = true; }
                if (!locked)
                    throw new InvalidOperationException("另一个安装程序正在准备文件。");
                try { Install(target, extractOnly); }
                finally { mutex.ReleaseMutex(); }
            }
            if (!extractOnly)
            {
                var launch = new ProcessStartInfo(
                    Path.Combine(target, "runtime", "python.exe"), "-X utf8 setup.py --gui --wizard-port 0");
                launch.WorkingDirectory = target;
                launch.CreateNoWindow = true;
                launch.UseShellExecute = false;
                using (var child = Process.Start(launch))
                {
                    if (child == null || (child.WaitForExit(1000) && child.ExitCode != 0))
                        throw new InvalidOperationException("本机部署向导启动失败。");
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

    private static void Install(string target, bool extractOnly)
    {
        using (var payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
        {
            string version;
            using (var reader = new StreamReader(zip.GetEntry(".package-version").Open()))
                version = reader.ReadToEnd().Trim();
            string marker = Path.Combine(target, ".package-version");
            if (Directory.Exists(target))
            {
                if (!extractOnly && File.Exists(marker) && File.ReadAllText(marker).Trim() == version
                    && File.Exists(Path.Combine(target, "runtime", "python.exe"))
                    && File.Exists(Path.Combine(target, "setup.py")))
                    return;
                throw new InvalidOperationException("安装目录已有其他版本或文件。请先备份现有实例。");
            }
            var parent = Directory.GetParent(target);
            if (parent == null)
                throw new InvalidOperationException("无法选用此安装目录。");
            Directory.CreateDirectory(parent.FullName);
            string stage = Path.Combine(parent.FullName, ".qingyi-stage-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            try
            {
                string prefix = stage + Path.DirectorySeparatorChar;
                foreach (ZipArchiveEntry entry in zip.Entries)
                {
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
                        entry.ExtractToFile(path);
                    }
                }
                Directory.Move(stage, target);
            }
            finally
            {
                if (Directory.Exists(stage))
                    Directory.Delete(stage, true);
            }
        }
    }
}
