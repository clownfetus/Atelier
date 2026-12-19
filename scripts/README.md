# Script entry points

Keep existing command paths stable: workflows, development guides and tests invoke
individual files directly.

| Area | Start here |
| --- | --- |
| Source setup and local runs | [bootstrap_windows.ps1](bootstrap_windows.ps1), [Start-AtelierDev.ps1](Start-AtelierDev.ps1), [Linux guide](../docs/LINUX.md) |
| Verification | [release_checks.py](release_checks.py) (backend suites), [release_browser_checks.py](release_browser_checks.py), [test runner guide](../tests/README.md) |
| Build and packaging | [build.py](build.py), [toolchain.py](toolchain.py), [Packaging guide](../docs/PACKAGING.md) |
| Release automation and receipts | [release_automation.py](release_automation.py), [release_inputs.py](release_inputs.py), [release_manifest.py](release_manifest.py) |
| Benchmarks and review | [benchmark_library_runtime.py](benchmark_library_runtime.py), [benchmark_mesh_fit.py](benchmark_mesh_fit.py), [audit_gallery_roster.py](audit_gallery_roster.py) |
| Brand and evidence | [brand_mark.py](brand_mark.py), [installer_art.py](installer_art.py), [capture_release_screenshots.py](capture_release_screenshots.py) |

Generated reports and installers are not script source. Keep them in the intended
output directories or attach them as review artifacts.
