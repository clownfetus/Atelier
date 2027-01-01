// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using Atelier.Native;
using CUE4Parse.FileProvider;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.FileProvider.Vfs;
using CUE4Parse.Compression;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.IO;
using CUE4Parse.UE4.IO.Objects;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Readers;
using CUE4Parse.UE4.Versions;
using CUE4Parse.UE4.VirtualFileSystem;

if (args.Length != 1)
    throw new ArgumentException("Pass the pinned CUE4Parse UE5_8 fixture directory.");

string fixtures = Path.GetFullPath(args[0]);
const string Target = "CUE4ParseFixtures/Content/PatchFixtures/DA_PatchTarget.uasset";
const string Package = "/Game/PatchFixtures/DA_PatchTarget";
var id = FPackageId.FromName(Package);

foreach (var extension in new[] { ".utoc", ".pak" })
{
    Check(!GameProvider.IsStockArchive("!ProjectGalacta_9999999_P" + extension), "exclude Galacta loader");
    Check(!GameProvider.IsStockArchive("!PG_VFXLab-Addon_9999999_P" + extension), "exclude VFX Lab");
    Check(GameProvider.IsStockArchive("pakchunkVFX-Windows" + extension), "keep game VFX");
}

using (var scratch = new Scratch())
{
    // A later filename must not outrank IoStore at equal engine priority.
    var utoc = CopyPair(scratch.Directory, "CUE4ParseFixtures-PatchBase_0_P", "A");
    var pak = Path.Combine(scratch.Directory, "Z.pak");
    File.Copy(Path.Combine(fixtures, "Patch", "Pak", "CUE4ParseFixtures-PatchBase.pak"), pak);
    using var provider = Provider(scratch.Directory);
    provider.RegisterVfs(utoc);
    provider.RegisterVfs(pak);
    Check(provider.Mount() == 2, "mixed archives mounted");
    var readers = provider.MountedVfs.Where(r => r.Files.ContainsKey(Target)).ToArray();
    Check(readers.Length == 2 && readers[0].ReadOrder == readers[1].ReadOrder, "both archives contain the same path at equal priority");
    GameProvider.RebuildIndex(provider);
    Check(provider.Files[Target] is FIoStoreEntry entry && ReferenceEquals(entry, provider.FilesById[id]),
        "IoStore wins over pak for both path and ID");
}

foreach (bool reverse in new[] { false, true })
{
    // These are upstream's small, unencrypted test packages, not game assets.
    using var scratch = new Scratch();
    var baseName = CopyPair(scratch.Directory, "CUE4ParseFixtures-PatchBase", "pakchunk0-1.1.3962284_P");
    var patchName = CopyPair(scratch.Directory, "CUE4ParseFixtures-PatchBase_0_P", "pakchunk0-1.1.3984769_P");
    using var provider = Provider(scratch.Directory);
    foreach (var name in reverse ? new[] { patchName, baseName } : new[] { baseName, patchName })
    {
        provider.RegisterVfs(name);
        Check(provider.Mount() == 1, "fixture archive mounted");
    }
    var readers = provider.MountedVfs.OfType<IoStoreReader>().Where(r => r.Name.StartsWith("pakchunk")).ToArray();
    Check(readers.Length == 2 && readers[0].ReadOrder == readers[1].ReadOrder, "dotted builds have equal engine priority");

    GameProvider.RebuildIndex(provider);
    Check(provider.LoadPackageObject<CUE4Parse.UE4.Assets.Exports.UObject>(Package + ".DA_PatchTarget").Get<int>("BaseMarker") == 0x22222222,
        "winning patched data decodes");
    var referencer = provider.LoadPackageObject<CUE4Parse.UE4.Assets.Exports.UObject>(
        "/Game/PatchFixtures/DA_PatchReferencer.DA_PatchReferencer");
    var hardTarget = referencer.Get<FPackageIndex>("HardObjectReference").Load();
    Check(hardTarget is not null && hardTarget.Get<int>("BaseMarker") == 0x22222222, "hard import resolves to patch");
    var softPath = referencer.Get<FSoftObjectPath>("SoftObjectReference").ToString();
    Check(provider.LoadPackageObject<CUE4Parse.UE4.Assets.Exports.UObject>(softPath).Get<int>("BaseMarker") == 0x22222222,
        "soft import resolves to patch");
    // Model optional index entries by naming an existing valid package chunk
    // as an optional companion. This checks routing/visibility, not decoding
    // the fixture bytes as a real optional realm.
    foreach (var reader in readers)
    {
        var normal = (FIoStoreEntry)reader.Files[Target];
        int tocIndex = Array.FindIndex(reader.TocResource.ChunkIds, x => x.Equals(normal.ChunkId));
        Check(tocIndex >= 0, "fixture chunk exists");
        reader.Files.Set(new FIoStoreEntry(reader, Target.Replace(".uasset", ".o.uasset"), (uint)tocIndex));
    }

    GameProvider.RebuildIndex(provider);
    var selected = provider.Files[Target];
    Check(((VfsEntry)selected).Vfs.Name == Path.GetFileName(patchName), "dotted filename winner independent of mount order");
    Check(ReferenceEquals(selected, provider.FilesById[id]), "path and normal package ID agree");
    Check(ReferenceEquals(selected, provider.Files["/" + Target.ToUpperInvariant()]), "case/leading slash path lookup");
    var optional = provider.Files[Target.Replace(".uasset", ".o.uasset")];
    Check(!ReferenceEquals(selected, optional) && optional.IsHidden, "optional segment is distinct and hidden");
    Check(ReferenceEquals(optional, provider.Files.OptionalById[id]), "optional segment ID selects the matching patch");
    Check(!provider.Files.Values.Contains(optional), "hidden optional entries stay out of listings");
}

