using System;
using System.Collections.Generic;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.SW;

namespace OpennessCli
{
    /// <summary>A PLC in the project: its station, CPU device item and software.</summary>
    internal sealed class Plc
    {
        public Device Device;
        public DeviceItem Cpu;
        public PlcSoftware Software;

        public string Name => Software.Name;

        public static IEnumerable<Device> Devices(Project project)
        {
            foreach (var device in project.Devices) yield return device;
            foreach (var device in project.UngroupedDevicesGroup.Devices) yield return device;
            foreach (var group in project.DeviceGroups)
                foreach (var device in InGroup(group))
                    yield return device;
        }

        private static IEnumerable<Device> InGroup(DeviceUserGroup group) =>
            group.Devices.Concat(group.Groups.SelectMany(InGroup));

        public static IEnumerable<DeviceItem> Items(IEnumerable<DeviceItem> items)
        {
            foreach (var item in items)
            {
                yield return item;
                foreach (var child in Items(item.DeviceItems)) yield return child;
            }
        }

        public static IEnumerable<Plc> All(Project project)
        {
            foreach (var device in Devices(project))
                foreach (var item in Items(device.DeviceItems))
                    if (item.GetService<SoftwareContainer>()?.Software is PlcSoftware software)
                        yield return new Plc { Device = device, Cpu = item, Software = software };
        }

        private static Project knownIn;
        private static List<Plc> known;

        /// <summary>
        /// The project's PLCs, looked up once: asking every item of every station takes seconds in a project with
        /// many stations, and each command needs its PLC. Forget() after a station was added.
        /// </summary>
        public static List<Plc> Known(Project project)
        {
            if (known == null || !ReferenceEquals(knownIn, project))
            {
                known = All(project).ToList();
                knownIn = project;
            }
            return known;
        }

        public static void Forget()
        {
            known = null;
            knownIn = null;
            NetworkCommands.Forget();
        }

        /// <summary>The PLC named by --device (PLC or station name), or the only one.</summary>
        public static Plc Find(Project project, string name)
        {
            List<Plc> all = null, matches = null;
            for (var again = false; ; again = true)
            {
                try
                {
                    all = Known(project);
                    matches = name == null
                        ? all
                        : all.Where(p => Same(p.Name, name) || Same(p.Device.Name, name)).ToList();
                    if (matches.Count == 1) return matches[0];
                }
                catch (Exception) when (!again) { }  // a PLC that is gone since
                if (again) break;
                Forget();  // it may be new: look once more
            }

            var names = all.Count == 0 ? "none" : string.Join(", ", all.Select(p => p.Name));
            throw new InvalidOperationException(name == null
                ? $"Choose a PLC with --device (PLCs: {names})"
                : $"No single PLC '{name}' (PLCs: {names})");
        }

        private static bool Same(string a, string b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    }
}
