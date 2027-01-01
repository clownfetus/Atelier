# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve an animated nameplate's actual texture pages on explicit request."""
from atelier import index
from atelier.handlers import asset_labels
from atelier.handlers.gallery_scene import _cached, _cache_root, _installed_documents, _properties


def atlas_textures(document, indexed):
    """Follow the atlasPages Texture2D imports, never infer from the plate ID."""
    imports = document.get('Imports') or []
    pages = {}

    def reference(value):
        if isinstance(value, int) and -len(imports) <= value < 0:
            entry = imports[-value - 1]
            if isinstance(entry, dict):
                return entry
        return {}

    for export in document.get('Exports') or []:
        for page in _properties(export.get('Data')).get('atlasPages') or []:
            if not isinstance(page, dict):
                return []
            texture = reference(page.get('Value'))
            package = reference(texture.get('OuterIndex'))
            package_name = package.get('ObjectName', '')
            texture_name = texture.get('ObjectName', '')
            if (texture.get('ClassName') != 'Texture2D' or package.get('ClassName') != 'Package'
                    or not isinstance(package_name, str)
                    or not package_name.startswith('/Game/Marvel/UI/SpineAnimation/')
                    or texture_name != package_name.rsplit('/', 1)[-1]):
                return []
            path = asset_labels.indexed_main_package(package_name, indexed)
            if not path:
                return []
            pages[path.casefold()] = path
    return list(pages.values())


def animated_nameplate_textures(fallback):
    """Only resolve a Spine atlas linked from a verified Dynamic fallback."""
    from atelier.config import validate_game_rel

    validate_game_rel(fallback)
    label = asset_labels.get_labels().get(asset_labels.asset_key(fallback)) or {}
    atlas = label.get('nameplate_atlas')
    if label.get('nameplate_role') != 'static_fallback' or not atlas:
        return []
    indexed = index.index_lookup()
    if asset_labels.indexed_main_package(atlas, indexed) != atlas:
        return []

    def read():
        docs = _installed_documents((), (atlas,))
        if atlas not in docs:
            raise RuntimeError('The installed animated atlas could not be read.')
        return atlas_textures(docs[atlas], indexed)

    return _cached(_cache_root(), 'animated-nameplate-v1:' + atlas.casefold(), read)
