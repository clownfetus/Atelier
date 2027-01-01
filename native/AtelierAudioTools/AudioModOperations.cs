// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Buffers.Binary;
using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using MRAudioKit;
using Xzound;

namespace AtelierAudioTools;

internal static class AudioModOperations
{
    private static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;
    private const string AudioRoot = "Marvel/Content/WwiseAudio/";

    private sealed record Artifact(string path, string role, string? key = null);

    private sealed record Clip(string Kind, string Path, uint MediaId, string Status, byte[] Modded,
                               byte[]? Original, bool CanMerge, string Event = "", string? StreamPath = null,
                               byte[]? FullModded = null, byte[]? FullOriginal = null)
    {
        public string Key => $"{Kind}/{Path.ToLowerInvariant()}/{MediaId}";
        public string Locale => GameSession.LanguageOf(Path) ?? "";
    }

    private sealed record ModRead(List<Clip> Clips, int Unchanged, List<string> Warnings);

    private sealed record Collision(string path, uint media_id, string @event, string secondary_path,
                                    int priority_bytes, int secondary_bytes);

    public static object Run(string action, JsonElement input, GameSession? session, Settings settings,
                             string workDirectory, Action<string> progress)
    {
        return action switch
        {
            "compare" => Compare(NeedGame(session), settings, InputPath(input, "source"), progress),
            "extract" => Extract(NeedGame(session), settings, input, workDirectory, progress),
            "merge" => Merge(NeedGame(session), settings, input, workDirectory, progress),
            "update" => Update(NeedGame(session), settings, input, workDirectory, progress),
            "organise" => Organise(NeedGame(session), input, workDirectory, progress),
            "recompress" => Recompress(settings, input, workDirectory, progress),
            "process" => ProcessAudio(settings, input, workDirectory),
            "history" => History(input),
            "snapshot" => Snapshot(NeedGame(session), input, progress),
            "import_history" => ImportHistory(input),
            _ => throw new ArgumentException($"Unknown audio operation {action}."),
        };
    }

    private static GameSession NeedGame(GameSession? session) =>
        session ?? throw new InvalidOperationException("Set the game Paks folder before using this tool.");

    private static string? Value(JsonElement input, string name) =>
        input.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString() : null;

