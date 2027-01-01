# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Measure the pinned native importer against a candidate on the same installed game.

Run with a private config and a fresh output directory. The benchmark alternates
fresh processes (not guaranteed cold OS caches), samples memory immediately after
mount, and optionally compares exact material/voice results. No game files are
written and no AES key or decoded material/voice values are included in the report.

Use --previews for a burst of the compatibility meshes under the desktop worker's
heap limit. This mode requires byte-identical GLBs and matching slot metadata.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

from native_cue_compatibility import ROOT, argv_for, preview_assets


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def game_snapshot(config):
    paks = Path(config["paks"])
    mounted = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in paks.iterdir()
               if p.is_file() and p.suffix.casefold() in (".pak", ".ucas", ".utoc")]
    with Path(config["usmap"]).open("rb") as stream:
        mapping_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"archive_metadata_sha256": digest(sorted(mounted)), "archive_files": len(mounted),
            "mapping_sha256": mapping_hash}


def measure(argv, config, scratch, materials, voice, previews=False):
    scratch.mkdir(parents=True)
    requests = [
        {"action": "initialize", "paks": config["paks"], "aes": config["aes_key"],
         "usmap": config["usmap"], "cache_root": str(scratch / "cache")},
        {"action": "stats"},
        *({"action": "material", "asset": name} for name in materials),
    ]
    if voice is not None:
        requests.append({"action": "voice_lines", **voice})
    preview_start = len(requests)
    if previews:
        for asset in preview_assets():
            requests.extend([{"action": "mesh", "asset": ROOT + asset}, {"action": "stats"}])
    payload = "".join(json.dumps({"id": str(i), **request}) + "\n" for i, request in enumerate(requests))
    # Match atelier.import_server._Worker's initial limit. Time the whole process
    # as well as each response so work between requests remains visible.
    env = dict(os.environ, DOTNET_GCHeapHardLimit="60000000") if previews else None
    start = time.perf_counter()
    run = subprocess.run([*argv, "serve"], input=payload, capture_output=True,
                         text=True, encoding="utf-8", cwd=scratch, timeout=240, env=env)
    process_ms = round((time.perf_counter() - start) * 1000)
    try:
        results = [json.loads(line) for line in run.stdout.splitlines()]
        assert run.returncode == 0 and len(results) == len(requests)
        for i, response in enumerate(results):
            assert response.get("id") == str(i) and response.get("ok")
    except (AssertionError, ValueError):
        # Never write full input, parsed responses or raw diagnostics into a
        # shareable report (the private config contains the decryption key).
        raise RuntimeError("Native import request failed; inspect locally") from None
    init, stats = (r["data"] for r in results[:2])
    assert init["pid"] == stats["pid"] and stats["initializations"] == 1
    assert init["files"] == stats["files"] and init["files"] > 0
    comparison = {name: digest(result["data"]) for name, result in zip(materials, results[2:])}
    if voice is not None:
        lines = results[preview_start - 1]["data"]["lines"]
        assert lines, "Use a verified non-empty voice event set"
        comparison["voice"] = {"lines": len(lines), "sha256": digest(lines)}
    sample = {"files": init["files"], "init_ms": results[0]["elapsed_ms"],
              "private_bytes": stats["private_bytes"], "managed_bytes": stats["managed_bytes"],
              "results": comparison}
    if previews:
        timings, memory = {}, []
        for i in range(preview_start, len(requests), 2):
            asset = requests[i]["asset"]
            data, usage = results[i]["data"], results[i + 1]["data"]
            assert usage["pid"] == init["pid"] and usage["initializations"] == 1
            model = scratch / "cache" / "gltf" / (asset + ".glb")
            assert Path(data["path"]) == model and model.stat().st_size > 0
            with model.open("rb") as stream:
                comparison[asset] = {"glb": hashlib.file_digest(stream, "sha256").hexdigest(),
                                     "metadata": digest(data["metadata"])}
            timings[asset] = results[i]["elapsed_ms"]
            memory.append(usage["private_bytes"])
        sample.update(preview_ms=timings, preview_median_ms=statistics.median(timings.values()),
                      max_post_preview_private_bytes=max(memory), process_ms=process_ms)
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--material", action="append", default=[])
    parser.add_argument("--voice-request", type=Path, help="JSON: exact hero, costume, locale and events")
    parser.add_argument("--previews", action="store_true", help="Compare preview times, memory, GLBs and metadata")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    out = args.out.resolve()
    if out.exists() or out.is_relative_to(Path(config["paks"]).resolve()) or args.repeats < 1:
        raise ValueError("Use a fresh scratch output outside game Paks and at least one sample")
    voice = json.loads(args.voice_request.read_text(encoding="utf-8-sig")) if args.voice_request else None
    if voice is not None and set(voice) != {"hero", "costume", "locale", "events"}:
        raise ValueError("Voice request must specify exactly hero, costume, locale and events")
    before = game_snapshot(config)
    out.mkdir(parents=True)
    natives = [("reference", args.reference), ("candidate", args.candidate)]
    results = {label: [] for label, _ in natives}
    for sample in range(args.repeats):
        for label, binary in natives if sample % 2 == 0 else reversed(natives):
            result = measure(argv_for(binary, args.dotnet), config, out / f"{sample}-{label}",
                             args.material, voice, args.previews)
            results[label].append(result)
            print(f"{label} {sample + 1}: {result['init_ms']} ms, {result['private_bytes'] / 2**20:.1f} MiB private, {result['files']} visible files", flush=True)
    assert before == game_snapshot(config), "Installed game changed during measurement; repeat the benchmark"
    for samples in results.values():
        assert len({r["files"] for r in samples}) == 1
        assert all(r["results"] == samples[0]["results"] for r in samples)
    assert results["reference"][0]["results"] == results["candidate"][0]["results"], "Native outputs differ"
    metrics = ["init_ms", "private_bytes", "managed_bytes", "files"]
    if args.previews:
        metrics.extend(["preview_median_ms", "max_post_preview_private_bytes", "process_ms"])
    summary = {label: {key: statistics.median(r[key] for r in samples) for key in metrics}
               for label, samples in results.items()}
    (out / "benchmark.json").write_text(json.dumps({"snapshot": before, "samples": results,
        "medians": summary, "note": "Fresh process, alternating order; OS cache not cleared."}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
