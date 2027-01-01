// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Buffers.Binary;
using System.Globalization;
using System.Text.Json;
using CUE4Parse.UE4.Wwise.Enums;
using CUE4Parse.UE4.Wwise.Objects.HIRC;
using CUE4Parse.UE4.Wwise.Objects.HIRC.Containers;
using MRAudioKit;
using Xzound;

namespace AtelierAudioTools;

public static class VoiceAuthoring
{
    private static readonly JsonSerializerOptions RequestJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    private sealed record VoiceSetsRequest(string? HeroId, int? SkinId);
    private sealed record VoiceTargetsRequest(string SetKey, string? ItemPackage, int[]? TakenVoiceIds);
    private sealed record LayerTargetsRequest(string? BankPath, uint? MediaId, uint? EventId,
                                              Dictionary<string, string>? BankOverrides);
    private sealed record StageRequest(string StageDir, LayerEntry[]? Layers, VoiceEntry[]? Voices,
                                       Dictionary<string, string>? BankOverrides);
    private sealed record LayerEntry(string Id, string BankPath, uint EventId, string? EventName, uint TemplateId,
                                     bool StopsWithEvent, string AudioPath);
    private sealed record VoiceEntry(string Id, int VoiceId, string SetKey, string? ItemPackage, TriggerSelection Trigger,
                                     string? Subtitle, bool? HearSelf, bool? HearAllies, bool? HearEnemies,
                                     bool? HearRelevant, string AudioPath);
    private sealed record TriggerSelection(string Field, int? EntryIndex, Dictionary<string, string>? Keys, bool Create);
    private sealed record EventReference(uint EventId, string? EventName);
    private sealed record LayerTarget(uint EventId, string? EventName, uint TemplateId, uint[] StopEventIds,
                                      EventReference[] StopEvents);

    public static object Run(string action, JsonElement input, GameSession session, Settings settings,
                             string workDirectory, Action<string> progress)
    {
        return action switch
        {
            "voice_sets" => VoiceSetsFor(session, Read<VoiceSetsRequest>(input)),
            "voice_targets" => VoiceTargets(session, Read<VoiceTargetsRequest>(input)),
            "layer_targets" => LayerTargets(session, Read<LayerTargetsRequest>(input), workDirectory),
            "stage_authoring" => Stage(session, settings, Read<StageRequest>(input), workDirectory, progress),
            _ => throw new InvalidDataException("Unknown audio authoring action."),
        };
    }

    private static T Read<T>(JsonElement input) where T : class =>
        input.Deserialize<T>(RequestJson) ?? throw new InvalidDataException("Missing audio authoring request.");

    private static object VoiceSetsFor(GameSession session, VoiceSetsRequest request)
    {
        var skinId = request.SkinId;
        var heroId = request.HeroId;
        if (skinId is int fullSkinId && fullSkinId >= 1000)
        {
            heroId ??= (fullSkinId / 1000).ToString(CultureInfo.InvariantCulture);
            skinId = fullSkinId % 1000;
        }
        var sets = VoiceSets.Discover(session)
            .Where(set => (string.IsNullOrEmpty(heroId) || set.HeroId == heroId) &&
                          (!skinId.HasValue || set.SkinIds.Contains(skinId.Value)))
            .Select(set => new
            {
                set.Key, set.HeroId, set.HeroName, set.Label, set.TablePackage, set.ItemPackages,
                set.SkinIds, set.Sculpts, set.IsDefault,
            }).ToArray();
        return new { sets };
    }

    private static VoiceSet FindSet(IReadOnlyList<VoiceSet> sets, string key) =>
        sets.FirstOrDefault(set => string.Equals(set.Key, key, StringComparison.OrdinalIgnoreCase))
        ?? throw new InvalidDataException("This voice set is missing from the installed game.");

    private static string FindItem(VoiceSet set, string? package) =>
        string.IsNullOrEmpty(package) ? set.ItemPackages[0] :
        set.ItemPackages.FirstOrDefault(item => string.Equals(item, package, StringComparison.OrdinalIgnoreCase))
        ?? throw new InvalidDataException("This form is missing from the selected voice set.");

    private static bool HealDeferred(bool healsByHealth, VoiceTriggers.Trigger trigger,
                                     IReadOnlyDictionary<string, string> keys) =>
        healsByHealth && trigger.HealTagDefers && keys.TryGetValue("Tag.TagName", out var tag) &&
        VoiceItemPath.SameKey(tag, VoiceTriggers.HealTag);

