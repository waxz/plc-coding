using System;
using System.Collections.Generic;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
#if CONNECTIONS
using Siemens.Engineering.HW.CommunicationConnections;
#endif

namespace OpennessCli
{
    /// <summary>The PROFINET connections between PLCs: subnets, IO systems, I-devices and their transfer areas.</summary>
    internal static class NetworkCommands
    {
        private const string Usage = "network list|devices|connections|subnet|iosystem|connect|area|start|s7";

        public static int Network(Session session, Args args)
        {
            switch (args.Need(1, "network action"))
            {
                case "list": return List(session);
                case "devices": return Devices(session);
                case "connections": return Connections(session);
                case "s7": return S7(session, args);
                case "start":
                {
                    // network start <device> <n> <address>: the n-th of the addresses 'network devices' tells
                    var name = args.Need(2, "device");
                    var addresses = Places(Of(session, name).Station).ToList();
                    var at = Number(args.Need(3, "which address"));
                    if (at < 1 || at > addresses.Count) throw new InvalidOperationException($"{name} has {addresses.Count} addresses");
                    addresses[at - 1].Value.SetAttribute("StartAddress", Number(args.Need(4, "start address")));
                    break;
                }
                case "subnet":
                {
                    var name = args.Need(3, "subnet");
                    var node = Interface(session, args).Nodes.First();
                    var subnet = session.Project.Subnets.FirstOrDefault(s => s.Name == name);
                    // A station copied from a library brings a subnet of its own.
                    if (node.ConnectedSubnet != null && node.ConnectedSubnet.Name != name) node.DisconnectFromSubnet();
                    else if (node.ConnectedSubnet != null) break;
                    if (subnet == null) node.CreateAndConnectToSubnet(name);
                    else node.ConnectToSubnet(subnet);
                    break;
                }
                case "iosystem":
                {
                    var name = args.Need(3, "IO system");
                    var controller = Interface(session, args).IoControllers.FirstOrDefault()
                                     ?? throw new InvalidOperationException("this interface is no IO controller");
                    var system = controller.IoSystem ?? controller.CreateIoSystem(name);
                    system.SetAttribute("Name", name);
                    if (args[4] != null) system.SetAttribute("Number", Number(args[4]));
                    break;
                }
                case "connect":
                {
                    var name = args.Need(3, "IO system");
                    var connector = Interface(session, args).IoConnectors.FirstOrDefault()
                                    ?? throw new InvalidOperationException("this interface is no IO device");
                    // Several controllers may have an IO system of that name: the last word tells whose it is.
                    var all = args[5] == null ? Interfaces(session) : new[] { Of(session, args[5]) };
                    var system = all.SelectMany(i => i.Network.IoControllers).Select(c => c.IoSystem)
                                     .FirstOrDefault(s => s != null && s.Name == name)
                                 ?? throw new InvalidOperationException($"No IO system '{name}'");
                    connector.ConnectToIoSystem(system);
                    if (args[4] != null && args[4] != "-") connector.SetAttribute("PnDeviceNumber", Number(args[4]));
                    break;
                }
                case "area": Area(session, args); break;
                default: throw new UsageException(Usage);
            }
            Console.WriteLine("Done");
            session.Changed();
            return 0;
        }

        private static int List(Session session)
        {
            var interfaces = Interfaces(session).ToList();
            var found = interfaces.Select(i => new
            {
                plc = i.Plc,
                @interface = i.Number,
                subnet = i.Network.Nodes.Select(n => n.ConnectedSubnet?.Name).FirstOrDefault(),
                io_system = Describe(i.Network.IoControllers.Select(c => c.IoSystem).FirstOrDefault()),
                connected_to = Describe(i.Network.IoConnectors.Select(Connected).FirstOrDefault(), interfaces),
                device_number = i.Network.IoConnectors.Select(c => Get(c, "PnDeviceNumber")).FirstOrDefault(),
                areas = i.Network.TransferAreas.Select(a => new
                {
                    name = Get(a, "Name"), type = Get(a, "Type"), direction = Get(a, "Direction"),
                    to_partner = Get(a, "LocalToPartnerLength"), to_local = Get(a, "PartnerToLocalLength"),
                    local = Addresses(a.LocalAddresses), partner = Addresses(a.PartnerAddresses)
                }).ToList()
            }).ToList();
            foreach (var i in found) Console.WriteLine($"{i.plc} {i.@interface}  {i.subnet}  {i.areas.Count} transfer area(s)");
            Reply.Data = found;
            return 0;
        }

