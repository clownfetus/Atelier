// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.IO.Objects;
using CUE4Parse.UE4.Objects.UObject;

namespace Atelier.Native;

// Used only in a disposable probe process. Do not enable shader deserialization
// on the resident preview provider or mix its cached objects with this reader.
static class ShaderResources
{
    const string Mount = "Marvel/Content/Marvel/";
    const string Root = "/Game/Marvel/";

    internal static object Read(DefaultFileProvider provider, string path)
    {
        if (!path.StartsWith(Mount, StringComparison.Ordinal))
            throw new InvalidDataException("Expected a stock Marvel material path");
        var material = provider.LoadPackageObject(path) as UMaterialInterface
            ?? throw new InvalidDataException("Expected a material or material instance");
        var selected = material;
        var chain = new List<string>();
        var owner = path[Mount.Length..];
        while (true)
        {
            if (chain.Count == 32 || chain.Contains(owner, StringComparer.OrdinalIgnoreCase))
                throw new InvalidDataException("Invalid material parent chain");
            chain.Add(owner);
            if (material is UMaterial) break;
            if (material is not UMaterialInstance instance)
                throw new InvalidDataException("Unsupported material type");
            // Never substitute a parent's shader when the selected instance
            // owns a static permutation, even if its parser returned no maps.
            if (instance.bHasStaticPermutationResource) break;
            var parent = instance.Parent;
            var name = parent?.ResolvedObject?.GetPathName();
            if (name == null || !name.StartsWith(Root, StringComparison.Ordinal)
                || parent?.TryLoad<UMaterialInterface>(out var next) != true)
                throw new InvalidDataException($"Unresolved parent of {owner}");
            owner = name[Root.Length..].Split('.')[0];
            material = next;
        }

        if (!provider.Files.TryGetValue(Mount + owner + ".uasset", out var entry)
            || entry is not FIoStoreEntry { IsPackageData: true, IsOptionalSegmentPackage: false } file)
            throw new InvalidDataException("No stock material package entry");
        var resources = new List<object>();
        int remaining = 8192;
        foreach (var resource in material.LoadedMaterialResources ?? [])
        {
            var map = resource.LoadedShaderMap;
            if (map?.Content is not FMaterialShaderMapContent content || map.ResourceHash is not { } hash)
                throw new InvalidDataException("Missing or inline material shader map");
            if (resources.Count >= 64)
                throw new InvalidDataException("Too many material shader maps");
            var pixels = new List<object>();
            // Some stock package-store entries omit their optional map list.
            // Record *all* referenced resource ordinals so the archive can
            // independently confirm every stage, including non-mesh shaders.
            var stages = new Dictionary<int, int>();
            void Stage(FShader shader)
            {
                int ordinal = shader.ResourceIndex, stage = (int)shader.Target.Frequency;
                if (ordinal is < 0 or >= 8192 ||
                    (stages.TryGetValue(ordinal, out int previous) && previous != stage))
                    throw new InvalidDataException("Inconsistent shader resource ordinal");
                stages[ordinal] = stage;
            }
            void ReadStages(FShaderMapContent table)
            {
                foreach (var shader in table.Shaders) Stage(shader);
                foreach (var pipeline in table.ShaderPipelines)
                    foreach (var shader in pipeline.Shaders)
                        if (shader is not null) Stage(shader);
            }
            ReadStages(content);
            foreach (var mesh in content.OrderedMeshShaderMaps)
            {
                ReadStages(mesh);
                if (mesh.ShaderTypes.Length != mesh.Shaders.Length || mesh.ShaderPermutations.Length != mesh.Shaders.Length)
                    throw new InvalidDataException("Inconsistent mesh shader arrays");
                for (int i = 0; i < mesh.Shaders.Length; i++)
                {
                    var shader = mesh.Shaders[i];
                    if ((int)shader.Target.Frequency != 3) continue;
                    if (shader.Type.Hash != mesh.ShaderTypes[i].Hash)
                        throw new InvalidDataException("Inconsistent shader type");
                    AddPixel(shader, mesh.VertexFactoryTypeName, mesh.ShaderPermutations[i], null, pixels, ref remaining);
                }
                foreach (var pipeline in mesh.ShaderPipelines)
                    for (int i = 0; i < pipeline.Shaders.Length; i++)
                        if (pipeline.Shaders[i] is { } shader && (int)shader.Target.Frequency == 3)
                            AddPixel(shader, mesh.VertexFactoryTypeName, pipeline.PermutationIds[i],
                                pipeline.TypeName, pixels, ref remaining);
            }
            var inputs = content.MaterialCompilationOutput?.UniformExpressionSet;
            // These are identifiers in the cooked material. TextureIndex and
            // DefaultValueOffset are not live GPU registers or buffer offsets.
            var parameters = new List<object>();
            if (inputs != null)
            {
                foreach (var numeric in inputs.UniformNumericParameters)
                    parameters.Add(Parameter(numeric.ParameterInfo, numeric.ParameterType.ToString()));
                foreach (var group in inputs.UniformTextureParameters)
                    foreach (var texture in group)
                        if (texture.ParameterInfo is { } info)
                            parameters.Add(Parameter(info, "Texture"));
                if ((remaining -= parameters.Count) < 0)
                    throw new InvalidDataException("Too many material parameters");
            }
            resources.Add(new {
                quality = map.ShaderMapId.QualityLevel.ToString(),
                feature = map.ShaderMapId.FeatureLevel.ToString(),
                platform = map.ShaderPlatform.ToString(),
                map_hash = hash.ToString().ToLowerInvariant(), pixels, parameters,
                stages = Enumerable.Range(0, stages.Count).All(stages.ContainsKey)
                    ? Enumerable.Range(0, stages.Count).Select(i => stages[i]).ToArray() : null,
                preshaders = inputs is null ? null : ShaderPreshaders.Read(inputs, selected, provider)
            });
        }
        // A package can still have candidate map hashes when CUE4Parse could
        // not read the material resources. Return the owner for cross-checking.
        return new { schema = 1, chain, owner, resources, container = file.Vfs.Name,
            package_id = file.ChunkId.ChunkId.ToString("x16") };
    }

    static object Parameter(FMemoryImageMaterialParameterInfo info, string kind) =>
        new { name = info.Name.Text, association = info.Association.ToString(), index = info.Index, kind };

    static void AddPixel(FShader shader, FHashedName factory, int permutation,
        FHashedName? pipeline, List<object> pixels, ref int remaining)
    {
        if (--remaining < 0 || shader.ResourceIndex < 0 || shader.VFType.Hash != factory.Hash)
            throw new InvalidDataException("Invalid mesh shader reference");
        HashedNamesProvider.TryGetEntry(shader.Type.Hash, out var name);
        HashedNamesProvider.TryGetEntry(factory.Hash, out var vf);
        pixels.Add(new {
            resource_index = shader.ResourceIndex, frequency = (int)shader.Target.Frequency,
            vertex_factory = factory.Hash.ToString("x16"), vertex_factory_name = vf,
            shader_type = shader.Type.Hash.ToString("x16"), shader_type_name = name,
            permutation, pipeline = pipeline?.Hash.ToString("x16")
        });
    }
}
