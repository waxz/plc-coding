using System;
using System.Collections.Generic;
using System.Linq;
using System.Security;
using Siemens.Engineering;
using Siemens.Engineering.Compare;
using Siemens.Engineering.Connection;
using Siemens.Engineering.Online;
using Siemens.Engineering.Download;
using Siemens.Engineering.Online.Configurations;
using Siemens.Engineering.Upload;
using Siemens.Engineering.Upload.Configurations;

namespace OpennessCli
{
    /// <summary>Commands that reach a PLC or PLCSIM.</summary>
    internal static class TargetCommands
    {
        private static DownloadProvider Provider(Session session, Args args)
        {
            var plc = Plc.Find(session.Project, args.Get("device"));
            return plc.Cpu.GetService<DownloadProvider>()
                   ?? throw new InvalidOperationException($"{plc.Name} offers no download (R/H systems are not supported)");
        }

        public static int Interfaces(Session session, Args args)
        {
            var found = new List<object>();
            Reply.Data = found;
            foreach (var mode in Provider(session, args).Configuration.Modes)
            {
                Console.WriteLine($"mode \"{mode.Name}\"");
                foreach (var pc in mode.PcInterfaces)
                {
                    Console.WriteLine($"  interface \"{pc.Name}\" number {pc.Number}");
                    found.Add(new
                    {
                        mode = mode.Name, name = pc.Name, number = pc.Number,
                        targets = pc.TargetInterfaces.Select(i => i.Name).ToList()
                    });
                    foreach (var target in pc.TargetInterfaces)
                        Console.WriteLine($"    target \"{target.Name}\"");
                }
            }
            return 0;
        }

        public static int Download(Session session, Args args)
        {
            if (args.Has("list-answers"))
            {
                Answers.List();
                return 0;
            }

            // A download is for a person, never for an AI agent (python/human_only.py has the same rule).
            // Claude Code marks its shells and what they start with CLAUDECODE. This guards against
            // mistakes, not attackers; .claude/settings.json denies the command as well.
            if (!string.IsNullOrEmpty(Environment.GetEnvironmentVariable("CLAUDECODE")))
                throw new UsageException("download changes a PLC and is for a person only: refused because CLAUDECODE " +
                                         "is set (an AI agent started this process). Run it yourself, or download in TIA Portal.");

            var answers = new Answers(args);
            var modeName = args.NeedOption("mode");
            var interfaceName = args.NeedOption("interface");
            if (!int.TryParse(args.Get("number", "1"), out var number)) throw new UsageException("--number takes a number");
            if (!args.Has("yes"))
                throw new UsageException("download changes a PLC: check the target, then add --yes");

            var provider = Provider(session, args);
            var configuration = provider.Configuration;
            var mode = configuration.Modes.Find(modeName)
                       ?? throw new InvalidOperationException($"No mode '{modeName}' (see 'interfaces')");
            var pc = mode.PcInterfaces.Find(interfaceName, number)
                     ?? throw new InvalidOperationException($"No interface '{interfaceName}' number {number} (see 'interfaces')");
            var targetName = args.Get("target");
            var targets = pc.TargetInterfaces.ToList();
            var target = targetName == null
                ? (targets.Count == 1 ? targets[0] : throw new UsageException(
                    "choose --target: " + string.Join(", ", targets.Select(t => $"\"{t.Name}\""))))
                : targets.FirstOrDefault(t => t.Name == targetName)
                  ?? throw new InvalidOperationException($"No target interface '{targetName}'");

            var options = args.Has("changes") ? DownloadOptions.SoftwareOnlyChanges : DownloadOptions.Software;
            if (args.Has("hardware")) options |= DownloadOptions.Hardware;

            OnlineConfigurationDelegate trust =
                online => Legitimate(online, Answers.Password(null), args.Has("trust-plc"));
            configuration.OnlineLegitimation += trust;

            DownloadResult result;
            try { result = provider.Download(target, answers.Answer, answers.Answer, options); }
            finally { configuration.OnlineLegitimation -= trust; }

            var messages = new List<object>();
            Print(result.Messages, 0, messages);
            Reply.Data = new
            {
                state = result.State.ToString(),
                errors = result.ErrorCount,
                warnings = result.WarningCount,
                messages
            };
            Console.WriteLine($"{result.State}: {result.ErrorCount} error(s), {result.WarningCount} warning(s)");
            answers.Report();
            return result.ErrorCount == 0 ? 0 : 1;
        }