        /// <summary>The stations that are no PLC and take part in a network: drives, remote IO.</summary>
        private static int Devices(Session session)
        {
            var controllers = Interfaces(session).ToList();
            var found = Others(session).Select(i => new
            {
                name = i.Plc,
                @interface = i.Number,
                type = i.Station.TypeIdentifier,
                subnet = i.Network.Nodes.Select(n => n.ConnectedSubnet?.Name).FirstOrDefault(),
                connected_to = Describe(i.Network.IoConnectors.Select(Connected).FirstOrDefault(), controllers),
                device_number = i.Network.IoConnectors.Select(c => Get(c, "PnDeviceNumber")).FirstOrDefault(),
                addresses = Places(i.Station).Select(a => new
                {
                    item = a.Key, io = Get(a.Value, "IoType"), start = Get(a.Value, "StartAddress"), length = Get(a.Value, "Length")
                }).ToList()
            }).ToList();
            Reply.Data = found;
            foreach (var i in found) Console.WriteLine($"{i.name} {i.@interface}  {i.subnet}  {i.addresses.Count} address(es)");
            return 0;
        }

#if CONNECTIONS
        private static IEnumerable<S7Connection> S7Of(Plc plc) =>
            plc.Cpu.GetService<CommunicationManagement>()?.Connections.OfType<S7Connection>() ?? Enumerable.Empty<S7Connection>();

        private static object Describe(string plc, S7Connection one) => new
        {
            plc, id = one.LocalConnectionId, name = one.LocalConnectionName, partner = one.PartnerAddress,
            rack = one.PartnerRack, slot = one.PartnerSlot, active = one.LocalActiveEstablishment, valid = one.IsValid,
            unspecified = one.PartnerTarget == null
        };

        /// <summary>100, 16#100 and W#16#100 are the same ID.</summary>
        private static int Id(string text)
        {
            var digits = (text ?? "").Substring((text ?? "").LastIndexOf('#') + 1);
            return int.TryParse(digits, System.Globalization.NumberStyles.AllowHexSpecifier,
                System.Globalization.CultureInfo.InvariantCulture, out var id) ? id : -1;
        }

        private static int Connections(Session session)
        {
            var found = Plc.Known(session.Project).SelectMany(p => S7Of(p).Select(c => Describe(p.Name, c))).ToList();
            foreach (var one in found) Console.WriteLine(one);
            Console.Error.WriteLine($"{found.Count} S7 connection(s)");
            Reply.Data = found;
            return 0;
        }

