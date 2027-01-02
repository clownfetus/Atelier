// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Buffers.Binary;
using System.Diagnostics;
using System.Text.Json;
using CUE4Parse.Encryption.Aes;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Assets.Exports.Texture;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.Misc;
using CUE4Parse.UE4.Versions;
using CUE4Parse_Conversion.Options;
using CUE4Parse_Conversion.Writers.Gltf;
using CUE4Parse_Conversion.Textures;
using SixLabors.ImageSharp;
using SixLabors.ImageSharp.Formats.Png;
using SixLabors.ImageSharp.PixelFormats;

namespace Atelier.Native;

static class ImportServer
{
    public static int Run()
    {
        // A private, parent-owned import server. The game provider is initialized once;
        // requests use inherited pipes, never a public HTTP listener or command-line key.
        // Provider use is serial because package deserialization is not thread safe.
        var protocol = Console.Out;
        Console.SetOut(Console.Error);
        using var service = new ImportService();
        bool trimPending = false;
        while (ReadRequest(ref trimPending) is { } line)
        {
            string? id = null;
            try
            {
                if (line.Length > 65536) throw new InvalidDataException("Import request is too large");
                using var document = JsonDocument.Parse(line);
                var request = document.RootElement;
                id = request.GetProperty("id").GetString();
                var timer = Stopwatch.StartNew();
                var data = service.Handle(request);
                trimPending |= request.GetProperty("action").GetString() == "mesh";
                // Leave a quarter of the desktop worker's normal 1.5 GiB heap
                // for the next decode, even during a continuous preview burst.
                if (trimPending && GC.GetTotalMemory(false) >= 1152L * 1024 * 1024)
                    TrimPreviewMemory(ref trimPending);
                protocol.WriteLine(JsonSerializer.Serialize(new { id, ok = true, data, elapsed_ms = timer.ElapsedMilliseconds }));
            }
            catch (Exception error)
            {
                Console.Error.WriteLine($"[import] {error.GetType().Name}: {error.Message}");
                protocol.WriteLine(JsonSerializer.Serialize(new { id, ok = false, error = error.Message }));
            }
            protocol.Flush();
        }
        return 0;
    }

    static string? ReadRequest(ref bool trimPending)
    {
        if (!trimPending) return Console.ReadLine();

        // Compaction walks the whole mounted index. Coalesce previews and their
        // follow-up material/texture requests, then release scratch space at idle.
        // Console.In can read synchronously even through ReadLineAsync. Only the
        // pipe read runs off-thread, never the provider or a second request.
        var next = Task.Run(Console.ReadLine);
        if (!next.Wait(TimeSpan.FromSeconds(2)))
            TrimPreviewMemory(ref trimPending);
        return next.GetAwaiter().GetResult();
    }

    static void TrimPreviewMemory(ref bool trimPending)
    {
        GC.Collect(2, GCCollectionMode.Aggressive, true, true);
        trimPending = false;
    }
}

sealed class ImportService : IDisposable
{
    DefaultFileProvider? provider;
    HeroVoiceLookup? heroVoice;
    string cache = "";
    int requests;
    readonly Dictionary<string, object> materials = new(StringComparer.OrdinalIgnoreCase);

    public object Handle(JsonElement request)
    {
        var action = request.GetProperty("action").GetString();
        if (action == "initialize")
        {
            if (provider != null) throw new InvalidOperationException("Import server is already initialized");
            cache = Path.GetFullPath(request.GetProperty("cache_root").GetString()!);
            Directory.CreateDirectory(cache);
            var paks = request.GetProperty("paks").GetString()!;
            // Only the game's own containers: ~mods, loose files and the Galacta loader never shadow them.
            var reader = GameProvider.Open(paks, request.GetProperty("aes").GetString()!,
                request.GetProperty("usmap").GetString()!);
            provider = reader;
            reader.ReadShaderMaps = request.TryGetProperty("shader_probe", out var probe) && probe.GetBoolean();
            return new { protocol = 1, pid = Environment.ProcessId, initializations = 1, files = reader.Files.Count };
        }
        if (provider == null) throw new InvalidOperationException("Initialize the import server first");
        requests++;
        if (provider.ReadShaderMaps)
        {
            if (action != "shader_resources") throw new InvalidDataException("Expected a shader probe");
            return ShaderResources.Read(provider, Asset(request.GetProperty("asset").GetString()!));
        }
        return action switch
        {
            "mesh" => Mesh(request.GetProperty("asset").GetString()!),
            "export_mesh" => ExportMesh(request),
            "material" => Material(request.GetProperty("asset").GetString()!),
            "texture" => Texture(request.GetProperty("asset").GetString()!),
            "voice_lines" => new { lines = (heroVoice ??= new HeroVoiceLookup(provider)).Find(
                request.GetProperty("events").EnumerateArray().Select(item => item.GetString()!),
                request.GetProperty("hero").GetString()!, request.GetProperty("costume").GetString()!,
                request.GetProperty("locale").GetString()!) },
            "stats" => Stats(),
            _ => throw new InvalidDataException("Unknown import action")
        };
    }

