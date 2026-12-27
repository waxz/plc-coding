using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace OpennessCli
{
    /// <summary>
    /// 'serve --remote --root &lt;dir&gt;[;&lt;dir&gt;...]': the session a remote program reaches, normally over SSH
    /// with a forced command (see docs/remote.md). Compared with a local 'serve':
    /// - download is refused: changing a PLC is for a person at this machine;
    /// - every path in a request must lie inside one of the roots, and ".." is refused;
    /// - relative paths are inside the first root, which is the working directory;
    /// - 'file put|get|list|delete' move files in and out of the roots, as one channel needs no scp.
    /// </summary>
    internal static class Remote
    {
        public const long MaxFile = 64L * 1024 * 1024;

        public static bool Enabled { get; private set; }

        /// <summary>
        /// 'serve --remote --allow-download': download passes. Only the HTTP bridge starts serve this way, when
        /// it was started with --downloads; it is the only client of that process, refuses download words
        /// from its own clients, and sends a download only for PLCSIM or after a person confirmed it at the PC.
        /// </summary>
        public static bool AllowDownload { get; private set; }
        public static IReadOnlyList<string> Roots { get; private set; } = new string[0];

        public static void Configure(Args args)
        {
            var roots = (args.Get("root") ?? "").Split(';').Select(r => r.Trim()).Where(r => r.Length > 0)
                .Select(r => Path.GetFullPath(r).TrimEnd('\\', '/') + Path.DirectorySeparatorChar).ToList();
            if (roots.Count == 0) throw new UsageException("serve --remote needs --root <directory>[;<directory>...]");
            if (args.Has("attach")) throw new UsageException("serve --remote starts its own TIA Portal: --attach is not allowed");
            var project = args.Get("project") ?? Environment.GetEnvironmentVariable("TIA_PROJECT");
            if (project != null && Refused(project, roots) != null) throw new UsageException(Refused(project, roots));
            Directory.CreateDirectory(roots[0]);
            Directory.SetCurrentDirectory(roots[0]);
            Roots = roots;
            AllowDownload = args.Has("allow-download");
            Enabled = true;
        }

        /// <summary>Whether a word is a path outside the roots, or climbs with "..". Words that are no path pass.</summary>
        public static string Refused(string word, IReadOnlyList<string> roots)
        {
            if (string.IsNullOrEmpty(word)) return null;
            var parts = word.Split('\\', '/');
            if (parts.Any(p => p == "..")) return $"'{word}': '..' is not allowed in a remote session";
            if (!LooksRooted(word)) return null;
            string full;
            try { full = Path.GetFullPath(word); }
            catch (Exception) { return $"'{word}' is not a valid path"; }
            var inside = roots.Any(r => (full + Path.DirectorySeparatorChar).StartsWith(r, StringComparison.OrdinalIgnoreCase));
            return inside ? null : $"'{word}' is outside the folders this remote session may use";
        }

        private static bool LooksRooted(string word) =>
            (word.Length >= 2 && word[1] == ':') || word.StartsWith("\\", StringComparison.Ordinal) ||
            word.StartsWith("/", StringComparison.Ordinal);

        /// <summary>Null when the request may run as usual; else its exit code (it was answered here).</summary>
        public static int? Handle(Args args)
        {
            if (!Enabled) return null;
            if (args[0] == "download" && !args.Has("list-answers") && !AllowDownload)
                throw new UsageException("download is not available in a remote session: a person downloads at this machine");
            var words = args.Rest(0).Concat(args.OptionNames.Select(o => args.Get(o))).ToList();
            foreach (var word in words)
            {
                var problem = Refused(word, Roots);
                if (problem != null) throw new UsageException(problem);
            }
            if (args[0] != "file") return null;
            var path = Inside(args.Need(2, "path"));
            switch (args[1])
            {
                case "put":
                    var data = Convert.FromBase64String(args.Need(3, "content (base64)"));
                    if (data.Length > MaxFile) throw new UsageException("file too large for a remote session");
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    File.WriteAllBytes(path, data);
                    Reply.Data = new Dictionary<string, object> { { "path", path }, { "bytes", data.Length } };
                    return 0;
                case "get":
                    if (new FileInfo(path).Length > MaxFile) throw new UsageException("file too large for a remote session");
                    Reply.Data = new Dictionary<string, object> { { "path", path }, { "base64", Convert.ToBase64String(File.ReadAllBytes(path)) } };
                    return 0;
                case "list":
                    Reply.Data = Directory.Exists(path)
                        ? Directory.GetFiles(path, "*", SearchOption.AllDirectories).Select(f => f.Substring(path.TrimEnd('\\', '/').Length + 1)).ToList()
                        : new List<string>();
                    return 0;
                case "delete":
                    if (Roots.Any(r => string.Equals(path.TrimEnd('\\', '/') + "\\", r, StringComparison.OrdinalIgnoreCase)))
                        throw new UsageException("a root itself is not deleted");
                    if (Directory.Exists(path)) Directory.Delete(path, true);
                    else if (File.Exists(path)) File.Delete(path);
                    return 0;
                default:
                    throw new UsageException("file put <path> <base64> | get <path> | list <folder> | delete <path>");
            }
        }

        private static string Inside(string word)
        {
            var problem = Refused(word, Roots);
            if (problem != null) throw new UsageException(problem);
            var full = Path.GetFullPath(LooksRooted(word) ? word : Path.Combine(Roots[0], word));
            if (!Roots.Any(r => (full + Path.DirectorySeparatorChar).StartsWith(r, StringComparison.OrdinalIgnoreCase)))
                throw new UsageException($"'{word}' is outside the folders this remote session may use");
            return full;
        }
    }
}
