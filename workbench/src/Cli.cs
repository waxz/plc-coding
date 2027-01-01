using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Principal;
using Siemens.Engineering;

namespace OpennessCli
{
    internal static class Cli
    {
        private const string Help = @"tia - command line for TIA Portal Openness

  tia <command> [options]

Session
  info                                   installed API, user group, running TIA Portals
  shell                                  read commands from stdin; TIA and the project stay open
  serve                                  the same for programs: JSON in, JSON out (see python/)
  serve --remote --root <dir>[;<dir>]    for a remote program over SSH: no download, paths only
                                         inside the roots, plus 'file put|get|list|delete' (docs/design/siemens-adapter.md)
  serve --remote --allow-download ...    the same, with download passing: for the HTTP bridge with --downloads

Project
  project info                           name, path, PLCs
  project new <directory> <name>         create an empty project
  project archive <directory> <name>     write a compressed archive (.zap21)
  project retrieve <archive> <directory> unpack an archive into a project
  project simulation [on|off]            compile blocks so that PLCSIM accepts them
  project languages [<culture>...]       list the project's languages, after adding these (zh-CN)
  devices                                stations and their modules
  catalog <text>                         search the hardware catalog for type identifiers
  device add <typeIdentifier> <name> [station]
  device plug <typeIdentifier> <name> <slot> [--device <plc>]   add a module to the PLC's rack
  device ip <address> [--mask <mask>] [--device <plc>]          address of the PLC's first interface
  device address <module> <address> [<n>] [--mask <mask>] [--device <plc>]  address of a module's n-th interface
  device type <module> <typeIdentifier> [--device <plc>]          change a module to another version or type
  station save <folder> <name> [<station>...]                     copy stations into a new library
  station load <library.al21> [<station>...]                      add copies of a library's stations
  station cax-export <file.aml> [<station>] | cax-import <file.aml>   hardware as AutomationML
  station addresses <plc>                                         every input and output of a CPU
  station io <plc> [<place>=<Input|Output>=<start>...]            the start addresses of a station's modules
  station gsd <plc>[/<n>] <file.xml> | inspect <plc>[/<n>]        an I-device's GSDML; what Openness offers there
  network list                                                    subnets, IO systems, I-devices, transfer areas
  network devices                                                 drives and remote IO: controller, number, addresses
  network start <device> <n> <address>                            the start of the n-th of those addresses
  network subnet|iosystem|connect <plc>[/<n>] <name> [<number>] [<controller>[/<n>]]   connect a PLC's n-th interface
  network area <plc>[/<n>] <name> <type> <direction> <toPartner> <toLocal> [local|partner:Input|Output:<start>...]
  network connections                                             the S7 connections of every PLC
  network s7 <plc>[/<n>] <partner IP> [<id>] [<rack> <slot>]      one to an unspecified partner, for PUT and GET (id: hex, 100)
  device attribute [<text>] | <name> <value> [--device <plc>]   list or set CPU and module settings
  device setting <item> <name> <value> [--device <plc>]         set a setting of one item: modules share names

PLC software (--device <plc> when the project has more than one; --unit <name> for a software unit)
  units list
  blocks|types|tags|watch list
  blocks|types|tags|watch delete <name>
  blocks number <name> <number>
  blocks renumber <name> <number> [<name> <number>...]   several at once, also when they swap numbers
  blocks|types|tags|watch export <directory> [--name <wildcard>]     one file per object
      [--format xml|sd]                   SimaticML XML (default) or SimaticSD text (blocks, types)
      [--with-offsets]                    XML with what TIA computed, such as byte offsets
  blocks|types|tags|watch import <file or directory>... [--folder <group>]
  source import <file.scl|.stl|.db|.udt>... [--keep]           generate blocks from text sources
  source export <file.scl> <name>... [--with-deps]             text source of blocks or types
  technology list                                              axes, PID controllers and their parameters
  technology set <name> <type> <version> [<parameter>=<value>...] [--folder <group>] [--number <n>]
  compile [--hardware]

Target (changes a PLC)
  interfaces                             download modes, PC interfaces and target interfaces
  download --mode <m> --interface <i> [--number <n>] [--target <t>] --yes
           [--allow-stop] [--no-start] [--hardware] [--changes] [--trust-plc]
           [--answer <question>=<choice>]...   reply to a question TIA asks during the download
  download --list-answers                every question and its choices; connects to nothing
  compare-online --interface <i> [--address <ip>] [--number <n>] [--trust-plc]   project against what the PLC runs
  reach [--address <ip>] [--device <plc>] [--trust-plc]   which PC interfaces reach the PLC (online, then offline)
  upload --address <ip> --interface <i> [--number <n>] [--trust-plc]   station at <ip> into the project
           the PLC password is read from the TIA_PLC_PASSWORD environment variable

Options
  -p, --project <file.ap21>   project to open (or TIA_PROJECT)
  --attach <pid|auto>         use a running TIA Portal instead of starting one
  --ui                        start TIA Portal with its window
  --upgrade                   upgrade an older project on open
  --save | --no-save          default: save only projects this command opened itself

Exit code: 0 done, 1 failed, 2 wrong usage.";

