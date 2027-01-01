// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Text;
using System.Text.Json;
using KawaiiPhysicsBinding;
using UAssetAPI;
using UAssetAPI.ExportTypes;
using UAssetAPI.UnrealTypes;
using UAssetAPI.Unversioned;

if (args is ["--help"] or ["-h"])
{
    Console.WriteLine("""
        AtelierAssetRepair <staged-directory> --usmap <mapping> [--kawaii]
          [--rebuild-chains] [--options-json <object>]
          [--hidden-materials |
            --hidden-material-bitmaps <csv> --hidden-material-mesh <relative-uasset>]
        """);
    return 0;
}

try
{
    Console.WriteLine(JsonSerializer.Serialize(Repair(RepairRequest.Parse(args))));
    return 0;
}
catch (Exception error)
{
    Console.Error.WriteLine(error.GetBaseException().Message);
    return 1;
}

static object Repair(RepairRequest request)
{
    var root = new DirectoryInfo(request.Directory);
    if (!root.Exists || (root.Attributes & FileAttributes.ReparsePoint) != 0)
        throw new ArgumentException("Select a local staging directory.");

    var assets = root.EnumerateFiles("*", new EnumerationOptions
    {
        RecurseSubdirectories = true,
        AttributesToSkip = FileAttributes.ReparsePoint,
        IgnoreInaccessible = false
    }).Where(file => file.Extension.Equals(".uasset", StringComparison.OrdinalIgnoreCase))
      .OrderBy(file => file.FullName, StringComparer.Ordinal).ToArray();

    var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
    string? selectedMesh = null;
    if (request.Mesh is not null)
    {
        if (Path.IsPathRooted(request.Mesh))
            throw new ArgumentException("The material bitmap target must be relative to the staged directory.");
        selectedMesh = Path.GetFullPath(Path.Combine(root.FullName, request.Mesh));
        if (!assets.Any(file => file.FullName.Equals(selectedMesh, comparison)))
            throw new ArgumentException("The selected skeletal mesh could not be found in the staged mod.");
    }

    var options = new KawaiiPhysicsPortOptions { ForceRebuildChain0 = request.Rebuild };
    KawaiiPhysicsBridge.ApplyOptionsJson(options, request.OptionsJson);
    var mappings = new Usmap(request.Mapping);
    var scratch = Directory.CreateTempSubdirectory("atelier-asset-repair-");
    var replacements = new List<(string Source, string Destination)>();
    var errors = new List<string>();
    int assetsChanged = 0, visited = 0, ported = 0, skipped = 0, hiddenLods = 0;