    static string Asset(string value)
    {
        var parts = value.Replace('\\', '/').Split('/');
        if (parts.Length < 2 || parts.Any(p => p.Length == 0 || p is "." or ".." || p.EndsWith('.') || p.EndsWith(' ')
            || p.Any(c => char.IsControl(c) || ":*?\"<>|".Contains(c))))
            throw new InvalidDataException("Invalid game asset path");
        return string.Join('/', parts);
    }

    string Target(string kind, string asset, string extension)
    {
        asset = Asset(asset);
        var root = Path.Combine(cache, kind);
        var target = Path.GetFullPath(Path.Combine(root, asset + extension));
        if (!target.StartsWith(Path.GetFullPath(root) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Import output must remain inside its cache");
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        return target;
    }

    static void Publish(string target, byte[] bytes)
    {
        string temporary = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try { File.WriteAllBytes(temporary, bytes); File.Move(temporary, target, true); }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    static string? GameRel(ResolvedObject? reference)
    {
        var path = reference?.GetPathName();
        if (path == null) return null;
        path = path.Split('.')[0];
        if (path.StartsWith("/Game/Marvel/", StringComparison.OrdinalIgnoreCase)) return path[13..];
        if (path.StartsWith("/Marvel_LQ/", StringComparison.OrdinalIgnoreCase)) return "Marvel_LQ/" + path[11..];
        return null;
    }

    object Mesh(string asset)
    {
        asset = Asset(asset);
        var mesh = provider!.LoadPackageObject(asset);
        // Preview retains source slot identities without exporting textures/morphs.
        // Publish completed GLB bytes synchronously to preserve the cache contract.
        var (_, data) = MeshCommand.BuildGlbs(mesh, allLods: false, morphs: false,
            preserveMaterialSlots: true).FirstOrDefault();
        if (data == null || data.Length == 0) throw new InvalidDataException("Mesh export failed");
        var target = Target("gltf", asset, ".glb");
        object[] slots = mesh switch
        {
            USkeletalMesh sk => (sk.SkeletalMaterials ?? []).Select((material, index) => MeshSlot(index, material.MaterialSlotName?.Text ?? "",
                material.MaterialInterface?.ResolvedObject, material.MaterialInterface?.IsNull ?? true)).ToArray(),
            UStaticMesh sm => (sm.StaticMaterials ?? []).Select((material, index) => MeshSlot(index, material.MaterialSlotName?.Text ?? "",
                material.MaterialInterface?.ResolvedObject, material.MaterialInterface?.IsNull ?? true)).ToArray(),
            _ => []
        };
        var gltfMaterials = ReadGltfMaterials(data, slots.Length);
        var metadata = new { version = 1, asset, slots, gltf_materials = gltfMaterials, preview_morphs = false };
        Publish(target, data);
        Publish(Target("meshes", asset, ".json"), JsonSerializer.SerializeToUtf8Bytes(metadata));
        return new { path = target, metadata };
    }

    static object MeshSlot(int index, string slot, ResolvedObject? material, bool isNull)
    {
        var mi = GameRel(material);
        string? via = mi != null ? "imports" : isNull ? "empty" : null;
        return new { index, slot, mi, via, gameplay_tags = Array.Empty<string>() };
    }

    record GltfMaterial(string name, int slot_index);

    static GltfMaterial?[] ReadGltfMaterials(byte[] glb, int slotCount)
    {
        // The JSON is the first GLB chunk, after the 12-byte GLB header and 8-byte chunk header.
        const int jsonOffset = 20;
        if (glb.Length < jsonOffset || !glb.AsSpan(0, 4).SequenceEqual("glTF"u8)
            || !glb.AsSpan(16, 4).SequenceEqual("JSON"u8))
            throw new InvalidDataException("Mesh export produced an invalid GLB header");
        int jsonLength = BinaryPrimitives.ReadInt32LittleEndian(glb.AsSpan(12, 4));
        if (jsonLength <= 0 || jsonLength > glb.Length - jsonOffset)
            throw new InvalidDataException("Mesh export produced an invalid GLB JSON chunk");

        using var document = JsonDocument.Parse(glb.AsMemory(jsonOffset, jsonLength));
        if (!document.RootElement.TryGetProperty("materials", out var materials)) return [];
        var result = new GltfMaterial?[materials.GetArrayLength()];
        for (int i = 0; i < result.Length; i++)
        {
            var material = materials[i];
            if (!material.TryGetProperty("extras", out var extras) || extras.ValueKind != JsonValueKind.Object
                || !extras.TryGetProperty(Gltf.MaterialSlotIndexKey, out var index)
                || index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var slotIndex)
                || slotIndex < 0 || slotIndex >= slotCount)
                continue;
            string name = material.TryGetProperty("name", out var value) ? value.GetString() ?? "" : "";
            result[i] = new GltfMaterial(name, slotIndex);
        }
        return result;
    }

    /// <summary>Full mesh export for Blender/editing (all LODs or first, morphs on) without re-mounting
    /// the game: the same output as the one-shot `mesh` command, written to the caller's folder.</summary>
    object ExportMesh(JsonElement request)
    {
        var asset = Asset(request.GetProperty("asset").GetString()!);
        var output = Path.GetFullPath(request.GetProperty("out").GetString()!);
        bool allLods = request.TryGetProperty("lods", out var lods) && lods.GetString() == "all";
        bool morphs = !request.TryGetProperty("morphs", out var m) || m.GetBoolean();
        var saved = MeshCommand.Export(provider!, asset, output, allLods, morphs);
        if (GC.GetTotalMemory(false) > 768L * 1024 * 1024)
            GC.Collect(2, GCCollectionMode.Optimized, false, false);
        return new { path = saved };
    }

    object Stats()
    {
        using var proc = Process.GetCurrentProcess();
        return new { pid = Environment.ProcessId, initializations = 1, requests, files = provider!.Files.Count,
            private_bytes = proc.PrivateMemorySize64, managed_bytes = GC.GetTotalMemory(false) };
    }

    object Material(string asset)
    {
        asset = Asset(asset);
        if (materials.TryGetValue(asset, out var hit)) return hit;
        var material = provider!.LoadPackageObject(asset) as UMaterialInstanceConstant
            ?? throw new InvalidDataException("The selected asset is not a material instance");
        var textures = new Dictionary<string, string>();
        var classes = new Dictionary<string, string>();
        foreach (var p in material.TextureParameterValues)
        {
            if (p.ParameterValue == null) continue;
            var resolved = p.ParameterValue.ResolvedObject;
            var rel = GameRel(resolved);
            if (rel == null) continue;
            textures.TryAdd(p.Name, rel);
            classes.TryAdd(p.Name, resolved?.Class?.Name.Text ?? "");
        }
        var parent = material.GetOrDefault<ResolvedObject>("Parent");
        var parentName = parent?.Name.Text ?? "";
        var scalars = material.ScalarParameterValues.Select(p => new { name = p.Name, value = Math.Round((double)p.ParameterValue, 5) }).ToArray();
        var overrides = material.GetOrDefault<FStructFallback>("BasePropertyOverrides");
        string? blend = material.BasePropertyOverrides == null ? null : (byte)material.BasePropertyOverrides.BlendMode switch
            { 2 => "BLEND_TranslucentGreyTransmittance", 4 => "BLEND_ColoredTransmittanceOnly", _ => material.BasePropertyOverrides.BlendMode.ToString() };
        var surface = new { blend_mode = blend
                ?? (parentName.Contains("translucent", StringComparison.OrdinalIgnoreCase) ? "BLEND_Translucent" : "BLEND_Opaque"),
            two_sided = overrides?.GetOrDefault("TwoSided", false) ?? false,
            opacity = Math.Clamp(scalars.FirstOrDefault(p => p.name.Equals("OpacityMultiplier", StringComparison.OrdinalIgnoreCase))?.value
                ?? scalars.FirstOrDefault(p => p.name.Equals("Opacity", StringComparison.OrdinalIgnoreCase))?.value ?? 1, 0, 1),
            mask_clip = Math.Clamp((double)(material.BasePropertyOverrides?.OpacityMaskClipValue ?? .3333f), 0, 1),
            parent = parentName, parent_path = GameRel(parent) };
        // The existing editor omits zero-mask LinearColor structs (no editable
        // serialized payload). Keep its parameter and tint contract unchanged.
        var result = new { colors = material.VectorParameterValues.Where(p => p.ParameterValue is { } v &&
                (v.R != 0 || v.G != 0 || v.B != 0 || v.A != 0)).Select(p => new {
            name = p.Name, rgba = new[] {p.ParameterValue!.Value.R, p.ParameterValue.Value.G, p.ParameterValue.Value.B, p.ParameterValue.Value.A}
                .Select(v => Math.Round((double)v, 5)).ToArray() }).ToArray(), scalars, textures, texture_classes = classes,
            surface, material_source = "" };
        if (materials.Count >= 512) materials.Clear();
        materials[asset] = result;
        return result;
    }

    object Texture(string asset)
    {
        asset = Asset(asset);
        var target = Target("textures", asset, ".png");
        if (File.Exists(target)) return new { path = target };
        var texture = provider!.LoadPackageObject(asset) as UTexture
            ?? throw new InvalidDataException("The selected asset is not a texture");
        var format = texture.PlatformData.PixelFormat.ToString().Replace("PF_", "");
        if (format is "DXT1" or "DXT5" or "BC4" or "BC5" or "BC6H" or "BC7")
        {
            // Keep original compressed blocks. A decoder's one-byte rounding
            // difference can cross a dye mask's quantized region boundary.
            // The parent uses its existing DDS/Pillow decoder for pixel parity.
            var mip = texture.GetFirstMip() ?? throw new InvalidDataException("Texture mip is unavailable");
            if (mip.SizeX < 1 || mip.SizeY < 1 || mip.SizeX > 16384 || mip.SizeY > 16384
                || mip.SizeX < 16 && texture.PlatformData.SizeX > 64 || mip.SizeY < 16 && texture.PlatformData.SizeY > 64)
                throw new InvalidDataException("Texture mip requires the compatibility decoder");
            var data = mip.BulkData?.Data ?? throw new InvalidDataException("Texture block data is unavailable");
            var bytesPerBlock = format is "DXT1" or "BC4" ? 8 : 16;
            var size = Math.Max(1, (mip.SizeX + 3) / 4) * Math.Max(1, (mip.SizeY + 3) / 4) * bytesPerBlock;
            if (data.Length != size) throw new InvalidDataException("Texture blocks require the compatibility decoder");
            var blocks = Target("blocks", asset, ".bin");
            Publish(blocks, data);
            return new { path = blocks, encoding = "blocks", format, width = mip.SizeX, height = mip.SizeY };
        }
        var decoded = texture.Decode(new ExportOptions()) ?? throw new InvalidDataException("Texture pixels are unavailable");
        if (decoded.Width < 1 || decoded.Height < 1 || decoded.Width > 16384 || decoded.Height > 16384
            || decoded.Width < 16 && texture.PlatformData.SizeX > 64 || decoded.Height < 16 && texture.PlatformData.SizeY > 64)
            throw new InvalidDataException("Texture mip requires the compatibility decoder");
        using var stream = new MemoryStream();
        var encoder = new PngEncoder { CompressionLevel = PngCompressionLevel.Level1 };
        if (decoded.Data.Length == decoded.Width * decoded.Height * 4)
        {
            if (decoded.PixelFormat == EPixelFormat.PF_R8G8B8A8)
            { using var image = Image.LoadPixelData<Rgba32>(decoded.Data, decoded.Width, decoded.Height); image.Save(stream, encoder); }
            else if (decoded.PixelFormat == EPixelFormat.PF_B8G8R8A8)
            { using var image = Image.LoadPixelData<Bgra32>(decoded.Data, decoded.Width, decoded.Height); image.Save(stream, encoder); }
            else
            { throw new InvalidDataException("Texture pixel format requires the compatibility decoder"); }
        }
        else if (decoded.Data.Length == decoded.Width * decoded.Height)
        { using var image = Image.LoadPixelData<L8>(decoded.Data, decoded.Width, decoded.Height); image.Save(stream, encoder); }
        else throw new InvalidDataException("Texture pixel format requires the compatibility decoder");
        Publish(target, stream.ToArray());
        return new { path = target, width = decoded.Width, height = decoded.Height };
    }

    public void Dispose() => provider?.Dispose();
}
