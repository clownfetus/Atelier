# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Round-trip the combined pack and each standalone skill at the checked SHA."""
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
EXPORTER = ROOT / "scripts/export_skill_pack.py"
PILLARS = ("atelier-design-system", "atelier-mod-workflows", "atelier-release-verification")


def run(*args, check=True):
    return subprocess.run([sys.executable, str(EXPORTER), *map(str, args)], cwd=ROOT, check=check)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for pillar in (None, *PILLARS):
            path = directory / f"{pillar or 'combined'}.zip"
            other = directory / "repeat.zip"
            args = ["--pillar", pillar] if pillar else []
            run("--out", path, *args)
            run("--out", other, *args)
            assert path.read_bytes() == other.read_bytes(), f"Not deterministic: {pillar}"
            run("--verify", path, "--check-source")
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                entry = "SKILL.md" if pillar else f"{PILLARS[0]}/SKILL.md"
                assert entry in names
                if pillar:
                    assert not any(name.startswith(("docs/", "scripts/")) for name in names)
                with zipfile.ZipFile(other, "w") as tampered:
                    for name in names:
                        data = archive.read(name)
                        tampered.writestr(name, data + b"\nchanged" if name == entry else data)
            assert run("--verify", other, check=False).returncode != 0, "Digest check accepted a modified skill"
    print("PASS combined pack and three standalone exports, determinism and tamper rejection")


if __name__ == "__main__":
    main()