    try
    {
        foreach (var file in assets)
        {
            string companion = Path.ChangeExtension(file.FullName, ".uexp");
            try
            {
                bool explicitMask = file.FullName.Equals(selectedMesh, comparison);
                bool split = File.Exists(companion);
                if (split && (File.GetAttributes(companion) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("The export companion is a link.");

                options.PatchKawaiiPhysics = request.Kawaii &&
                    (Contains(file.FullName, "KawaiiPhysics") || (split && Contains(companion, "KawaiiPhysics")));
                options.PatchDefaultHiddenMaterials = explicitMask ||
                    (request.HiddenMaterials && Contains(file.FullName, "LODHiddenMaterials",
                        "HiddenMaterialsAssetUserData", "MaterialTagAssetUserData", "RivalsMeshData"));
                options.DefaultHiddenMaterialBitmaps = explicitMask ? request.Bitmaps : null;
                if (!options.PatchKawaiiPhysics && !options.PatchDefaultHiddenMaterials)
                    continue;

                var asset = new UAsset(file.FullName, EngineVersion.VER_UE5_3, mappings)
                {
                    UseSeparateBulkDataFiles = split
                };
                var meshes = asset.Exports.OfType<SkeletalMeshExport>().ToArray();
                if (explicitMask && meshes.Length != 1)
                    throw new InvalidDataException("The selected package must contain exactly one skeletal mesh.");
                options.PatchDefaultHiddenMaterials &= meshes.Length > 0;

                var result = KawaiiPhysicsLegacyPorter.PortLegacyAnimNodes(asset, options);
                if (explicitMask && result.PatchedDefaultHiddenMaterialLods == 0)
                    throw new InvalidDataException("The selected skeletal mesh has no readable LOD material flags.");
                if (result.PortedAnimNodes > 0 || result.PatchedDefaultHiddenMaterialLods > 0)
                {
                    var candidate = scratch.CreateSubdirectory(Guid.NewGuid().ToString("N"));
                    string temporary = Path.Combine(candidate.FullName, file.Name);
                    asset.Write(temporary);
                    Verify(temporary, mappings, meshes, result);
                    replacements.Add((temporary, file.FullName));
                    if (split)
                        replacements.Add((Path.ChangeExtension(temporary, ".uexp"), companion));
                    assetsChanged++;
                }
                visited += result.VisitedAnimNodes;
                ported += result.PortedAnimNodes;
                skipped += result.SkippedExistingChains;
                hiddenLods += result.PatchedDefaultHiddenMaterialLods;
            }
            catch (Exception error)
            {
                errors.Add($"{Path.GetRelativePath(root.FullName, file.FullName)} — {error.GetBaseException().Message}");
            }
        }

        // The caller owns this disposable staging directory and publishes only after success.
        foreach (var (source, destination) in replacements)
            File.Move(source, destination, overwrite: true);
    }
    finally
    {
        scratch.Delete(recursive: true);
    }

    return new
    {
        assets_changed = assetsChanged,
        visited_anim_nodes = visited,
        ported_anim_nodes = ported,
        skipped_existing_chains = skipped,
        patched_hidden_material_lods = hiddenLods,
        errors
    };
}

static void Verify(string path, Usmap mappings, SkeletalMeshExport[] original,
                   KawaiiPhysicsLegacyPortResult expected)
{
    var asset = new UAsset(path, EngineVersion.VER_UE5_3, mappings);
    if (expected.PortedAnimNodes > 0)
    {
        var check = KawaiiPhysicsLegacyPorter.PortLegacyAnimNodes(asset, new KawaiiPhysicsPortOptions());
        if (check.VisitedAnimNodes != expected.VisitedAnimNodes ||
            check.SkippedExistingChains != expected.PortedAnimNodes + expected.SkippedExistingChains ||
            check.PortedAnimNodes != 0)
            throw new InvalidDataException("KawaiiPhysics chain readback did not match the modified nodes.");
    }

    if (expected.PatchedDefaultHiddenMaterialLods > 0)
    {
        var readback = asset.Exports.OfType<SkeletalMeshExport>().ToArray();
        if (readback.Length != original.Length)
            throw new InvalidDataException("Skeletal mesh export count changed during readback.");
        for (int mesh = 0; mesh < original.Length; mesh++)
        {
            var expectedFlags = HiddenMaterialsReader.ExtractFromCookedMesh(original[mesh]);
            var actualFlags = HiddenMaterialsReader.ExtractFromCookedMesh(readback[mesh]);
            if (expectedFlags.Count != actualFlags.Count ||
                expectedFlags.Where((flags, lod) => !flags.SequenceEqual(actualFlags[lod])).Any())
                throw new InvalidDataException("Per-LOD hidden-material flag readback did not match.");
        }
    }
}

static bool Contains(string path, params string[] markers)
{
    // UE FNames may be stored as ASCII or UTF-16LE.
    var needles = markers.SelectMany(marker => new[]
    {
        Encoding.ASCII.GetBytes(marker),
        Encoding.Unicode.GetBytes(marker)
    }).ToArray();
    int overlap = needles.Max(bytes => bytes.Length) - 1;
    byte[] buffer = new byte[64 * 1024 + overlap];
    using var stream = File.OpenRead(path);
    int retained = 0;
    while (true)
    {
        int read = stream.Read(buffer, retained, buffer.Length - retained);
        if (read == 0)
            return false;
        var window = buffer.AsSpan(0, read + retained);
        foreach (var needle in needles)
            if (window.IndexOf(needle) >= 0)
                return true;
        retained = Math.Min(overlap, window.Length);
        window[^retained..].CopyTo(buffer);
    }
}

record RepairRequest(string Directory, string Mapping, bool Kawaii, bool Rebuild, string? OptionsJson,
                     bool HiddenMaterials, IReadOnlyList<ulong>? Bitmaps, string? Mesh)
{
    public static RepairRequest Parse(string[] args)
    {
        if (args.Length == 0 || args[0].StartsWith("--", StringComparison.Ordinal))
            throw new ArgumentException("Select a staging directory. Run AtelierAssetRepair --help for options.");

        var flags = new HashSet<string>(StringComparer.Ordinal);
        var values = new Dictionary<string, string>(StringComparer.Ordinal);
        for (int i = 1; i < args.Length; i++)
        {
            string flag = args[i];
            if (!flags.Add(flag))
                throw new ArgumentException($"Option {flag} was supplied more than once.");
            switch (flag)
            {
                case "--usmap" or "--options-json" or "--hidden-material-bitmaps" or "--hidden-material-mesh":
                    if (i + 1 == args.Length || args[i + 1].StartsWith("--", StringComparison.Ordinal))
                        throw new ArgumentException($"Missing value for {flag}.");
                    values.Add(flag, args[++i]);
                    break;
                case "--kawaii" or "--rebuild-chains" or "--hidden-materials":
                    break;
                default:
                    throw new ArgumentException($"Unknown option {flag}.");
            }
        }

        bool kawaii = flags.Contains("--kawaii");
        bool rebuild = flags.Contains("--rebuild-chains");
        bool auto = flags.Contains("--hidden-materials");
        string? bitmap = values.GetValueOrDefault("--hidden-material-bitmaps");
        string? mesh = values.GetValueOrDefault("--hidden-material-mesh");
        string? options = values.GetValueOrDefault("--options-json");
        if ((bitmap is null) != (mesh is null) || (auto && bitmap is not null))
            throw new ArgumentException("Supply a mesh with explicit material bitmaps, or use automatic hidden materials.");
        if (!kawaii && (rebuild || options is not null))
            throw new ArgumentException("Enable KawaiiPhysics to set chain or physics options.");
        if (!kawaii && !auto && bitmap is null)
            throw new ArgumentException("Select at least one asset repair.");
        if (!values.TryGetValue("--usmap", out var mapping) || !File.Exists(mapping))
            throw new ArgumentException("Select an existing game mapping.");
        var bitmaps = bitmap is null ? null : KawaiiPhysicsBridge.ParseDefaultHiddenMaterialBitmaps(bitmap);
        return new RepairRequest(args[0], mapping, kawaii, rebuild, options, auto, bitmaps, mesh);
    }
}
