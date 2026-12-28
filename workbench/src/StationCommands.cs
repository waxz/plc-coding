using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.Cax;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.Library;

namespace OpennessCli
{
    /// <summary>
    /// Whole stations, for what single settings do not reach (an S7-1200's I-device transfer areas): copied
    /// through a library, exchanged as AutomationML, or an I-device's description as GSDML.
    /// </summary>
    internal static class StationCommands
    {
        public static int Station(Session session, Args args)
        {
            switch (args.Need(1, "station action"))
            {
                case "save": return Save(session, args);
                case "load": return Load(session, args);
                case "cax-export":
                {
                    var file = NewFile(args.Need(2, "file.aml"));
                    var cax = Cax(session);
                    var done = args[3] == null
                        ? cax.Export(session.Project, file)
                        : cax.Export(Named(session, args[3]), file);
                    file.Refresh();
                    if (!file.Exists) throw new InvalidOperationException($"TIA Portal wrote no {file.Name} ({done})");
                    Console.WriteLine($"{file.FullName} ({done})");
                    Reply.Data = file.FullName;
                    return 0;
                }
                case "cax-import":
                {
                    var file = new FileInfo(Path.GetFullPath(args.Need(2, "file.aml")));
                    var done = Cax(session).Import(file, CaxImportOptions.MoveToParkingLot);
                    Plc.Forget();
                    Console.WriteLine($"Imported ({done})");
                    session.Changed();
                    return 0;
                }
                case "gsd":
                {
                    var file = NewFile(args.Need(3, "file.xml"));
                    var item = NetworkCommands.Item(session, args.Need(2, "PLC"));
                    var provider = item.GetService<GsdExportProvider>()
                                   ?? throw new InvalidOperationException($"{item.Name} has no GSD export");
                    provider.Export(file, args[4] ?? "IDevice", "");
                    Console.WriteLine(file.FullName);
                    Reply.Data = file.FullName;
                    return 0;
                }
                case "addresses":
                {
                    // All inputs and outputs of a CPU, also those of its I-devices' transfer areas.
                    var name = args.Need(2, "PLC");
                    var plc = Plc.Find(session.Project, name);
                    var found = Plc.Items(plc.Device.DeviceItems)
                        .Select(i => new { item = i.Name, controller = i.GetService<AddressController>() })
                        .Where(i => i.controller != null)
                        .Select(i => new { i.item, addresses = NetworkCommands.Addresses(i.controller.RegisteredAddresses) }).ToList();
                    Reply.Data = found;
                    Console.WriteLine($"{found.Count} address controller(s)");
                    return 0;
                }
                case "io": return Io(session, args);
                case "inspect":
                {
                    var item = NetworkCommands.Item(session, args.Need(2, "PLC"));
                    var found = new[] { item }.Concat(Plc.Items(item.DeviceItems)).Select(Describe).ToList();
                    found.Add(Describe(item.GetService<NetworkInterface>()));
                    Reply.Data = found;
                    Console.WriteLine($"{found.Count} objects");
                    return 0;
                }
                default:
                    throw new UsageException("station save|load|cax-export|cax-import|gsd|addresses|io|inspect");
            }
        }

        /// <summary>station save folder name [device...]: a new library with a copy of each station (default: all).</summary>
        private static int Save(Session session, Args args)
        {
            var folder = new DirectoryInfo(Path.GetFullPath(args.Need(2, "folder")));
            var name = args.Need(3, "library name");
            var wanted = args.Rest(4);
            var devices = wanted.Count == 0
                ? Plc.Devices(session.Project).ToList()
                : wanted.Select(w => Named(session, w)).ToList();
            folder.Create();
            var library = session.Portal.GlobalLibraries.Create<UserGlobalLibrary>(folder, name);
            var saved = new List<string>();
            var failed = new List<object>();
            try
            {
                foreach (var device in devices)
                {
                    try { saved.Add(library.MasterCopyFolder.MasterCopies.Create(device).Name); }
                    catch (EngineeringException error) { failed.Add(new { device = device.Name, error = error.Message }); }
                }
                library.Save();
            }
            finally { library.Close(); }
            Console.WriteLine($"{saved.Count} station(s) saved, {failed.Count} failed");
            Reply.Data = new { saved, failed };
            return 0;
        }

        /// <summary>station load library.al21 [device...]: adds copies of the library's stations to the project.</summary>
        private static int Load(Session session, Args args)
        {
            var file = new FileInfo(Path.GetFullPath(args.Need(2, "library file")));
            var wanted = args.Rest(3);
            var library = session.Portal.GlobalLibraries.Open(file, OpenMode.ReadOnly);
            var loaded = new List<string>();
            var failed = new List<object>();
            try
            {
                foreach (var copy in library.MasterCopyFolder.MasterCopies.Where(c => wanted.Count == 0 || wanted.Contains(c.Name)).ToList())
                {
                    try { loaded.Add(session.Project.Devices.CreateFrom(copy).Name); }
                    catch (EngineeringException error) { failed.Add(new { device = copy.Name, error = error.Message }); }
                }
            }
            finally { library.Close(); }
            Plc.Forget();
            if (loaded.Count > 0) session.Changed();
            Console.WriteLine($"{loaded.Count} station(s) added, {failed.Count} failed");
            Reply.Data = new { loaded, failed };
            return 0;
        }