        /// <summary>Compares the project's program with the one the PLC runs; neither is changed.</summary>
        public static int CompareOnline(Session session, Args args)
        {
            var plc = Plc.Find(session.Project, args.Get("device"));
            var online = plc.Cpu.GetService<OnlineProvider>()
                         ?? throw new InvalidOperationException($"{plc.Name} offers no online connection");
            var interfaceName = args.NeedOption("interface");
            if (!int.TryParse(args.Get("number", "1"), out var number)) throw new UsageException("--number takes a number");
            var configuration = online.Configuration;
            var modeName = args.Get("mode", "PN/IE");
            var mode = configuration.Modes.Find(modeName)
                       ?? throw new InvalidOperationException($"No mode '{modeName}' (see 'interfaces')");
            var pc = mode.PcInterfaces.Find(interfaceName, number)
                     ?? throw new InvalidOperationException(
                         "No such interface; there are: " + string.Join(", ", mode.PcInterfaces.Select(i => $"\"{i.Name}\"")));
            var targets = pc.TargetInterfaces.ToList();
            var targetName = args.Get("target");
            var target = targets.FirstOrDefault(t => targetName == null || t.Name == targetName)
                         ?? throw new InvalidOperationException($"No target interface '{targetName}'");
            configuration.ApplyConfiguration(target);
            OnlineConfigurationDelegate trust =
                connection => Legitimate(connection, Answers.Password(null), args.Has("trust-plc"));
            configuration.OnlineLegitimation += trust;
            try
            {
                // at the address given, not the one the project holds: it is that PLC which gets monitored
                var address = args.Get("address");
                var state = address == null
                    ? online.GoOnline()
                    : online.GoOnline(pc.Addresses.Find(address) ?? pc.Addresses.Create(address));
                if (state != OnlineState.Online)
                    throw new InvalidOperationException($"Could not go online with the PLC: {state}");
                var differences = new List<object>();
                Differences(plc.Software.CompareToOnline().RootElement, "", differences);
                Reply.Data = new { identical = differences.Count == 0, differences };
                Console.WriteLine(differences.Count == 0 ? "Project and PLC are identical."
                    : $"{differences.Count} difference(s) between project and PLC.");
                return 0;
            }
            finally
            {
                configuration.OnlineLegitimation -= trust;
                if (online.State != OnlineState.Offline) online.GoOffline();
            }
        }

        /// <summary>
        /// Which PC interfaces reach the PLC: for each one the download configuration offers (mode PN/IE),
        /// go online at the address and offline again. Reads nothing and changes nothing on the PLC.
        /// </summary>
        public static int Reach(Session session, Args args)
        {
            var plc = Plc.Find(session.Project, args.Get("device"));
            var online = plc.Cpu.GetService<OnlineProvider>()
                         ?? throw new InvalidOperationException($"{plc.Name} offers no online connection");
            var configuration = online.Configuration;
            var modeName = args.Get("mode", "PN/IE");
            var mode = configuration.Modes.Find(modeName)
                       ?? throw new InvalidOperationException($"No mode '{modeName}' (see 'interfaces')");
            var address = args.Get("address");
            var results = new List<object>();
            OnlineConfigurationDelegate trust =
                connection => Legitimate(connection, Answers.Password(null), args.Has("trust-plc"));
            configuration.OnlineLegitimation += trust;
            try
            {
                foreach (var pc in mode.PcInterfaces)
                {
                    var target = pc.TargetInterfaces.FirstOrDefault();
                    string state, reason = "";
                    if (target == null)
                    {
                        results.Add(new { @interface = pc.Name, number = pc.Number, reached = false, state = "no target interface", reason });
                        continue;
                    }
                    try
                    {
                        configuration.ApplyConfiguration(target);
                        var reached = address == null
                            ? online.GoOnline()
                            : online.GoOnline(pc.Addresses.Find(address) ?? pc.Addresses.Create(address));
                        state = reached.ToString();
                    }
                    catch (Exception e)
                    {
                        state = "failed";
                        reason = string.Join(" | ", new[] { e.Message.Trim() }.Concat(Cli.Details(e)));
                    }
                    finally
                    {
                        try { if (online.State != OnlineState.Offline) online.GoOffline(); } catch (Exception) { }
                    }
                    var ok = state == OnlineState.Online.ToString();
                    Console.WriteLine($"{(ok ? "reached " : "no      ")} {pc.Name} [{pc.Number}]  {state} {reason}".TrimEnd());
                    results.Add(new { @interface = pc.Name, number = pc.Number, reached = ok, state, reason });
                }
            }
            finally
            {
                configuration.OnlineLegitimation -= trust;
            }
            Reply.Data = new { device = plc.Name, address, interfaces = results };
            return 0;
        }

