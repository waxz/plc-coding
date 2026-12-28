using System;
using System.IO;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.SW;

namespace OpennessCli
{
    internal static class ProjectCommands
    {
        public static int Project(Session session, Args args)
        {
            switch (args.Need(1, "project action"))
            {
                case "use":
                {
                    // For a long-lived 'serve': the next command opens this project.
                    session.Use(Path.GetFullPath(args.Need(2, "project file")));
                    return 0;
                }
                case "close":
                {
                    // Closes without saving, so what was only imported or compiled is gone.
                    session.Close();
                    return 0;
                }
                case "info":
                {
                    var project = session.Project;
                    Console.WriteLine($"Name     {project.Name}");
                    Console.WriteLine($"Path     {project.Path.FullName}");
                    Console.WriteLine($"Modified {project.LastModified:u}{(project.IsModified ? " (unsaved changes)" : "")}");
                    Plc.Forget();  // what is there now
                    foreach (var plc in Plc.Known(project))
                        Console.WriteLine($"PLC      {plc.Name}  (station {plc.Device.Name}, {plc.Cpu.TypeIdentifier})");
                    Reply.Data = new
                    {
                        name = project.Name,
                        path = project.Path.FullName,
                        modified = project.IsModified,
                        plcs = Plc.Known(project).Select(p => new
                            { name = p.Name, station = p.Device.Name, type_identifier = p.Cpu.TypeIdentifier }).ToList()
                    };
                    return 0;
                }
                case "new":
                {
                    var directory = new DirectoryInfo(Path.GetFullPath(args.Need(2, "directory")));
                    var name = args.Need(3, "project name");
                    session.Adopt(session.Portal.Projects.Create(directory, name));
                    Console.WriteLine(session.Project.Path.FullName);
                    Reply.Data = session.Project.Path.FullName;
                    return 0;
                }
                case "languages":
                {
                    // Texts in a language the project does not have are refused at import.
                    var languages = session.Project.LanguageSettings;
                    var wanted = args.Rest(2);
                    foreach (var culture in wanted)
                    {
                        if (languages.ActiveLanguages.Any(l => l.Culture.Name.Equals(culture, StringComparison.OrdinalIgnoreCase))) continue;
                        languages.ActiveLanguages.Add(
                            languages.Languages.FirstOrDefault(l => l.Culture.Name.Equals(culture, StringComparison.OrdinalIgnoreCase))
                            ?? throw new InvalidOperationException($"TIA Portal has no project language {culture}"));
                    }
                    if (wanted.Count > 0) session.Changed();
                    var active = languages.ActiveLanguages.Select(l => l.Culture.Name).ToList();
                    Console.WriteLine(string.Join("\n", active));
                    Reply.Data = active;
                    return 0;
                }
                case "archive":
                {
                    var directory = new DirectoryInfo(Path.GetFullPath(args.Need(2, "directory")));
                    var name = args.Need(3, "archive name");
                    if (!name.Contains(".")) name += ".zap" + Program.BuiltAgainst().Major;
                    var project = session.Project;
                    if (project.IsModified)
                        throw new InvalidOperationException("The project has unsaved changes; save it first");
                    directory.Create();
                    project.Archive(directory, name, ProjectArchivationMode.Compressed);
                    Console.WriteLine(Path.Combine(directory.FullName, name));
                    Reply.Data = Path.Combine(directory.FullName, name);
                    return 0;
                }
                case "retrieve":
                {
                    var archive = new FileInfo(Path.GetFullPath(args.Need(2, "archive")));
                    var directory = new DirectoryInfo(Path.GetFullPath(args.Need(3, "directory")));
                    session.Adopt(args.Has("upgrade")
                        ? session.Portal.Projects.RetrieveWithUpgrade(archive, directory)
                        : session.Portal.Projects.Retrieve(archive, directory));
                    Console.WriteLine(session.Project.Path.FullName);
                    Reply.Data = session.Project.Path.FullName;
                    return 0;
                }
                case "save":
                {
                    // For callers that open with --no-save and save only once everything worked.
                    session.Project.Save();
                    Console.WriteLine("Saved.");
                    return 0;
                }
                case "simulation":
                {
                    // PLCSIM only takes blocks compiled with this on.
                    var settings = session.Project.GetService<PlcSimulationSettingsProvider>()
                                   ?? throw new InvalidOperationException("This project has no simulation setting");
                    var state = args[2];
                    if (state == null)
                    {
                        Console.WriteLine(settings.IsSimulationDuringBlockCompilationEnabled ? "on" : "off");
                        Reply.Data = new { enabled = settings.IsSimulationDuringBlockCompilationEnabled };
                        return 0;
                    }
                    if (state != "on" && state != "off") throw new UsageException("project simulation [on|off]");
                    settings.IsSimulationDuringBlockCompilationEnabled = state == "on";
                    Console.WriteLine($"Simulation during block compilation: {state}");
                    session.Changed();
                    return 0;
                }
                default:
                    throw new UsageException("project info|new|archive|retrieve|save|simulation|languages");
            }
        }

