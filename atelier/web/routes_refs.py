"""Shared-asset reference inspection and 1-click Safe Fork routes."""
import json
from bottle import request, response

from atelier import asset_refs


def register(app):
    @app.post('/api/project/coverage')
    def api_form_coverage():
        from atelier.handlers.form_coverage import coverage
        from atelier.web.routes import _submit_job
        skin = (request.json or {}).get('skin_id')
        return _submit_job('bulk-preview', 'Check Gameplay and Lobby', lambda job: coverage(skin))

    @app.post('/api/private_texture/review')
    def api_private_review():
        from atelier import private_texture
        from atelier.web.routes import _submit_job
        data = request.json or {}
        return _submit_job('bulk-preview', 'Check private texture', lambda job: private_texture.review(data))

    @app.post('/api/private_texture/create')
    def api_private_create():
        from atelier import private_texture
        from atelier.web.routes import _submit_job
        data = request.json or {}
        return _submit_job('asset-add', 'Create private texture', lambda job: private_texture.create(data))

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