        /// <summary>
        /// station io plc [place=Input|Output=start...]: where the station's modules start, after setting these. A
        /// place is the slot numbers from the rack down, as names depend on the language of TIA Portal.
        /// </summary>
        private static int Io(Session session, Args args)
        {
            var station = Plc.Find(session.Project, args.Need(2, "PLC")).Device;
            var wanted = args.Rest(3).Select(w => w.Split('=')).ToList();
            if (wanted.Any(w => w.Length != 3 || !int.TryParse(w[2], out _)))
                throw new UsageException("an address is <place>=<Input|Output>=<start>");
            var places = Places(station.DeviceItems, "").ToList();
            foreach (var same in places.GroupBy(p => p.Key + "=" + p.Io).Where(g => g.Count() > 1).Select(g => g.ToList()).ToList())
                for (var n = 1; n < same.Count; n++) same[n].Key += $"#{n + 1}";  // several at one place
            var why = new Dictionary<string, string>();
            // A start may be taken until another module has moved, and an output may move with its input: again.
            for (var turn = 0; turn < 4; turn++)
            {
                var changed = false;
                foreach (var want in wanted)
                {
                    var key = want[0] + "=" + want[1];
                    var place = places.FirstOrDefault(p => p.Key == want[0] && p.Io == want[1]);
                    if (place == null) { why[key] = "the station has no such address"; continue; }
                    if (place.Address.StartAddress == int.Parse(want[2])) { why.Remove(key); continue; }
                    try
                    {
                        place.Address.StartAddress = int.Parse(want[2]);
                        why.Remove(key);
                        changed = true;
                    }
                    catch (EngineeringException error) { why[key] = error.Message; }
                }
                if (!changed) break;
                session.Changed();
            }
            Reply.Data = new
            {
                addresses = places.Select(p => new
                {
                    place = p.Key, item = p.Item, io = p.Io, start = p.Address.StartAddress, length = p.Address.Length
                }).ToList(),
                refused = why.Select(w => new { address = w.Key, why = w.Value }).ToList()
            };
            foreach (var p in places) Console.WriteLine($"{p.Key,-12} {p.Item,-28} {p.Io,-6} {p.Address.StartAddress}");
            return 0;
        }

        private sealed class Place
        {
            public string Key;
            public string Item;
            public string Io;
            public Address Address;
        }

        private static IEnumerable<Place> Places(IEnumerable<DeviceItem> items, string above)
        {
            foreach (var item in items)
            {
                var key = above.Length == 0 ? $"{item.PositionNumber}" : $"{above}/{item.PositionNumber}";
                foreach (var address in item.Addresses.Where(a => a.IoType == AddressIoType.Input || a.IoType == AddressIoType.Output))
                    yield return new Place { Key = key, Item = item.Name, Io = address.IoType.ToString(), Address = address };
                foreach (var inner in Places(item.DeviceItems, key)) yield return inner;
            }
        }

        private static CaxProvider Cax(Session session) =>
            session.Project.GetService<CaxProvider>()
            ?? throw new InvalidOperationException("this TIA Portal has no CAx export");

        private static Device Named(Session session, string name) =>
            Plc.Devices(session.Project).FirstOrDefault(d => d.Name == name || Plc.Items(d.DeviceItems).Any(i => i.Name == name))
            ?? throw new InvalidOperationException($"No station '{name}'");

        private static FileInfo NewFile(string word)
        {
            var file = new FileInfo(Path.GetFullPath(word));
            if (file.Exists) throw new InvalidOperationException($"{file.FullName} exists already");
            file.Directory.Create();
            return file;
        }

        /// <summary>What Openness offers at an object: to find out what a module supports.</summary>
        private static object Describe(IEngineeringObject what) => what == null ? null : new
        {
            type = what.GetType().Name,
            attributes = what.GetAttributeInfos().ToDictionary(a => a.Name, a => Value(what, a.Name)),
            compositions = what.GetCompositionInfos().Select(c => c.Name).ToList(),
            actions = what.GetInvocationInfos().Select(i => i.Name).ToList(),
            services = (what as IEngineeringServiceProvider)?.GetServiceInfos().Select(s => s.Type.Name).ToList()
        };

        private static string Value(IEngineeringObject what, string name)
        {
            try { return Convert.ToString(what.GetAttribute(name)); }
            catch (Exception error) when (error is EngineeringException || error is NotSupportedException) { return null; }
        }
    }
}