        public static int Run(string[] argv)
        {
            try
            {
                var args = new Args(argv);
                var command = args[0];
                if (command == null || command == "help" || args.Has("help"))
                {
                    Console.WriteLine(Help);
                    return command == null && !args.Has("help") ? 2 : 0;
                }

                using (var session = new Session(args))
                {
                    if (command == "shell") return Shell(session);
                    if (command != "serve") return Execute(session, args);
                    if (args.Has("remote")) Remote.Configure(args);
                    Serve.RunOnStandardStreams(request => Remote.Handle(request) ?? InSession(session, request), Report);
                    return 0;
                }
            }
            catch (Exception e)
            {
                return Report(e);
            }
        }

        private static int Shell(Session session)
        {
            var worst = 0;
            while (true)
            {
                if (!Console.IsInputRedirected) Console.Write("tia> ");
                var line = Console.ReadLine();
                if (line == null) break;
                line = line.Trim();
                if (line.Length == 0 || line.StartsWith("#", StringComparison.Ordinal)) continue;
                if (line == "exit" || line == "quit") break;

                int code;
                try
                {
                    code = InSession(session, new Args(Args.Tokenize(line)));
                }
                catch (Exception e)
                {
                    code = Report(e);
                }

                worst = Math.Max(worst, code);
                // A script stops at its first failure; a person at the prompt carries on.
                if (code != 0 && Console.IsInputRedirected) break;
            }
            return worst;
        }

        /// <summary>One command of 'shell' or 'serve', which share the session of the command line.</summary>
        private static int InSession(Session session, Args args)
        {
            var global = args.OptionNames.FirstOrDefault(o =>
                o == "project" || o == "attach" || o == "ui" || o == "upgrade" || o == "save" || o == "no-save");
            if (global != null) throw new UsageException($"--{global} belongs on the 'tia shell' or 'serve' command line");
            if (args[0] != "help") return Execute(session, args);
            Console.WriteLine(Help);
            return 0;
        }

        private static int Execute(Session session, Args args)
        {
            switch (args[0])
            {
                case "info": return Info();
                case "project": return ProjectCommands.Project(session, args);
                case "devices": return ProjectCommands.Devices(session);
                case "catalog": return ProjectCommands.Catalog(session, args);
                case "station": return StationCommands.Station(session, args);
                case "technology": return TechnologyCommands.Technology(session, args);
                case "network": return NetworkCommands.Network(session, args);
                case "device": return ProjectCommands.Device(session, args);
                case "blocks":
                case "types":
                case "tags":
                case "watch": return SoftwareCommands.Objects(session, args);
                case "units": return SoftwareCommands.Units(session, args);
                case "source": return SoftwareCommands.Source(session, args);
                case "compile": return SoftwareCommands.Compile(session, args);
                case "interfaces": return TargetCommands.Interfaces(session, args);
                case "download": return TargetCommands.Download(session, args);
                case "compare-online": return TargetCommands.CompareOnline(session, args);
                case "reach": return TargetCommands.Reach(session, args);
                case "upload": return TargetCommands.Upload(session, args);
                default: throw new UsageException($"unknown command '{args[0]}' (see 'tia help')");
            }
        }

