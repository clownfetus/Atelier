// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.Assets.Exports.Texture;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;

namespace Atelier.Native;

// Called only by the isolated shader reader. Keep raw HDR components and explicit
// zero overrides. The editor-facing material summary rounds and drops some of them.
static class ShaderPreshaders
{
    const int Limit = 8192;
    const string Prefix = "/Game/Marvel/";

    static string? Relative(string? path) =>
        path?.StartsWith(Prefix, StringComparison.Ordinal) == true ? path[Prefix.Length..].Split('.')[0] : null;

    static object? NumericValue(object? value) => value switch
    {
        float scalar when float.IsFinite(scalar) => scalar,
        FLinearColor c when float.IsFinite(c.R) && float.IsFinite(c.G) && float.IsFinite(c.B) && float.IsFinite(c.A)
            => new[] { c.R, c.G, c.B, c.A },
        _ => null
    };

    record Saved(object? value, string? source);

    // Walk child first, including parents above the static permutation owner.
    // Resolve only full global identities. An ambiguous override blocks fallback.
    sealed class Overrides
    {
        readonly Dictionary<string, Saved> saved = new(StringComparer.OrdinalIgnoreCase);
        public readonly UMaterial? Master;
        public readonly List<string> Instances = [];
        public readonly FPackageIndex?[] References = [];

        public Overrides(UMaterialInterface selected)
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            int remaining = Limit;
            while (selected is UMaterialInstanceConstant instance)
            {
                var path = Relative(instance.GetPathName());
                if (path is null || seen.Count >= 32 || !seen.Add(path)) return;
                Instances.Add(path);
                var local = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                void Add(string kind, string name, FMaterialParameterInfo? info, object? value)
                {
                    if (--remaining < 0) throw new InvalidDataException("Too many saved material parameters");
                    if (info != null && info.Association != EMaterialParameterAssociation.GlobalParameter) return;
                    var key = kind + ":" + name;
                    if (saved.TryGetValue(key, out var previous) && previous.source != path) return;
                    bool valid = info?.Index == -1 && info.Name.Text.Equals(name, StringComparison.OrdinalIgnoreCase);
                    saved[key] = new Saved(valid && local.Add(key) ? value : null, path);
                }
                foreach (var p in instance.ScalarParameterValues)
                    Add("Scalar", p.Name, p.ParameterInfo, NumericValue(p.ParameterValue));
                foreach (var p in instance.VectorParameterValues)
                    Add("Vector", p.Name, p.ParameterInfo, NumericValue(p.ParameterValue));
                foreach (var p in instance.TextureParameterValues)
                    Add("Texture", p.Name, p.ParameterInfo, Relative(p.ParameterValue?.ResolvedObject?.GetPathName()));
                if (instance.Parent?.TryLoad<UMaterialInterface>(out var next) != true) return;
                selected = next;
            }
            Master = selected as UMaterial;
            // CUE4Parse also appends a scan of imports to ReferencedTextures.
            // Only use explicitly serialized reference arrays for indexed defaults.
            if (Master != null && (Master.CachedExpressionData?.TryGetValue(out FPackageIndex?[] refs, "ReferencedTextures") == true
                || Master.TryGetValue(out refs, "ReferencedTextures")))
                References = refs;
        }