        /// <summary>network s7 plc[/n] address [id] [rack slot]: what this PLC's own PUT and GET need.</summary>
        private static int S7(Session session, Args args)
        {
            var at = Of(session, args.Need(2, "PLC, or PLC/interface number"));
            var address = args.Need(3, "the partner's IP address");
            if (!System.Net.IPAddress.TryParse(address, out var ip) || ip.ToString() != address || address.Contains(":"))
                throw new UsageException($"'{address}' is no IPv4 address");
            var id = Id(args[4] ?? "100");
            if (id < 1 || id > 0xFFF) throw new UsageException($"'{args[4]}' is no connection ID: hexadecimal, 1 to FFF");
            var rack = Number(args[5] ?? "0");
            var slot = Number(args[6] ?? "1");
            var plc = Plc.Known(session.Project).FirstOrDefault(p => p.Name == at.Plc)
                      ?? throw new InvalidOperationException($"{at.Plc} is no PLC");
            if (S7Of(plc).Any(c => Id(c.LocalConnectionId) == id))
                throw new InvalidOperationException($"{plc.Name} has an S7 connection with the ID 16#{id:X} already");
            var service = plc.Cpu.GetService<CommunicationManagement>()
                          ?? throw new InvalidOperationException($"{plc.Name} offers no connections");
            // no partner: "unspecified" in TIA Portal, so its address has to be told
            var made = service.Connections.Create<S7Connection>(at.Network.Nodes.First(), null, null) as S7Connection
                       ?? throw new InvalidOperationException("TIA Portal made no S7 connection");
            try
            {
                made.LocalConnectionId = id.ToString("X");
                made.LocalActiveEstablishment = true;
                made.PartnerAddress = address;
                made.PartnerRack = rack;
                made.PartnerSlot = slot;
                if (Id(made.LocalConnectionId) != id || made.PartnerAddress != address)
                    throw new InvalidOperationException($"TIA Portal took the ID {made.LocalConnectionId} and the partner {made.PartnerAddress} instead");
            }
            catch
            {
                made.Delete();
                throw;
            }
            session.Changed();
            Reply.Data = Describe(plc.Name, made);
            Console.WriteLine($"{plc.Name}: S7 connection {made.LocalConnectionName}, ID 16#{id:X}, to {address}");
            return 0;
        }
#else
        private static int Connections(Session session) => throw new InvalidOperationException("Openness has connections since TIA Portal V21");

        private static int S7(Session session, Args args) => Connections(session);
#endif

        /// <summary>A station's inputs and outputs, always in the same order.</summary>
        private static IEnumerable<KeyValuePair<string, Address>> Places(Device station) =>
            Plc.Items(station.DeviceItems).SelectMany(i => i.Addresses
                .Where(a => a.IoType == AddressIoType.Input || a.IoType == AddressIoType.Output)
                .Select(a => new KeyValuePair<string, Address>(i.Name, a)));

        /// <summary>network area plc[/n] name type direction toPartner toLocal [local|partner:Input|Output:start ...]</summary>
        private static void Area(Session session, Args args)
        {
            var type = (TransferAreaType)Enum.Parse(typeof(TransferAreaType), args.Need(4, "type"));
            var direction = (TransferAreaDirection)Enum.Parse(typeof(TransferAreaDirection), args.Need(5, "direction"), true);
            var name = args.Need(3, "transfer area");
            var areas = Interface(session, args).TransferAreas;
            var area = areas.FirstOrDefault(a => Get(a, "Name") == name) ?? areas.Create(name, type);
            area.Direction = direction;
            if (direction != TransferAreaDirection.PartnerToLocal) area.LocalToPartnerLength = Number(args.Need(6, "length"));
            if (direction != TransferAreaDirection.LocalToPartner) area.PartnerToLocalLength = Number(args.Need(7, "length"));
            for (var place = 8; args[place] != null; place++)
            {
                var part = args[place].Split(':');
                if (part.Length != 3) throw new UsageException("an address is local|partner:Input|Output:start");
                var address = (part[0] == "partner" ? area.PartnerAddresses : area.LocalAddresses)
                              .FirstOrDefault(a => Get(a, "IoType") == part[1])
                              ?? throw new InvalidOperationException($"{name} has no {part[0]} {part[1]} address");
                address.SetAttribute("StartAddress", Number(part[2]));
            }
        }

        private sealed class Found
        {
            public string Plc;
            public int Number;
            public NetworkInterface Network;
            public DeviceItem Item;
            public Device Station;
        }

        /// <summary>The network interfaces of every CPU itself, numbered from 1.</summary>
        private static IEnumerable<Found> Interfaces(Session session) =>
            Plc.Known(session.Project).SelectMany(plc => Plc.Items(plc.Device.DeviceItems).Where(i => i.Name == plc.Name)
                .SelectMany(cpu => Plc.Items(cpu.DeviceItems))
                .Select(i => new { Item = i, Network = i.GetService<NetworkInterface>() })
                .Where(i => i.Network != null && i.Network.Nodes.Any())
                .Select((i, at) => new Found { Plc = plc.Name, Number = at + 1, Network = i.Network, Item = i.Item, Station = plc.Device }));