        public static int Devices(Session session)
        {
            foreach (var device in Plc.Devices(session.Project))
            {
                Console.WriteLine($"{device.Name}  [{device.TypeIdentifier}]");
                foreach (var item in Plc.Items(device.DeviceItems).Where(i => !string.IsNullOrEmpty(i.TypeIdentifier)))
                    Console.WriteLine($"  {item.Name,-30} {item.TypeIdentifier}");
            }
            Reply.Data = Plc.Devices(session.Project).Select(d => new
            {
                name = d.Name,
                type_identifier = d.TypeIdentifier,
                items = Plc.Items(d.DeviceItems).Where(i => !string.IsNullOrEmpty(i.TypeIdentifier))
                    .Select(i => new
                    {
                        name = i.Name, type_identifier = i.TypeIdentifier, slot = i.PositionNumber,
                        addresses = Addresses(i)
                    }).ToList()
            }).ToList();
            return 0;
        }

        /// <summary>The IP addresses of a module's own interfaces (those of its sub-modules).</summary>
        private static object Addresses(Siemens.Engineering.HW.DeviceItem module)
        {
            var found = new System.Collections.Generic.List<object>();
            foreach (var item in Plc.Items(module.DeviceItems))
            {
                var network = item.GetService<NetworkInterface>();
                if (network == null) continue;
                foreach (var node in network.Nodes)
                {
                    try
                    {
                        found.Add(new
                        {
                            port = item.Name,
                            address = Convert.ToString(node.GetAttribute("Address")),
                            mask = Convert.ToString(node.GetAttribute("SubnetMask"))
                        });
                    }
                    catch (EngineeringException) { }  // a node without IP, such as PROFIBUS
                }
            }
            return found;
        }

        public static int Catalog(Session session, Args args)
        {
            var entries = session.Portal.HardwareCatalog.Find(args.Need(1, "search text"));
            var found = entries.Select(e => new { type_identifier = e.TypeIdentifier, name = e.TypeName }).ToList();
            foreach (var entry in found) Console.WriteLine($"{entry.type_identifier,-50} {entry.name}");
            Console.Error.WriteLine($"{found.Count} entries");
            Reply.Data = found;
            return 0;
        }

