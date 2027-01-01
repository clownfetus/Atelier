// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Diagnostics;
using System.Globalization;
using System.Text.Json;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.UE4.Wwise;
using CUE4Parse.UE4.Wwise.Enums;
using CUE4Parse.UE4.Wwise.Objects;
using CUE4Parse.UE4.Wwise.Objects.HIRC;
using CUE4Parse.UE4.Wwise.Objects.HIRC.Containers;
using MRAudioKit;
using NAudio.Wave;

namespace AtelierAudioTools;

public static class GameAudioPreview
{
    private const int MaximumPreviewSeconds = 120;
    private static readonly JsonSerializerOptions RequestJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    private sealed record PreviewRequest(string? BankPath, string? SourcePath, uint MediaId, uint? EventId);
    private sealed record Route(string BankPath, string SourcePath, string Storage, uint BankVersion, uint EventId,
                                WwiseProps.Applied Properties, Func<byte[]?> ReadMedia, int MusicPlacements = 0);

    public static object Run(string action, JsonElement input, GameSession session, Settings settings,
                             string workDirectory, Action<string> progress)
    {
        if (action != "game_preview" || input.Deserialize<PreviewRequest>(RequestJson) is not { MediaId: > 0 } request)
            throw new InvalidDataException("Choose an installed audio clip to preview.");

        var stream = FindStream(session, request);
        var routes = new List<Route>();
        foreach (var bank in FindBanks(session, request, stream, progress))
            routes.AddRange(ReadRoutes(session, request, bank, stream));
        if (routes.Count == 0)
            throw new InvalidDataException("No playable Wwise source for this clip was found in the selected bank context.");

        var picked = routes.OrderByDescending(route => route.EventId != 0 && route.EventId == request.EventId)
            .ThenByDescending(route => route.EventId != 0)
            .ThenByDescending(route => EventName(session, route.EventId) is not null)
            .First();
        var original = picked.Properties;
        var applied = new WwiseProps.Applied
        {
            AuxSends = original.AuxSends,
            LoopCount = original.LoopCount,
            ActionDelay = original.ActionDelay,
        };
        applied.Props.AddRange(original.Props.Where(prop => !prop.Driven && float.IsFinite(prop.Float)));

        var work = Path.Combine(workDirectory, "game-preview-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        var wem = Path.Combine(work, "source.wem");
        var wav = Path.Combine(work, "source.wav");
        var preview = Path.Combine(work, "game-preview.wav");
        if (picked.ReadMedia() is not { Length: > 0 } bytes)
            throw new InvalidDataException("The installed source has no readable audio.");
        progress("Decoding the installed audio…");
        try
        {
            File.WriteAllBytes(wem, bytes);
            Decode(settings.VgmstreamPath, wem, wav);
            progress("Rendering Wwise playback properties…");
            using var source = new WaveFileReader(wav);
            var samples = InGameChain.Build(source, applied, out var summary);
            var (duration, truncated) = WritePreview(preview, samples);
            return Describe(session, request, picked, routes, applied, workDirectory, preview, duration, truncated, summary);
        }
        finally
        {
            File.Delete(wem);
            File.Delete(wav);
        }
    }

    private static string Canonical(string? path) => path?.Replace('\\', '/').TrimStart('/') ?? "";

    private static GameFile? FindStream(GameSession session, PreviewRequest request)
    {
        var source = Canonical(request.SourcePath);
        if (source.Length != 0 && !string.Equals(source, Canonical(request.BankPath), StringComparison.OrdinalIgnoreCase))
        {
            if (!source.EndsWith(".wem", StringComparison.OrdinalIgnoreCase) ||
                !uint.TryParse(Path.GetFileNameWithoutExtension(source), out var id) || id != request.MediaId ||
                session.GameFileAt(source) is not { } streamed)
                throw new InvalidDataException("The selected streamed audio path is missing from the installed game.");
            return streamed;
        }
        if (string.IsNullOrWhiteSpace(request.BankPath))
            return session.LooseMedia(request.MediaId, session.Language)
                ?? throw new InvalidDataException("The full streamed audio file is missing for this language.");
        return null;
    }

    private static IEnumerable<GameFile> FindBanks(GameSession session, PreviewRequest request, GameFile? stream,
                                                   Action<string> progress)
    {
        if (!string.IsNullOrWhiteSpace(request.BankPath))
        {
            yield return session.Bank(Canonical(request.BankPath))
                ?? throw new InvalidDataException("The selected Wwise bank is missing from the installed game.");
            yield break;
        }
        progress("Finding the installed bank that plays this stream…");
        var snapshot = session.Snapshot();
        var language = GameSession.LanguageOf(stream?.Path) ?? session.Language;
        var paths = snapshot.PlayersOf(request.MediaId, language).Select(player => snapshot.Banks[player.Bank])
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(path => GameSession.LanguageOf(path) is null);
        foreach (var path in paths)
            if (session.Bank(path) is { } bank)
                yield return bank;
    }

    private static List<Route> ReadRoutes(GameSession session, PreviewRequest request, GameFile bank, GameFile? stream)
    {
        using var archive = bank.CreateReader();
        using var wwise = new FWwiseArchive(archive);
        var parsed = new WwiseReader(wwise, new WwiseGameFileSource(bank));
        if (parsed.Hierarchies is null)
            return [];
        var ordered = parsed.Hierarchies.Select(entry => entry.Data).OfType<AbstractHierarchy>().ToArray();
        var nodes = ordered.ToLookup(node => node.Id).ToDictionary(group => group.Key, group => group.Last());
        var media = request.MediaId.ToString(CultureInfo.InvariantCulture);
        var language = GameSession.LanguageOf(bank.Path);
        var routes = new List<Route>();

        Route? Read(AbstractHierarchy node, AkBankSourceData source, uint eventId, float delay, MusicIndex.Clip? music = null)
        {
            var properties = WwiseProps.Read(node, nodes, parsed.Header.Version, delay);
            if (music is not null)
            {
                properties.ClipSeconds = music.Seconds;
                properties.SegmentSeconds = music.SegmentSeconds;
                properties.ClipTrimmed = music.Trimmed;
            }
            var placements = music?.Placements.Count ?? 0;
            if (source.SourceType == EAKBKSourceType.Data)
            {
                if (stream is not null || !parsed.WwiseEncodedMedias.TryGetValue(media, out var embedded))
                    return null;
                return new(bank.Path, bank.Path, "embedded", parsed.Header.Version, eventId, properties,
                           () => embedded.GetData(), placements);
            }
            if (source.SourceType is not (EAKBKSourceType.Streaming or EAKBKSourceType.PrefetchStreaming))
                return null;
            var file = stream ?? session.LooseMedia(request.MediaId, language)
                ?? (language is null ? session.LooseMedia(request.MediaId, session.Language) : null);
            var streamLanguage = GameSession.LanguageOf(file?.Path);
            if (file is null || (language is not null && streamLanguage is not null &&
                                 !language.Equals(streamLanguage, StringComparison.OrdinalIgnoreCase)))
                return null;
            return new(bank.Path, file.Path, "streamed", parsed.Header.Version, eventId, properties, () => file.Read(), placements);
        }

        var sounds = ordered.OfType<HierarchySoundSfxVoice>().Where(sound =>
            (sound.Source.SourceId != 0 ? sound.Source.SourceId : sound.Source.FileId) == request.MediaId
            && EventLayer.IsAudio(sound)).ToDictionary(sound => sound.Id);
        if (sounds.Count > 0)
        {
            foreach (var ev in ordered.OfType<HierarchyEvent>())
            {
                foreach (var actionId in ev.EventActionIds)
                {
                    if (nodes.GetValueOrDefault(actionId) is not HierarchyEventAction { EventActionType: EAkActionType.Play } action)
                        continue;
                    foreach (var sound in WwiseProps.SoundsUnder(action.ReferencedId, nodes).Where(sound => sounds.ContainsKey(sound.Id)))
                        if (Read(sound, sound.Source, ev.Id, ActionDelay(action)) is { } route)
                            routes.Add(route);
                }
            }
            if (routes.Count == 0)
                foreach (var sound in sounds.Values)
                    if (Read(sound, sound.Source, 0, 0) is { } route)
                        routes.Add(route);
        }
        if (routes.Count > 0 || !ordered.Any(node => node is HierarchyMusicTrack))
            return routes;

        var music = MusicIndex.Read(ordered, nodes, session.EventName).FirstOrDefault(clip => clip.MediaId == request.MediaId);
        if (music is not null && request.EventId is uint requested && requested != 0 && music.EventHash != requested)
        {
            var selected = ordered.Where(node => node is not HierarchyEvent || node.Id == requested);
            var preferred = MusicIndex.Read(selected, nodes, session.EventName).FirstOrDefault(clip => clip.MediaId == request.MediaId);
            if (preferred?.EventHash == requested)
                music = preferred;
        }
        if (music is not null && Read(music.Track, music.Source, music.EventHash, ActionDelay(music.Action), music) is { } musicRoute)
            routes.Add(musicRoute);
        return routes;
    }

    private static float ActionDelay(HierarchyEventAction? action)
    {
        if (action is not null && action.PropBundle.Props is { } properties)
            foreach (var property in properties)
                if (property.Id == 0x0F && float.IsFinite(property.Value.f32))
                    return property.Value.f32;
        return 0;
    }

    private static string? EventName(GameSession session, uint id)
    {
        var name = id == 0 ? null : session.EventName(id);
        return name is not null && VoiceLine.Fnv(name) == id ? name : null;
    }

    private static void Decode(string decoder, string input, string output)
    {
        if (string.IsNullOrWhiteSpace(decoder) || !File.Exists(decoder))
            throw new InvalidOperationException("The vgmstream decoder is unavailable for the in-game preview.");
        var start = new ProcessStartInfo(decoder)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        start.ArgumentList.Add(AudioDecode.NoLoop);
        start.ArgumentList.Add("-o");
        start.ArgumentList.Add(output);
        start.ArgumentList.Add(input);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Could not start vgmstream.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        if (!process.WaitForExit(60_000))
        {
            try { process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            throw new TimeoutException("vgmstream took too long to decode this clip.");
        }
        var outText = stdout.GetAwaiter().GetResult().Trim();
        var errText = stderr.GetAwaiter().GetResult().Trim();
        if (process.ExitCode != 0 || !File.Exists(output))
        {
            var error = errText.Length > 0 ? errText : outText;
            throw new InvalidDataException("vgmstream could not decode the installed audio. " + error[^Math.Min(error.Length, 400)..]);
        }
    }

    private static (double Seconds, bool Truncated) WritePreview(string output, ISampleProvider samples)
    {
        var format = samples.WaveFormat;
        using var writer = new WaveFileWriter(output, new WaveFormat(format.SampleRate, 16, format.Channels));
        var buffer = new float[4096 * format.Channels];
        var limit = (long)MaximumPreviewSeconds * format.SampleRate * format.Channels;
        long written = 0;
        while (written < limit)
        {
            var length = samples.Read(buffer.AsSpan(0, (int)Math.Min(buffer.Length, limit - written)));
            if (length == 0)
                break;
            for (var i = 0; i < length; i++)
                buffer[i] = float.IsFinite(buffer[i]) ? Math.Clamp(buffer[i], -1, 1) : 0;
            writer.WriteSamples(buffer, 0, length);
            written += length;
        }
        if (written == 0)
            throw new InvalidDataException("The installed audio decoded without any samples.");
        var truncated = written == limit && samples.Read(buffer.AsSpan(0, format.Channels)) > 0;
        return (written / (double)format.SampleRate / format.Channels, truncated);
    }

    private static object Describe(GameSession session, PreviewRequest request, Route picked, List<Route> routes,
                                   WwiseProps.Applied applied, string workDirectory, string preview, double duration,
                                   bool truncated, string summary)
    {
        var original = picked.Properties;
        var unapplied = new List<string>();
        if (InGameChain.Unapplied(original) is { Length: > 0 } missing) unapplied.Add(missing);
        if (picked.EventId == 0) unapplied.Add("event properties outside this bank");
        if (picked.BankVersion is < WwiseProps.FirstVersion or > WwiseProps.LastVersion)
            unapplied.Add($"static properties for Wwise bank version {picked.BankVersion}");
        if (original.ClipTrimmed) unapplied.Add("music playlist trim");
        if (picked.MusicPlacements > 1) unapplied.Add("other music placements");
        var fixedProperties = applied.Props;
        var pitch = fixedProperties.Where(prop => prop.Unit == WwiseProps.Unit.Cents).ToArray();
        var speed = fixedProperties.Where(prop => prop.Unit == WwiseProps.Unit.Multiplier && prop.Float > 0.01f).ToArray();
        var delay = fixedProperties.Where(prop => prop.Id is 0x0F or 0x3B).Sum(prop => prop.Float) + applied.ActionDelay;
        var alternatives = routes.Select(route => route.EventId).Where(id => id != 0 && id != picked.EventId).Distinct().ToArray();
        return new
        {
            Artifacts = new[] { new { Path = Path.GetRelativePath(workDirectory, preview).Replace('\\', '/'), Role = "game_preview" } },
            picked.BankPath, picked.SourcePath, picked.Storage, picked.BankVersion, request.MediaId,
            RequestedEventId = request.EventId,
            EventId = picked.EventId == 0 ? (uint?)null : picked.EventId,
            EventName = EventName(session, picked.EventId),
            AlternateEventIds = alternatives, RouteCount = routes.Count,
            Duration = duration, Truncated = truncated, Summary = summary,
            Unapplied = string.Join(", ", unapplied),
            Properties = new
            {
                GainDb = fixedProperties.Any(original.CountsToLevel) ? (float?)applied.StaticDb : null,
                PitchCents = pitch.Length == 0 ? (float?)null : pitch.Sum(prop => prop.Float),
                SpeedMultiplier = speed.Length == 0 ? (float?)null : speed.Aggregate(1f, (rate, prop) => rate * prop.Float),
                DelaySeconds = delay > 0.0005f ? (float?)delay : null,
                original.LoopCount,
                PreviewPasses = original.LoopCount == 0 ? InGameChain.MaxLoops : Math.Max(original.LoopCount ?? 1, 1),
                original.Silenced, original.LevelDriven, RuntimeCurves = original.Rtpc, original.StateGroups,
                original.ClipSeconds, original.SegmentSeconds, original.ClipTrimmed,
                Values = original.Props.Select(prop => new
                {
                    prop.Id, prop.Name, Unit = prop.Unit.ToString().ToLowerInvariant(),
                    Value = prop.Unit != WwiseProps.Unit.ObjectId && float.IsFinite(prop.Float) ? (float?)prop.Float : null,
                    ObjectId = prop.Unit == WwiseProps.Unit.ObjectId ? (uint?)prop.Raw : null,
                    prop.Owner, prop.OwnerId, prop.Driven,
                }).ToArray(),
            },
        };
    }
}
