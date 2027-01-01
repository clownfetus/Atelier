// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
using System.Buffers;
using System.Diagnostics;
using System.Text.Json;
using static System.Buffers.Binary.BinaryPrimitives;
using CUE4Parse.UE4.Assets.Exports.Animation;
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;
using CUE4Parse.UE4.Readers;
using CUE4Parse.UE4.Versions;

namespace Atelier.Native;

/// <summary>Independent CUE4Parse reading of a morph-target buffer Atelier wrote (verification only).</summary>
static class MorphCheckCommand
{
    const int MaxInput = 64 * 1024 * 1024, MaxOutput = 256 * 1024 * 1024;
    const int MaxTargets = 4096, MaxBatches = 65536, HeaderSize = 40;
    const int MaxTargetVertices = 1_000_000, MaxVertices = 2_000_000;

    public static int Run(string[] args)
    {
        if (args.Length != 2)
        {
            Console.Error.WriteLine("usage: AtelierNative morph-check <buffer.bin> <out.json>");
            return 2;
        }
        try
        {
            Check(args[0], args[1]);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine($"Morph check failed: {error.Message}");
            return 1;
        }
    }

    // CUE4Parse allocates both the tables and every batch's deltas in its constructor.
    // Bound the packed layout before passing the same immutable bytes to the reader.
    static void Validate(byte[] data)
    {
        int cursor = 0;
        ReadOnlySpan<byte> Table(int width, int limit)
        {
            if (data.Length - cursor < 4)
                throw new InvalidDataException("Missing morph table.");
            int count = ReadInt32LittleEndian(data.AsSpan(cursor));
            cursor += 4;
            if (count < 0 || count > limit || count > (data.Length - cursor) / width)
                throw new InvalidDataException("Invalid morph table length.");
            var table = data.AsSpan(cursor, count * width);
            cursor += table.Length;
            return table;
        }

        var packed = Table(4, MaxInput / 4);
        int targets = Table(16, MaxTargets).Length / 16;
        int maxima = Table(16, MaxTargets).Length / 16;
        var starts = Table(4, MaxTargets);
        var counts = Table(4, MaxTargets);
        if (targets != maxima || starts.Length != targets * 4 || counts.Length != starts.Length ||
            data.Length - cursor != 12)
            throw new InvalidDataException("Inconsistent morph tables.");

        int batches = ReadInt32LittleEndian(data.AsSpan(cursor));
        if (batches < 0 || batches > MaxBatches || batches > packed.Length / HeaderSize)
            throw new InvalidDataException("Invalid batch count.");
        int[] vertices = new int[batches + 1];
        for (int i = 0; i < batches; i++)
        {
            var header = packed[(i * HeaderSize)..];
            int offset = ReadInt32LittleEndian(header);
            uint bits = ReadUInt32LittleEndian(header[4..]);
            int elements = (int)(bits >> 21);
            vertices[i + 1] = vertices[i] + elements;
            if (elements > 64 || vertices[i + 1] > MaxVertices)
                throw new InvalidDataException("Too many packed morph vertices.");
            static int Widths(uint v) => (int)((v & 31) + (v >> 5 & 31) + (v >> 10 & 31));
            int stride = (int)(bits & 31) + Widths(bits >> 5);
            if ((bits & (1 << 20)) != 0)
                stride += Widths(ReadUInt32LittleEndian(header[24..]));
            int bytes = (elements * stride + 31) / 32 * 4;
            if (offset < batches * HeaderSize || offset > packed.Length - bytes)
                throw new InvalidDataException("Invalid morph batch payload.");
        }

        // Repeated ranges also cost work and JSON space, even if they share packed data.
        int remainingBatches = MaxBatches, remainingVertices = MaxVertices;
        for (int i = 0; i < targets; i++)
        {
            int start = ReadInt32LittleEndian(starts[(i * 4)..]);
            int count = ReadInt32LittleEndian(counts[(i * 4)..]);
            if (start < 0 || start > batches || count < 0 || count > batches - start || count > remainingBatches)
                throw new InvalidDataException("Invalid morph batch range.");
            int size = vertices[start + count] - vertices[start];
            if (size > MaxTargetVertices || size > remainingVertices)
                throw new InvalidDataException("Too many decoded morph vertices.");
            remainingBatches -= count;
            remainingVertices -= size;
        }
    }

    static void Check(string input, string output)
    {
        var timer = Stopwatch.StartNew();
        byte[] data;
        using (var file = File.OpenRead(input))
        {
            long length = file.Length;
            if (length is < 32 or > MaxInput)
                throw new InvalidDataException("Morph input must be between 32 bytes and 64 MiB.");
            data = new byte[length];
            file.ReadExactly(data);
        }
        Validate(data);
        using var reader = new FByteArchive("Morph buffer", data, new VersionContainer(EGame.GAME_MarvelRivals));
        var buffer = new FMorphTargetVertexInfoBuffers(reader);
        var temp = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(output))!, Path.GetRandomFileName());
        var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        try
        {
            using (stream)
                WriteReport(stream, buffer, reader.Position, timer);
            File.Move(temp, output, overwrite: true);
        }
        finally
        {
            File.Delete(temp);
        }
        Console.WriteLine($"CUE4PARSE_MORPH_OK targets={buffer.BatchesPerMorph.Length} batches={buffer.NumTotalBatches}");
    }

    static void WriteReport(Stream stream, FMorphTargetVertexInfoBuffers buffer, long consumed, Stopwatch timer)
    {
        var chunk = new ArrayBufferWriter<byte>();
        using var json = new Utf8JsonWriter(chunk);
        void Flush(bool force = false)
        {
            if (!force && chunk.WrittenCount + json.BytesPending < 64 * 1024) return;
            if (timer.Elapsed > TimeSpan.FromSeconds(60))
                throw new TimeoutException("Morph check exceeded 60 seconds.");
            json.Flush();
            if (stream.Position + chunk.WrittenCount > MaxOutput)
                throw new InvalidDataException("Morph report exceeds 256 MiB.");
            stream.Write(chunk.WrittenSpan);
            chunk.Clear();
        }

        json.WriteStartObject();
        json.WriteStartArray("targets");
        for (int index = 0; index < buffer.BatchesPerMorph.Length; index++)
        {
            var target = new FMorphTargetLODModel(buffer, index, []);
            json.WriteStartObject();
            json.WriteStartArray("indices");
            foreach (var v in target.Vertices)
            {
                json.WriteNumberValue(v.SourceIdx);
                Flush();
            }
            json.WriteEndArray();
            json.WriteStartArray("deltas");
            foreach (var v in target.Vertices)
            {
                json.WriteStartArray();
                json.WriteNumberValue(v.PositionDelta.X);
                json.WriteNumberValue(v.PositionDelta.Y);
                json.WriteNumberValue(v.PositionDelta.Z);
                json.WriteNumberValue(v.TangentZDelta.X);
                json.WriteNumberValue(v.TangentZDelta.Y);
                json.WriteNumberValue(v.TangentZDelta.Z);
                json.WriteEndArray();
                Flush();
            }
            json.WriteEndArray();
            json.WriteEndObject();
            Flush();
        }
        json.WriteEndArray();
        json.WriteNumber("position_precision", buffer.PositionPrecision);
        json.WriteNumber("tangent_precision", buffer.TangentZPrecision);
        json.WriteNumber("consumed", consumed);
        json.WriteEndObject();
        Flush(force: true);
    }
}
