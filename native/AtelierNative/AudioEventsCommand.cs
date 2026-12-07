using System.Text.Json;
using CUE4Parse.UE4.Wwise;
using CUE4Parse.UE4.Wwise.Enums;
using CUE4Parse.UE4.Wwise.Objects.HIRC;
using CUE4Parse.UE4.Wwise.Objects.HIRC.Containers;

namespace Atelier.Native;

// Wwise events point to actions, which play sounds or containers. Let CUE4Parse
// read the versioned objects and return only the relationship Atelier needs.
static class AudioEventsCommand
{
    public static int Run(string[] args)
    {
        if (args.Length != 2 || !uint.TryParse(args[0], out var version))
        {
            Console.Error.WriteLine("Usage: AtelierNative bank-events <version> <hierarchy.bin>");
            return 2;
        }
        try
        {
            using var archive = new FWwiseArchive("HIRC", File.ReadAllBytes(args[1])) { Version = version };
            var nodes = ReadNodes(archive);
            var events = new Dictionary<uint, List<uint>>();
            foreach (var soundEvent in nodes.Values.OfType<HierarchyEvent>())
            {
                foreach (var mediaId in PlayedMedia(soundEvent.Id, nodes))
                {
                    if (!events.TryGetValue(mediaId, out var ids))
                        events[mediaId] = ids = [];
                    ids.Add(soundEvent.Id);
                }
            }
            Console.WriteLine(JsonSerializer.Serialize(events));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine($"Could not read Wwise bank events. {error.Message}");
            return 1;
        }
    }

    private static Dictionary<uint, AbstractHierarchy> ReadNodes(FWwiseArchive archive)
    {
        var count = archive.Read<uint>();
        var nodes = new Dictionary<uint, AbstractHierarchy>();
        for (uint i = 0; i < count; i++)
        {
            var start = archive.Position;
            if (start + 9 > archive.Length)
                throw new InvalidDataException("Truncated HIRC object.");
            archive.Position++;
            var length = archive.Read<uint>();
            if (length < 4 || start + 5 + length > archive.Length)
                throw new InvalidDataException("Invalid HIRC object size.");
            archive.Position = start;
            var node = new Hierarchy(archive).Data;
            nodes.TryAdd(node.Id, node);
        }
        return nodes;
    }

    private static HashSet<uint> PlayedMedia(uint eventId, Dictionary<uint, AbstractHierarchy> nodes)
    {
        var visited = new HashSet<uint>();
        var media = new HashSet<uint>();
        var pending = new Stack<uint>();
        pending.Push(eventId);
        while (pending.TryPop(out var id))
        {
            if (!visited.Add(id) || !nodes.TryGetValue(id, out var node))
                continue;
            switch (node)
            {
                case HierarchySoundSfxVoice sound:
                    media.Add(sound.Source.SourceId);
                    break;
                case HierarchyMusicTrack track:
                    foreach (var source in track.Sources)
                        media.Add(source.SourceId);
                    break;
                default:
                    foreach (var child in PlaybackChildren(node))
                        pending.Push(child);
                    break;
            }
        }
        media.Remove(0);
        return media;
    }

    private static uint[] PlaybackChildren(AbstractHierarchy node) => node switch
    {
        HierarchyEvent soundEvent => soundEvent.EventActionIds,
        HierarchyEventAction
        {
            IsBus: false,
            EventActionType: EAkActionType.Play or EAkActionType.PlayAndContinue or EAkActionType.PlayEvent
        } action => [action.ReferencedId],
        HierarchyRandomSequenceContainer random => random.ChildIds,
        HierarchyActorMixer mixer => mixer.ChildIds,
        HierarchySwitchContainer selection => selection.ChildIds,
        HierarchyLayerContainer layers => layers.ChildIds,
        BaseHierarchyMusic music => music.ChildIds,
        _ => [],
    };
}
