using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

[assembly: AssemblyTitle("拾光 · 本地图片整理")]
[assembly: AssemblyProduct("拾光")]
[assembly: AssemblyVersion("1.1.0.0")]

class Launcher
{
    const string VersionMarker = ".shiguang-1.1.0";

    static void Upgrade(string home)
    {
        // 1.1 uses exactly the 1.0 runtime. Refresh only embedded application files.
        Console.WriteLine("正在更新拾光程序和手册。若旧版仍在运行，请退出后重试。");
        using (FileStream gate = File.Open(Path.Combine(home, ".running"), FileMode.OpenOrCreate,
                                           FileAccess.ReadWrite, FileShare.None))
        using (Stream data = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using (ZipArchive archive = new ZipArchive(data, ZipArchiveMode.Read, false, Encoding.UTF8))
        {
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                if (entry.FullName.StartsWith("runtime/", StringComparison.Ordinal)) continue;
                string path = Path.GetFullPath(Path.Combine(home, entry.FullName));
                if (!path.StartsWith(home + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("更新路径异常");
                for (DirectoryInfo dir = Directory.GetParent(path); dir.FullName != home; dir = dir.Parent)
                    if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("程序目录包含链接，停止更新");
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                string temp = path + "." + Guid.NewGuid().ToString("N");
                entry.ExtractToFile(temp);
                if (File.Exists(path)) File.Replace(temp, path, null);
                else File.Move(temp, path);
            }
            using (File.Create(Path.Combine(home, VersionMarker))) {}
        }
    }

    static void Extract(string home)
    {
        const string marker = ".shiguang-1.0.0";
        if (Directory.Exists(home))
        {
            if ((File.GetAttributes(home) & FileAttributes.ReparsePoint) != 0 ||
                !File.Exists(Path.Combine(home, marker)))
                throw new IOException("同名目录异常，请将 EXE 放在新的本地文件夹中。");
            if (!File.Exists(Path.Combine(home, VersionMarker))) Upgrade(home);
            return;
        }
        Console.WriteLine("正在展开内置 Python 和图库组件，首次使用需要几秒钟…");
        string temp = home + "-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(temp);
        using (Stream data = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using (ZipArchive archive = new ZipArchive(data, ZipArchiveMode.Read, false, Encoding.UTF8))
            archive.ExtractToDirectory(temp);
        File.WriteAllText(Path.Combine(temp, marker), "1.0.0");
        using (File.Create(Path.Combine(temp, VersionMarker))) {}
        Directory.Move(temp, home);
    }

    static int Run(string[] args)
    {
        string mode = args.Length == 0 ? "" : args[0];
        if (args.Length > 1 || Array.IndexOf(new[] {"", "--basic", "--menu", "--install-only", "--check"}, mode) < 0)
            throw new ArgumentException("可用参数 --basic、--menu、--install-only、--check");
        string home = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ShiGuang-v1");
        Console.WriteLine("拾光 1.1.0  |  本地图片整理");
        Console.WriteLine("数据目录  " + home);
        if (home.StartsWith(@"\\") || home.Length > 90)
            throw new IOException("请将 EXE 放到路径较短、可写的本地文件夹中。");
        Extract(home);
        var start = new ProcessStartInfo(Path.Combine(home, "runtime", "python.exe"), "-I -X utf8 -u desktop.py " + mode);
        start.WorkingDirectory = home;
        start.UseShellExecute = false;
        start.EnvironmentVariables.Remove("PYTHONHOME");
        start.EnvironmentVariables.Remove("PYTHONPATH");
        start.EnvironmentVariables["PYTHONUTF8"] = "1";
        using (Process child = Process.Start(start))
        {
            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    static int Main(string[] args)
    {
        int code = 1;
        try
        {
            Console.OutputEncoding = new UTF8Encoding(false);
            code = Run(args);
        }
        catch (Exception error) { Console.Error.WriteLine(error.Message); }
        if (code != 0 && !Console.IsInputRedirected)
        {
            Console.WriteLine("启动未完成。请检查网络、可写权限和剩余空间后重试。按回车关闭。");
            Console.ReadLine();
        }
        return code;
    }
}
