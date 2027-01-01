# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Shared-asset reference inspection and 1-click Safe Fork routes."""
import json
from pathlib import Path
import re
import tempfile
from bottle import request, response

from atelier import asset_refs


def register(app):
    @app.post('/api/assembly/costume_effects')
    def api_costume_effects():
        """Read-only, explicitly requested actor/sequence inspection in the opening project."""
        from atelier import config
        from atelier.handlers import assembly
        from atelier.web.routes import _submit_job
        body = request.json
        response.set_header('Cache-Control', 'no-store')
        if (not isinstance(body, dict) or body.keys() - {'skin_id', 'inspect', 'background'}
                or type(body.get('background', False)) is not bool
                or not isinstance(body.get('skin_id'), str) or not re.fullmatch('[0-9]{7}', body['skin_id'])):
            return {'ok': False, 'error': 'Choose one installed costume to check its effects.'}
        skin, path = body['skin_id'], body.get('inspect')
        if 'inspect' in body:
            try:
                if not isinstance(path, str) or not path or len(path) > 1024:
                    raise ValueError()
                config.validate_game_rel(path)
            except ValueError:
                return {'ok': False, 'error': 'Choose an actor effect from this costume.'}
        return _submit_job('bulk-preview', 'Check effect curves' if path else 'Check costume effects',
                           lambda job: assembly.costume_effects(skin, inspect=path))

    @app.post('/api/texture_impact')
    def api_texture_impact():
        from atelier import config, index
        from atelier.handlers import costume_textures
        from atelier.web.browse import stock_texture_has_library_card
        response.set_header('Cache-Control', 'no-store')
        body = request.json
        if not isinstance(body, dict) or body.keys() != {'game_rel'} or not isinstance(body['game_rel'], str):
            return {'ok': False, 'error': 'Select one installed texture.'}
        path = body['game_rel']
        try:
            config.validate_game_rel(path)
            row = index.index_lookup().get(path.lower() + '.uasset')
            if (not row or row[0] != path + '.uasset' or row[2] != 'Marvel/Content/Marvel/'
                    or not stock_texture_has_library_card(path)):
                return {'ok': False, 'error': 'Choose the exact installed texture in the main game files.'}
            return dict(ok=True, path=path, **costume_textures.impact([path], limit=32)[path])
        except (KeyError, ValueError, OSError, RuntimeError):
            return {'ok': False, 'error': 'Could not verify the texture users. Refresh the game index and retry.'}

    @app.post('/api/project/coverage')
    def api_form_coverage():
        from atelier.handlers.form_coverage import coverage
        from atelier.web.routes import _submit_job
        skin = (request.json or {}).get('skin_id')
        return _submit_job('bulk-preview', 'Check Gameplay and Lobby', lambda job: coverage(skin))

    @app.post('/api/private_texture/slots')
    def api_private_slots():
        from atelier import private_texture
        from atelier.web.routes import _submit_job
        data = request.json or {}
        path, skin = data.get('gameRel'), data.get('skin')
        return _submit_job('bulk-preview', 'Find costume texture slots', lambda job: private_texture.slots(path, skin))

    @app.post('/api/private_texture/review')
    def api_private_review():
        from atelier import private_texture
        from atelier.web.routes import _submit_job
        data = request.json or {}
        return _submit_job('bulk-preview', 'Check private texture', lambda job: private_texture.review(data))

    @app.post('/api/private_texture/create')
    def api_private_create():
        from atelier import private_texture
        from atelier.web.routes import _submit_job, _MAX_REPLACEMENT_BYTES
        if not request.content_type.startswith('multipart/'):
            data = request.json or {}
            return _submit_job('asset-add', 'Create private texture', lambda job: private_texture.create(data))
        # Stage only the incoming bytes. The shared project image is never an upload destination.
        data = json.loads(request.forms.getunicode('review') or '{}')
        upload = request.files.get('file')
        if not isinstance(data, dict) or data.get('replacement') is not True or not upload:
            raise ValueError('Review the replacement image before making a private copy.')
        if not 0 < upload.file.seek(0, 2) <= _MAX_REPLACEMENT_BYTES:
            raise ValueError('Choose a non-empty image up to 128 MB.')
        upload.file.seek(0)
        ext = Path(upload.filename).suffix.lower()
        if ext not in ('.png', '.jpg', '.jpeg', '.tga', '.bmp', '.webp', '.dds', '.tif', '.tiff'):
            raise ValueError('Choose a 2D image for the private texture.')
        directory = tempfile.TemporaryDirectory(prefix='atelier-private-upload-')
        try:
            # Pillow identifies TIFF by its header. Added assets expect an image extension.
            image = Path(directory.name) / ('image' + ('.png' if ext in ('.tif', '.tiff') else ext))
            upload.save(str(image))
            return _submit_job('asset-add', 'Create private texture', lambda job: private_texture.create(data, image=image),
                               directory.cleanup)
        except BaseException:
            directory.cleanup()
            raise

    @app.get('/api/colour_id_materials')
    def api_colour_id_materials():
        from atelier.handlers.costume_textures import colour_id_materials
        from atelier.web.browse import all_imported

        response.set_header("Cache-Control", "no-store")
        try:
            materials = (item['game_rel'] for item in all_imported() if item['file_type'] == 'material')
            return {'ok': True, 'materials': colour_id_materials(request.query.get('game_rel', ''), materials)}
        except ValueError as error:
            response.status = 400
            return {'ok': False, 'error': str(error)}
        except (OSError, RuntimeError):
            response.status = 503
            return {'ok': False, 'error': 'Could not read the materials for this Colour ID texture.'}

    @app.get('/api/moved_textures')
    def api_moved_textures():
        from atelier.handlers.costume_textures import moved_textures
        from atelier.handlers.asset_labels import get_labels
        from atelier.web.browse import _home_content

        response.set_header("Cache-Control", "no-store")
        try:
            visible, _ = _home_content(get_labels(wait=False))
            return {'ok': True, 'textures': moved_textures(request.query.get('folder', ''), visible)}
        except ValueError as error:
            response.status = 400
            return {'ok': False, 'error': str(error)}
        except (OSError, RuntimeError):
            response.status = 503
            return {'ok': False, 'error': 'Could not check the installed texture links.'}

    @app.get('/api/costume_textures')
    def api_costume_textures():
        from atelier.handlers import costume_textures

        response.set_header("Cache-Control", "no-store")
        try:
            return costume_textures.find(request.query.get('skin_id', ''), request.query.get('view', 'gameplay'))
        except ValueError as error:
            response.status = 400
            return {'ok': False, 'error': str(error)}
        except (OSError, RuntimeError):
            response.status = 503
            return {'ok': False, 'error': 'Could not read this costume’s installed materials. Check your game files and mapping in Settings.'}

    @app.get('/api/asset_refs')
    def api_asset_refs():
        response.content_type = 'application/json'
        game_rel = request.query.get('game_rel', '')
        deep = str(request.query.get('deep', '')).lower() in ('1', 'true', 'yes')
        try:
            return json.dumps(asset_refs.find_references(game_rel, deep=deep))
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/asset_refs/fork')
    def api_asset_refs_fork():
        response.content_type = 'application/json'
        body = request.json or {}
        try:
            return json.dumps(asset_refs.safe_fork(
                body.get('game_rel', ''),
                body.get('file_type') or None,
                folder=body.get('folder') or None,
                name=body.get('name') or None,
            ))
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    return {
        'api_asset_refs': api_asset_refs,
        'api_asset_refs_fork': api_asset_refs_fork,
    }
