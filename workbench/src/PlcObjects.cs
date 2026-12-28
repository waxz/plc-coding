using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Siemens.Engineering;
using Siemens.Engineering.SW;
using Siemens.Engineering.SW.Blocks;
using Siemens.Engineering.SW.ExternalSources;
using Siemens.Engineering.SW.Tags;
using Siemens.Engineering.SW.WatchAndForceTables;
using Siemens.Engineering.SW.Types;
using Siemens.Engineering.SW.Units;

namespace OpennessCli
{
    internal sealed class ImportFailedException : Exception
    {
        public ImportFailedException(string message) : base(message) { }
    }

    /// <summary>One block, data type or tag table, with the group folder it sits in.</summary>
    internal sealed class Item
    {
        public string Folder;
        public string Name;
        public string Detail;
        /// <summary>The detail as separate values, for 'serve'.</summary>
        public Dictionary<string, object> Facts = new Dictionary<string, object>();
        public Action<FileInfo> Export;
        public Action Delete;
        public Action<int> Number;
        public IGenerateSource Source;
        /// <summary>SimaticSD text export into a folder; null where TIA offers none.</summary>
        public Func<DirectoryInfo, string, DocumentExportResult> ExportDocuments;

        public string Path => Folder.Length == 0 ? Name : Folder + "/" + Name;
    }

    /// <summary>Where objects live: the PLC itself, or one of its software units (--unit).</summary>
    internal sealed class Scope
    {
        public PlcBlockGroup Blocks;
        /// <summary>"System blocks": the data blocks of timers, edges and other instructions; null in a unit.</summary>
        public PlcSystemBlockGroupComposition SystemBlocks;
        public PlcTypeGroup Types;
        public PlcTagTableGroup Tags;
        public PlcExternalSourceSystemGroup Sources;
        /// <summary>Watch and force tables; null in a software unit, which has none.</summary>
        public PlcWatchAndForceTableSystemGroup Watch;

        public static IEnumerable<PlcUnit> Units(PlcSoftware plc)
        {
            var units = plc.GetService<PlcUnitProvider>()?.UnitGroup.Units;
            return units == null ? Enumerable.Empty<PlcUnit>() : units;
        }

        public static Scope Of(PlcSoftware plc, string unit)
        {
            if (unit == null)
                return new Scope
                {
                    Blocks = plc.BlockGroup, SystemBlocks = plc.BlockGroup.SystemBlockGroups, Types = plc.TypeGroup,
                    Tags = plc.TagTableGroup, Sources = plc.ExternalSourceGroup,
                    Watch = plc.WatchAndForceTableGroup
                };

            var found = Units(plc).FirstOrDefault(u => string.Equals(u.Name, unit, StringComparison.OrdinalIgnoreCase))
                        ?? throw new InvalidOperationException($"No software unit '{unit}' (see 'units list')");
            return new Scope
            {
                Blocks = found.BlockGroup, Types = found.TypeGroup,
                Tags = found.TagTableGroup, Sources = found.ExternalSourceGroup
            };
        }
    }

    /// <summary>Blocks, types and tag tables behave alike: a tree of groups, XML export and import.</summary>
    internal abstract class Kind
    {
        public abstract IEnumerable<Item> List(Scope scope);

        /// <summary>Imports into the group folder (created as needed).</summary>
        public abstract void Import(Scope scope, string folder, FileInfo file);

        public static Kind Of(string noun)
        {
            switch (noun)
            {
                case "blocks": return new Blocks();
                case "types": return new Types();
                case "tags": return new TagTables();
                case "watch": return new WatchTables();
                default: throw new UsageException("unknown object kind " + noun);
            }
        }

        /// <summary>A SimaticSD document rather than SimaticML XML.</summary>
        private static bool IsDocument(FileInfo file) =>
            !string.Equals(file.Extension, ".xml", StringComparison.OrdinalIgnoreCase);

        private static void Check(DocumentResultState state)
        {
            if (state == DocumentResultState.Failure) throw new ImportFailedException("document import failed");
        }

        /// <summary>Set by --with-offsets: the XML then carries what TIA computed, e.g. byte offsets.</summary>
        public static bool WithReadOnly;

        protected static ExportOptions Options =>
            WithReadOnly ? ExportOptions.WithDefaults | ExportOptions.WithReadOnly : ExportOptions.WithDefaults;

        protected static string Sub(string folder, string name) => folder.Length == 0 ? name : folder + "/" + name;

        protected static IEnumerable<string> Parts(string folder) =>
            folder.Split(new[] { '/', '\\' }, StringSplitOptions.RemoveEmptyEntries);

        private sealed class Blocks : Kind
        {
            public override IEnumerable<Item> List(Scope scope) => Walk(scope.Blocks, "").Concat(
                scope.SystemBlocks == null ? Enumerable.Empty<Item>()
                    : scope.SystemBlocks.SelectMany(g => WalkSystem(g, "System blocks")));

            private static IEnumerable<Item> WalkSystem(PlcSystemBlockGroup group, string folder) =>
                group.Blocks.Select(b =>
                    {
                        var item = OfBlock(b, folder);
                        item.Facts["system"] = true;
                        return item;
                    })
                    .Concat(group.Groups.SelectMany(g => WalkSystem(g, Sub(folder, g.Name))));