    private static string FullPath(JsonElement input, string name)
    {
        string? path = Value(input, name);
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path))
            throw new ArgumentException("Choose the source or destination in Atelier first.");
        return Path.GetFullPath(path);
    }

    private static string InputPath(JsonElement input, string name)
    {
        string path = FullPath(input, name);
        if (!File.Exists(path) && !Directory.Exists(path))
            throw new FileNotFoundException($"Could not find {Path.GetFileName(path)}.");
        return path;
    }

    private static bool SafeSegment(string part) =>
        part.Length != 0 && part[^1] is not ('.' or ' ') &&
        !part.Any(c => char.IsControl(c) || "<>:\"/\\|?*".Contains(c)) &&
        !System.Text.RegularExpressions.Regex.IsMatch(part.Split('.')[0], @"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$",
                                                      System.Text.RegularExpressions.RegexOptions.IgnoreCase);

    private static string MountedPath(string path)
    {
        string relative = path.Replace('\\', '/').TrimStart('/');
        if (!relative.Split('/').All(SafeSegment))
            throw new InvalidDataException($"Unsafe audio path in the mod. {path}");
        return relative;
    }

    private static string Destination(string root, string relative)
    {
        relative = relative.Replace('\\', '/');
        if (!relative.Split('/').All(SafeSegment))
            throw new InvalidDataException($"Invalid audio output path. {relative}");
        return Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
    }

    private static Artifact FoundArtifact(string root, string path, string role, string? key = null)
    {
        string relative = Path.GetRelativePath(root, Path.GetFullPath(path)).Replace('\\', '/');
        string full = Destination(root, relative);
        if (!File.Exists(full) && !Directory.Exists(full))
            throw new IOException($"The audio tool did not produce {relative}.");
        return new Artifact(relative, role, key);
    }

    private static void WriteFile(string root, string relative, byte[] data)
    {
        string path = Destination(root, relative);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllBytes(path, data);
    }

    private static string SafeName(string? name, string fallback)
    {
        var nameChars = (name ?? "").Take(90)
            .Select(c => char.IsControl(c) || "<>:\"/\\|?*".Contains(c) ? '_' : c).ToArray();
        string clean = new string(nameChars).Trim(' ', '.');
        return SafeSegment(clean) ? clean : fallback;
    }

    private static bool IsWem(string path) => path.EndsWith(".wem", StringComparison.OrdinalIgnoreCase);

    private static IEnumerable<string> Containers(IEnumerable<string> paths) =>
        paths.Where(p => ModBank.IsPak(p) || p.EndsWith(".ucas", StringComparison.OrdinalIgnoreCase))
            .GroupBy(p => Path.ChangeExtension(p, null), Paths)
            .Select(group => group.FirstOrDefault(p => p.EndsWith(".utoc", StringComparison.OrdinalIgnoreCase))
                          ?? group.FirstOrDefault(p => p.EndsWith(".pak", StringComparison.OrdinalIgnoreCase))
                          ?? Path.ChangeExtension(group.First(), ".utoc"))
            .OrderBy(p => p, Paths);

    private static bool MediaId(string path, out uint id)
    {
        string name = Path.GetFileNameWithoutExtension(path);
        int dash = name.IndexOf('-');
        return uint.TryParse(dash < 0 ? name.AsSpan() : name.AsSpan(0, dash),
                             NumberStyles.None, CultureInfo.InvariantCulture, out id);
    }

    private static string? MountedLooseFile(string file)
    {
        string slashes = file.Replace('\\', '/');
        int start = slashes.IndexOf("/" + AudioRoot, StringComparison.OrdinalIgnoreCase);
        if (start < 0) return null;
        return MountedPath(slashes[(start + 1)..]);
    }

    private static string UnpackedWemPath(string file, string relative, GameSession? session)
    {
        if (MountedLooseFile(file) is { } mounted) return mounted;
        if (session?.Provider is not null && MediaId(file, out uint id))
        {
            if (GameSession.LanguageOf("/" + relative.Replace('\\', '/')) is { } locale &&
                session.LooseMedia(id, locale)?.Path is { } precise &&
                Paths.Equals(GameSession.LanguageOf(precise), locale))
                return MountedPath(precise);

            var paths = GameSession.Languages.Cast<string?>().Append(null)
                .Select(language => session.LooseMedia(id, language)?.Path)
                .OfType<string>().Distinct(Paths).Take(2).ToArray();
            if (paths.Length == 1) return MountedPath(paths[0]);
        }
        return MountedPath("Unmapped/" + relative);
    }

    private static ModBank.Opened Open(string source, Settings settings, GameSession? session = null)
    {
        bool folder = Directory.Exists(source);
        string[] paths = folder ? Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories)
                                           .OrderBy(p => p, Paths).ToArray() : [source];
        var banks = new Dictionary<string, ModBank.Bank>(Paths);
        var media = new Dictionary<string, ModBank.LooseMedia>(Paths);
        var skipped = new List<string>();
        var others = new List<string>();
        foreach (string path in Containers(paths))
        {
            try
            {
                var packed = ModBank.Open(path, settings, withMedia: true);
                foreach (var bank in packed.Banks)
                    banks[bank.MountedAt is { } mounted ? MountedPath(mounted) : bank.Name] = bank;
                foreach (var wem in packed.Media)
                    media[MountedPath(wem.MountedAt)] = wem;
                skipped.AddRange(packed.Skipped);
                others.AddRange(packed.Others);
            }
            catch (Exception error) when (folder && (error is IOException or InvalidDataException or UnauthorizedAccessException))
            {
                skipped.Add($"{Path.GetFileName(path)} could not be read. {error.Message}");
            }
        }
        foreach (string path in paths.Where(p => ModBank.IsBank(p) || IsWem(p)))
        {
            string relative = folder ? Path.GetRelativePath(source, path) : Path.GetFileName(path);
            if (ModBank.IsBank(path))
            {
                string? mounted = MountedLooseFile(path);
                string name = Path.GetFileName(path);
                banks[mounted ?? relative] = new ModBank.Bank(name, path, File.ReadAllBytes(path)) { MountedAt = mounted };
            }
            else
            {
                string mounted = UnpackedWemPath(path, relative, session);
                media[mounted] = new ModBank.LooseMedia(mounted, File.ReadAllBytes(path));
            }
        }
        if (folder)
            others.AddRange(paths.Where(p => Path.GetExtension(p).ToLowerInvariant() is ".uasset" or ".ubulk" or ".uexp"));
        if (banks.Count == 0 && media.Count == 0)
            throw new InvalidDataException(skipped.Count > 0
                ? string.Join(Environment.NewLine, skipped)
                : "The selection does not contain a SoundBank or WEM audio.");
        return new ModBank.Opened(banks.Values.ToList(), skipped)
        {
            Media = media.Values.ToList(),
            Others = others.Distinct(Paths).ToList(),
        };
    }



    private static string? StockBankPath(GameSession session, ModBank.Bank bank)
    {
        if (bank.MountedAt is { } mounted)
            return session.Bank(MountedPath(mounted))?.Path;
        var possible = session.BankPaths
            .Where(path => Paths.Equals(Path.GetFileName(path), bank.Name)).Take(2).ToArray();
        return possible.Length == 1 ? possible[0] : null;
    }

    private static string GameRel(Clip clip)
    {
        string identity = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(clip.Path.ToLowerInvariant())))
            .ToLowerInvariant()[..32];
        return clip.Kind == "bank"
            ? $"Audio/Banks/bank-{identity}/{clip.MediaId}"
            : $"Audio/Streams/stream-{identity}";
    }

    private static ModRead Read(GameSession session, Settings settings, string source, Action<string> progress)
    {
        var opened = Open(source, settings, session);
        var warnings = new List<string>(opened.Skipped);
        if (opened.Others.Count > 0)
            warnings.Add($"This mod contains {opened.Others.Count} files outside its SoundBanks and WEM audio.");
        var loose = new Dictionary<string, ModBank.LooseMedia>(Paths);
        foreach (var file in opened.Media)
            loose[MountedPath(file.MountedAt)] = file;

        var clips = new Dictionary<string, Clip>(Paths);
        int unchanged = 0;
        bool folder = Directory.Exists(source);
        var banks = opened.Banks.Select(bank =>
        {
            string? matched = StockBankPath(session, bank);
            string label = folder ? Path.GetRelativePath(source, bank.SourcePath) : bank.Name;
            string path = matched ?? MountedPath(bank.MountedAt ?? label);
            return (Bank: bank, Matched: matched, Path: path);
        }).GroupBy(bank => bank.Path, Paths).Select(group => group.Last());
        foreach (var (bank, matched, path) in banks)
        {
            progress($"Comparing {bank.Name}…");
            if (matched is null)
                warnings.Add($"{path} has no unique matching SoundBank in the game.");
            byte[]? stockBytes = matched is null ? null : session.Bank(matched)?.Read();
            var mod = ModUpdate.Read(bank.Bytes);
            if (mod.Version == 0)
            {
                warnings.Add($"{path} could not be read as a Wwise SoundBank.");
                continue;
            }
            var stock = stockBytes is null ? null : ModUpdate.Read(stockBytes);
            bool structureMatches = stockBytes is not null &&
                                    SameStructure(stockBytes, bank.Bytes, stock!.Media, mod.Media);
            if (stock is not null && !structureMatches)
                warnings.Add($"{path} changes SoundBank settings or events. Its comparisons are available for extraction.");
            if (stock is not null && stock.Media.Keys.Any(id => !mod.Media.ContainsKey(id)))
                warnings.Add($"{path} omits some of the game's embedded sounds.");

            // Use this exact bank's event graph when there are changes. Language variants can
            // have the same bank name and media IDs.
            ModUpdate.Lines? lines = null;
            foreach (var (id, wem) in mod.Media)
            {
                byte[]? original = stock?.Media.GetValueOrDefault(id);
                if (original is not null && wem.AsSpan().SequenceEqual(original))
                {
                    unchanged++;
                    continue;
                }
                if (!BnkBuilder.Inspect(wem).IsRiff)
                {
                    warnings.Add($"{path}, media {id}, is missing its WEM audio header.");
                    continue;
                }
                lines ??= ModUpdate.Lines.Of(bank.Bytes, path);
                string label = EventName(session, lines, id);
                string? streamPath = null;
                byte[]? fullStock = null, fullMod = null;
                if (stock is not null && stock.SoundSource
                    .Any(pair => pair.Value == id && stock.SoundBodies.TryGetValue(pair.Key, out var sound) &&
                                 sound.PlaysMedia && sound.StreamType == 1))
                {
                    var stream = session.LooseMedia(id, GameSession.LanguageOf(path));
                    if (stream is not null && stream.Path is not null)
                    {
                        streamPath = MountedPath(stream.Path);
                        if (original is not null && stream.Size > original.Length)
                        {
                            byte[] full = stream.Read();
                            if (full.AsSpan().StartsWith(original)) fullStock = full;
                        }
                        if (loose.TryGetValue(streamPath, out var replacement) && replacement.Bytes.Length > wem.Length &&
                            replacement.Bytes.AsSpan().StartsWith(wem))
                            fullMod = replacement.Bytes;
                    }
                }

                string status = matched is null ? "unmatched" : original is null ? "new" : "changed";
                var clip = new Clip("bank", path, id, status, wem, original,
                                    structureMatches && original is not null, label, streamPath, fullMod, fullStock);
                clips[clip.Key] = clip;
            }
        }

        foreach (var (path, file) in loose)
        {
            if (!MediaId(path, out uint id) ||
                !BnkBuilder.Inspect(file.Bytes).IsRiff)
            {
                warnings.Add($"{path} has no readable WEM or numeric media ID.");
                continue;
            }
            var original = session.GameFileAt(path)?.Read();
            if (original is not null && file.Bytes.AsSpan().SequenceEqual(original))
            {
                unchanged++;
                continue;
            }
            bool mounted = path.StartsWith(AudioRoot, StringComparison.OrdinalIgnoreCase);
            string status = !mounted ? "unmatched" : original is null ? "new" : "changed";
            var clip = new Clip("wem", path, id, status,
                                file.Bytes, original, mounted);
            clips[clip.Key] = clip;
        }
        return new ModRead(clips.Values.OrderBy(clip => clip.Path, Paths).ThenBy(clip => clip.MediaId).ToList(),
                           unchanged, warnings.Distinct(Paths).ToList());
    }

    private static string EventName(GameSession session, ModUpdate.Lines lines, uint media)
    {
        foreach (var player in lines.Players(media))
            if (lines.SoundEvents.TryGetValue(player, out var events))
                foreach (uint id in events)
                    if (session.EventName(id) is { Length: > 0 } name)
                        return name;
        return "";
    }

    private static object Compare(GameSession session, Settings settings, string source, Action<string> progress)
    {
        var read = Read(session, settings, source, progress);
        return new
        {
            ok = true,
            entries = read.Clips.Select(clip => new
            {
                key = clip.Key, kind = clip.Kind, path = clip.Path, locale = clip.Locale,
                media_id = clip.MediaId, original = clip.Original is not null, status = clip.Status,
                bytes = (clip.FullModded ?? clip.Modded).Length, @event = clip.Event,
                game_rel = clip.Original is null ? null : GameRel(clip),
            }),
            unchanged = read.Unchanged,
            warnings = read.Warnings,
        };
    }

    private static object Extract(GameSession session, Settings settings, JsonElement input, string work,
                                  Action<string> progress)
    {
        var read = Read(session, settings, InputPath(input, "source"), progress);
        var keys = input.TryGetProperty("keys", out var requested) && requested.ValueKind == JsonValueKind.Array
            ? requested.EnumerateArray().Select(key => key.GetString()).ToHashSet(Paths) : null;
        var clips = read.Clips.Where(clip => keys is null || keys.Contains(clip.Key)).ToList();
        if (keys is not null && clips.Count != keys.Count)
            throw new InvalidOperationException("The selected sounds changed. Open the audio mod again.");
        var artifacts = new List<Artifact>();
        foreach (var clip in clips)
        {
            string label = SafeName(clip.Event, "");
            string shortName = string.IsNullOrEmpty(label) ? $"{clip.MediaId}.wem" : $"{clip.MediaId}-{label}.wem";
            string relative = clip.Kind == "bank" ? $"{clip.Path}/{shortName}" : clip.Path;
            SaveClip("Modded", "modded", clip.FullModded ?? clip.Modded);
            if ((clip.FullOriginal ?? clip.Original) is { } original)
                SaveClip("Original", "original", original);

            void SaveClip(string folder, string role, byte[] bytes)
            {
                string destination = $"{folder}/{relative}";
                WriteFile(work, destination, bytes);
                artifacts.Add(new Artifact(destination, role, clip.Key));
            }
        }
        return new { ok = true, extracted = clips.Count, artifacts, warnings = read.Warnings };
    }

    private static byte[] UpdateEmbeddedSizes(byte[] hirc, IReadOnlyDictionary<uint, byte[]> input,
                                   IReadOnlyDictionary<uint, byte[]>? replacements = null,
                                   bool recompress = false)
    {
        byte[] copy = (byte[])hirc.Clone();
        if (copy.Length < 4) return copy;
        uint count = BinaryPrimitives.ReadUInt32LittleEndian(copy);
        int pos = 4;
        for (uint i = 0; i < count && pos <= copy.Length - 5; i++)
        {
            uint size = BinaryPrimitives.ReadUInt32LittleEndian(copy.AsSpan(pos + 1, 4));
            if (size > copy.Length - pos - 5) break;
            // CAkSound's size field can track the embedded payload length. Other run-time
            // parameters and source layouts must agree before the two banks can be merged.
            if (copy[pos] == 2 && size >= 17 && copy[pos + 13] == 0)
            {
                uint id = BinaryPrimitives.ReadUInt32LittleEndian(copy.AsSpan(pos + 14, 4));
                var declared = copy.AsSpan(pos + 18, 4);
                if (input.TryGetValue(id, out var old) && BinaryPrimitives.ReadUInt32LittleEndian(declared) == old.Length)
                {
                    if (replacements is null) declared.Clear();
                    else if (replacements.TryGetValue(id, out var replaced))
                        BinaryPrimitives.WriteUInt32LittleEndian(declared, (uint)replaced.Length);
                }
            }
            if (recompress && copy[pos] == 2 && size >= 17)
                RetargetCodec(pos + 9);
            if (recompress && copy[pos] == 11)
            {
                int cursor = pos + 14;
                int end = pos + 5 + (int)size;
                if (cursor > end) throw new InvalidDataException("The Wwise music track source is incomplete.");
                uint sources = BinaryPrimitives.ReadUInt32LittleEndian(copy.AsSpan(cursor - 4, 4));
                for (uint source = 0; source < sources; source++)
                {
                    if (cursor > end - 14)
                        throw new InvalidDataException("The Wwise music track source is incomplete.");
                    uint plugin = RetargetCodec(cursor);
                    cursor += 14;
                    if ((plugin & 15) == 2)
                    {
                        if (cursor > end - 4) throw new InvalidDataException("The Wwise source plugin is incomplete.");
                        uint sizeOfPlugin = BinaryPrimitives.ReadUInt32LittleEndian(copy.AsSpan(cursor, 4));
                        if (sizeOfPlugin > end - cursor - 4)
                            throw new InvalidDataException("The Wwise source plugin is incomplete.");
                        cursor += 4 + (int)sizeOfPlugin;
                    }
                }
            }
            pos += 5 + (int)size;
        }
        return copy;

        uint RetargetCodec(int offset)
        {
            var codec = copy.AsSpan(offset, 4);
            uint plugin = BinaryPrimitives.ReadUInt32LittleEndian(codec);
            uint media = BinaryPrimitives.ReadUInt32LittleEndian(copy.AsSpan(offset + 5, 4));
            if ((plugin & 15) != 1 || copy[offset + 4] != 0 ||
                !replacements!.TryGetValue(media, out var replacement))
                return plugin;
            if (plugin is not (0x00010001 or 0x00040001))
                throw new InvalidDataException("A PCM sound declares an unsupported Wwise playback codec.");
            BinaryPrimitives.WriteUInt32LittleEndian(codec, 0x00040001);
            BinaryPrimitives.WriteUInt32LittleEndian(copy.AsSpan(offset + 9, 4), (uint)replacement.Length);
            return plugin;
        }
    }

    private static bool SameStructure(byte[] left, byte[] right, Dictionary<uint, byte[]> leftMedia,
                                      Dictionary<uint, byte[]> rightMedia)
    {
        var a = BnkBuilder.ReadSections(left).Where(s => s.Tag is not ("DIDX" or "DATA")).ToList();
        var b = BnkBuilder.ReadSections(right).Where(s => s.Tag is not ("DIDX" or "DATA")).ToList();
        return a.Count == b.Count && a.Zip(b).All(pair =>
            pair.First.Tag == pair.Second.Tag &&
            (pair.First.Body.AsSpan().SequenceEqual(pair.Second.Body) ||
             (pair.First.Tag == "HIRC" && UpdateEmbeddedSizes(pair.First.Body, leftMedia).AsSpan()
                 .SequenceEqual(UpdateEmbeddedSizes(pair.Second.Body, rightMedia)))));
    }

    private static byte[] PatchSizes(byte[] rebuilt, IReadOnlyDictionary<uint, byte[]> original,
                                     IReadOnlyDictionary<uint, byte[]> replacements, bool recompress = false)
    {
        // BnkBuilder preserves chunk order and bytes outside DIDX/DATA. Fix sizes only
        // where the shipped embedded Sound declares the original byte count verbatim.
        int pos = 0;
        while (pos <= rebuilt.Length - 8)
        {
            uint size = BinaryPrimitives.ReadUInt32LittleEndian(rebuilt.AsSpan(pos + 4, 4));
            int start = pos + 8;
            if (size > rebuilt.Length - start) break;
            if (rebuilt.AsSpan(pos, 4).SequenceEqual("HIRC"u8))
            {
                byte[] body = UpdateEmbeddedSizes(rebuilt.AsSpan(start, (int)size).ToArray(),
                                                  original, replacements, recompress);
                body.CopyTo(rebuilt, start);
            }
            pos = start + (int)size;
        }
        return rebuilt;
    }

    private static object Merge(GameSession session, Settings settings, JsonElement input, string work,
                                Action<string> progress)
    {
        string priority = InputPath(input, "priority");
        string secondary = InputPath(input, "secondary");
        var first = Read(session, settings, priority, progress);
        var second = Read(session, settings, secondary, progress);
        var warnings = first.Warnings.Concat(second.Warnings).Distinct(Paths).ToList();
        var ahead = first.Clips.Where(clip => clip.CanMerge).ToDictionary(clip => clip.Key, Paths);
        var final = new List<Clip>(ahead.Values);
        var collisions = new List<Collision>();
        int fromSecondary = 0, skipped = first.Clips.Concat(second.Clips).Count(clip => !clip.CanMerge);
        if (skipped > 0)
            warnings.Add($"{skipped} changed sounds could not be placed on an existing, matching SoundBank.");

        foreach (var clip in second.Clips.Where(clip => clip.CanMerge))
        {
            if (!ahead.TryGetValue(clip.Key, out var winner))
                winner = ahead.Values.FirstOrDefault(a => a.Kind != clip.Kind &&
                    (Paths.Equals(a.StreamPath, clip.Path) || Paths.Equals(clip.StreamPath, a.Path)));
            if (winner is null)
            {
                final.Add(clip);
                fromSecondary++;
            }
            else if (winner.Kind != clip.Kind || !winner.Modded.AsSpan().SequenceEqual(clip.Modded))
                collisions.Add(new Collision(winner.Path, clip.MediaId,
                    winner.Event.Length > 0 ? winner.Event : clip.Event, clip.Path, winner.Modded.Length, clip.Modded.Length));
        }

        string payload = Destination(work, "merge-payload");
        var files = new List<string>();
        foreach (var group in final.GroupBy(clip => clip.Path, Paths))
        {
            string path = group.Key;
            byte[] bytes;
            if (group.First().Kind == "bank")
            {
                byte[] stock = session.Bank(path).Read();
                var replacements = group.ToDictionary(clip => clip.MediaId, clip => clip.Modded);
                var built = BnkBuilder.Build(stock, replacements);
                if (built.Replaced != replacements.Count)
                    throw new InvalidDataException($"Could not apply every selected sound to {path}.");
                bytes = PatchSizes(built.Bytes, ModUpdate.Read(stock).Media, replacements);
            }
            else bytes = group.First().Modded;
            WriteFile(payload, path, bytes);
            files.Add(path);
        }

        var artifacts = new List<Artifact>();
        if (files.Count > 0)
        {
            string stem = $"{SafeName(VerbPak.Stem(priority), "Priority")}+{SafeName(VerbPak.Stem(secondary), "Secondary")}";
            artifacts.Add(Package(work, payload, files, stem + VerbPak.PatchSuffix, settings));
        }
        string report = "merge-report.json";
        WriteFile(work, report, JsonSerializer.SerializeToUtf8Bytes(new
        {
            priority = Path.GetFileName(priority), secondary = Path.GetFileName(secondary),
            from_priority = ahead.Count, from_secondary = fromSecondary, skipped, collisions, warnings,
        }, new JsonSerializerOptions { WriteIndented = true }));
        artifacts.Add(new Artifact(report, "report"));
        return new { ok = true, from_priority = ahead.Count, from_secondary = fromSecondary, skipped,
                     collisions, artifacts, warnings };
    }

    private static Artifact Package(string work, string payload, IReadOnlyCollection<string> files, string name,
                                    Settings settings)
    {
        string output = Destination(work, name) + ".pak";
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        if (string.IsNullOrWhiteSpace(settings.AesKey))
            throw new InvalidOperationException("Set the game key in Atelier before packaging an audio mod.");

        using var pak = new UAssetTool.IoStore.PakWriter(aesKeyHex: settings.AesKey);
        foreach (string path in files.OrderBy(path => path, Paths))
        {
            string input = Destination(payload, path);
            if (!File.Exists(input)) throw new IOException($"The staged audio file is missing. {path}");
            pak.AddEntry(path.Replace('\\', '/'), File.ReadAllBytes(input));
        }
        pak.Write(output);
        return FoundArtifact(work, output, "mod");
    }

    private static GameHistory ReadHistory(JsonElement input)
    {
        if (Value(input, "history_dir") is { Length: > 0 })
            return GameHistory.Load(FullPath(input, "history_dir"));
        return new GameHistory();
    }

    private static object Update(GameSession session, Settings settings, JsonElement input, string work,
                                 Action<string> progress)
    {
        string source = InputPath(input, "source");
        var opened = Open(source, settings, session);
        var history = ReadHistory(input);
        string payload = Destination(work, "update-payload");
        var warnings = history.Problems.Concat(opened.Skipped).ToList();
        if (opened.Others.Count > 0)
            warnings.Add($"The update covers audio. This mod also contains {opened.Others.Count} other files.");
        string staged = Destination(work, "update-source");
        int placed = 0, unmatched = 0, unmountedBanks = 0;
        foreach (var bank in opened.Banks)
        {
            string path = bank.MountedAt is { } mounted ? MountedPath(mounted)
                : $"unmounted-banks/{unmountedBanks++}/{SafeName(bank.Name, "SoundBank.bnk")}";
            WriteFile(staged, path, bank.Bytes);
            placed++;
        }
        foreach (var file in opened.Media)
        {
            string path = MountedPath(file.MountedAt);
            if (!path.StartsWith(MediaLayout.Root, StringComparison.OrdinalIgnoreCase))
            {
                WriteFile(payload, $"{ModUpdate.Result.UnplacedFolder}/{path}", file.Bytes);
                unmatched++;
                continue;
            }
            WriteFile(staged, path, file.Bytes);
            placed++;
        }

        ModUpdate.Result? result = null;
        if (placed > 0)
            result = ModUpdate.Build(session, staged, payload, settings, progress, history: history,
                                     madeFor: Value(input, "made_for"), keepUnverifiedLoose: false);
        if (unmatched > 0)
        {
            string text = $"{unmatched} loose WEM files lacked an exact game location and were kept for manual placement.";
            warnings.Add(text);
            WriteFile(payload, "unmatched-audio.txt", Encoding.UTF8.GetBytes(text + Environment.NewLine));
        }
        if (result?.LooseNeedsReview > 0)
            warnings.Add($"{result.LooseNeedsReview} loose sounds need older game version evidence to be placed.");

        var artifacts = Directory.EnumerateFiles(payload)
            .Where(path => Path.GetExtension(path) is ".txt" or ".csv")
            .OrderBy(path => path, Paths)
            .Select(path => FoundArtifact(work, path, "report")).ToList();
        string unresolved = Destination(payload, ModUpdate.Result.UnplacedFolder);
        if (Directory.Exists(unresolved))
            artifacts.AddRange(Directory.EnumerateFiles(unresolved, "*", SearchOption.AllDirectories)
                .Where(IsWem).OrderBy(path => path, Paths)
                .Select(path => FoundArtifact(work, path, "unplaced")));

        if (result?.Outputs.Count > 0)
            artifacts.Add(Package(work, payload, result.Outputs, SafeName(VerbPak.Stem(source), "Audio") +
                                  "_updated" + VerbPak.PatchSuffix, settings));

        return new
        {
            ok = true, carried = result?.Carried ?? 0, refused = (result?.Refused ?? 0) + unmatched,
            unplaced = (result?.Unplaced ?? 0) + unmatched, versions = result?.Versions ?? [],
            made_for = result?.MadeFor ?? "", loose_unverified = result?.LooseNeedsReview ?? 0,
            warnings, artifacts,
        };
    }

    private static object Organise(GameSession session, JsonElement input, string work, Action<string> progress)
    {
        string folder = InputPath(input, "input_dir");
        string? rules = Value(input, "rules") is { Length: > 0 } ? InputPath(input, "rules") : null;
        string output = Destination(work, "Organised");
        var result = WemOrganizer.Run(session, folder, rules, output, progress);
        return new
        {
            ok = true, copied = result.Copied, left_out = result.LeftOut, unmatched = result.Unmatched,
            unknown = result.Unknown, report = result.Report, warnings = Array.Empty<string>(),
            artifacts = new[] { FoundArtifact(work, output, "organised") },
        };
    }

    private static object Recompress(Settings settings, JsonElement input, string work, Action<string> progress)
    {
        string source = InputPath(input, "source");
        bool folder = Directory.Exists(source);
        string[] paths = folder ? Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories).ToArray() : [source];
        var containers = Containers(paths).ToList();
        string output = Destination(work, "Recompressed");
        int converted = 0, kept = 0, failed = 0;
        long before = 0, after = 0;
        var artifacts = new List<Artifact>();
        var notes = new List<string>();

        if (folder || containers.Count == 0)
        {
            if (!folder && !IsWem(source) && !ModBank.IsBank(source))
                throw new InvalidDataException("Choose a mod, SoundBank, WEM file or audio folder.");
            var loose = BankRecompress.RunPicked([source], settings, output, progress);
            Record(loose.Converted, loose.Kept, loose.Failed, loose.Before, loose.After, loose.Lines);
            foreach (string path in loose.Written)
            {
                string original = folder ? Path.Combine(source, Path.GetRelativePath(output, path)) : source;
                RepairRecompression(path, File.ReadAllBytes(original));
                artifacts.Add(FoundArtifact(work, path, ModBank.IsBank(path) ? "bank" : "wem"));
            }
        }

        for (int index = 0; index < containers.Count; index++)
        {
            string container = containers[index];
            string relative = folder ? Path.GetRelativePath(source, container) : Path.GetFileName(container);
            string payload = Destination(work, $"recompress-payload/{index}");
            try
            {
                var original = Open(container, settings);
                Directory.CreateDirectory(payload);
                var packed = BankRecompress.RunMod(container, settings, payload, progress);
                Record(packed.Converted, packed.Kept, packed.Failed, packed.Before, packed.After, packed.Notes);
                if (packed.Converted > 0)
                {
                    foreach (var bank in original.Banks)
                        if (bank.MountedAt is { } path)
                            RepairRecompression(Destination(payload, MountedPath(path)), bank.Bytes);
                    foreach (var wem in original.Media)
                        RepairRecompression(Destination(payload, MountedPath(wem.MountedAt)), wem.Bytes);
                    string stem = Path.ChangeExtension(relative, null).Replace('\\', '/');
                    artifacts.Add(Package(work, payload, packed.Outputs, $"Recompressed/{stem}", settings));
                }
            }
            catch (InvalidDataException error) when (folder)
            {
                failed++;
                notes.Add($"{relative} was skipped. {error.Message}");
            }
        }

        return new { ok = true, converted, kept, failed, before, after, warnings = notes, artifacts };

        void Record(int scaled, int retained, int errors, long originalSize, long outputSize, IEnumerable<string> details)
        {
            converted += scaled;
            kept += retained;
            failed += errors;
            before += originalSize;
            after += outputSize;
            notes.AddRange(details);
        }
    }

    private static void RepairRecompression(string path, byte[] original)
    {
        byte[] encoded = File.ReadAllBytes(path);
        if (IsWem(path))
        {
            if (IsPcmToVorbis(original, encoded))
                File.WriteAllBytes(path, KeepLoopPoints(original, encoded));
            return;
        }
        var old = ModUpdate.Read(original);
        var current = ModUpdate.Read(encoded);
        var replacements = new Dictionary<uint, byte[]>();
        foreach (var (id, bytes) in current.Media)
            if (old.Media.TryGetValue(id, out var previous) && IsPcmToVorbis(previous, bytes))
                replacements[id] = KeepLoopPoints(previous, bytes);
        if (replacements.Count == 0) return;
        if (old.Version != 145 && BnkBuilder.ReadSections(original).Any(section => section.Tag == "HIRC"))
            throw new InvalidDataException("This SoundBank version cannot safely retarget its Wwise codecs.");
        var rebuilt = BnkBuilder.Build(original, replacements);
        if (rebuilt.Replaced != replacements.Count)
            throw new InvalidDataException("The recompressed sounds could not be written back to the SoundBank.");
        File.WriteAllBytes(path, PatchSizes(rebuilt.Bytes, old.Media, replacements, recompress: true));

        static bool IsPcmToVorbis(byte[] before, byte[] after) =>
            BnkBuilder.Inspect(before).FormatTag == 0xFFFE && BnkBuilder.Inspect(after).FormatTag == 0xFFFF;
    }

    private static object ProcessAudio(Settings settings, JsonElement input, string work)
    {
        byte[] wem = File.ReadAllBytes(InputPath(input, "source"));
        var info = BnkBuilder.Inspect(wem);
        bool mute = input.TryGetProperty("mute", out var muted) && muted.ValueKind == JsonValueKind.True;
        double gainDb = 0;
        if (input.TryGetProperty("gain_db", out var db) && db.ValueKind != JsonValueKind.Null &&
            (db.ValueKind != JsonValueKind.Number || !db.TryGetDouble(out gainDb) || !double.IsFinite(gainDb) || gainDb is < -24 or > 12))
            throw new ArgumentException("Use a gain between −24 and +12 dB.");
        double gain = mute ? 0 : Math.Pow(10, gainDb / 20);
        int clipped = 0;
        if (info.FormatTag is 0x0001 or 0xFFFE)
            clipped = ScalePcm(wem, gain);
        else if (info.FormatTag == 0xFFFF && mute)
        {
            double duration = BnkBuilder.Seconds(wem)
                ?? throw new InvalidDataException("Could not read the length of the original audio.");
            int sampleCount = checked((int)Math.Round(duration * info.SampleRate) * info.Channels);
            if (sampleCount <= 0 || info.Channels is < 1 or > 2)
                throw new InvalidDataException("This audio has an unsupported duration or channel count.");
            var blank = new WwiseWem.WavData((int)info.SampleRate, (short)info.Channels, 16,
                                            new byte[checked(sampleCount * 2)]);
            wem = KeepLoopPoints(wem, XzoundCore.Encode(blank));
        }
        else if (info.FormatTag == 0xFFFF)
        {
            var scaled = VolumeTool.Scale(wem, gain, settings.VgmstreamPath)
                ?? throw new InvalidDataException("Could not decode and adjust this audio.");
            wem = KeepLoopPoints(wem, scaled.Bytes);
            clipped = scaled.ClippedSamples;
        }
        else throw new InvalidDataException("Gain and mute support Wwise Vorbis and 16-bit PCM audio.");

        const string file = "edited.wem";
        WriteFile(work, file, wem);
        return new { ok = true, mute, gain_db = gainDb, clipped_samples = clipped,
                     artifacts = new[] { new Artifact(file, "wem") }, warnings = Array.Empty<string>() };
    }

    private static IEnumerable<(int Offset, int Size)> WemChunks(byte[] wem)
    {
        int pos = 12;
        while (pos <= wem.Length - 8)
        {
            uint size = BinaryPrimitives.ReadUInt32LittleEndian(wem.AsSpan(pos + 4, 4));
            int start = pos + 8;
            if (size > wem.Length - start) yield break;
            yield return (pos, (int)size);
            pos = start + (int)size + ((size & 1) == 0 ? 0 : 1);
        }
    }

    private static byte[] KeepLoopPoints(byte[] original, byte[] encoded)
    {
        // The encoder writes a new RIFF. Retain the WEM's sampler loop at the same
        // sample positions and on the same side of the audio data chunk.
        bool beforeData = true;
        foreach (var (offset, size) in WemChunks(original))
        {
            var tag = original.AsSpan(offset, 4);
            if (tag.SequenceEqual("data"u8)) beforeData = false;
            if (!tag.SequenceEqual("smpl"u8) || size < 60) continue;

            int audio = encoded.Length;
            if (beforeData)
                foreach (var (chunk, _) in WemChunks(encoded))
                    if (encoded.AsSpan(chunk, 4).SequenceEqual("data"u8))
                    {
                        audio = chunk;
                        break;
                    }

            int loopSize = 8 + size + (size & 1);
            if (loopSize > original.Length - offset)
                throw new InvalidDataException("The WEM loop point block is incomplete.");
            // The encoder permits odd terminal data without padding. Once another
            // chunk follows, RIFF requires padding before its header.
            int padding = audio & 1;
            int loopStart = audio + padding;
            byte[] result = new byte[checked(encoded.Length + padding + loopSize)];
            encoded.AsSpan(0, audio).CopyTo(result);
            original.AsSpan(offset, loopSize).CopyTo(result.AsSpan(loopStart));
            encoded.AsSpan(audio).CopyTo(result.AsSpan(loopStart + loopSize));
            BinaryPrimitives.WriteUInt32LittleEndian(result.AsSpan(4, 4), (uint)(result.Length - 8));
            return result;
        }
        return encoded;
    }

    private static int ScalePcm(byte[] wem, double gain)
    {
        bool validPcm = false;
        foreach (var (offset, size) in WemChunks(wem))
        {
            var tag = wem.AsSpan(offset, 4);
            int start = offset + 8;
            if (tag.SequenceEqual("fmt "u8) && size >= 16)
                validPcm = BinaryPrimitives.ReadUInt16LittleEndian(wem.AsSpan(start + 14, 2)) == 16;
            else if (tag.SequenceEqual("data"u8) && validPcm && size % 2 == 0 && size > 0)
            {
                int clipped = 0;
                for (int p = start; p < start + size; p += 2)
                {
                    var sample = wem.AsSpan(p, 2);
                    double value = Math.Round(BinaryPrimitives.ReadInt16LittleEndian(sample) * gain);
                    double safe = Math.Clamp(value, short.MinValue, short.MaxValue);
                    if (safe != value) clipped++;
                    BinaryPrimitives.WriteInt16LittleEndian(sample, (short)safe);
                }
                return clipped;
            }
        }
        throw new InvalidDataException("The WEM does not contain complete 16-bit PCM samples.");
    }

    private static object History(JsonElement input)
    {
        var history = ReadHistory(input);
        var snapshots = history.Snapshots.Select(s => new { label = s.Label, fingerprint = s.Fingerprint });
        var lists = history.Subs.Select(s => new { label = s.Label, locale = s.Language });
        var versions = snapshots.Select(s => s.label).Concat(lists.Select(s => s.label)).Distinct(Paths).ToList();
        return new { ok = true, versions, snapshots, lists, warnings = history.Problems };
    }

    private static object Snapshot(GameSession session, JsonElement input, Action<string> progress)
    {
        string folder = FullPath(input, "history_dir");
        progress("Recording the game's audio version…");
        Directory.CreateDirectory(folder);
        var snapshot = GameHistory.EnsureSnapshot(session, "Atelier", folder);
        if (session.SnapshotFailures > 0)
            throw new InvalidDataException("Some SoundBanks could not be read. The game version could not be recorded.");
        return new { ok = true, saved = snapshot is not null, label = snapshot?.Label };
    }

    private static object ImportHistory(JsonElement input)
    {
        string source = InputPath(input, "source");
        string history = FullPath(input, "history_dir");
        var versions = new List<string>();
        var warnings = new List<string>();
        bool folder = Directory.Exists(source);
        string[] snapshots = folder ? Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories)
                              .Where(IsSnapshot).OrderBy(path => path, Paths).ToArray() : [source];
        foreach (string file in snapshots)
        {
            if (!IsSnapshot(file))
                throw new InvalidDataException("Choose a game snapshot or SoundKit history folder.");
            try
            {
                var snapshot = GameSnapshot.Load(file);
                if (snapshot.Fingerprint.Length != 16 || !snapshot.Fingerprint.All(char.IsAsciiHexDigit) ||
                    snapshot.Media.Values.Any(players => players.Any(player =>
                        player.Bank < 0 || player.Bank >= snapshot.Banks.Count)))
                    throw new InvalidDataException("The snapshot has an invalid bank index or fingerprint.");
                var destination = GameHistory.PathFor(snapshot.Version, snapshot.Fingerprint, history);
                snapshot.Save(destination);
                versions.Add(snapshot.Label);
            }
            catch (Exception error) when (error is IOException or InvalidDataException or ArgumentException)
            {
                warnings.Add($"{Path.GetFileName(file)} could not be imported. {error.Message}");
            }
        }
        if (folder)
        {
            var directories = Directory.EnumerateDirectories(source, "*", SearchOption.AllDirectories)
                .Prepend(source).OrderBy(path => path, Paths);
            foreach (string path in directories)
            {
                var set = SubsSet.Read(path);
                if (set.Lines.Count == 0) continue;
                string label = SafeName(set.Label, "Imported");
                var lines = set.Lines.Select(line => $"{line.Media}-{line.Event}, \"{line.Subtitle.Replace("\"", "\"\"")}\"");
                string filename = $"subs/{label}/atelier-imported.txt";
                WriteFile(history, filename, Encoding.UTF8.GetBytes(string.Join('\n', lines) + "\n"));
                versions.Add(label);
            }
        }
        if (versions.Count == 0)
            throw new InvalidDataException(warnings.Count > 0 ? string.Join(Environment.NewLine, warnings)
                : "No game snapshots or SoundKit subtitle lists were found in the selection.");
        return new { ok = true, versions = versions.Distinct(Paths).ToList(), warnings };

        static bool IsSnapshot(string path) => path.EndsWith(".xzh", StringComparison.OrdinalIgnoreCase);
    }
}
