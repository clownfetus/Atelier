"""Measure the pinned native importer against a candidate on the same installed game.

Run with a private config and a fresh output directory. The benchmark alternates
fresh processes (not guaranteed cold OS caches), samples memory immediately after
mount, and optionally compares exact material/voice results. No game files are
written and no AES key or decoded material/voice values are included in the report.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess

from native_cue_compatibility import argv_for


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


def measure(argv, config, scratch, materials, voice):
    scratch.mkdir(parents=True)
    requests = [
        {"action": "initialize", "paks": config["paks"], "aes": config["aes_key"],
         "usmap": config["usmap"], "cache_root": str(scratch / "cache")},
        {"action": "stats"},
        *({"action": "material", "asset": name} for name in materials),
    ]
    if voice is not None:
        requests.append({"action": "voice_lines", **voice})
    payload = "".join(json.dumps({"id": str(i), **request}) + "\n" for i, request in enumerate(requests))
    run = subprocess.run([*argv, "serve"], input=payload, capture_output=True,
                         text=True, encoding="utf-8", cwd=scratch, timeout=240)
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
        lines = results[-1]["data"]["lines"]
        assert lines, "Use a verified non-empty voice event set"
        comparison["voice"] = {"lines": len(lines), "sha256": digest(lines)}
    return {"files": init["files"], "init_ms": results[0]["elapsed_ms"],
            "private_bytes": stats["private_bytes"], "managed_bytes": stats["managed_bytes"],
            "results": comparison}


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
            result = measure(argv_for(binary, args.dotnet), config, out / f"{sample}-{label}", args.material, voice)
            results[label].append(result)
            print(f"{label} {sample + 1}: {result['init_ms']} ms, {result['private_bytes'] / 2**20:.1f} MiB private, {result['files']} visible files", flush=True)
    assert before == game_snapshot(config), "Installed game changed during measurement; repeat the benchmark"
    for samples in results.values():
        assert len({r["files"] for r in samples}) == 1
        assert all(r["results"] == samples[0]["results"] for r in samples)
    assert results["reference"][0]["results"] == results["candidate"][0]["results"], "Material or voice data differs"
    summary = {label: {key: statistics.median(r[key] for r in samples)
                       for key in ("init_ms", "private_bytes", "managed_bytes", "files")}
               for label, samples in results.items()}
    (out / "benchmark.json").write_text(json.dumps({"snapshot": before, "samples": results,
        "medians": summary, "note": "Fresh process, alternating order; OS cache not cleared."}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