            private static Item OfBlock(PlcBlock b, string folder)
            {
                // each read is a call into TIA Portal: once is enough
                var type = b.GetType().Name;
                var number = b.Number;
                var language = b.ProgrammingLanguage;
                bool consistent = b.IsConsistent, secret = b.IsKnowHowProtected;
                return new Item
                {
                    Folder = folder,
                    Name = b.Name,
                    Facts = new Dictionary<string, object>
                    {
                        { "type", type }, { "number", number }, { "language", language.ToString() },
                        { "consistent", consistent }, { "protected", secret }
                    },
                    Detail = $"{type,-12} {number,6}  {language,-8}" + (consistent ? "" : " not compiled") +
                             (secret ? " protected" : ""),
                    Export = file => b.Export(file, Options),
                    Delete = b.Delete,
                    Number = n => { b.AutoNumber = false; b.Number = n; },
                    Source = b,
                    ExportDocuments = b.ExportAsDocuments
                };
            }

            private static IEnumerable<Item> Walk(PlcBlockGroup group, string folder) =>
                group.Blocks.Select(b => OfBlock(b, folder))
                    .Concat(group.Groups.SelectMany(g => Walk(g, Sub(folder, g.Name))));

            public override void Import(Scope scope, string folder, FileInfo file)
            {
                PlcBlockGroup group = scope.Blocks;
                foreach (var part in Parts(folder))
                    group = group.Groups.Find(part) ?? group.Groups.Create(part);
                if (IsDocument(file))
                    Check(group.Blocks.ImportFromDocuments(file.Directory, System.IO.Path.GetFileNameWithoutExtension(file.Name),
                        ImportDocumentOptions.Override).State);
                else group.Blocks.Import(file, ImportOptions.Override);
            }
        }

        private sealed class Types : Kind
        {
            public override IEnumerable<Item> List(Scope scope) => Walk(scope.Types, "");

            private static IEnumerable<Item> Walk(PlcTypeGroup group, string folder) =>
                group.Types.Select(t => new Item
                    {
                        Folder = folder,
                        Name = t.Name,
                        Facts = new Dictionary<string, object> { { "consistent", t.IsConsistent } },
                        Detail = t.IsConsistent ? "" : "not compiled",
                        Export = file => t.Export(file, ExportOptions.WithDefaults),
                        Delete = t.Delete,
                        Source = t,
                        ExportDocuments = t.ExportAsDocuments
                    })
                    .Concat(group.Groups.SelectMany(g => Walk(g, Sub(folder, g.Name))));

            public override void Import(Scope scope, string folder, FileInfo file)
            {
                PlcTypeGroup group = scope.Types;
                foreach (var part in Parts(folder))
                    group = group.Groups.Find(part) ?? group.Groups.Create(part);
                if (IsDocument(file))
                    Check(group.Types.ImportFromDocuments(file.Directory, System.IO.Path.GetFileNameWithoutExtension(file.Name),
                        ImportDocumentOptions.Override).State);
                else group.Types.Import(file, ImportOptions.Override);
            }
        }

        /// <summary>TIA's watch tables (SimaticML export and import, like tag tables). Not written: tested on Windows.</summary>
        private sealed class WatchTables : Kind
        {
            public override IEnumerable<Item> List(Scope scope)
            {
                if (scope.Watch == null) return Enumerable.Empty<Item>();
                return Walk(scope.Watch.WatchTables, "").Concat(scope.Watch.Groups.SelectMany(g => Walk(g, g.Name)));
            }

            private static IEnumerable<Item> Walk(PlcWatchAndForceTableUserGroup group, string folder) =>
                Walk(group.WatchTables, folder).Concat(group.Groups.SelectMany(g => Walk(g, Sub(folder, g.Name))));

            private static IEnumerable<Item> Walk(PlcWatchTableComposition tables, string folder) =>
                tables.Select(t => new Item
                {
                    Folder = folder,
                    Name = t.Name,
                    Facts = new Dictionary<string, object> { { "entries", t.Entries.Count } },
                    Detail = $"{t.Entries.Count} entries",
                    Export = file => t.Export(file, ExportOptions.WithDefaults),
                    Delete = t.Delete
                });

            public override void Import(Scope scope, string folder, FileInfo file)
            {
                if (scope.Watch == null) throw new InvalidOperationException("a software unit has no watch tables");
                var parts = Parts(folder).ToList();
                if (parts.Count == 0)
                {
                    scope.Watch.WatchTables.Import(file, ImportOptions.Override);
                    return;
                }
                var group = scope.Watch.Groups.Find(parts[0]) ?? scope.Watch.Groups.Create(parts[0]);
                foreach (var part in parts.Skip(1))
                    group = group.Groups.Find(part) ?? group.Groups.Create(part);
                group.WatchTables.Import(file, ImportOptions.Override);
            }
        }

        private sealed class TagTables : Kind
        {
            public override IEnumerable<Item> List(Scope scope) => Walk(scope.Tags, "");

            private static IEnumerable<Item> Walk(PlcTagTableGroup group, string folder) =>
                group.TagTables.Select(t => new Item
                    {
                        Folder = folder,
                        Name = t.Name,
                        Facts = new Dictionary<string, object> { { "tags", t.Tags.Count } },
                        Detail = $"{t.Tags.Count} tags",
                        Export = file => t.Export(file, ExportOptions.WithDefaults),
                        Delete = t.Delete
                    })
                    .Concat(group.Groups.SelectMany(g => Walk(g, Sub(folder, g.Name))));

            public override void Import(Scope scope, string folder, FileInfo file)
            {
                PlcTagTableGroup group = scope.Tags;
                foreach (var part in Parts(folder))
                    group = group.Groups.Find(part) ?? group.Groups.Create(part);
                group.TagTables.Import(file, ImportOptions.Override);
            }
        }
    }
}
