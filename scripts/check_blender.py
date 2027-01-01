# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run Atelier's native Blender checks without game assets or a user profile."""
import argparse
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', type=Path, required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    blender = args.blender.resolve()
    if not blender.is_file():
        parser.error(f'Blender executable not found at {blender}')
    report = args.report_dir.resolve()
    report.mkdir(parents=True, exist_ok=True)
    checks = {
        'native_blender_portable_scene.py': (),
        'native_blender_scene_presentation.py': (),
        'native_blender_shader_families.py': (ROOT,),
        'native_blender_authored_materials.py': (),
        'native_blender_animation.py': (),
        'native_blender_ik.py': (),
        'native_blender_performance.py': (),
        'native_blender_bridge.py': (ROOT, report / 'live-bridge.json'),
    }
    base = [str(blender), '--background', '--factory-startup', '--disable-autoexec',
            '--python-exit-code', '1', '--python']
    for script, arguments in checks.items():
        print(f'Running {script}', flush=True)
        command = [*base, str(ROOT / 'tests' / script)]
        if arguments:
            command.extend(('--', *map(str, arguments)))
        subprocess.run(command, cwd=ROOT, check=True, timeout=240)


if __name__ == '__main__':
    main()
