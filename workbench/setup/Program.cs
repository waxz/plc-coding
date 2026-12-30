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
            if (!File.Exists(Path.Combine(home, "install-bridge.ps1")) || !Directory.Exists(Path.Combine(home, "workbench")))
            {
                MessageBox.Show("Unpack the whole zip into a folder that stays, then start install.exe there: the bridge runs from that folder.", "PLC Proof bridge: setup");
                return 1;
            }
            Application.Run(new SetupForm(home, false));
            return 0;
        }

        static int Check(string home, string report, string picture)
        {
            string key = Machine.NewKey(), uri = Machine.Uri(key, "PLC Proof bridge " + Environment.MachineName);
            using (var form = new SetupForm(home, true))
            {
                form.Look(true);
                form.Show();
                Application.DoEvents();
                using (var shown = new Bitmap(form.Width, form.Height)) { form.DrawToBitmap(shown, new Rectangle(Point.Empty, form.Size)); shown.Save(picture); }
            }
            Machine.WriteSecret(report + ".secret", key);
            var readers = File.GetAccessControl(report + ".secret").GetAccessRules(true, true, typeof(System.Security.Principal.SecurityIdentifier));
            bool[,] code = Qr.Encode(uri);
            int size = code.GetLength(0);
            var result = new
            {
                tia = Machine.TiaPortals().Select(t => t.ToString()).ToArray(), openness = Machine.InOpennessGroup(), python = Machine.Python(), sdk = Machine.DotnetSdk(),
                token = Machine.NewToken(), key, uri, code = Machine.Code(key, 59), quoted = Machine.Quote("C:\\a b\\"), readers = readers.Count,
                qr = Enumerable.Range(0, size).Select(r => string.Concat(Enumerable.Range(0, size).Select(c => code[r, c] ? "1" : "0"))).ToArray()
            };
            File.WriteAllText(report, new JavaScriptSerializer().Serialize(result), new UTF8Encoding(false));
            return 0;
        }
    }
}