        /// <summary>The objects (not the folders) that are not the same on both sides.</summary>
        private static void Differences(CompareResultElement element, string path, List<object> found)
        {
            var state = element.ComparisonResult;
            // the side that lacks the object is named "Does not exist" or nothing: take the other one
            var name = state == CompareResultState.LeftMissing || string.IsNullOrEmpty(element.LeftName)
                ? element.RightName : element.LeftName;
            if (element.Elements.Count == 0 &&
                (state == CompareResultState.ObjectsDifferent || state == CompareResultState.LeftMissing ||
                 state == CompareResultState.RightMissing))
            {
                Console.WriteLine($"{state}: {path}{name}");
                found.Add(new { name, path, state = state.ToString() });
            }
            foreach (var child in element.Elements) Differences(child, path + name + "/", found);
        }

        /// <summary>Reads the station at an address into the open project; the PLC is only read.</summary>
        public static int Upload(Session session, Args args)
        {
            var address = args.NeedOption("address");
            var interfaceName = args.NeedOption("interface");
            if (!int.TryParse(args.Get("number", "1"), out var number)) throw new UsageException("--number takes a number");
            var provider = ((IEngineeringServiceProvider)session.Project).GetService<StationUploadProvider>()
                           ?? throw new InvalidOperationException("This project offers no upload from a station");
            var modeName = args.Get("mode", "PN/IE");
            var mode = provider.Configuration.Modes.Find(modeName)
                       ?? throw new InvalidOperationException($"No mode '{modeName}'");
            var pc = mode.PcInterfaces.Find(interfaceName, number)
                     ?? throw new InvalidOperationException(
                         "No such interface; there are: " + string.Join(", ", mode.PcInterfaces.Select(i => $"\"{i.Name}\"")));
            var target = pc.Addresses.Find(address) ?? pc.Addresses.Create(address);

            OnlineConfigurationDelegate trust =
                online => Legitimate(online, Answers.Password(null), args.Has("trust-plc"));
            provider.Configuration.OnlineLegitimation += trust;

            Plc.Forget();
            UploadResult result;
            try
            {
                result = provider.StationUpload(target, configuration =>
                {
                    if (configuration is UploadPasswordConfiguration secret && Answers.Password(null) != null)
                        secret.SetPassword(Answers.Password(null));
                });
            }
            finally { provider.Configuration.OnlineLegitimation -= trust; }
            var messages = new List<object>();
            Print(result.Messages, messages);
            Reply.Data = new
            {
                state = result.State.ToString(),
                errors = result.ErrorCount,
                warnings = result.WarningCount,
                messages
            };
            Console.WriteLine($"{result.State}: {result.ErrorCount} error(s), {result.WarningCount} warning(s)");
            return result.ErrorCount == 0 ? 0 : 1;
        }

        private static void Print(UploadResultMessageComposition messages, List<object> all)
        {
            foreach (var message in messages)
            {
                if (!string.IsNullOrEmpty(message.Message))
                {
                    Console.WriteLine($"{message.State}: {message.Message}");
                    all.Add(new { state = message.State.ToString(), text = message.Message });
                }
                Print(message.Messages, all);
            }
        }

        private static void Legitimate(OnlineConfiguration online, SecureString password, bool trust)
        {
            switch (online)
            {
                case TlsVerificationConfiguration tls:
                    Console.Error.WriteLine($"PLC certificate of {tls.PlcName}: {tls.VerificationInfo}");
                    if (trust) tls.CurrentSelection = TlsVerificationConfigurationSelection.Trusted;
                    else Console.Error.WriteLine("Not trusted; pass --trust-plc after checking the certificate.");
                    break;
                case OnlinePasswordConfiguration protectedAccess when password != null:
                    protectedAccess.SetPassword(password);
                    break;
            }
        }

        private static void Print(DownloadResultMessageComposition messages, int depth, List<object> all)
        {
            foreach (var message in messages)
            {
                if (!string.IsNullOrEmpty(message.Message))
                {
                    Console.WriteLine($"{new string(' ', depth * 2)}{message.State}: {message.Message}");
                    all.Add(new { state = message.State.ToString(), text = message.Message, depth });
                }
                Print(message.Messages, depth + 1, all);
            }
        }
    }
}
