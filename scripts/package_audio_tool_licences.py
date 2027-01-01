# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Reproduce the licences from the .NET runtime and NuGet packages in the audio companion."""
import json
from pathlib import Path
from xml.etree import ElementTree


LICENSES = Path(__file__).resolve().parents[1] / "toolchain" / "licenses" / "AtelierAudioTools"

# Older NuGet packages only publish a link to their MIT text in the manifest.
# These notices come from the license files in the linked upstream repositories.
LEGACY_MIT = {
    "K4os.Compression.LZ4": "Copyright (c) 2017 Milosz Krajewski",
    "K4os.Compression.LZ4.Streams": "Copyright (c) 2017 Milosz Krajewski",
    "K4os.Hash.xxHash": "Copyright (c) 2017 Milosz Krajewski",
    "VGAudio": "Copyright (c) 2016 Alex Barney",
}
COPYRIGHT = {
    "Fmod5Sharp": "Copyright (c) 2021 Sam Byass",
    "OggVorbisEncoder": "Copyright (c) 2016 Steve Lillis",
}


def write_dotnet_notices(assets_file: Path, rid: str, output: Path, *, tool="AtelierAudioTools") -> None:
    assets = json.loads(assets_file.read_bytes())
    framework = next(name for name in assets["project"]["frameworks"]
                     if f"{name}/{rid}" in assets["targets"])
    package_roots = [Path(path) for path in assets["packageFolders"]]

    def package_path(relative: str) -> Path:
        for root in package_roots:
            path = root / relative.lower()
            if path.is_dir():
                return path
        raise FileNotFoundError(f"The {tool} restore did not include {relative}.")

    def read(path: Path) -> str:
        return path.read_text(encoding="utf-8-sig").strip()

    packages = []
    texts = {}
    standard = set()
    runtime_name = f"Microsoft.NETCore.App.Runtime.{rid}"
    runtime = next(dep for dep in assets["project"]["frameworks"][framework]["downloadDependencies"]
                   if dep["name"].casefold() == runtime_name.casefold())
    runtime_version = runtime["version"].strip("[]").split(",", 1)[0]
    runtime_path = package_path(f"{runtime_name}/{runtime_version}")
    packages.append(f"{runtime_name} {runtime_version} — MIT")
    for name in ("LICENSE.TXT", "THIRD-PARTY-NOTICES.TXT"):
        texts.setdefault(read(runtime_path / name), []).append(f"{runtime_name}/{name}")

    for key, target in sorted(assets["targets"][f"{framework}/{rid}"].items()):
        if target["type"] != "package" or not any(
            not asset.endswith("/_._") for kind in ("runtime", "runtimeTargets", "native")
            for asset in target.get(kind, {})
        ):
            continue
        library = assets["libraries"][key]
        folder = package_path(library["path"])
        package, _, version = key.partition("/")
        metadata = ElementTree.parse(folder / f"{package.lower()}.nuspec").getroot().find("{*}metadata")
        copyright_notice = COPYRIGHT.get(package) or LEGACY_MIT.get(package) or metadata.findtext("{*}copyright")
        copyright_notice = copyright_notice or metadata.findtext("{*}authors") or ""
        license_name = metadata.findtext("{*}license") or ("MIT" if package in LEGACY_MIT else "")
        if license_name in {"MIT", "Apache-2.0", "BSD-2-Clause"}:
            standard.add(license_name)
        license_url = metadata.findtext("{*}licenseUrl")
        repo = metadata.find("{*}repository")
        origin = [repo.get("url"), repo.get("commit")] if repo is not None else [license_url]
        packages.append(f"{package} {version} — {license_name or 'see accompanying notice'}\n"
                        f"  {copyright_notice}\n"
                        f"  {' @ '.join(part for part in origin if part)}")
        for name in library["files"]:
            filename = Path(name).name.casefold()
            if filename.startswith(("license", "notice", "copying", "copyright", "third-party-notice", "thirdpartynotice")):
                path = folder / name
                if path.suffix.casefold() in {"", ".txt", ".md"}:
                    texts.setdefault(read(path), []).append(f"{key}/{name}")
    terms = [f"{name}\n\n{read(LICENSES / (name + '.txt'))}" for name in sorted(standard)]
    terms.extend(f"{', '.join(names)}\n\n{text}" for text, names in texts.items())
    output.write_text("\n\n".join([f"{tool} .NET runtime and package notices", *packages, *terms]) + "\n",
                      encoding="utf-8", newline="\n")