    private static object VoiceTargets(GameSession session, VoiceTargetsRequest request)
    {
        var sets = VoiceSets.Discover(session);
        var set = FindSet(sets, request.SetKey);
        var item = FindItem(set, request.ItemPackage);
        var entriesByTrigger = VoiceTriggers.AllEntries(session, set, item);
        var healsByHealth = VoiceTriggers.ItemFlag(session, item, VoiceTriggers.HealsByHealthFlag);
        var triggers = VoiceTriggers.All.Select(trigger =>
        {
            var entries = entriesByTrigger.GetValueOrDefault(trigger.Field) ?? [];
            var visible = entries.Select(entry => new
            {
                entry.Index, entry.Keys, VoiceIds = entry.Voices,
                Available = entry.Voices.Count > 0 && !HealDeferred(healsByHealth, trigger, entry.Keys) &&
                            (entry.Keys.Count == 0 || VoiceTriggers.Find(entries, entry.Keys)?.Index == entry.Index),
            }).ToArray();
            var available = visible.Any(entry => entry.Available);
            return new
            {
                trigger.Field, trigger.Group, trigger.Name, trigger.Description,
                Shape = trigger.Shape.ToString().ToLowerInvariant(),
                Keys = trigger.Keys ?? [],
                AllowsNewEntry = trigger.NewEntry && visible is [{ Available: true }, ..],
                trigger.HeroKey, trigger.NeedsAllies, trigger.PickKey, trigger.HealTagDefers,
                Available = available,
                UnavailableReason = available ? null : "This form has no playable line to copy for this trigger.",
                Entries = visible,
            };
        }).ToArray();
        var heroes = sets.GroupBy(voiceSet => voiceSet.HeroId).Select(group => new
        {
            HeroId = group.Key, group.First().HeroName,
            Sculpts = group.SelectMany(voiceSet => voiceSet.Sculpts ?? [0]).Distinct().Order().ToArray(),
        }).ToArray();
        return new
        {
            SetKey = set.Key, ItemPackage = item,
            NextVoiceId = VoiceLineBuilder.AllocateVoiceId(session, set, request.TakenVoiceIds ?? []),
            Triggers = triggers, heroes,
        };
    }

    private static string BankPath(GameSession session, string? path)
    {
        var normalised = path?.Replace('\\', '/').TrimStart('/');
        if (string.IsNullOrEmpty(normalised) || session.Bank(normalised) is not { } bank)
            throw new InvalidDataException("The selected Wwise bank is missing from the installed game.");
        return bank.Path;
    }

    private static BankBase ReadBankOverrides(GameSession session, Dictionary<string, string>? paths, string workDirectory)
    {
        var overrides = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        if (paths is not null)
        {
            foreach (var (path, source) in paths)
            {
                var name = BankPath(session, path);
                if (!overrides.TryAdd(name, File.ReadAllBytes(WorkPath(workDirectory, source))))
                    throw new InvalidDataException("The same base bank was supplied more than once.");
            }
        }
        return new BankBase(overrides);
    }

    private static object LayerTargets(GameSession session, LayerTargetsRequest request, string workDirectory)
    {
        var player = string.IsNullOrWhiteSpace(request.BankPath) && request.MediaId is uint mediaId
            ? session.PlayingBank(mediaId) : request.BankPath;
        var path = BankPath(session, player);
        var overrides = ReadBankOverrides(session, request.BankOverrides, workDirectory);
        var bytes = overrides.Read(session, path);
        var bank = HircBank.Parse(Path.GetFileName(path), bytes);
        if (!bank.Write().AsSpan().SequenceEqual(bytes))
            throw new InvalidDataException("The selected bank could not be read back without changes.");

