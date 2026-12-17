"""Shared-asset reference inspection and 1-click Safe Fork routes."""
import json
from bottle import request, response

from atelier import asset_refs


def register(app):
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