        public static int Device(Session session, Args args)
        {
            switch (args.Need(1, "device action"))
            {
                case "add":
                {
                    var type = args.Need(2, "type identifier, e.g. OrderNumber:6ES7 516-3AP03-0AB0/V3.1");
                    var name = args.Need(3, "name");
                    var station = args[4] ?? name + "_station";
                    session.Project.Devices.CreateWithItem(type, name, station);
                    Plc.Forget();
                    Console.WriteLine($"Added {name} (station {station})");
                    session.Changed();
                    return 0;
                }
                case "plug":
                {
                    var type = args.Need(2, "type identifier of the module");
                    var name = args.Need(3, "module name");
                    if (!int.TryParse(args.Need(4, "slot number"), out var slot))
                        throw new UsageException("the slot is a number");
                    var plc = Plc.Find(session.Project, args.Get("device"));
                    var rail = plc.Device.DeviceItems.FirstOrDefault(i => i.CanPlugNew(type, name, slot))
                               ?? throw new InvalidOperationException(
                                   $"{type} cannot be plugged into slot {slot} of {plc.Device.Name}");
                    rail.PlugNew(type, name, slot);
                    Console.WriteLine($"Plugged {name} into slot {slot}");
                    session.Changed();
                    return 0;
                }
                case "ip":
                {
                    var address = args.Need(2, "IP address");
                    var plc = Plc.Find(session.Project, args.Get("device"));
                    // The first interface of the station with a node is the CPU's X1.
                    var node = Plc.Items(plc.Device.DeviceItems)
                                   .Select(i => i.GetService<NetworkInterface>())
                                   .Where(n => n != null)
                                   .SelectMany(n => n.Nodes)
                                   .FirstOrDefault()
                               ?? throw new InvalidOperationException($"{plc.Name} has no network interface");
                    node.SetAttribute("Address", address);
                    if (args.Get("mask") != null) node.SetAttribute("SubnetMask", args.Get("mask"));
                    Console.WriteLine($"{plc.Name} {node.Name}: {node.GetAttribute("Address")}");
                    session.Changed();
                    return 0;
                }
                case "address":
                    return Address(session, args);
                case "type":
                {
                    // Another version or CPU of a kind TIA Portal can change this one to; the configuration stays.
                    var name = args.Need(2, "module");
                    var type = args.Need(3, "type identifier");
                    var plc = Plc.Find(session.Project, args.Get("device"));
                    var modules = Plc.Items(plc.Device.DeviceItems)
                        .Where(i => i.Name == name && !string.IsNullOrEmpty(i.TypeIdentifier)).ToList();
                    if (modules.Count != 1)
                        throw new InvalidOperationException($"{modules.Count} modules of {plc.Device.Name} are named {name}");
                    modules[0].ChangeType(type);
                    Plc.Forget();
                    Console.WriteLine($"{name}: {type}");
                    session.Changed();
                    return 0;
                }
                case "attribute":
                    return Attribute(session, args);
                case "setting":
                    return Setting(session, args);
                default:
                    throw new UsageException("device add|plug|ip|address|type|attribute|setting");
            }
        }

        /// <summary>The address of one module's interface, such as a communication module's beside the CPU's.</summary>
        private static int Address(Session session, Args args)
        {
            var name = args.Need(2, "module");
            var address = args.Need(3, "IP address");
            if (!int.TryParse(args[4] ?? "1", out var number) || number < 1)
                throw new UsageException("the interface is a number from 1");
            var plc = Plc.Find(session.Project, args.Get("device"));
            var modules = Plc.Items(plc.Device.DeviceItems).Where(i => i.Name == name).ToList();
            if (modules.Count != 1)
                throw new InvalidOperationException($"{modules.Count} modules of {plc.Device.Name} are named {name}");
            var node = Plc.Items(modules[0].DeviceItems)
                           .Select(i => i.GetService<NetworkInterface>())
                           .Where(n => n != null)
                           .SelectMany(n => n.Nodes)
                           .Skip(number - 1).FirstOrDefault()
                       ?? throw new InvalidOperationException($"{name} has no network interface {number}");
            node.SetAttribute("Address", address);
            if (args.Get("mask") != null) node.SetAttribute("SubnetMask", args.Get("mask"));
            Console.WriteLine($"{name} {node.Name}: {node.GetAttribute("Address")}");
            session.Changed();
            return 0;
        }