        public Saved? Find(string kind, string name) => saved.GetValueOrDefault(kind + ":" + name);
    }

    static bool Global(FMemoryImageMaterialParameterInfo? info) =>
        info is { Association: EMaterialParameterAssociation.GlobalParameter, Index: -1 } && !info.Name.IsNone;

    // ParameterRuntimeUpdate is a cooked set. Its serialized ordinal is evidence
    // for a name's membership, never a constant-buffer slot assignment.
    static (string[], Dictionary<string, object>, Dictionary<string, object>) RuntimeInputs(Overrides values)
    {
        var vectors = new Dictionary<string, object>();
        var scalars = new Dictionary<string, object>();
        var data = values.Master?.CachedExpressionData;
        if (data == null || !data.TryGetValue(out FName[] runtime, "ParameterRuntimeUpdate")
            || runtime.Length > Limit || !data.TryGetAllValues(out FStructFallback[] entries, "RuntimeEntries")
            || entries.Length < 2) return ([], vectors, scalars);
        var updates = runtime.Select(n => n.Text).ToArray();
        if (updates.Distinct(StringComparer.OrdinalIgnoreCase).Count() != updates.Length)
            throw new InvalidDataException("Ambiguous runtime parameter names");
        void ReadSet<T>(int group, string kind, IEnumerable<string> requested)
        {
            if (entries[group] == null || !entries[group].TryGetValue(out FMaterialParameterInfo[] names, "ParameterInfoSet")
                || !data.TryGetValue(out T[] defaults, kind + "Values")
                || names.Length > Limit || names.Length != defaults.Length) return;
            foreach (string name in requested)
            {
                int ordinal = Array.IndexOf(updates, name);
                if (ordinal < 0) continue;
                bool Match(FMaterialParameterInfo p) => p is { Association: EMaterialParameterAssociation.GlobalParameter, Index: -1 }
                    && p.Name.Text.Equals(name, StringComparison.OrdinalIgnoreCase);
                int index = Array.FindIndex(names, Match);
                if (index < 0 || Array.FindLastIndex(names, Match) != index) continue;
                var saved = values.Find(kind, name);
                var value = saved != null ? saved.value : NumericValue(defaults[index]);
                var source = saved?.source ?? Relative(values.Master?.GetPathName());
                var origin = value == null ? "unresolved" : saved != null ? "override" : "default";
                if (kind == "Vector")
                    vectors[name] = new { value, source, origin, runtime_index = ordinal, vector_index = index };
                else
                    scalars[name] = new { value, source, origin, runtime_index = ordinal, scalar_index = index };
            }
        }
        ReadSet<float>(0, "Scalar", ["NormalIntensity", "BaseGlowPower", "EmissiveStrength"]);
        var palette = Enumerable.Range(1, 7).SelectMany(i => new[] { $"Region {i} - ColorA", $"Region {i} - ColorB" });
        ReadSet<FLinearColor>(1, "Vector", palette.Append("EmissiveColor"));
        return (updates, vectors, scalars);
    }

    // Only the probe's stock provider is used here. Reading platform headers
    // leaves the mip payloads lazy. Keep serialized flags distinct from defaults.
    static object? TextureMetadata(DefaultFileProvider provider, string path)
    {
        if (!provider.TryLoadPackageObject<UTexture2D>("Marvel/Content/Marvel/" + path, out var texture)
            || Relative(texture.GetPathName()) != path || texture.PlatformData.VTData != null)
            return null;
        var platform = texture.PlatformData;
        if (platform.SizeX <= 0 || platform.SizeY <= 0 || platform.Mips is not { Length: > 0 }) return null;
        return new {
            format = texture.Format.ToString(), srgb = texture.SRGB, filter = texture.Filter.ToString(),
            address_x = texture.GetTextureAddressX().ToString(), address_y = texture.GetTextureAddressY().ToString(),
            width = platform.SizeX, height = platform.SizeY, mips = platform.Mips.Length,
            compression = texture.CompressionSettings.ToString(), lod_group = texture.LODGroup.ToString(),
            serialized = texture.Properties.Select(p => p.Name.Text).Where(n => n is
                "SRGB" or "Filter" or "AddressX" or "AddressY" or "LODGroup" or "CompressionSettings").Distinct()
        };
    }

    internal static object? Read(FUniformExpressionSet inputs, UMaterialInterface selected, DefaultFileProvider provider)
    {
        var layout = inputs.UniformBufferLayoutInitializer;
        if (inputs.UniformPreshaderData == null || inputs.UniformPreshaderData.bPreshader2
            || inputs.UniformPreshaders.Any(p => p is not FMaterialUniformPreshaderHeader_5_1)
            || inputs.UniformPreshaderBufferSize is 0 or > 4096 || layout == null
            || inputs.UniformPreshaderData.Data.Length > 262144 || inputs.UniformPreshaders.Length > Limit
            || inputs.UniformPreshaderFields.Length > Limit || inputs.UniformNumericParameters.Length > Limit
            || layout.Resources.Length > Limit || inputs.UniformTextureParameters.Sum(t => t.Length) > Limit)
            return null;
        var values = new Overrides(selected);
        var numeric = inputs.UniformNumericParameters.Select(p => {
            var info = p.ParameterInfo;
            string kind = p.ParameterType.ToString(), name = info.Name.Text;
            var saved = Global(info) ? values.Find(kind, name) : null;
            // CUE4Parse already decoded Value from the default-value table.
            // The preshader field, not that table, determines the float4 destination.
            var value = saved != null ? saved.value : Global(info) && values.Master != null ? NumericValue(p.Value) : null;
            return new { name, kind, association = info.Association.ToString(), index = info.Index,
                value, source = saved?.source, origin = value == null ? "unresolved" : saved != null ? "override" : "default" };
        }).ToArray();

        // 2D textures come first, followed by cube / array textures and two shared
        // samplers. Verify every member but publish bindings only for the 2D prefix.
        var groups = inputs.UniformTextureParameters;
        var members = layout.Resources;
        int pairs = groups.Sum(g => g.Length);
        bool paired = groups.Length > 0 && groups.Skip(3).All(g => g.Length == 0)
            && members.Length == pairs * 2 + 2
            && layout.ConstantBufferSize == inputs.UniformPreshaderBufferSize * 16 + members.Length * 8
            && members.Select((member, i) => member.MemberOffset == inputs.UniformPreshaderBufferSize * 16 + i * 8
                && member.MemberType == (i % 2 == 0 && i < pairs * 2
                    ? EUniformBufferBaseType.UBMT_TEXTURE : EUniformBufferBaseType.UBMT_SAMPLER)).All(ok => ok);
        var selectedNames = groups.SelectMany(g => g).Where(t => Global(t.ParameterInfo))
            .GroupBy(t => t.ParameterInfo!.Name.Text, StringComparer.OrdinalIgnoreCase)
            .Where(g => g.Count() == 1).Select(g => g.Key).ToHashSet(StringComparer.Ordinal);
        var textures = groups.SelectMany((items, group) => items.Select((p, ordinal) => {
            var info = p.ParameterInfo;
            var name = info?.Name.Text;
            var saved = Global(info) ? values.Find("Texture", name!) : null;
            var reference = Relative(values.References.ElementAtOrDefault(p.TextureIndex)?.ResolvedObject?.GetPathName());
            var path = saved != null ? saved.value as string : (Global(info) || info?.Name.IsNone == true) ? reference : null;
            var source = saved?.source ?? (path == null ? null : Relative(values.Master?.GetPathName()));
            bool named = name is ("BaseColor" or "DyeingTexture" or "SpecularTexture" or "Normal" or "ORM"
                or "Emissive" or "OpacityMask" or "ShadowColor(UV1)" or "ScleraBaseColor" or "IrisBaseAO"
                or "IrisBaseColor" or "ToothBaseColor") && selectedNames.Contains(name);
            // The displacement and normal are indexed master references, without editable slot names.
            bool fixedEye = info?.Name.IsNone == true && reference is ("Characters/Common/Textures/Eyes/T_Eye_N"
                or "Characters/Common/Textures/Eyes/T_EyeMidPlaneDisplacement");
            var metadata = paired && group == 0 && path != null && (named || fixedEye)
                ? TextureMetadata(provider, path) : null;
            return new { group, ordinal, name, association = info?.Association.ToString(), index = info?.Index,
                texture_index = p.TextureIndex, sampler = p.SamplerSource.ToString(), path, source, reference, metadata,
                member_index = paired && group == 0 ? ordinal * 2 : (int?)null };
        })).ToArray();

        // These names are stored on instances but may be absent from this compiled
        // expression set. Their participation in MaterialRuntime requires independent proof.
        var (updates, runtime, scalars) = RuntimeInputs(values);

        return new {
            schema = 1, numeric, textures, runtime_candidates = runtime, runtime_update = updates, runtime_scalars = scalars,
            instances = values.Instances, master = Relative(values.Master?.GetPathName()),
            size = inputs.UniformPreshaderBufferSize,
            layout = new { name = layout.Name, hash = layout.Hash.ToString("x8"), constant_buffer_size = layout.ConstantBufferSize,
                resources = members.Select(m => new { member_offset = m.MemberOffset,
                    member_type = m.MemberType == EUniformBufferBaseType.UBMT_TEXTURE ? "UBMT_TEXTURE" : m.MemberType.ToString() }) },
            code = Convert.ToHexString(inputs.UniformPreshaderData.Data),
            headers = inputs.UniformPreshaders.Cast<FMaterialUniformPreshaderHeader_5_1>()
                .Select(h => new[] { h.OpcodeOffset, h.OpcodeSize, h.FieldIndex, h.NumFields }),
            fields = inputs.UniformPreshaderFields.Select(f =>
                new { offset = f.BufferOffset, component = f.ComponentIndex, kind = f.Type.ToString() })
        };
    }
}