using (var scratch = new Scratch())
{
    // A mod with a plain filename has lower engine read order than stock _P.
    // Verification must still resolve the mod by both its root path and ID.
    string stock = CopyPair(scratch.Directory, "CUE4ParseFixtures-PatchBase", "stock_999_P");
    string mod = CopyPair(scratch.Directory, "CUE4ParseFixtures-PatchBase_0_P", "mod");
    using var provider = Provider(scratch.Directory);
    provider.RegisterVfs(stock);
    Check(provider.Mount() == 1, "stock mounted");
    GameProvider.RebuildIndex(provider);
    var original = (FIoStoreEntry)provider.Files[Target];
    var stockReaders = provider.MountedVfs.ToHashSet();
    provider.RegisterVfs(mod);
    Check(provider.Mount() == 1, "mod mounted");
    GameProvider.RebuildIndex(provider, stockReaders);
    var selected = provider.Files[Target];
    Check(!ReferenceEquals(original, selected), "mod wins over stock even at lower engine priority");
    Check(((VfsEntry)selected).Vfs.Name == Path.GetFileName(mod), "mod archive selected");
    Check(ReferenceEquals(selected, provider.FilesById[id]), "mod path and package ID agree");
    Check(provider.LoadPackageObject<CUE4Parse.UE4.Assets.Exports.UObject>(Package + ".DA_PatchTarget").Get<int>("BaseMarker") == 0x22222222,
        "mod bytes are decoded rather than the stock asset");

    // An alternate stock path can survive path merging with the same chunk ID.
    // Both paths remain readable, but hard imports still need the staged data.
    var stockReader = original.IoStoreReader;
    int chunk = Array.FindIndex(stockReader.TocResource.ChunkIds, x => x.Equals(original.ChunkId));
    string alias = Target.Replace("DA_PatchTarget", "StockAlias");
    stockReader.Files.Set(new FIoStoreEntry(stockReader, alias, (uint)chunk));
    GameProvider.RebuildIndex(provider, stockReaders);
    Check(provider.Files.ContainsKey(alias) && ReferenceEquals(selected, provider.FilesById[id]),
        "mod wins by ID even when stock has a second path");
}

var voiceFiles = new GameFileSet(StringComparer.OrdinalIgnoreCase);
foreach (var path in new[] { "Z/1053001_HeroVoice.uasset", "A/MarvelHeroVoiceTable.uasset",
    "A/1025001_HEROVOICE.UASSET", "A/MarvelHeroVoiceTable.uasset.bak", "MarvelHeroVoiceTable.uasset", "A/Unrelated.uasset" })
    voiceFiles.Set(new TestFile(path));
var index = new FileProviderDictionary();
index.AddFiles(voiceFiles);
Check(HeroVoiceLookup.TablePaths(index).SequenceEqual(new[] { "A/1025001_HEROVOICE.UASSET", "A/MarvelHeroVoiceTable.uasset", "Z/1053001_HeroVoice.uasset" }),
    "voice table scan preserves exact suffix, folder requirement and sorted order");
Console.WriteLine("PASS: Galacta isolation, IoStore over pak, dotted patches, path/ID/optional routing, aliased mod overlay, decoded fixture data and voice tables");

DefaultFileProvider Provider(string directory)
{
    var provider = new DefaultFileProvider(directory, SearchOption.TopDirectoryOnly,
        new VersionContainer(EGame.GAME_UE5_8), StringComparer.OrdinalIgnoreCase);
    provider.RegisterVfs(Path.Combine(fixtures, "IoStore", "Tagged", "global.utoc"));
    // The global container has no directory index; the first package mount reads it.
    return provider;
}

string CopyPair(string directory, string sourceStem, string targetStem)
{
    foreach (var extension in new[] { ".utoc", ".ucas" })
        File.Copy(Path.Combine(fixtures, "Patch", "IoStore", sourceStem + extension), Path.Combine(directory, targetStem + extension));
    return Path.Combine(directory, targetStem + ".utoc");
}

static void Check(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}

sealed class Scratch : IDisposable
{
    public string Directory { get; } = System.IO.Directory.CreateTempSubdirectory("atelier-index-check-").FullName;
    public void Dispose() => System.IO.Directory.Delete(Directory, recursive: true);
}

sealed class TestFile(string path) : GameFile(path, 0)
{
    public override bool IsEncrypted => false;
    public override CompressionMethod CompressionMethod => CompressionMethod.None;
    public override byte[] Read(FByteBulkDataHeader? header = null) => throw new NotSupportedException();
    public override FArchive CreateReader(FByteBulkDataHeader? header = null) => throw new NotSupportedException();
}