        /// <summary>Sets one setting of one item of the PLC's station: many items share setting names.</summary>
        private static int Setting(Session session, Args args)
        {
            var itemName = args.Need(2, "item, as 'device attribute' lists it");
            var name = args.Need(3, "setting");
            var value = args.Need(4, "value");
            var plc = Plc.Find(session.Project, args.Get("device"));
            var items = Plc.Items(plc.Device.DeviceItems).Where(i => i.Name == itemName)
                .Where(i => ((IEngineeringObject)i).GetAttributeInfos().Any(a => a.Name == name)).ToList();
            if (items.Count == 0) throw new InvalidOperationException($"{itemName} has no setting {name}");
            if (items.Count > 1)
                throw new InvalidOperationException($"{items.Count} items are named {itemName} and have {name}: rename them in TIA Portal first");
            var item = items[0];
            Set(item, name, value);
            var current = item.GetAttribute(name);
            session.Changed();
            Console.WriteLine($"{item.Name,-24} {name} = {current}");
            Reply.Data = new System.Collections.Generic.List<object>
            {
                new { item = item.Name, name, value = Convert.ToString(current, System.Globalization.CultureInfo.InvariantCulture),
                      boolean = current is bool, writable = true }
            };
            return 0;
        }

        private static void Set(Siemens.Engineering.HW.DeviceItem item, string name, string value)
        {
            var type = item.GetAttribute(name)?.GetType() ?? typeof(string);
            item.SetAttribute(name, type.IsEnum
                ? Enum.Parse(type, value, true)
                : Convert.ChangeType(value, type, System.Globalization.CultureInfo.InvariantCulture));
        }

        /// <summary>Lists the settings of the PLC station whose name contains a text, or sets one.</summary>
        private static int Attribute(Session session, Args args)
        {
            var wanted = args[2] ?? "";
            var value = args[3];
            var plc = Plc.Find(session.Project, args.Get("device"));
            if (value != null)  // by name alone only where one item has it: it was set on every item before
            {
                var having = Plc.Items(plc.Device.DeviceItems)
                    .Where(i => ((IEngineeringObject)i).GetAttributeInfos()
                        .Any(a => a.Name.Equals(wanted, StringComparison.OrdinalIgnoreCase)))
                    .Select(i => i.Name).ToList();
                if (having.Count > 1)
                    throw new InvalidOperationException($"{having.Count} items have {wanted} ({string.Join(", ", having.Take(6))}): " +
                                                        "use 'device setting <item> <name> <value>'");
            }
            var found = 0;
            var listed = new System.Collections.Generic.List<object>();
            foreach (var item in Plc.Items(plc.Device.DeviceItems))
            foreach (var info in ((IEngineeringObject)item).GetAttributeInfos())
            {
                var match = value == null
                    ? info.Name.IndexOf(wanted, StringComparison.OrdinalIgnoreCase) >= 0
                    : info.Name.Equals(wanted, StringComparison.OrdinalIgnoreCase);
                if (!match) continue;
                object current;
                try { current = item.GetAttribute(info.Name); }
                catch (EngineeringException) { continue; }
                if (value != null)
                {
                    Set(item, info.Name, value);
                    current = item.GetAttribute(info.Name);
                    session.Changed();
                }
                Console.WriteLine($"{item.Name,-24} {info.Name} = {current}");
                if (current == null || current is string || current is bool || current is Enum || current is int
                    || current is uint || current is long || current is ulong || current is double)
                    listed.Add(new
                    {
                        item = item.Name, name = info.Name, value = Convert.ToString(current, System.Globalization.CultureInfo.InvariantCulture),
                        boolean = current is bool,
                        writable = (info.AccessMode & EngineeringAttributeAccessMode.Write) != 0
                    });
                found++;
            }
            if (found == 0) throw new InvalidOperationException($"No setting matches '{wanted}'");
            Reply.Data = listed;
            return 0;
        }
    }
}
