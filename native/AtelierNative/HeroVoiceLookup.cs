using CUE4Parse.FileProvider;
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
    record Line(string Table, string Category, string Text, string Namespace, string Key);

    readonly Dictionary<string, string> tableNamespaces = new(StringComparer.OrdinalIgnoreCase);
    readonly Dictionary<string, Dictionary<(string, string), string>> translations = new(StringComparer.OrdinalIgnoreCase);
    Dictionary<string, List<Line>>? byEvent;

    public Dictionary<string, object> Find(IEnumerable<string> events, string hero, string costume, string locale)
    {
        byEvent ??= ReadTables();
        string culture = locale.Split('(')[0].Trim().ToLowerInvariant() switch
        {
            "japanese" => "ja",
            "chinese" => "zh-Hans-CN",
            _ => "en",
        };
        var matches = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
        foreach (var name in events)
        {
            if (!byEvent.TryGetValue(name, out var candidates)) continue;
            var line = candidates.MinBy(line => Rank(line.Table, hero, costume))!;
            var subtitle = line.Key.Length == 0 ? line.Text
                : Localise(culture).GetValueOrDefault((line.Namespace, line.Key))
                  ?? Localise("en").GetValueOrDefault((line.Namespace, line.Key)) ?? line.Text;
            matches[name.ToLowerInvariant()] = new { subtitle, category = line.Category };
        }
        return matches;
    }

    Dictionary<string, List<Line>> ReadTables()
    {
        var result = new Dictionary<string, List<Line>>(StringComparer.OrdinalIgnoreCase);
        var paths = provider.Files.Keys.Where(path => path.EndsWith("_HeroVoice.uasset", StringComparison.OrdinalIgnoreCase)
            || path.EndsWith("/MarvelHeroVoiceTable.uasset", StringComparison.OrdinalIgnoreCase));
        foreach (var path in paths.Order(StringComparer.OrdinalIgnoreCase))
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
                    FTextHistory.Base value => new Line(stem, category, value.SourceString, value.Namespace, value.Key),
                    FTextHistory.StringTableEntry value => new Line(stem, category, value.SourceString ?? "",
                        TableNamespace(value.TableId.Text), value.Key),
                    _ => new Line(stem, category, text?.Text ?? "", "", ""),
                };
                if (line.Category.Length == 0 && line.Text.Length == 0 && line.Key.Length == 0) continue;
                if (!result.TryGetValue(name, out var lines)) result[name] = lines = [];
                lines.Add(line);
            }
        }
        return result;
    }

    static int Rank(string table, string hero, string costume)
    {
        if (costume.Length > 0 && table.Equals($"{costume}_HeroVoice", StringComparison.OrdinalIgnoreCase)) return 0;
        if (hero.Length == 0) return 4;
        if (table.Equals($"{hero}001_HeroVoice", StringComparison.OrdinalIgnoreCase)) return 1;
        if (table.StartsWith(hero, StringComparison.Ordinal)) return 2;
        return table.Contains($"_{hero}", StringComparison.Ordinal) ? 3 : 4;
    }

    string TableNamespace(string id)
    {
        if (!tableNamespaces.TryGetValue(id, out var ns))
        {
            ns = provider.TryLoadPackageObject<UStringTable>(id, out var table) ? table.StringTable.TableNamespace : id;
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