        private static Project othersIn;
        private static List<Found> others;

        /// <summary>Called when stations were added.</summary>
        internal static void Forget()
        {
            others = null;
            othersIn = null;
        }

        /// <summary>The interfaces of the stations without a PLC, looked up once; each has its head module's name.</summary>
        private static List<Found> Others(Session session)
        {
            if (others != null && ReferenceEquals(othersIn, session.Project)) return others;
            var plcs = new HashSet<string>(Plc.Known(session.Project).Select(p => p.Device.Name));
            others = Plc.Devices(session.Project).Where(d => !plcs.Contains(d.Name))
                .SelectMany(d => Plc.Items(d.DeviceItems)
                    .Select(i => new { Item = i, Network = i.GetService<NetworkInterface>() })
                    .Where(i => i.Network != null && i.Network.Nodes.Any())
                    .Select((i, at) => new Found { Plc = Head(i.Item), Number = at + 1, Network = i.Network, Item = i.Item, Station = d }))
                .ToList();
            othersIn = session.Project;
            return others;
        }

        /// <summary>The module an interface belongs to: the next one above it that has a type of its own.</summary>
        private static string Head(DeviceItem item)
        {
            IEngineeringObject at = item;
            while (at is DeviceItem module)
            {
                if (!string.IsNullOrEmpty(module.TypeIdentifier)) return module.Name;
                at = module.Parent;
            }
            return item.Name;
        }

        /// <summary>The interface "plc" or "plc/2" names.</summary>
        private static NetworkInterface Interface(Session session, Args args) =>
            Of(session, args.Need(2, "PLC, or PLC/interface number")).Network;

        /// <summary>The device item of that interface.</summary>
        internal static DeviceItem Item(Session session, string word) => Of(session, word).Item;

        private static Found Of(Session session, string word)
        {
            var cut = word.LastIndexOf('/');
            var number = cut > 0 ? Number(word.Substring(cut + 1)) : 1;
            var plc = cut > 0 ? word.Substring(0, cut) : word;
            return Interfaces(session).FirstOrDefault(i => i.Plc == plc && i.Number == number)
                   ?? Others(session).FirstOrDefault(i => i.Plc == plc && i.Number == number)
                   ?? throw new InvalidOperationException($"{plc} has no network interface {number}");
        }

        private static int Number(string text) =>
            int.TryParse(text, out var number) ? number : throw new UsageException($"'{text}' is no number");

        private static object Describe(IoSystem system) =>
            system == null ? null : new { name = system.Name, number = Get(system, "Number") };

        /// <summary>The same with the PLC/interface that controls it; null when that is no PLC of this project.</summary>
        private static object Describe(IoSystem system, IEnumerable<Found> interfaces)
        {
            if (system == null) return null;
            var owner = interfaces.FirstOrDefault(i => i.Network.IoControllers.Any(c => system.Equals(c.IoSystem)));
            return new { name = system.Name, number = Get(system, "Number"), controller = owner == null ? null : $"{owner.Plc}/{owner.Number}" };
        }

        /// <summary>The IO system a connector is connected to: its property has two names in Siemens' manuals.</summary>
        private static IoSystem Connected(IoConnector connector) =>
            new[] { "ConnectedToIoSystem", "ConnectedIoSystem" }
                .Select(name => connector.GetType().GetProperty(name)?.GetValue(connector) as IoSystem)
                .FirstOrDefault(system => system != null);

        internal static object Addresses(IEnumerable<Address> addresses) =>
            addresses.Select(a => new { io = Get(a, "IoType"), start = Get(a, "StartAddress"), length = Get(a, "Length") }).ToList();

        /// <summary>An attribute as text; null when this object has none of that name.</summary>
        private static string Get(IEngineeringObject what, string name)
        {
            try { return Convert.ToString(what.GetAttribute(name)); }
            catch (EngineeringException) { return null; }
        }
    }
}
