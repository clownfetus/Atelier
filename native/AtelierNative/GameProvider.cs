// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using CUE4Parse.Encryption.Aes;
using CUE4Parse.FileProvider;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.VirtualFileSystem;
using CUE4Parse.UE4.Objects.Core.Misc;
using CUE4Parse.UE4.Versions;

namespace Atelier.Native;

/// <summary>
/// Opens the game's own containers only. Mods (~mods, loose files) and the Project Galacta loader
/// sit beside or below the Paks folder and would otherwise shadow pristine packages, which is how
/// a decode used to silently return someone's installed mod instead of the game asset.
/// </summary>
static class GameProvider
{
    // Keep in sync with atelier.config.MODLOADER_STEMS.
    internal static bool IsStockArchive(string name)
    {
        var extension = Path.GetExtension(name);
        if (!extension.Equals(".pak", StringComparison.OrdinalIgnoreCase)
            && !extension.Equals(".utoc", StringComparison.OrdinalIgnoreCase)) return false;
        var stem = Path.GetFileNameWithoutExtension(name);
        return !stem.Equals("!ProjectGalacta_9999999_P", StringComparison.OrdinalIgnoreCase)
            && !stem.Equals("!PG_VFXLab-Addon_9999999_P", StringComparison.OrdinalIgnoreCase);
    }

    public static DefaultFileProvider Open(string paks, string aesHex, string? usmap)
    {
        var provider = new DefaultFileProvider(paks, SearchOption.TopDirectoryOnly,
            new VersionContainer(EGame.GAME_MarvelRivals), StringComparer.OrdinalIgnoreCase);
        try
        {
            foreach (var file in new DirectoryInfo(paks).EnumerateFiles("*", SearchOption.TopDirectoryOnly))
                if (IsStockArchive(file.Name))
                    provider.RegisterVfs(file);
            provider.SubmitKey(new FGuid(), new FAesKey(aesHex));
            RebuildIndex(provider);
            if (!string.IsNullOrEmpty(usmap))
                provider.MappingsContainer = new FileUsmapTypeMappingsProvider(usmap);
            return provider;
        }
        catch
        {
            provider.Dispose();
            throw;
        }
    }

    /// <summary>
    /// CUE4Parse mounts concurrently, and Rivals' dotted build filenames can
    /// have equal engine priority. Select winners before any package reads.
    /// Verification can supply the original stock reader set: explicitly
    /// mounted mod archives take precedence over stock, including by ID.
    /// </summary>
    internal static void RebuildIndex(DefaultFileProvider provider, IReadOnlySet<IAesVfsReader>? stockReaders = null)
    {
        // A stock alias can share a package ID with a staged package even
        // after merging paths. Both lookups must use the same reader priority.
        var mounted = provider.MountedVfs.ToArray();
        foreach (var reader in mounted)
            if (reader is AbstractVfsReader archive)
                archive.MountPriority = stockReaders is not null && !stockReaders.Contains(reader) ? 1 : 0;

        var readers = mounted.OrderBy(reader => (IVfsReader)reader)
            .ThenBy(reader => reader.Name, StringComparer.Ordinal);
        var files = new GameFileSet(StringComparer.OrdinalIgnoreCase);
        foreach (var reader in readers)
            foreach (var file in reader.Files.Values)
                files.Set(file);

        // AddFiles now constructs both normal and hidden optional package indexes.
        provider.Files.Clear();
        provider.Files.AddFiles(files);
    }

    /// <summary>Whether CUE4Parse-Natives (ACL animation decompression) loaded beside the executable.</summary>
    public static bool NativesAvailable()
    {
        try { return CUE4Parse.Utils.CUE4ParseNatives.IsFeatureAvailable("ACL"); }
        catch { return false; }
    }

    public static Dictionary<string, string> Options(string[] args)
    {
        var options = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i + 1 < args.Length; i += 2)
            options[args[i].TrimStart('-')] = args[i + 1];
        return options;
    }
}
