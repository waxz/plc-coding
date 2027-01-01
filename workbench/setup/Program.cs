using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;
using System.Web.Script.Serialization;

namespace PlcProof.Setup
{
    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            string home = AppDomain.CurrentDomain.BaseDirectory;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            // for scripts/check-release.py: what it finds, and a picture of the window with made-up secrets
            if (args.Length == 3 && args[0] == "--check") return Check(home, args[1], args[2]);
            if (args.Length == 2 && args[0] == "--check-run") return CheckRun(home, args[1]);
            if (!File.Exists(Path.Combine(home, "install-bridge.ps1")) || !Directory.Exists(Path.Combine(home, "workbench")))
            {
                MessageBox.Show("Unpack the whole zip into a folder that stays, then start install.exe there: the bridge runs from that folder.", "PLC Proof bridge: setup");
                return 1;
            }
            Application.Run(new SetupForm(home, false));
            return 0;
        }

        // starts the bridge of the settings in %LOCALAPPDATA% (the test's own), asks it, stops it: twice, as a person may
        static int CheckRun(string home, string report)
        {
            var said = new StringBuilder();
            int port = Convert.ToInt32(Machine.Config()["port"]), good = 0;
            for (int turn = 0; turn < 2; turn++)
                using (var ended = new System.Threading.ManualResetEvent(false))
                {
                    int code = -1;
                    var run = new BridgeRun(home, Machine.StartOptions(false, false, false, false, false), line => { lock (said) said.AppendLine(line); }, result => { code = result; ended.Set(); });
                    string version = "";
                    for (int i = 0; i < 60 && version == "" && !ended.WaitOne(500); i++)
                    {
                        var answer = Machine.Running(port, Machine.Secret(Machine.TokenFile));
                        if (answer != null) version = Machine.Text(answer, "version");
                    }
                    var clock = System.Diagnostics.Stopwatch.StartNew();
                    run.Stop();
                    bool clean = ended.WaitOne(30000) && clock.ElapsedMilliseconds < 15000;  // by itself, not by force
                    lock (said) said.AppendLine("== " + version + ", exit code " + code + ", " + clock.ElapsedMilliseconds + " ms to stop");
                    if (version == Machine.PackageVersion(home) && clean && Machine.Running(port, "x") == null) good++;
                }
            File.WriteAllText(report, good + "\n" + said, new UTF8Encoding(false));
            return good == 2 ? 0 : 1;
        }

        static int Check(string home, string report, string picture)
        {
            string key = Machine.NewKey(), uri = Machine.Uri(key, "PLC Proof bridge " + Environment.MachineName);
            using (var form = new SetupForm(home, true))
            {
                form.Look(true);
                form.Show();
                Application.DoEvents();
                Action<string> take = file =>
                {
                    Application.DoEvents();
                    using (var shown = new Bitmap(form.Width, form.Height)) { form.DrawToBitmap(shown, new Rectangle(Point.Empty, form.Size)); shown.Save(file); }
                };
                form.ShowSetup();
                take(picture);
                form.Example();
                take(Path.ChangeExtension(picture, null) + "-bridge.png");
            }
            Machine.WriteSecret(report + ".secret", key);
            var readers = File.GetAccessControl(report + ".secret").GetAccessRules(true, true, typeof(System.Security.Principal.SecurityIdentifier));
            bool[,] code = Qr.Encode(uri);
            int size = code.GetLength(0);
            var result = new
            {
                tia = Machine.TiaPortals().Select(t => t.ToString()).ToArray(), openness = Machine.InOpennessGroup(), python = Machine.Python(), sdk = Machine.DotnetSdk(),
                token = Machine.NewToken(), key, uri, code = Machine.Code(key, 59), quoted = Machine.Quote("C:\\a b\\"), readers = readers.Count,
                version = Machine.PackageVersion(home), build = Machine.PackageCode(home), start = Machine.StartOptions(true, true, false, false, false), freed = Machine.StartOptions(false, false, true, true, true),
                qr = Enumerable.Range(0, size).Select(r => string.Concat(Enumerable.Range(0, size).Select(c => code[r, c] ? "1" : "0"))).ToArray()
            };
            File.WriteAllText(report, new JavaScriptSerializer().Serialize(result), new UTF8Encoding(false));
            return 0;
        }
    }
}
