// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.Utils;
using CUE4Parse_Conversion.Dto.Meshes;
using CUE4Parse_Conversion.Options;
using CUE4Parse_Conversion.Writers.Gltf;

namespace Atelier.Native;

/// <summary>
/// One-shot mesh export to glTF (.glb), the former AtelierMesh. Defaults match it exactly:
/// first LOD only, morph targets included.
/// </summary>
static class MeshCommand
{
    public static int Run(string[] args)
    {
        try
        {
            var options = GameProvider.Options(args);
            using var provider = GameProvider.Open(options["paks"], options["aes"], options.GetValueOrDefault("usmap"));
            var saved = Export(provider, options["asset"], options["out"],
                allLods: options.GetValueOrDefault("lods", "first") == "all",
                morphs: options.GetValueOrDefault("morphs", "1") != "0");
            Console.WriteLine("OK " + saved);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("ERROR: " + error.Message);
            return 1;
        }
    }

    /// <summary>Export one mesh into <paramref name="outDir"/>; returns the written .glb path.</summary>
    public static string Export(CUE4Parse.FileProvider.AbstractFileProvider provider, string asset, string outDir,
        bool allLods, bool morphs)
    {
        var mesh = provider.LoadPackageObject(asset);
        var package = mesh.Owner?.Name ?? mesh.GetPathName();
        var fixedPath = provider.FixPath(package);
        var lastSlash = fixedPath.LastIndexOf('/');
        var lastDot = fixedPath.LastIndexOf('.');
        package = lastDot > lastSlash ? fixedPath[..lastDot] : fixedPath;
        // The legacy exporter appended the export name only for non-matching packages.
        var relativeBase = (package.SubstringAfterLast('/').Equals(mesh.Name, StringComparison.InvariantCulture)
            ? package : package + '/' + mesh.Name).TrimStart('/');
        string savedFilePath = "";
        foreach (var lod in BuildGlbs(mesh, allLods, morphs))
        {
            if (lod.Data.Length == 0) continue;
            var suffix = allLods ? $"_LOD{lod.Index}" : "";
            savedFilePath = Path.Combine(outDir, relativeBase + suffix + ".glb");
            Directory.CreateDirectory(Path.GetDirectoryName(savedFilePath)!);
            File.WriteAllBytes(savedFilePath, lod.Data);
        }
        if (savedFilePath.Length == 0)
            throw new InvalidDataException("export failed");
        return savedFilePath;
    }

    internal static IEnumerable<(uint Index, byte[] Data)> BuildGlbs(UObject mesh,
        bool allLods, bool morphs, bool preserveMaterialSlots = false)
    {
        var options = new ExportOptions(meshFormat: EMeshFormat.Gltf2,
            meshQuality: allLods ? EMeshQuality.All : EMeshQuality.Highest,
            exportMaterials: false, exportMorphTargets: morphs, includeDisabledMeshSections: true)
        {
            PreserveGltfMaterialSlots = preserveMaterialSlots,
            // The frontend and version 2 animation cache expect the
            // legacy armature name and unit scale on every joint.
            UseLegacyGltfBindPose = true,
        };
        switch (mesh)
        {
            case USkeletalMesh skeletal:
                using (var dto = new SkeletalMeshDto(skeletal, options))
                    foreach (var lod in dto.LODs)
                        yield return (lod.SourceLodIndex, new Gltf(mesh.Name, lod, options).Model.WriteGLB().ToArray());
                break;
            case UStaticMesh stationary:
                using (var dto = new StaticMeshDto(stationary, options))
                    foreach (var lod in dto.LODs)
                        yield return (lod.SourceLodIndex, new Gltf(mesh.Name, lod, options).Model.WriteGLB().ToArray());
                break;
            default:
                throw new InvalidDataException("The selected asset is not a mesh");
        }
    }
}
