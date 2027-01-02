# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""The files of a project that leave it in an export or a backup.

Shared by the project ZIP export (`_build_project_zip_reserved` in atelier/web/routes.py) and
project backups (atelier/backups.py), so both leave out the same things: recovery data and
staged writes (storage.project_copy_exclusions), the project trash, saved looks (view
references), artwork layers that are not active and private images kept only for Undo.
"""
import os

from atelier.storage import project_copy_exclusions


def walk(root):
    """Yield (relative_folder, file_names) for each folder that leaves the project.

    `relative_folder` is "." for the project itself. A folder with no files is yielded with an
    empty list so callers can keep it; folders that hold nothing shareable are not yielded."""
    # Imported here: these read project metadata and images, which a plain stdlib caller
    # (backups' unit tests) may replace with its own lister.
    from atelier import artwork, project_trash, view_references
    from atelier import project_meta as _project_meta
    from atelier.handlers import custom_texture as _custom_tex

    # Windows can return different casing for the same local folders.
    # Compare the reserved directories, preserving the actual archive paths.
    metadata = os.path.normcase(os.path.join(root, ".atelier"))
    artwork_store = os.path.join(metadata, "artwork")
    image_store = os.path.normcase(_custom_tex.store_dir(root))
    for folder, subdirs, files in os.walk(root):
        directory = os.path.normcase(folder)
        excluded = project_copy_exclusions(root, folder, subdirs + files)
        subdirs[:] = [part for part in subdirs if part not in excluded
                      and os.path.normcase(part) != project_trash.DIRECTORY]
        if directory == metadata:
            subdirs[:] = [part for part in subdirs if os.path.normcase(part) != view_references.FOLDER]
        elif directory == artwork_store:
            files = []  # Only an active layer folder can own shareable artwork.
        elif os.path.dirname(directory) == artwork_store:
            subdirs.clear()
            files = artwork.archive_files(root, folder)
            if not files:
                continue  # No active layer, including no folder identifying its target.
        elif directory == image_store:
            # The private store also holds images kept solely for local Undo.
            subdirs.clear()
            live = _custom_tex.stored_images(_project_meta.get_asset_opts(root).values())
            files = [name for name in files if name in live]
        files = [part for part in files if part not in excluded]
        yield os.path.relpath(folder, root), files
