// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using CUE4Parse.FileProvider;
using CUE4Parse.FileProvider.Vfs;
using CUE4Parse.UE4.Assets.Exports.Engine;
using CUE4Parse.UE4.Assets.Exports.Internationalization;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Localization;
using CUE4Parse.UE4.Objects.Core.i18N;
using CUE4Parse.UE4.Objects.UObject;

namespace Atelier.Native;

// The import worker owns this index and all package reads. It is built on first audio use.
sealed class HeroVoiceLookup(DefaultFileProvider provider)
{
    record Line(string Table, string Category, string Namespace, string Key);

    readonly Dictionary<string, string> tableNamespaces = new(StringComparer.OrdinalIgnoreCase);
    readonly Dictionary<string, Dictionary<(string, string), string>> translations = new(StringComparer.OrdinalIgnoreCase);
    Dictionary<string, List<Line>>? byEvent;

    public Dictionary<string, object> Find(IEnumerable<string> events, string hero, string costume, string locale)
    {
        var matches = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
        string? culture = locale.Replace(" ", "").ToLowerInvariant() switch
        {
            "japanese(jp)" => "ja",
            "chinese(cn)" => "zh-Hans-CN",
            "english(us)" => "en",
            _ => null,
        };
        if (culture is null || hero.Length == 0 || costume.Length == 0 ||
            !costume.StartsWith(hero, StringComparison.Ordinal)) return matches;
        byEvent ??= ReadTables();
        foreach (var name in events)
        {
            if (!byEvent.TryGetValue(name, out var candidates)) continue;
            // A different costume, a nearby key or English fallback text cannot
            // establish what this recording says. Require a single exact link.
            var exact = candidates.Where(line => line.Table.Equals($"{costume}_HeroVoice",
                StringComparison.OrdinalIgnoreCase)).Distinct().ToArray();
            if (exact.Length != 1) continue;
            var line = exact[0];
            if (line.Key.Length == 0 || line.Namespace.Length == 0 ||
                !Localise(culture).TryGetValue((line.Namespace, line.Key), out var subtitle)) continue;
            matches[name.ToLowerInvariant()] = new { subtitle, category = line.Category, verified = true };
        }
        return matches;
    }

    // Values are visible winners; filter names before materialising full paths.
    internal static IEnumerable<string> TablePaths(FileProviderDictionary files) =>
        files.Values.Where(file => file.Name.EndsWith("_HeroVoice.uasset", StringComparison.OrdinalIgnoreCase)
            || file.Folder.Length > 0 && file.Name.Equals("MarvelHeroVoiceTable.uasset", StringComparison.OrdinalIgnoreCase))
        .Select(file => file.Path).Order(StringComparer.OrdinalIgnoreCase);

    Dictionary<string, List<Line>> ReadTables()
    {
        var result = new Dictionary<string, List<Line>>(StringComparer.OrdinalIgnoreCase);
        foreach (var path in TablePaths(provider.Files))
        {
            string stem = Path.GetFileNameWithoutExtension(path);
            if (!provider.TryLoadPackageObject<UDataTable>($"{path[..^7]}.{stem}", out var table)) continue;
            foreach (var row in table.RowMap.Values)
            {
                var name = row.GetOrDefault<FPackageIndex?>("Event")?.Name;
                if (string.IsNullOrEmpty(name)) continue;
                var categoryName = row.GetOrDefault<FName>("Category");
                var category = categoryName.IsNone ? "" : categoryName.Text;
                var text = row.GetOrDefault<FText?>("Lines");
                var line = text?.TextHistory switch
                {
                    FTextHistory.Base value => new Line(stem, category, value.Namespace, value.Key),
                    FTextHistory.StringTableEntry value => new Line(stem, category,
                        TableNamespace(value.TableId.Text), value.Key),
                    _ => new Line(stem, category, "", ""),
                };
                if (!result.TryGetValue(name, out var lines)) result[name] = lines = [];
                lines.Add(line);
            }
        }
        return result;
    }

    string TableNamespace(string id)
    {
        if (!tableNamespaces.TryGetValue(id, out var ns))
        {
            ns = provider.TryLoadPackageObject<UStringTable>(id, out var table) ? table.StringTable.TableNamespace : "";
            tableNamespaces[id] = ns;
        }
        return ns;
    }

    Dictionary<(string, string), string> Localise(string culture)
    {
        if (translations.TryGetValue(culture, out var found)) return found;
        var texts = new Dictionary<(string, string), string>();
        string path = $"Marvel/Content/Localization/Game/{culture}/Game.locres";
        try
        {
            if (provider.Files.TryGetValue(path, out var file))
            {
                using var archive = file.CreateReader();
                var locres = new FTextLocalizationResource(archive).Entries;
                var needed = byEvent!.Values.SelectMany(lines => lines)
                    .Select(line => (line.Namespace, line.Key)).ToHashSet();
                foreach (var (ns, entries) in locres)
                {
                    foreach (var (key, entry) in entries)
                        if (needed.Contains((ns.Str, key.Str)) && !string.IsNullOrWhiteSpace(entry.LocalizedString))
                            texts.TryAdd((ns.Str, key.Str), entry.LocalizedString);
                }
            }
        }
        catch (Exception error) when (error is IOException or CUE4Parse.UE4.Exceptions.ParserException)
        {
            Console.Error.WriteLine($"[import] Voice localisation {culture}: {error.Message}");
        }
        return translations[culture] = texts;
    }
}