        private static int Info()
        {
            Console.WriteLine($"Built against Openness {Program.BuiltAgainst()}");
            Console.WriteLine($"Assemblies  {Program.FindApiDirectory() ?? "NOT FOUND"}");

            using (var identity = WindowsIdentity.GetCurrent())
            {
                var member = new WindowsPrincipal(identity).IsInRole(Environment.MachineName + @"\Siemens TIA Openness");
                Console.WriteLine($"User group  {(member ? "in" : "NOT in")} 'Siemens TIA Openness'");
            }

            IList<TiaPortalProcess> processes = TiaPortal.GetProcesses();
            Reply.Data = new
            {
                openness = Program.BuiltAgainst().ToString(),
                processes = processes.Select(p => new
                    { id = p.Id, mode = p.Mode.ToString(), project = p.ProjectPath?.FullName }).ToList()
            };
            Console.WriteLine($"Running     {processes.Count} TIA Portal process(es)");
            foreach (var p in processes)
                Console.WriteLine($"  {p.Id,6}  {p.Mode,-20} {p.ProjectPath?.FullName ?? "(no project)"}");
            return 0;
        }

        /// <summary>
        /// Openness keeps the reason of a failed online or download call in DetailMessageData (and MessageData)
        /// of its exceptions, not in Message. Read by reflection, so that a TIA version without them still builds.
        /// </summary>
        internal static IEnumerable<string> Details(Exception e)
        {
            for (var current = e; current != null; current = current.InnerException)
            {
                // every other text the exception carries (some Openness calls, such as GoOnline, keep their reason there)
                foreach (var property in current.GetType().GetProperties())
                {
                    if (property.PropertyType != typeof(string) || property.GetIndexParameters().Length > 0) continue;
                    if (new[] { "Message", "StackTrace", "Source", "HelpLink" }.Contains(property.Name)) continue;
                    string value;
                    try { value = property.GetValue(current, null) as string; } catch (Exception) { continue; }
                    if (!string.IsNullOrWhiteSpace(value) && !e.Message.Contains(value.Trim()))
                        yield return $"{current.GetType().Name}.{property.Name}: {value.Trim()}";
                }
                if (current.InnerException == null && current != e)
                    yield return $"({current.GetType().FullName})";
            }
            for (var current = e; current != null; current = current.InnerException)
                foreach (var name in new[] { "DetailMessageData", "MessageData" })
                {
                    var items = current.GetType().GetProperty(name)?.GetValue(current, null) as System.Collections.IEnumerable;
                    if (items == null) continue;
                    foreach (var item in items)
                    {
                        var text = item?.GetType().GetProperty("Text")?.GetValue(item, null) as string
                                   ?? item?.GetType().GetProperty("Message")?.GetValue(item, null) as string
                                   ?? item?.ToString();
                        if (!string.IsNullOrWhiteSpace(text) && !e.Message.Contains(text.Trim())) yield return text.Trim();
                    }
                }
        }

        private static int Report(Exception e)
        {
            if (e is UsageException)
            {
                Console.Error.WriteLine("usage: " + e.Message);
                return 2;
            }

            Console.Error.WriteLine("error: " + e.Message.Trim());
            for (var inner = e.InnerException; inner != null; inner = inner.InnerException)
                Console.Error.WriteLine("  " + inner.Message.Trim());
            foreach (var detail in Details(e))
                Console.Error.WriteLine("  " + detail);
            if (e.GetType().Name == "EngineeringSecurityException")
                Console.Error.WriteLine(
                    "Allow this program in the TIA Portal Openness dialog, and check the 'Siemens TIA Openness' user group.");
            return 1;
        }
    }
}
