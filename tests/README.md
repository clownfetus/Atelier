# Regression tests

Run the isolated backend/script set from the repository root:

    python tests/run_checks.py --list-suites
    python tests/run_checks.py --suite test_folder_repair.py

Suite names remain the filenames, even when a file lives in a subdirectory. Filenames
must be unique across this tree for targeted commands, logs and CI receipts. The
default set is recursive, sorted by filename, and excludes browser helpers that
do not begin with `test_`. Browser and native smoke commands remain separate;
see [Development](../docs/DEVELOPMENT.md).

- [Folder repair](folder_repair/): repair publication, material rebuild and Activity feedback.
- [Fixtures](fixtures/): synthetic fixtures and installer verification manifests.
- [Accessibility](a11y/): browser accessibility tooling and fixtures.
- Most existing suites remain at this level to keep command, fixture and import
  paths stable. Move a family only when its callers and fixture paths are checked.