        IEnumerable<uint> candidates = request.MediaId is uint medium ? EventLayer.PlayersOf(bank, medium)
            : request.EventId.HasValue ? [] : bank.Nodes.Values.OfType<HierarchyEvent>().Select(item => item.Id);
        if (request.EventId is uint chosen)
            candidates = candidates.Prepend(chosen);
        var targets = new List<LayerTarget>();
        string? unavailableReason = null;
        foreach (var eventId in candidates.Distinct())
        {
            var template = EventLayer.TemplateFor(bank, eventId, request.MediaId, out var reason);
            if (template is not uint templateId)
            {
                unavailableReason ??= reason;
                continue;
            }
            var stops = EventLayer.StopsOf(bank, templateId).Distinct().ToArray();
            if (request.EventId.HasValue || request.MediaId.HasValue)
            {
                try
                {
                    var name = LayerBuild.NameFor(bank, $"atelier/probe/{eventId}", _ => false);
                    EventLayer.Add(HircBank.Parse("layer probe", bytes), eventId, new byte[64],
                                   EventLayer.Ids.For(name), templateId, stops);
                }
                catch (Exception error) when (error is InvalidDataException or InvalidOperationException or NotSupportedException)
                {
                    unavailableReason ??= error.Message;
                    continue;
                }
            }
            targets.Add(new LayerTarget(eventId, EventName(session, eventId), templateId, stops,
                        stops.Select(id => new EventReference(id, EventName(session, id))).ToArray()));
        }
        return new
        {
            BankPath = path,
            Targets = targets,
            UnavailableReason = targets.Count > 0 ? null
                : unavailableReason ?? "There is no supported Play event for this sound in the selected bank.",
        };
    }

    private static string? EventName(GameSession session, uint id)
    {
        var name = session.EventName(id);
        return name is not null && VoiceLine.Fnv(name) == id ? name : null;
    }

