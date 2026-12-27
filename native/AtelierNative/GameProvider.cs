using CUE4Parse.Encryption.Aes;
using CUE4Parse.FileProvider;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.IO.Objects;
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
    const string GalactaLoader = "!projectgalacta_9999999_p";

    public static DefaultFileProvider Open(string paks, string aesHex, string? usmap)
    {
        var provider = new DefaultFileProvider(paks, SearchOption.TopDirectoryOnly,
            new VersionContainer(EGame.GAME_MarvelRivals), StringComparer.OrdinalIgnoreCase);
        try
        {
            foreach (var file in new DirectoryInfo(paks).EnumerateFiles("*", SearchOption.TopDirectoryOnly))
                if ((file.Extension.Equals(".pak", StringComparison.OrdinalIgnoreCase)
                     || file.Extension.Equals(".utoc", StringComparison.OrdinalIgnoreCase))
                    && !Path.GetFileNameWithoutExtension(file.Name).Equals(GalactaLoader, StringComparison.OrdinalIgnoreCase))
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
        var readers = provider.MountedVfs
            .OrderBy(reader => stockReaders is not null && !stockReaders.Contains(reader) ? 1 : 0)
            .ThenBy(reader => reader.ReadOrder)
            .ThenBy(reader => reader.Name, StringComparer.OrdinalIgnoreCase)
            .ThenBy(reader => reader.Name, StringComparer.Ordinal)
            .ToArray();
        var rank = new Dictionary<IVfsReader, int>();
        var files = new GameFileSet(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < readers.Length; i++)
        {
            var reader = readers[i];
            rank[reader] = i;
            // The new set keeps shared folder/name strings instead of building
            // and retaining a second full path string for every mounted file.
            foreach (var file in reader.Files.Values)
                files.Set(file);
        }

        // Reader-local ID dictionaries are released on mount upstream. Rebuild
        // both indexes from the surviving files, using the same archive rank.
        // Optional package chunks (including hidden .o.uasset) must be routed
        // separately: they share a package ID with the normal package.
        var packages = new Dictionary<FPackageId, GameFile>();
        var optional = new Dictionary<FPackageId, GameFile>();
        foreach (var file in files.Values)
        {
            if (file is not FIoStoreEntry { IsPackageData: true } io) continue;
            var index = io.IsOptionalSegmentPackage || io.IsOptionalPackage ? optional : packages;
            var id = io.ChunkId.AsPackageId();
            if (!index.TryGetValue(id, out var existing) ||
                rank[io.Vfs] > rank[((VfsEntry)existing).Vfs] ||
                rank[io.Vfs] == rank[((VfsEntry)existing).Vfs] &&
                StringComparer.Ordinal.Compare(io.Path, existing.Path) > 0)
                index[id] = io;
        }

        provider.Files.Clear();
        provider.Files.AddFiles(files, packageFiles: packages, optionalSegmentPackageFiles: optional);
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
