# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run managed archive-index fixtures and optionally audit both native image tools."""
from __future__ import annotations

import argparse
import subprocess

from toolchain import HOST, RID, ROOT, checkout, dotnet_env, load_lock


def audit_dependencies(upstream):
    """Check both patched Release graphs, including transitive and runtime dependencies."""
    source = checkout(load_lock()["sources"]["uassettool"], "uassettool")
    builds = [
        (ROOT / "native/AtelierNative/AtelierNative.csproj", [f"-p:Cue4ParseSource={upstream}"]),
        (source / "src/UAssetTool/UAssetTool.csproj", []),
    ]
    # Fail on all levels of vulnerability, missing audit data and unavailable feeds.
    audit = ["-p:NuGetAudit=true", "-p:NuGetAuditMode=all", "-p:NuGetAuditLevel=low",
             "-warnaserror:NU1900;NU1901;NU1902;NU1903;NU1904;NU1905"]
    env = {**dotnet_env(), "CUE4PARSE_SKIP_NATIVE": "true"}
    for project, props in builds:
        print(f"Auditing and building {project.stem} ({RID[HOST]}, Release)", flush=True)
        subprocess.run(["dotnet", "build", str(project), "-c", "Release", "--force",
                        "-r", RID[HOST], "--self-contained", "true", "-p:PublishSingleFile=true",
                        *props, *audit], check=True, env=env, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", action="store_true", help="Audit and build both ImageSharp consumers")
    args = parser.parse_args()
    source = load_lock()["sources"]["cue4parse"]
    # Managed-only fixtures need no C++ submodules. Use a separate cache name
    # so a later packaged native build cannot reuse this incomplete checkout.
    managed_source = {**source, "submodules": [], "submodule_pins": {}}
    upstream = checkout(managed_source, "cue4parse-managed-index")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=upstream, text=True).strip()
    if revision != source["commit"]:
        raise RuntimeError(f"CUE4Parse checkout is {revision}, expected {source['commit']}")
    if args.audit:
        audit_dependencies(upstream)
    print(f"Atelier native index fixtures against CUE4Parse {revision}", flush=True)
    # These upstream fixture containers are unencrypted and use no ACL. The
    # real Windows/Linux packaged native builds remain separate release gates.
    env = {**dotnet_env(), "CUE4PARSE_SKIP_NATIVE": "true"}
    subprocess.run([
        "dotnet", "run", "--project", str(ROOT / "native/AtelierNative.IndexChecks/AtelierNative.IndexChecks.csproj"),
        "-c", "Release", f"-p:Cue4ParseSource={upstream}", "--",
        str(upstream / "CUE4Parse.Tests/Fixtures/UE5_8"),
    ], check=True, env=env, cwd=ROOT)


if __name__ == "__main__":
    main()
