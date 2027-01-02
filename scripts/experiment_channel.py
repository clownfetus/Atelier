# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Write the `channel` file that makes a build an experimental Atelier.

Used by .github/workflows/experiment.yml; standard library only. Reads the branch name
(BRANCH, e.g. experiment/123-brush-size) and run number (RUN_NUMBER) from the environment and,
when the branch has one, `experiment.json` at the repository root:

    {"idea": "Bigger brush sizes", "features": ["report-screenshots-annotate"]}

`idea` is the title shown in the launch toast; without it the branch name is used. `features`
names feature switches (atelier/features.py) that start on in this build. Prints
`suffix=...` and `tag=...` lines for $GITHUB_OUTPUT.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier import channel  # noqa: E402


def build(branch, run, settings=None, now=None):
    suffix = channel.branch_suffix(branch)
    if not branch.startswith("experiment/") or not suffix:
        raise ValueError(f"Not an experiment branch: {branch!r}")
    if not isinstance(run, int) or run < 1:
        raise ValueError("The run number must be a positive whole number.")
    settings = settings if isinstance(settings, dict) else {}
    idea = settings.get("idea") if isinstance(settings.get("idea"), str) else ""
    idea = " ".join(idea.split())[:120] or suffix.split("-", 1)[-1].replace("-", " ")
    features = [name for name in settings.get("features", []) if isinstance(name, str)][:50]
    now = now or datetime.datetime.now(datetime.timezone.utc)
    tag = f"{channel.TAG_PREFIX}{suffix}-{run}"
    return {
        "channel": channel.EXPERIMENTAL,
        "idea": idea,
        "branch": branch,
        "run": run,
        "tag": tag,
        "built": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "features": features,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=ROOT / "channel")
    args = parser.parse_args()
    settings = {}
    config = ROOT / "experiment.json"
    if config.is_file():
        settings = json.loads(config.read_text(encoding="utf-8"))
    data = build(os.environ.get("BRANCH", ""), int(os.environ.get("RUN_NUMBER", "0") or 0), settings)
    # The AppImage's AppRun greps for '"channel": "experimental"': keep json.dumps's separators.
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"suffix={channel.branch_suffix(data['branch'])}")
    print(f"tag={data['tag']}")


if __name__ == "__main__":
    main()
