using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace PlcProof.Setup
{
    /// <summary>The bridge as a program of this window: started without a window of its own, what it says comes line by
    /// line, and it is stopped as with Ctrl+C, so it closes TIA Portal and its connections itself.</summary>
    public class BridgeRun
    {
        [DllImport("kernel32.dll", SetLastError = true)] static extern bool AttachConsole(int process);
        [DllImport("kernel32.dll", SetLastError = true)] static extern bool FreeConsole();
        [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetConsoleCtrlHandler(IntPtr handler, bool add);
        [DllImport("kernel32.dll", SetLastError = true)] static extern bool GenerateConsoleCtrlEvent(int what, int group);

        readonly Process process;
        int stopping;

        public bool Stopping { get { return stopping != 0; } }

        /// <param name="said">one line of it; from another thread</param>
        /// <param name="ended">its exit code; from another thread, after the last line</param>
        public BridgeRun(string home, string[] options, Action<string> said, Action<int> ended)
        {
            var begin = Machine.Script(Path.Combine(home, "workbench", "remote", "start-bridge.ps1"), options);
            begin.UseShellExecute = false;
            begin.CreateNoWindow = true;
            begin.RedirectStandardOutput = begin.RedirectStandardError = begin.RedirectStandardInput = true;
            int page = CultureInfo.CurrentCulture.TextInfo.OEMCodePage;  // what PowerShell writes in
            begin.StandardOutputEncoding = begin.StandardErrorEncoding = Encoding.GetEncoding(page);
            begin.EnvironmentVariables["PYTHONIOENCODING"] = "cp" + page + ":replace";
            begin.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            // if this window ends without stopping it, the bridge ends by itself (bridge/server.py): nobody could see it any more
            begin.EnvironmentVariables["PLC_BRIDGE_PARENT"] = Process.GetCurrentProcess().Id.ToString();
            SetConsoleCtrlHandler(IntPtr.Zero, false);  // or the bridge would inherit that Ctrl+C is ignored
            process = new Process { StartInfo = begin };
            DataReceivedEventHandler line = (s, e) => { if (e.Data != null) said(e.Data); };
            process.OutputDataReceived += line;
            process.ErrorDataReceived += line;
            process.Start();
            process.StandardInput.Close();  // nobody can answer a question here
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            new Thread(() => { process.WaitForExit(); ended(process.ExitCode); }) { IsBackground = true }.Start();
        }

        /// <summary>Asks it to end; after 20 seconds it is ended with everything it started. Returns at once.</summary>
        public void Stop()
        {
            if (Interlocked.Exchange(ref stopping, 1) != 0) return;
            new Thread(() =>
            {
                FreeConsole();
                if (AttachConsole(process.Id))
                {
                    SetConsoleCtrlHandler(IntPtr.Zero, true);  // this program stays
                    GenerateConsoleCtrlEvent(0, 0);
                    FreeConsole();
                }
                if (process.WaitForExit(20000)) return;
                try
                {
                    using (var end = Process.Start(new ProcessStartInfo("taskkill.exe", "/PID " + process.Id + " /T /F") { UseShellExecute = false, CreateNoWindow = true })) end.WaitForExit(10000);
                }
                catch (Win32Exception) { }
            }) { IsBackground = true }.Start();
        }
    }
}
