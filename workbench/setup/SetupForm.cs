using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace PlcProof.Setup
{
    /// <summary>The bridge's window. Setup: what this PC has, the port, the access token and the authenticator key; the work
    /// itself is install-bridge.ps1's, this only fills in its options and shows what it says. Bridge: start, stop and its log.</summary>
    public class SetupForm : Form
    {
        static readonly Color Good = Color.FromArgb(16, 124, 16), Bad = Color.FromArgb(196, 43, 28), Quiet = Color.FromArgb(96, 96, 96);
        const string Dots = "\u2022\u2022\u2022\u2022 \u2022\u2022\u2022\u2022 \u2022\u2022\u2022\u2022 \u2022\u2022\u2022\u2022";

        readonly string home;
        readonly bool prebuilt;
        readonly ComboBox tia = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList };
        readonly Label group = Note(), python = Note(), sdk = Note(), running = Note(), portNote = Note(), tokenNote = Note(), keyNote = Note(), codeNote = Note();
        readonly TextBox program = new TextBox { Text = @"C:\Tools\tia" }, folders = new TextBox { Text = @"C:\tia-remote;C:\Projects" };
        readonly NumericUpDown port = new NumericUpDown { Minimum = 1024, Maximum = 65535, Value = 8765, Width = S(90) };
        readonly TextBox token = new TextBox { ReadOnly = true }, key = new TextBox { ReadOnly = true }, code = new TextBox { MaxLength = 7, Width = S(90) };
        readonly CheckBox showToken = new CheckBox { Text = "Show", AutoSize = true }, showKey = new CheckBox { Text = "Show the key and the QR code", AutoSize = true };
        readonly CheckBox downloads = Option("Downloads to a PLC: a person confirms each one", true), editor = Option("Confirm in the editor too, with the authenticator's code", true),
            plcsimFree = Option("PLCSIM needs no confirmation", false), opcuaFree = Option("OPC UA writes", false), s7Free = Option("S7 writes", false);
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 4000 };
        readonly PictureBox qr = new PictureBox { SizeMode = PictureBoxSizeMode.CenterImage, BackColor = Color.White, BorderStyle = BorderStyle.FixedSingle };
        readonly TextBox log = Log(), bridgeLog = Log();
        readonly Button install = Button("Install"), start = Button("\u25B6  Start"), stop = Button("\u25A0  Stop"), again = Button("Check again"), copyLog = Button("Copy"), clearLog = Button("Clear");
        readonly Label state = State(), runState = State();
        readonly CheckBox every = Option("Show every request", false);
        readonly TabControl tabs = new TabControl { Dock = DockStyle.Fill, Padding = new Point(14, 5) };
        readonly TabPage bridgePage = new TabPage("Bridge") { BackColor = Color.White, Padding = new Padding(10) }, setupPage = new TabPage("Setup") { BackColor = Color.White, Padding = new Padding(10), AutoScroll = true };
        BridgeRun run;  // the bridge that this window started, while it runs
        bool closing;
        static readonly Regex Request = new Regex(@"^\S+ (GET|POST|DELETE) /v1/\S* [23]\d\d\b");  // one that went well
        const int Kept = 400000;  // characters of the log

        string tokenText = "", keyText = "", savedToken = "", savedKey = "", pythonFound, sdkFound;
        string packageCode;  // of the bridge in this package: a running one with another code is another version
        readonly string packageVersion;
        readonly bool example;
        int savedPort;
        bool busy, looked, asking, answers;

        static Label Note() { return new Label { AutoSize = true, ForeColor = Quiet, Margin = new Padding(3, 6, 3, 3), UseMnemonic = false }; }
        static Label State() { return new Label { AutoSize = true, Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold), Margin = new Padding(3, 9, 12, 3), UseMnemonic = false }; }
        static TextBox Log() { return new TextBox { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, WordWrap = true, Dock = DockStyle.Fill, BackColor = Color.FromArgb(250, 250, 250), Font = new Font(FontFamily.GenericMonospace, 8.5f) }; }
        static readonly float Scale96 = Dpi();
        static float Dpi() { using (var screen = Graphics.FromHwnd(IntPtr.Zero)) return screen.DpiX / 96f; }
        static int S(int pixels) { return (int)(pixels * Scale96); }  // a fixed size on a scaled display
        static CheckBox Option(string text, bool on) { return new CheckBox { Text = text, Checked = on, AutoSize = true, Margin = new Padding(3, 3, 12, 1) }; }
        static Button Button(string text) { return new Button { Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(8, 2, 8, 2) }; }

        /// <param name="example">made-up secrets, nothing read: for the picture that the tests take</param>
        public SetupForm(string home, bool example)
        {
            this.home = home;
            prebuilt = File.Exists(Path.Combine(home, "workbench", "bin", "Release", "net48", "tia.core.dll"));
            this.example = example;
            packageVersion = Machine.PackageVersion(home);
            Text = "PLC Proof bridge" + (packageVersion == "" ? "" : " " + packageVersion);
            using (var icon = typeof(SetupForm).Assembly.GetManifestResourceStream("install.ico")) if (icon != null) Icon = new Icon(icon);
            Font = SystemFonts.MessageBoxFont;
            AutoScaleMode = AutoScaleMode.Font;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            Build();
            if (!example) ReadSaved();
            if (tokenText == "") { tokenText = Machine.NewToken(); tokenNote.Text = "New. Saved with Install."; }
            if (keyText == "") { keyText = Machine.NewKey(); showKey.Checked = true; keyNote.Text = "New. Saved with Install."; }
            ShowSecrets();

            showToken.CheckedChanged += (s, e) => ShowSecrets();
            showKey.CheckedChanged += (s, e) => ShowSecrets();
            code.TextChanged += (s, e) => CheckCode();
            port.ValueChanged += (s, e) => CheckPort();
            tia.SelectedIndexChanged += (s, e) => Ready();
            program.TextChanged += (s, e) => Ready();
            folders.TextChanged += (s, e) => Ready();
            again.Click += (s, e) => Look();
            install.Click += (s, e) => Install();
            start.Click += (s, e) => StartBridge();
            stop.Click += (s, e) => StopBridge();
            copyLog.Click += (s, e) => { if (bridgeLog.TextLength > 0) Clipboard.SetText(bridgeLog.Text); };
            clearLog.Click += (s, e) => bridgeLog.Clear();
            tabs.SelectedTab = savedPort != 0 && savedToken != "" ? bridgePage : setupPage;  // installed: to start it
            Shown += (s, e) => { if (!looked) Look(); if (!example) timer.Start(); };
            timer.Tick += (s, e) => { if (!busy) { CheckPort(); AskRunning(); } };
            FormClosed += (s, e) => timer.Dispose();
            FormClosing += (s, e) =>
            {
                if (busy)
                {
                    e.Cancel = true;
                    MessageBox.Show(this, "The setup is still running. Wait until it is done.", Text);
                }
                else if (run != null)  // closes when the bridge has ended
                {
                    e.Cancel = true;
                    if (closing || e.CloseReason == CloseReason.UserClosing && MessageBox.Show(this, "The bridge runs in this window. Stop it and close?", Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return;
                    closing = true;
                    StopBridge();
                }
            };
        }

        // ---- the window ----
        void Build()
        {
            var left = new TableLayoutPanel { ColumnCount = 2, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0, 0, 16, 0) };
            left.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            left.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, S(430)));
            Action<string, Control[]> row = (label, controls) =>
            {
                left.Controls.Add(new Label { Text = label, AutoSize = true, Margin = new Padding(3, 7, 10, 3) });
                if (controls.Length == 1 && !(controls[0] is NumericUpDown)) { controls[0].Dock = DockStyle.Fill; left.Controls.Add(controls[0]); return; }
                var side = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0), WrapContents = false };
                side.Controls.AddRange(controls);
                left.Controls.Add(side);
            };
            Action<string> head = text =>
            {
                var title = new Label { Text = text, AutoSize = true, Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold), Margin = new Padding(3, left.Controls.Count == 0 ? 0 : 14, 3, 2) };
                left.Controls.Add(title);
                left.SetColumnSpan(title, 2);
            };
            Action<Control> under = control => { left.Controls.Add(new Label { AutoSize = true }); left.Controls.Add(control); };

            head("This PC");
            row("TIA Portal", new Control[] { tia });
            row("Openness", new Control[] { group });
            row("Python", new Control[] { python });
            row(".NET SDK", new Control[] { sdk });
            again.Margin = new Padding(3, 3, 3, 3);
            under(again);
            head("Bridge");
            row("Port", new Control[] { port, portNote });
            row("Program folder", new Control[] { program });
            row("Project folders", new Control[] { folders });
            var folderNote = Note();
            folderNote.Text = "The bridge can only use TIA projects in these. Separate several with ;";
            folderNote.Margin = new Padding(3, 0, 3, 3);
            under(folderNote);
            head("Access token");
            var copyToken = Button("Copy"); var newToken = Button("New");
            token.Width = S(422);
            left.Controls.Add(new Label { Text = "Token", AutoSize = true, Margin = new Padding(3, 7, 10, 3) });
            token.Dock = DockStyle.Fill;
            left.Controls.Add(token);
            var tokenRow = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0), WrapContents = false };
            showToken.Margin = new Padding(3, 7, 8, 3);
            tokenRow.Controls.AddRange(new Control[] { showToken, copyToken, newToken, tokenNote });
            under(tokenRow);
            var tokenHelp = Note();
            tokenHelp.Text = "For the extension's field \"Bridge token\". Whoever has it can use the bridge.";
            tokenHelp.Margin = new Padding(3, 0, 3, 3);
            under(tokenHelp);
            copyToken.Click += (s, e) => { Clipboard.SetText(tokenText); tokenNote.Text = "Copied."; };
            newToken.Click += (s, e) =>
            {
                if (savedToken != "" && MessageBox.Show(this, "Make a new token?\n\nThe old one stops working when the bridge starts again. Every extension then needs the new one.", Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
                tokenText = Machine.NewToken();
                tokenNote.Text = "New. Saved with Install.";
                ShowSecrets();
            };

            var right = new TableLayoutPanel { ColumnCount = 1, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0) };
            right.Controls.Add(new Label { Text = "Authenticator (TOTP)", AutoSize = true, Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold), Margin = new Padding(3, 0, 3, 2) });
            var what = Note();
            what.MaximumSize = new Size(S(360), 0);
            what.Text = "Scan this with an authenticator app on your phone. With its 6 digits you can confirm changes to a PLC from the editor, too.";
            right.Controls.Add(what);
            qr.Size = new Size(S(360), S(300));
            right.Controls.Add(qr);
            key.Width = S(360);
            right.Controls.Add(key);
            right.Controls.Add(showKey);
            var copyKey = Button("Copy"); var newKey = Button("New");
            var keyRow = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0), WrapContents = false };
            keyRow.Controls.AddRange(new Control[] { copyKey, newKey, keyNote });
            right.Controls.Add(keyRow);
            var codeRow = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0, 6, 0, 0), WrapContents = false };
            codeRow.Controls.AddRange(new Control[] { new Label { Text = "Try the app's code", AutoSize = true, Margin = new Padding(3, 7, 6, 3) }, code, codeNote });
            right.Controls.Add(codeRow);
            copyKey.Click += (s, e) => { Clipboard.SetText(keyText); keyNote.Text = "Copied."; };
            newKey.Click += (s, e) =>
            {
                if (savedKey != "" && MessageBox.Show(this, "Make a new key?\n\nThe entry in your phone's app stops working when the bridge starts again. Scan the new QR code then.", Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
                keyText = Machine.NewKey();
                keyNote.Text = "New. Saved with Install.";
                showKey.Checked = true;
                ShowSecrets();
            };

            var top = new TableLayoutPanel { ColumnCount = 2, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Top };
            top.Controls.Add(left);
            top.Controls.Add(right);
            var buttons = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill, Margin = new Padding(0, 6, 0, 6), WrapContents = false };
            buttons.Controls.AddRange(new Control[] { install, state });
            log.MinimumSize = new Size(0, S(110));
            setupPage.Controls.Add(Stack(top, buttons, log));
            bridgePage.Controls.Add(BridgePage());
            tabs.TabPages.AddRange(new[] { bridgePage, setupPage });
            var all = new Panel { Dock = DockStyle.Fill, Padding = new Padding(8) };
            all.Controls.Add(tabs);
            Controls.Add(all);
            var wanted = top.GetPreferredSize(Size.Empty);
            ClientSize = new Size(wanted.Width + S(60), wanted.Height + S(48 + 150 + 60));
            MinimumSize = new Size(S(560), S(420));
            var area = Screen.PrimaryScreen.WorkingArea;  // a small screen: the Setup tab scrolls
            Size = new Size(Math.Min(Width, area.Width), Math.Min(Height, area.Height));
            foreach (var pair in new Dictionary<Control, string> { { tia, "TIA Portal version" }, { port, "Port" }, { program, "Program folder" }, { folders, "Project folders" }, { token, "Access token" }, { key, "Authenticator key" }, { code, "Code of the authenticator app" }, { log, "Messages of the setup" }, { bridgeLog, "Log of the bridge" }, { qr, "QR code of the authenticator key" } })
                pair.Key.AccessibleName = pair.Value;
        }

        // one under the other; the last takes what is left
        static TableLayoutPanel Stack(params Control[] parts)
        {
            var all = new TableLayoutPanel { ColumnCount = 1, RowCount = parts.Length, Dock = DockStyle.Fill };
            all.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            for (int i = 0; i < parts.Length; i++)
            {
                all.RowStyles.Add(i == parts.Length - 1 ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.AutoSize));
                all.Controls.Add(parts[i]);
            }
            return all;
        }

        static FlowLayoutPanel Line(params Control[] parts)
        {
            var line = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0), WrapContents = true, Dock = DockStyle.Fill };
            line.Controls.AddRange(parts);
            return line;
        }

        Control BridgePage()
        {
            start.Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold);
            running.Margin = new Padding(3, 4, 3, 6);
            var options = new GroupBox { Text = "For the next start", AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill, Padding = new Padding(8, 4, 8, 6) };
            var free = new Label { Text = "No confirmation for:", AutoSize = true, Margin = new Padding(3, 5, 6, 1) };
            var inside = new TableLayoutPanel { ColumnCount = 1, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill };
            foreach (var line in new Control[] { downloads, editor, plcsimFree, Line(free, opcuaFree, s7Free) }) inside.Controls.Add(line);
            options.Controls.Add(inside);
            every.Margin = new Padding(12, 7, 3, 3);
            return Stack(Line(start, stop, runState), running, options, Line(new Label { Text = "Log", AutoSize = true, Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold), Margin = new Padding(3, 9, 10, 3) }, copyLog, clearLog, every), bridgeLog);
        }

        // ---- what is there already ----
        void ReadSaved()
        {
            var config = Machine.Config();
            Func<string, string> text = name => config.ContainsKey(name) ? Convert.ToString(config[name]) : "";
            if (text("exe") != "") program.Text = Path.GetDirectoryName(text("exe"));
            if (text("root") != "") folders.Text = text("root");
            int number;
            if (int.TryParse(text("port"), out number) && number >= port.Minimum && number <= port.Maximum) { savedPort = number; port.Value = number; }
            tokenText = savedToken = Machine.Secret(Machine.TokenFile);
            keyText = savedKey = Machine.Secret(Machine.KeyFile);
            if (savedToken != "") tokenNote.Text = "In use already.";
            if (savedKey != "") keyNote.Text = "In use already.";
        }

        void ShowSecrets()
        {
            token.Text = showToken.Checked ? tokenText : Dots;
            key.Text = showKey.Checked ? Regex.Replace(keyText, "(.{4})(?!$)", "$1 ") : Dots;
            var old = qr.Image;
            qr.Image = showKey.Checked ? Qr.Picture(Machine.Uri(keyText, "PLC Proof bridge " + Environment.MachineName), S(298)) : null;
            if (old != null) old.Dispose();
            CheckCode();
        }

        void CheckCode()
        {
            string given = code.Text.Replace(" ", "");
            bool fits = false;
            if (given.Length == 6)
                try { fits = Machine.CodeFits(keyText, given); } catch (FormatException) { }
            Say(codeNote, given.Length < 6 ? "" : fits ? "\u2713 It works" : "\u2717 Doesn't match", fits ? Good : Bad);
        }

        static void Say(Label label, string text, Color color) { label.Text = text; label.ForeColor = color; }

        void CheckPort()
        {
            bool used = false;
            try { used = Machine.PortInUse((int)port.Value); } catch (SystemException) { }
            if (used != portUsed) { portUsed = used; if (!used) { answers = false; Running(null); } }
            bool moved = savedPort != 0 && savedPort != port.Value;
            Say(portNote, used ? port.Value == savedPort ? "In use now, probably by the bridge: stop it first" : "\u2717 Another program uses it"
                : moved ? "Change it in the extension and the tunnel too" : "Only this PC reaches it: 127.0.0.1", used ? Bad : Quiet);
            Ready();
        }

        bool portUsed;

        // whether the bridge runs, and whether it is the one of this package: a replaced bridge goes on with its old code until it starts again
        void AskRunning()
        {
            if (example || asking || savedPort == 0 || savedToken == "") { if (!asking && !answers) Running(null); return; }
            asking = true;
            int at = savedPort;
            string with = savedToken;
            new Thread(() =>
            {
                var said = Machine.Running(at, with);
                Later(() => { asking = false; answers = said != null; Running(said); });
            }) { IsBackground = true }.Start();
        }

        void Running(Dictionary<string, object> said)
        {
            if (said == null) { Say(running, savedPort == 0 || savedToken == "" ? "Not installed yet: press Install in Setup" : "Not running", Quiet); Ready(); return; }
            if (said.Count == 0) { Say(running, "\u2717 A bridge runs with another token: stop it where it was started, then start it here", Bad); return; }
            Ready();
            string version = Machine.Text(said, "version"), made = Machine.Text(said, "code");
            if (made == "") Say(running, "\u2717 An old version runs: stop it where it was started, press Install in Setup, then start it here", Bad);
            else if (packageCode != null && made != packageCode) Say(running, "\u2717 " + version + " runs, not the version of this package: stop it, press Install in Setup, then start it here", Bad);
            else Say(running, "\u2713 " + version + " runs" + (packageCode == null ? "" : ", the same as in this package"), Good);
        }

        // Python and the SDK are asked in the background: starting them takes a moment
        public void Look(bool wait = false)
        {
            looked = true;
            var found = Machine.TiaPortals();
            string before = tia.SelectedItem == null ? null : tia.SelectedItem.ToString();
            tia.Items.Clear();
            tia.Items.AddRange(found.Cast<object>().ToArray());
            if (found.Count == 0) tia.Items.Add("No TIA Portal found on this PC");
            tia.SelectedIndex = Math.Max(0, found.FindIndex(t => t.ToString() == before));
            bool member = Machine.InOpennessGroup();
            Say(group, member ? "\u2713 You are in the group \"Siemens TIA Openness\"" : "\u2717 Add yourself to the group \"Siemens TIA Openness\",\nthen sign out and in", member ? Good : Bad);
            Say(python, "Looking\u2026", Quiet);
            Say(sdk, prebuilt ? "Not needed: tia.exe is in this package" : "Looking\u2026", Quiet);
            CheckPort();
            ThreadStart ask = () =>
            {
                string p = Machine.Python(), s = prebuilt ? "" : Machine.DotnetSdk(), c = p == null ? null : Machine.PackageCode(home);
                Action show = () =>
                {
                    pythonFound = p; sdkFound = s; packageCode = c;
                    AskRunning();
                    Say(python, p != null ? "\u2713 " + p : "\u2717 Install Python 3.9 or newer from python.org", p != null ? Good : Bad);
                    if (!prebuilt) Say(sdk, s != null ? "\u2713 " + s : "\u2717 Install the .NET SDK: dotnet.microsoft.com/download", s != null ? Good : Bad);
                    Ready();
                };
                if (wait) show(); else try { BeginInvoke(show); } catch (InvalidOperationException) { }  // closed meanwhile
            };
            if (wait) ask(); else new Thread(ask) { IsBackground = true }.Start();
        }

        string[] Roots() { return folders.Text.Split(';').Select(f => f.Trim()).Where(f => f != "").ToArray(); }

        // what is missing, in words; "" when it can start
        string Missing()
        {
            var version = tia.SelectedItem as TiaVersion;
            if (version == null) return "TIA Portal V" + Machine.OldestTia + " or newer is needed.";
            if (version.Why != "") return version + ".";
            if (pythonFound == null) return "Python is needed.";
            if (sdkFound == null) return "The .NET SDK is needed to make tia.exe.";
            Func<string, bool> full = f => Regex.IsMatch(f, @"^[A-Za-z]:\\") && f.IndexOfAny(Path.GetInvalidPathChars()) < 0;
            if (!full(program.Text.Trim())) return "The program folder must be a full path, such as C:\\Tools\\tia.";
            if (Roots().Length == 0 || !Roots().All(full)) return "The project folders must be full paths, such as C:\\Projects.";
            string kept = Machine.Settings + "\\", tools = program.Text.Trim().TrimEnd('\\') + "\\";
            foreach (string root in Roots().Select(r => r.TrimEnd('\\') + "\\"))
            {
                if (kept.StartsWith(root, StringComparison.OrdinalIgnoreCase)) return "The token would lie inside " + root + ", where the bridge's users can change files.";
                if (tools.StartsWith(root, StringComparison.OrdinalIgnoreCase)) return "The program folder must not be inside " + root + ", where the bridge's users can change files.";
            }
            return "";
        }

        void Ready()
        {
            start.Enabled = !busy && run == null && !answers && savedPort != 0 && savedToken != "" && File.Exists(Machine.ConfigFile);
            stop.Enabled = run != null && !run.Stopping;
            foreach (var option in new[] { downloads, editor, plcsimFree, opcuaFree, s7Free }) option.Enabled = run == null;
            if (busy) return;
            string missing = run != null ? "The bridge runs: stop it before you install." : Missing();
            install.Enabled = missing == "";
            if (missing != "") Say(state, missing, Bad);
            else if (state.ForeColor == Bad) Say(state, "", Quiet);
        }

        // ---- the work ----
        void Install()
        {
            string missing = Missing();
            if (missing != "" || busy || run != null) return;
            log.Clear();
            busy = true;
            foreach (var control in new Control[] { install, start, again, tia, port, program, folders }) control.Enabled = false;
            Say(state, "Installing\u2026 TIA Portal may ask about tia.exe: answer \"Yes to all\".", Quiet);
            try
            {
                Machine.Unblock(home);
                if (tokenText != savedToken) { Machine.WriteSecret(Machine.TokenFile, tokenText); savedToken = tokenText; tokenNote.Text = "Saved."; }
                if (keyText != savedKey) { Machine.WriteSecret(Machine.KeyFile, keyText); savedKey = keyText; keyNote.Text = "Saved."; }
                var version = (TiaVersion)tia.SelectedItem;
                var begin = Machine.Script(Path.Combine(home, "install-bridge.ps1"), "-Destination", program.Text.Trim(), "-Root", string.Join(";", Roots()),
                    "-TiaVersion", version.Number.ToString(), "-Port", ((int)port.Value).ToString());
                begin.UseShellExecute = false;
                begin.CreateNoWindow = true;
                begin.RedirectStandardOutput = begin.RedirectStandardError = true;
                var script = new Process { StartInfo = begin, EnableRaisingEvents = true };
                DataReceivedEventHandler said = (s, e) => { if (e.Data != null) Later(() => log.AppendText(e.Data + Environment.NewLine)); };
                script.OutputDataReceived += said;
                script.ErrorDataReceived += said;
                script.Start();
                script.BeginOutputReadLine();
                script.BeginErrorReadLine();
                new Thread(() => { script.WaitForExit(); int result = script.ExitCode; Later(() => Done(result)); }) { IsBackground = true }.Start();
            }
            catch (Exception error) when (error is SystemException || error is System.ComponentModel.Win32Exception)
            {
                log.AppendText(error.Message + Environment.NewLine);
                Done(1);
            }
        }

        void Later(Action act) { try { BeginInvoke(act); } catch (InvalidOperationException) { } }

        void Done(int result)
        {
            busy = false;
            foreach (var control in new Control[] { again, tia, port, program, folders }) control.Enabled = true;
            var config = Machine.Config();
            if (config.ContainsKey("port")) savedPort = Convert.ToInt32(config["port"]);
            CheckPort();
            if (result == 0) Say(state, "\u2713 Installed. Start it in the tab Bridge.", Good);
            else Say(state, "\u2717 Not finished: the last messages below say why.", Bad);
        }

        // in this window: its log is below the button. Questions about a PLC still open windows of their own
        void StartBridge()
        {
            string free = string.Join(" and ", new[] { opcuaFree, s7Free }.Where(o => o.Checked).Select(o => o.Text));
            if (free != "" && MessageBox.Show(this, "Start without confirmation for " + free + "?\n\nEverybody with the bridge's token can then write values to every PLC it reaches, real ones too, and nobody is asked. "
                + "It holds until the bridge ends.\n\nWithout this, each user can free them in the editor, which a person confirms once.", Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.OK) return;
            try
            {
                if (editor.Checked && savedKey == "") { Machine.WriteSecret(Machine.KeyFile, keyText); savedKey = keyText; keyNote.Text = "Saved."; }
                Note("Starting\u2026");
                run = new BridgeRun(home, Machine.StartOptions(downloads.Checked, editor.Checked, plcsimFree.Checked, opcuaFree.Checked, s7Free.Checked),
                    line => Later(() => { if (every.Checked || !Request.IsMatch(line)) Note(line.Replace("Ctrl+C stops it. ", "")); }), result => Later(() => Ended(result)));
                Say(runState, "\u2713 Started. Closing this window stops it.", Good);
            }
            catch (Exception error) when (error is SystemException || error is IOException || error is System.ComponentModel.Win32Exception) { run = null; Say(runState, error.Message, Bad); }
            Ready();
        }

        void Note(string line)
        {
            if (bridgeLog.TextLength > Kept) bridgeLog.Text = bridgeLog.Text.Substring(bridgeLog.TextLength - Kept / 2);
            bridgeLog.AppendText((Regex.IsMatch(line, @"^\d\d:\d\d:\d\d ") ? "" : DateTime.Now.ToString("HH:mm:ss ")) + line + Environment.NewLine);
        }

        void StopBridge()
        {
            if (run == null || run.Stopping) return;
            Note("Stopping\u2026");
            Say(runState, "Stopping\u2026 TIA Portal is closed first, if the bridge uses it.", Quiet);
            run.Stop();
            Ready();
        }

        void Ended(int result)
        {
            bool asked = run != null && run.Stopping;
            run = null;
            answers = false;
            Note(asked ? "Stopped." : "The bridge ended (exit code " + result + ").");
            Say(runState, asked ? "Stopped." : "\u2717 The bridge ended: the log says why.", asked ? Quiet : Bad);
            Running(null);
            CheckPort();
            if (closing) Close();
        }

        /// <summary>For the tests: what the tab looks like while the bridge runs.</summary>
        public void Example()
        {
            tabs.SelectedTab = bridgePage;
            Say(runState, "\u2713 Started. Closing this window stops it.", Good);
            Say(running, "\u2713 " + packageVersion + " runs, the same as in this package", Good);
            Note("version " + packageVersion + ", code " + packageCode);
            Note("bridge on http://127.0.0.1:8765");
        }
        public void ShowSetup() { tabs.SelectedTab = setupPage; }
    }
}
