// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Text.Json;
using System.Globalization;
using CUE4Parse.Compression;
using MRAudioKit;
using Xzound;

namespace AtelierAudioTools;

static class Program
{
    static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    public static int Main(string[] args)
    {
        if (args.SequenceEqual(new[] { "version" }))
        {
            Console.WriteLine("AtelierAudioTools 1");
            return 0;
        }
        if (args is ["encode-wem", var source, var destination, var quality])
            return EncodeWem(source, destination, quality);
        if (args.Length != 0) return 2;

        // Only one framed reply goes to stdout. The parent owns the private workspace and pipes.
        var reply = Console.Out;
        Console.SetOut(Console.Error);
        var aes = "";
        try
        {
            using var request = JsonDocument.Parse(Console.In.ReadToEnd());
            var input = request.RootElement;
            var action = Read(input, "action");
            aes = Read(input, "aes");
            var settings = new Settings
            {
                PaksDir = Read(input, "paks"),
                AesKey = aes,
                UsmapPath = Read(input, "usmap"),
                Language = Read(input, "language", "English(US)"),
                VgmstreamPath = Read(input, "vgmstream"),
                CacheConvertedAudio = false,
            };
            var progress = new Action<string>(message => Console.Error.WriteLine(Redact(message, aes)));
            var session = new GameSession();
            try
            {
                if (action is not ("process" or "recompress" or "history" or "import_history"))
                {
                    if (string.IsNullOrWhiteSpace(aes) || !Directory.Exists(settings.PaksDir))
                        throw new InvalidOperationException("Set up your Marvel Rivals game folder in Atelier first.");
                    var oodle = Read(input, "oodle");
                    if (File.Exists(oodle))
                    {
                        Environment.SetEnvironmentVariable("ATELIER_AUDIO_OODLE", oodle);
                        OodleHelper.Initialize(oodle);
                    }
                    session.Mount(settings, progress);
                }
                var work = Directory.GetCurrentDirectory();
                var result = action switch
                {
                    "voice_sets" or "voice_targets" or "layer_targets" =>
                        VoiceAuthoring.Run(action, input, session, settings, work, progress),
                    "game_preview" => GameAudioPreview.Run(action, input, session, settings, work, progress),
                    "stage_authoring" => PackageAuthoring(input, session, settings, work, progress),
                    "compare" or "extract" or "merge" or "update" or "organise" or "recompress"
                        or "process" or "history" or "snapshot" or "import_history" =>
                        AudioModOperations.Run(action, input, session, settings, work, progress),
                    _ => throw new InvalidDataException("Unknown audio tools operation."),
                };
                reply.WriteLine(JsonSerializer.Serialize(new { ok = true, result }, Json));
                return 0;
            }
            finally { session.Provider?.Dispose(); }
        }
        catch (Exception error)
        {
            reply.WriteLine(JsonSerializer.Serialize(new { ok = false, error = Redact(error.Message, aes) }, Json));
            return 1;
        }
    }

    static object PackageAuthoring(JsonElement input, GameSession session, Settings settings,
        string work, Action<string> progress)
    {
        var stage = Path.GetFullPath(Read(input, "stage_dir"), work);
        var relative = Path.GetRelativePath(work, stage);
        if (relative == "." || Path.IsPathRooted(relative) || relative.Split(Path.DirectorySeparatorChar).Contains(".."))
            throw new InvalidDataException("Audio authoring output must stay inside the build workspace.");
        var output = Path.Combine(work, "authoring-output");
        if (Directory.Exists(output))
            throw new InvalidDataException("Build audio additions in a fresh workspace.");
        var receipt = VoiceAuthoring.Run("stage_authoring", input, session, settings, work, progress);
        var files = Directory.GetFiles(stage, "*", SearchOption.AllDirectories)
            .Select(path => Path.GetRelativePath(stage, path)).ToArray();
        var name = Path.Combine(output, "Atelier_Audio_Additions_9999999_P");
        bool cooked = files.Any(file => file.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase));
        if (cooked)
        {
            var built = ModPackager.Package(stage, name);
            if (!built.Ok) throw new InvalidOperationException(built.Message);
        }
        else
        {
            if (files.Length == 0) throw new InvalidDataException("There are no staged audio additions.");
            Directory.CreateDirectory(output);
            using var pak = new UAssetTool.IoStore.PakWriter(aesKeyHex: settings.AesKey);
            foreach (var file in files.Order(StringComparer.OrdinalIgnoreCase))
                pak.AddEntry(file.Replace('\\', '/'), File.ReadAllBytes(Path.Combine(stage, file)));
            pak.Write(name + ".pak");
        }
        return new { receipt, artifacts = Directory.GetFiles(output).Select(path =>
            new { path = Path.GetRelativePath(work, path), role = "mod" }).ToArray() };
    }

    static string Read(JsonElement data, string name, string fallback = "") =>
        data.TryGetProperty(name, out var field) && field.ValueKind == JsonValueKind.String
            ? field.GetString() ?? fallback : fallback;

    static int EncodeWem(string source, string destination, string quality)
    {
        try
        {
            var wav = WwiseWem.ReadWav(File.ReadAllBytes(source));
            var score = Math.Clamp(float.Parse(quality, CultureInfo.InvariantCulture), -1, 10) / 10;
            File.WriteAllBytes(destination, XzoundCore.Encode(wav, score));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }

    static string Redact(string message, string secret)
    {
        if (secret.Length == 0) return message;
        var key = secret.StartsWith("0x", StringComparison.OrdinalIgnoreCase) ? secret[2..] : secret;
        return key.Length == 0 ? message : message.Replace(key, "[redacted]", StringComparison.OrdinalIgnoreCase);
    }
}
