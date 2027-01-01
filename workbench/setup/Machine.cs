using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace PlcProof.Setup
{
    public class TiaVersion
    {
        public int Number;
        public string Path, Why = "";  // Why: what keeps the bridge from using it; "" for nothing
        public override string ToString() { return "TIA Portal V" + Number + (Why == "" ? "" : ": " + Why); }
    }

    /// <summary>What this PC has, and the bridge's files in %LOCALAPPDATA%\plc-coding (as build-windows.ps1 and
    /// start-bridge.ps1 read them).</summary>
    public static class Machine
    {
        public const int OldestTia = 21;  // Openness in Siemens.Engineering.Base and .Step7: from V21 on
        public static readonly string Settings = Path.Combine(
            Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "plc-coding");
        public static string TokenFile { get { return Path.Combine(Settings, "bridge.token"); } }
        public static string KeyFile { get { return Path.Combine(Settings, "approval.totp"); } }
        public static string ConfigFile { get { return Path.Combine(Settings, "bridge.json"); } }

        public static List<TiaVersion> TiaPortals()
        {
            var found = new List<TiaVersion>();
            using (var hive = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (var all = hive.OpenSubKey(@"SOFTWARE\Siemens\Automation\_InstalledSW"))
                foreach (string name in all == null ? new string[0] : all.GetSubKeyNames())
                {
                    var match = Regex.Match(name, @"^TIAP(\d\d)$", RegexOptions.IgnoreCase);
                    if (!match.Success) continue;
                    using (var key = all.OpenSubKey(name + @"\Global"))
                    {
                        string path = key == null ? null : key.GetValue("Path") as string;
                        if (string.IsNullOrEmpty(path) || !Directory.Exists(path)) continue;
                        var one = new TiaVersion { Number = int.Parse(match.Groups[1].Value), Path = path };
                        if (one.Number < OldestTia) one.Why = "too old, the bridge needs V" + OldestTia;
                        else if (!File.Exists(Path.Combine(path, "PublicAPI", "V" + one.Number, "net48", "Siemens.Engineering.Base.dll"))) one.Why = "installed without Openness";
                        found.Add(one);
                    }
                }
            return found.OrderBy(t => t.Why != "").ThenByDescending(t => t.Number).ToList();
        }

        public static bool InOpennessGroup()
        {
            using (var me = WindowsIdentity.GetCurrent())
                try { return new WindowsPrincipal(me).IsInRole(Environment.MachineName + @"\Siemens TIA Openness"); }
                catch (SystemException) { return false; }  // no such group
        }

        /// <summary>The Python that build-windows.ps1 takes too: "3.12 (py)", or null.</summary>
        public static string Python()
        {
            foreach (string name in new[] { "py", "python" })
            {
                string said = Said(name, (name == "py" ? "-3 " : "") + "-c \"import sys; print('%d.%d' % sys.version_info[:2])\"");
                Version version;
                if (said != null && Version.TryParse(said.Trim(), out version)) return version >= new Version(3, 9) ? version + " (" + name + ")" : null;
            }
            return null;
        }

        public static string DotnetSdk()
        {
            string said = Said("dotnet", "--list-sdks");
            string last = (said ?? "").Split('\n').Select(l => l.Trim()).LastOrDefault(l => l != "");
            return last == null ? null : last.Split(' ')[0];
        }

        static string Said(string program, string arguments)
        {
            try
            {
                using (var run = Process.Start(new ProcessStartInfo(program, arguments) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true }))
                {
                    var reading = run.StandardOutput.ReadToEndAsync();
                    if (!run.WaitForExit(15000)) { run.Kill(); return null; }
                    return run.ExitCode == 0 ? reading.Result : null;
                }
            }
            catch (SystemException) { return null; }  // not there
        }

        public static bool PortInUse(int port)
        {
            return IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(e => e.Port == port && (IPAddress.IsLoopback(e.Address) || e.Address.Equals(IPAddress.Any)));
        }

        /// <summary>What an earlier setup wrote: exe, root, port. Empty when there is none.</summary>
        public static Dictionary<string, object> Config()
        {
            try { return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(ConfigFile)) ?? new Dictionary<string, object>(); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is ArgumentException || e is InvalidOperationException) { return new Dictionary<string, object>(); }
        }

        public static string Secret(string file)
        {
            try { return File.ReadAllText(file).Trim(); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return ""; }
        }

        /// <summary>For this user, SYSTEM and administrators only, from its first byte on.</summary>
        public static void WriteSecret(string file, string text)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            string made = file + ".new";
            File.WriteAllText(made, "");
            var rights = new FileSecurity();
            rights.SetAccessRuleProtection(true, false);
            using (var me = WindowsIdentity.GetCurrent())
                foreach (var who in new[] { me.User, new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null), new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null) })
                    rights.AddAccessRule(new FileSystemAccessRule(who, FileSystemRights.FullControl, AccessControlType.Allow));
            File.SetAccessControl(made, rights);
            File.WriteAllText(made, text + "\n");
            if (File.Exists(file)) File.Delete(file);
            File.Move(made, file);
        }

        static byte[] Random(int count)
        {
            var bytes = new byte[count];
            using (var source = RandomNumberGenerator.Create()) source.GetBytes(bytes);
            return bytes;
        }

        public static string NewToken() { return Convert.ToBase64String(Random(32)).TrimEnd('=').Replace('+', '-').Replace('/', '_'); }

        // ---- the authenticator's key and codes, as bridge/totp.py has them ----
        const string Alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

        public static string NewKey()
        {
            var made = new StringBuilder();
            int held = 0, bits = 0;
            foreach (byte b in Random(20))
                for (held = held << 8 | b, bits += 8; bits >= 5; bits -= 5) made.Append(Alphabet[held >> (bits - 5) & 31]);
            return made.ToString();
        }

        public static string Uri(string key, string label)
        {
            return "otpauth://totp/" + System.Uri.EscapeDataString(label) + "?secret=" + key + "&issuer=plc-coding&digits=6&period=30";
        }

        public static string Code(string key, long step)
        {
            var bytes = new List<byte>();
            int held = 0, bits = 0;
            foreach (char c in key.Replace(" ", "").ToUpperInvariant())
            {
                int value = Alphabet.IndexOf(c);
                if (value < 0) throw new FormatException("not an authenticator key");
                held = held << 5 | value; bits += 5;
                if (bits >= 8) { bytes.Add((byte)(held >> (bits - 8))); bits -= 8; }
            }
            byte[] counter = BitConverter.GetBytes(step);
            if (BitConverter.IsLittleEndian) Array.Reverse(counter);
            using (var hmac = new HMACSHA1(bytes.ToArray()))
            {
                byte[] digest = hmac.ComputeHash(counter);
                int at = digest[19] & 15;
                int number = (digest[at] & 127) << 24 | digest[at + 1] << 16 | digest[at + 2] << 8 | digest[at + 3];
                return (number % 1000000).ToString("D6");
            }
        }

        public static bool CodeFits(string key, string code)
        {
            long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds() / 30;
            return new[] { now - 1, now, now + 1 }.Any(step => Code(key, step) == code.Replace(" ", ""));
        }

        // ---- which bridge: the one in this package, and the one that runs ----
        /// <summary>The version in this package, "" when it says none.</summary>
        public static string PackageVersion(string home)
        {
            try { return Text(Json(File.ReadAllText(Path.Combine(home, "workbench", "python", "release.json"))), "version"); }
            catch (Exception error) when (error is IOException || error is SystemException) { return ""; }
        }

        /// <summary>The fingerprint of this package's bridge, as build_info.py makes it; null without Python.</summary>
        public static string PackageCode(string home)
        {
            string ask = " -B -c \"import sys; sys.path.insert(0, sys.argv[1]); from build_info import code; print(code())\" " + Quote(Path.Combine(home, "workbench", "python"));
            string said = Said("py", "-3" + ask) ?? Said("python", ask);
            return said == null || said.Trim() == "" ? null : said.Trim();
        }

        /// <summary>What the bridge on this PC says of itself: its answer, an empty one when it refuses the token, null when nobody answers.</summary>
        public static Dictionary<string, object> Running(int port, string token)
        {
            try
            {
                var request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + "/v1/health");
                request.Proxy = null;
                request.AllowAutoRedirect = false;
                request.Timeout = request.ReadWriteTimeout = 3000;
                request.Headers["X-Client"] = "{\"id\": \"setup\", \"program\": \"install.exe\"}";  // bridge/identity.py
                request.Headers["Authorization"] = "Bearer " + token;
                using (var reply = request.GetResponse())
                using (var reader = new StreamReader(reply.GetResponseStream()))
                    return Json(reader.ReadToEnd());
            }
            catch (WebException error) { using (var refused = error.Response as HttpWebResponse) return refused != null && refused.StatusCode == HttpStatusCode.Unauthorized ? new Dictionary<string, object>() : null; }
            catch (Exception error) when (error is IOException || error is SystemException) { return null; }
        }

        static Dictionary<string, object> Json(string text) { return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(text) ?? new Dictionary<string, object>(); }
        public static string Text(Dictionary<string, object> from, string name) { return from.ContainsKey(name) ? Convert.ToString(from[name]) : ""; }

        /// <summary>The options of workbench\remote\start-bridge.ps1.</summary>
        public static string[] StartOptions(bool downloads, bool editor, bool plcsimFree, bool opcuaFree, bool s7Free)
        {
            var options = new List<string>();
            if (downloads) options.Add("-Downloads");
            options.AddRange(new[] { "-RemoteApproval", editor ? "totp" : "off", "-Confirm", plcsimFree ? "real" : "all" });
            if (opcuaFree) options.AddRange(new[] { "-OpcUaWrites", "auto" });
            if (s7Free) options.AddRange(new[] { "-S7Writes", "auto" });
            return options.ToArray();
        }

        // ---- running the scripts ----
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool DeleteFile(string name);

        /// <summary>Takes the mark "from the internet" off the package's files: this program was started on purpose.</summary>
        public static void Unblock(string folder)
        {
            foreach (string file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories)) DeleteFile(file + ":Zone.Identifier");
        }

        /// <summary>One argument of a command line, as Windows programs read it.</summary>
        public static string Quote(string text)
        {
            return "\"" + Regex.Replace(Regex.Replace(text, "(\\\\*)\"", "$1$1\\\""), "(\\\\+)$", "$1$1") + "\"";
        }

        public static ProcessStartInfo Script(string file, params string[] arguments)
        {
            return new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File " + Quote(file)
                + string.Concat(arguments.Select(a => " " + (Regex.IsMatch(a, @"^-?\w+$") ? a : Quote(a))))) { WorkingDirectory = Path.GetDirectoryName(file) };
        }
    }
}