    private static object Stage(GameSession session, Settings settings, StageRequest request, string workDirectory,
                                Action<string> progress)
    {
        var layers = request.Layers ?? [];
        var voices = request.Voices ?? [];
        if (layers.Length == 0 && voices.Length == 0)
            throw new InvalidDataException("No audio authoring edits were selected.");
        var editIds = layers.Select(layer => layer.Id).Concat(voices.Select(voice => voice.Id)).ToArray();
        if (editIds.Any(string.IsNullOrWhiteSpace) || editIds.Distinct(StringComparer.Ordinal).Count() != editIds.Length)
            throw new InvalidDataException("Each authored sound must have a distinct project identifier.");
        if (voices.Select(voice => voice.VoiceId).Distinct().Count() != voices.Length)
            throw new InvalidDataException("Two authored lines have the same voice ID.");

        var stage = WorkPath(workDirectory, request.StageDir);
        if (Directory.Exists(stage) && Directory.EnumerateFileSystemEntries(stage).Any())
            throw new InvalidDataException("Audio authoring needs an empty staging directory.");
        Directory.CreateDirectory(stage);
        var overrides = ReadBankOverrides(session, request.BankOverrides, workDirectory);
        var sounds = new Dictionary<uint, VoiceLineBuilder.Audio>();
        var encodes = new Dictionary<string, VoiceLineBuilder.Audio>(
            OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
        var logs = new List<string>();

        void AddAudio(uint mediaId, string path)
        {
            if (sounds.ContainsKey(mediaId) || session.MediaBank.ContainsKey(mediaId) || session.LooseMedia(mediaId) is not null)
                throw new InvalidDataException($"Authored audio media ID {mediaId} collides with another sound.");
            var source = WorkPath(workDirectory, path);
            if (!encodes.TryGetValue(source, out var encoded))
            {
                var wav = WwiseWem.ReadWav(File.ReadAllBytes(source));
                var frameSize = 2 * wav.Channels;
                if (wav.Bits != 16 || wav.Channels is not (1 or 2) || wav.SampleRate <= 0 ||
                    wav.Pcm.Length <= 0 || wav.Pcm.Length % frameSize != 0)
                    throw new InvalidDataException("Authoring audio must contain 16-bit mono or stereo PCM WAV samples.");
                encoded = new VoiceLineBuilder.Audio(XzoundCore.Encode(wav), wav.Pcm.Length / (double)frameSize / wav.SampleRate);
                encodes.Add(source, encoded);
            }
            sounds.Add(mediaId, encoded);
        }

        var sets = voices.Length == 0 ? [] : VoiceSets.Discover(session);
        var preparedVoices = new List<VoiceLine>();
        foreach (var entry in voices)
        {
            var voice = PrepareVoice(session, sets, entry);
            AddAudio(voice.MediaId, entry.AudioPath);
            preparedVoices.Add(voice);
        }
        var preparedLayers = new List<ProjectLayer>();
        foreach (var entry in layers)
        {
            if (entry.EventId == 0 || entry.TemplateId == 0 ||
                entry.EventName is not null && VoiceLine.Fnv(entry.EventName) != entry.EventId)
                throw new InvalidDataException("The selected layer event or its sound template is invalid.");
            var layer = new ProjectLayer
            {
                Name = $"atelier/layer/{entry.Id}",
                Bank = BankPath(session, entry.BankPath),
                Event = entry.EventId,
                EventName = entry.EventName ?? EventName(session, entry.EventId),
                Template = entry.TemplateId,
                Stops = entry.StopsWithEvent,
            };
            layer.MediaId = layer.Ids.MediaId;
            AddAudio(layer.MediaId, entry.AudioPath);
            preparedLayers.Add(layer);
        }

        if (preparedLayers.Count > 0)
        {
            progress("Adding sounds to Wwise events…");
            var result = LayerBuild.Apply(session, preparedLayers, id => sounds[id].Wem, stage, overrides);
            logs.AddRange(result.Log);
        }
        var kept = new HashSet<int>();
        var extractor = new GameAssetExtractor(settings, session);
        foreach (var group in preparedVoices.GroupBy(voice => voice.Set))
        {
            progress("Cooking voice lines…");
            var set = FindSet(sets, group.Key);
            byte[] ReadLatestBank(string path)
            {
                var staged = Path.Combine(stage, path.Replace('/', Path.DirectorySeparatorChar));
                return File.Exists(staged) ? File.ReadAllBytes(staged) : overrides.Read(session, path);
            }
            var result = VoiceLineBuilder.Build(session, settings, extractor, set, group.ToArray(),
                                                id => sounds[id], stage, progress, ReadLatestBank, kept);
            logs.AddRange(result.Log);
            kept.UnionWith(group.Select(voice => voice.VoiceId));
        }

        var files = Directory.EnumerateFiles(stage, "*", SearchOption.AllDirectories).Order(StringComparer.Ordinal).ToArray();
        var banks = files.Where(file => file.EndsWith(".bnk", StringComparison.OrdinalIgnoreCase)).ToArray();
        foreach (var file in banks)
            MatchAuthoredCodecs(file, sounds);
        string Relative(string path) => Path.GetRelativePath(stage, path).Replace('\\', '/');
        return new { Files = files.Select(Relative).ToArray(), BankPaths = banks.Select(Relative).ToArray(), Logs = logs };
    }

    private static VoiceLine PrepareVoice(GameSession session, IReadOnlyList<VoiceSet> sets, VoiceEntry entry)
    {
        var set = FindSet(sets, entry.SetKey);
        var item = FindItem(set, entry.ItemPackage);
        if (entry.Trigger is null || VoiceTriggers.ByField(entry.Trigger.Field) is not { } trigger)
            throw new InvalidDataException("Choose a supported voice trigger.");
        var entries = VoiceTriggers.Entries(session, set, trigger, item);
        var keys = NormaliseKeys(trigger, entry.Trigger.Keys, entries);
        VoiceTriggers.Entry? existing = trigger.Shape == VoiceTriggers.Shape.Single ? entries.FirstOrDefault()
            : keys.Count > 0 ? VoiceTriggers.Find(entries, keys)
            : entries.FirstOrDefault(candidate => candidate.Index == entry.Trigger.EntryIndex);
        var allies = entry.HearAllies ?? true;
        if (trigger.NeedsAllies && !allies)
            throw new InvalidDataException($"{trigger.Name} needs teammates selected in the audience.");
        var selectedKeys = existing?.Keys ?? keys;
        if (trigger.HealTagDefers &&
            HealDeferred(VoiceTriggers.ItemFlag(session, item, VoiceTriggers.HealsByHealthFlag), trigger, selectedKeys))
            throw new InvalidDataException("This form uses the healing triggers for this line.");

        string target;
        if (existing is { Voices.Count: > 0 })
        {
            target = VoiceTriggers.Target(trigger with { NewEntry = false }, existing.Keys, existing.Index);
        }
        else if (existing is null && entry.Trigger.Create && trigger.NewEntry &&
                 entries.FirstOrDefault() is { Voices.Count: > 0 } && keys.Count == trigger.Keys?.Length &&
                 keys.Values.All(value => value.Length > 0))
        {
            if (trigger.HeroKey && !sets.Any(other => other.HeroId == keys.GetValueOrDefault("HeroID") &&
                (other.Sculpts ?? [0]).Any(sculpt => sculpt.ToString(CultureInfo.InvariantCulture) == keys.GetValueOrDefault("SculptID"))))
                throw new InvalidDataException("Choose a hero and a form from the installed game.");
            if (trigger.PickKey is { } pickKey && (keys.GetValueOrDefault(pickKey) == "0" ||
                entries.Any(other => VoiceItemPath.SameKey(other.Keys.GetValueOrDefault(pickKey), keys[pickKey]))))
                throw new InvalidDataException("Choose an ability that does not already have an entry for this trigger.");
            target = VoiceTriggers.NewEntryPath(trigger, keys);
        }
        else
        {
            throw new InvalidDataException($"{trigger.Name} has no matching entry with voice routing to copy.");
        }

        return new VoiceLine
        {
            Set = set.Key,
            Item = item,
            Target = target,
            VoiceId = entry.VoiceId,
            Subtitle = entry.Subtitle ?? "",
            HearSelf = entry.HearSelf ?? true,
            HearAllies = allies,
            HearEnemies = entry.HearEnemies ?? false,
            HearRelevant = entry.HearRelevant,
        };
    }

    private static Dictionary<string, string> NormaliseKeys(VoiceTriggers.Trigger trigger,
        Dictionary<string, string>? keys, IReadOnlyList<VoiceTriggers.Entry> entries)
    {
        if (keys is null || keys.Count == 0)
            return [];
        var expected = trigger.Keys ?? [];
        if (keys.Count != expected.Length)
            throw new InvalidDataException("The selected trigger condition has missing or unexpected fields.");
        var result = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var key in expected)
        {
            if (!keys.TryGetValue(key, out var raw) || raw is null ||
                raw.IndexOfAny(['[', ']', ',', '=', '\0', '\r', '\n']) >= 0)
                throw new InvalidDataException($"Enter a valid value for {key}.");
            var value = raw.Trim();
            var numeric = trigger.HeroKey || key == trigger.PickKey ||
                          (entries.Count > 0 && entries.All(entry => int.TryParse(entry.Keys.GetValueOrDefault(key), out _)));
            if (numeric && value.Length > 0)
            {
                if (!int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var number))
                    throw new InvalidDataException($"{key} must be a number.");
                value = number.ToString(CultureInfo.InvariantCulture);
            }
            result[key] = value;
        }
        return result;
    }

    private static void MatchAuthoredCodecs(string path, IReadOnlyDictionary<uint, VoiceLineBuilder.Audio> sounds)
    {
        // The cloned routing comes from the donor, but additions all contain newly encoded Vorbis.
        var bank = HircBank.Parse(Path.GetFileName(path), File.ReadAllBytes(path));
        var changed = false;
        foreach (var item in bank.Objects)
        {
            if (item.Node is not HierarchySoundSfxVoice sound ||
                !sounds.TryGetValue(sound.Source.SourceId, out var audio) ||
                sound.Source.Plugin.PluginId == EAkPluginId.VORBIS)
                continue;
            var span = HircLayout.Sound(item.Body, bank.Version);
            if (sound.Source.Plugin.Type != EAkPluginType.Codec || sound.Source.HasPluginParams ||
                sound.Source.SourceType != EAKBKSourceType.Data ||
                !bank.MediaBytes(sound.Source.SourceId).AsSpan().SequenceEqual(audio.Wem))
                throw new InvalidDataException("An authored sound does not have a compatible Wwise codec.");
            BinaryPrimitives.WriteUInt32LittleEndian(item.Body.AsSpan(span.SourceStart), (uint)EAkPluginId.VORBIS);
            HircBank.ReadExact(item.Type, item.Body, bank.Version, "authored Vorbis sound");
            changed = true;
        }
        if (changed)
            File.WriteAllBytes(path, bank.Write());
    }

    private static string WorkPath(string root, string path)
    {
        if (string.IsNullOrWhiteSpace(path))
            throw new InvalidDataException("An audio authoring file path is missing.");
        var full = Path.GetFullPath(path, root);
        var relative = Path.GetRelativePath(root, full);
        var parts = relative.Split(Path.DirectorySeparatorChar);
        if (Path.IsPathRooted(relative) || relative == "." || parts.Contains(".."))
            throw new InvalidDataException("Audio authoring files must stay inside the build workspace.");
        var current = root;
        foreach (var part in parts)
        {
            current = Path.Combine(current, part);
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Audio authoring file paths cannot follow links.");
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return full;
    }
}
