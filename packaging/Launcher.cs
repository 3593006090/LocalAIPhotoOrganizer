using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

[assembly: AssemblyTitle("拾光 · 本地图片整理")]
[assembly: AssemblyProduct("拾光")]
[assembly: AssemblyVersion("1.0.0.0")]

class Launcher
{
    static void Extract(string home)
    {
        const string marker = ".shiguang-1.0.0";
        if (Directory.Exists(home))
        {
            if ((File.GetAttributes(home) & FileAttributes.ReparsePoint) != 0 ||
                !File.Exists(Path.Combine(home, marker)))
                throw new IOException("同名目录异常，请将 EXE 放在新的本地文件夹中。");
            return;
        }
        Console.WriteLine("正在展开内置 Python 和图库组件，首次使用需要几秒钟…");
        string temp = home + "-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(temp);
        using (Stream data = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using (ZipArchive archive = new ZipArchive(data, ZipArchiveMode.Read, false, Encoding.UTF8))
            archive.ExtractToDirectory(temp);
        File.WriteAllText(Path.Combine(temp, marker), "1.0.0");
        Directory.Move(temp, home);
    }

    static int Run(string[] args)
    {
        string mode = args.Length == 0 ? "" : args[0];
        if (args.Length > 1 || Array.IndexOf(new[] {"", "--basic", "--menu", "--install-only", "--check"}, mode) < 0)
            throw new ArgumentException("可用参数 --basic、--menu、--install-only、--check");
        string home = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ShiGuang-v1");
        Console.WriteLine("拾光 1.0.0  |  本地图片整理");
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
