// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Text.Json;
using CUE4Parse.UE4.Assets.Exports.Engine;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.i18N;
using CUE4Parse.UE4.Objects.UObject;

namespace Atelier.Native;

/// <summary>
/// Read the cooked item rows that own hero accessories. FInstancedStruct in this
/// table cannot be read through the loose-package JSON converter.
/// </summary>
static class AccessoryLabelsCommand
{
    const string ItemTable = "Marvel/Content/Marvel/Data/DataTable/MarvelItemTable.MarvelItemTable";

    public static int Run(string[] args)
    {
        try
        {
            var options = GameProvider.Options(args);
            using var provider = GameProvider.Open(options["paks"], options["aes"], options["usmap"]);
            if (!provider.TryLoadPackageObject<UDataTable>(ItemTable, out var table))
                throw new InvalidOperationException("Could not read the installed item table.");
            var items = new List<object>();
            foreach (var (id, row) in table.RowMap)
            {
                var type = row.GetOrDefault<FName>("TypeID");
                if (!type.Text.EndsWith("HERO_ACCESSORY_SLOT", StringComparison.OrdinalIgnoreCase))
                    continue;

                var indices = row.GetOrDefault("ItemIndexes", Array.Empty<FStructFallback>());
                var selected = indices.FirstOrDefault(index => index.GetOrDefault("ShapeID", 0) == 0)
                    ?? indices.FirstOrDefault();
                var indexId = selected?.GetOrDefault("IndexID", "") ?? "";
                if (indexId.Length < 7 || !indexId.All(char.IsAsciiDigit)) continue;

                var text = row.GetOrDefault<FText?>("ItemName");
                var (name, tableId, key) = text?.TextHistory switch
                {
                    FTextHistory.Base item => (item.SourceString, item.Namespace, item.Key),
                    FTextHistory.StringTableEntry item => (item.SourceString ?? "", item.TableId.Text, item.Key),
                    _ => (text?.Text ?? "", "", ""),
                };
                var sparse = row.GetOrDefault<FInstancedStruct?>("ItemSparseConfig")?.NonConstStruct;
                var icons = (sparse?.GetOrDefault("BigIcons", Array.Empty<FStructFallback>()) ?? [])
                    .Select(icon => icon.GetOrDefault<FSoftObjectPath>("Icon").AssetPathName.Text)
                    .Where(path => !string.IsNullOrWhiteSpace(path) && !path.Equals("None", StringComparison.OrdinalIgnoreCase))
                    .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();

                items.Add(new { item_id = id.Text, index_id = indexId, source_name = name,
                                table_id = tableId, name_key = key, icons });
            }
            File.WriteAllText(options["out"], JsonSerializer.Serialize(items));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("ERROR: " + error.Message);
            return 1;
        }
    }
}
