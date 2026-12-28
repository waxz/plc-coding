using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.SW.TechnologicalObjects;

namespace OpennessCli
{
    /// <summary>
    /// Technology objects (axes, PID controllers) with their parameters. TIA exports an S7-1200's axes only from
    /// firmware V4.4, but creates them and takes their parameters from V4.2.
    /// </summary>
    internal static class TechnologyCommands
    {
        private const string Usage = "technology list | set <name> <type> <version> [<parameter>=<value>...] [--folder <group>] [--number <n>]";

        public static int Technology(Session session, Args args)
        {
            var root = Plc.Find(session.Project, args.Get("device")).Software.TechnologicalObjectGroup;
            switch (args.Need(1, "technology action"))
            {
                case "list": return List(root);
                case "set": return Set(session, args, root);
                default: throw new UsageException(Usage);
            }
        }

        private static int List(TechnologicalInstanceDBGroup root)
        {
            var found = All(root, "").Select(o => new
            {
                name = o.Value.Name,
                folder = o.Key,
                type = Get(o.Value, "OfSystemLibElement"),
                version = Get(o.Value, "OfSystemLibVersion"),
                number = Get(o.Value, "Number"),
                parameters = o.Value.Parameters.Select(p => new { name = p.Name, value = Text(Value(p)) })
                    .Where(p => p.value != null).ToList()
            }).ToList();
            foreach (var o in found) Console.WriteLine($"{o.name}  {o.type} V{o.version}  {o.parameters.Count} parameter(s)");
            Reply.Data = found;
            return 0;
        }

        /// <summary>
        /// Makes the object unless it is there, and sets the parameters that differ. One parameter may only be
        /// settable, or change, once another is set: so again until all are right or nothing more helps.
        /// </summary>
        private static int Set(Session session, Args args, TechnologicalInstanceDBGroup root)
        {
            var name = args.Need(2, "name");
            var type = args.Need(3, "type");
            var version = args.Need(4, "version");
            var wanted = args.Rest(5).Select(w => new { cut = w.IndexOf('='), word = w }).Select(w => w.cut > 0
                ? new KeyValuePair<string, string>(w.word.Substring(0, w.cut), w.word.Substring(w.cut + 1))
                : throw new UsageException($"'{w.word}' is no <parameter>=<value>")).ToList();

            var what = All(root, "").Select(o => o.Value).FirstOrDefault(o => o.Name == name);
            var made = what == null;
            if (made)
            {
                var group = root;
                foreach (var part in (args.Get("folder") ?? "").Split('/').Where(p => p.Length > 0))
                    group = group.Groups.Find(part) ?? group.Groups.Create(part);
                what = group.TechnologicalObjects.Create(name, type, new System.Version(version));
            }
            session.Changed();

            var why = new Dictionary<string, string>();
            var left = Wrong(what, wanted);
            for (var turn = 0; left.Count > 0 && turn < 6; turn++)
            {
                var took = false;
                foreach (var one in left)
                {
                    try
                    {
                        var parameter = what.Parameters.Find(one.Key);
                        if (parameter == null) { why[one.Key] = "no such parameter"; continue; }
                        parameter.Value = Typed(one.Value, parameter.Value);
                        why.Remove(one.Key);
                        took = true;
                    }
                    catch (Exception error) when (error is EngineeringException || error is FormatException ||
                                                  error is InvalidCastException || error is OverflowException || error is ArgumentException)
                    {
                        why[one.Key] = error.Message;
                    }
                }
                left = Wrong(what, wanted);
                if (!took) break;
            }
            if (args.Get("number") is string number && Get(what, "Number") != number)
            {
                try
                {
                    ((IEngineeringObject)what).SetAttribute("AutoNumber", false);
                    ((IEngineeringObject)what).SetAttribute("Number", int.Parse(number, CultureInfo.InvariantCulture));
                }
                catch (EngineeringException error)
                {
                    left.Add(new KeyValuePair<string, string>("Number", number));
                    why["Number"] = error.Message;
                }
            }
            Console.WriteLine($"{name}: {(made ? "made" : "there")}, {left.Count} of {wanted.Count} parameter(s) not as wanted");
            Reply.Data = new
            {
                made,
                refused = left.Select(o => new
                {
                    name = o.Key, value = o.Value, why = why.TryGetValue(o.Key, out var said) ? said : "TIA Portal keeps another value"
                }).ToList()
            };
            return 0;
        }

        private static List<KeyValuePair<string, string>> Wrong(TechnologicalInstanceDB what, List<KeyValuePair<string, string>> wanted)
        {
            var now = what.Parameters.GroupBy(p => p.Name).ToDictionary(g => g.Key, g => Text(Value(g.First())));
            return wanted.Where(w => !now.TryGetValue(w.Key, out var value) || value != w.Value).ToList();
        }

        private static IEnumerable<KeyValuePair<string, TechnologicalInstanceDB>> All(TechnologicalInstanceDBGroup group, string folder)
        {
            foreach (var one in group.TechnologicalObjects)
                yield return new KeyValuePair<string, TechnologicalInstanceDB>(folder, one);
            foreach (var inner in group.Groups)
                foreach (var one in All(inner, folder.Length == 0 ? inner.Name : folder + "/" + inner.Name))
                    yield return one;
        }

        private static object Value(TechnologicalParameter parameter)
        {
            try { return parameter.Value; }
            catch (EngineeringException) { return null; }
        }

        /// <summary>A value as text that reads back as the same; null for one that is an object of TIA Portal.</summary>
        private static string Text(object value)
        {
            if (value is double d) return d.ToString("R", CultureInfo.InvariantCulture);
            if (value is float f) return f.ToString("R", CultureInfo.InvariantCulture);
            return value is IConvertible ? Convert.ToString(value, CultureInfo.InvariantCulture) : null;
        }

        private static object Typed(string text, object now)
        {
            if (now == null) return text;
            var type = now.GetType();
            return type.IsEnum ? Enum.Parse(type, text, true) : Convert.ChangeType(text, type, CultureInfo.InvariantCulture);
        }

        private static string Get(IEngineeringObject what, string name)
        {
            try { return Convert.ToString(what.GetAttribute(name), CultureInfo.InvariantCulture); }
            catch (EngineeringException) { return null; }
        }
    }
}
