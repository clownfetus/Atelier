# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run managed Atelier native archive-index fixtures against the exact source lock."""
from __future__ import annotations

import os
import subprocess

from toolchain import ROOT, checkout, load_lock


def main():
    source = load_lock()["sources"]["cue4parse"]
    # Managed-only fixtures need no C++ submodules. Use a separate cache name
    # so a later packaged native build cannot reuse this incomplete checkout.
    managed_source = {**source, "submodules": [], "submodule_pins": {}}
    upstream = checkout(managed_source, "cue4parse-managed-index")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=upstream, text=True).strip()
    if revision != source["commit"]:
        raise RuntimeError(f"CUE4Parse checkout is {revision}, expected {source['commit']}")
    print(f"Atelier native index fixtures against CUE4Parse {revision}", flush=True)
    # These upstream fixture containers are unencrypted and use no ACL. The
    # real Windows/Linux packaged native builds remain separate release gates.
    env = {**os.environ, "CUE4PARSE_SKIP_NATIVE": "true", "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}
    subprocess.run([
        "dotnet", "run", "--project", str(ROOT / "native/AtelierNative.IndexChecks/AtelierNative.IndexChecks.csproj"),
        "-c", "Release", f"-p:Cue4ParseSource={upstream}", "--",
        str(upstream / "CUE4Parse.Tests/Fixtures/UE5_8"),
    ], check=True, env=env)


if __name__ == "__main__":
    main()
