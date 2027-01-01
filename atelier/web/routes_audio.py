# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Audio & Voice Line Studio routes (catalog, bank clips, waveform, WAV streaming, save/reset, subtitles)."""
import json
import re
from bottle import request, response, static_file

from atelier.handlers import audio, audio_labels, audio_search, audio_tests, audio_tools, wwise_wem


def _mix_request():
    if not request.content_type.lower().startswith("multipart/form-data"):
        return request.json or {}, None
    data = json.loads(request.forms.getunicode("options") or "{}")
    upload = request.files.get("wav")
    if not isinstance(data, dict) or not upload:
        raise ValueError("Choose a replacement audio file.")
    return data, upload.file.read()


def register(app, get_import_root):
    @app.post('/api/audio/wem/decode')
    def api_audio_wem_decode():
        try:
            wav = wwise_wem.decode_wem_to_wav(request.body.read())
        except (OSError, RuntimeError, ValueError) as exc:
            response.status = 400
            return {'ok': False, 'error': str(exc)}
        response.content_type = 'audio/wav'
        response.set_header('Cache-Control', 'no-store')
        return wav

    @app.post('/api/audio/tools/run')
    def api_audio_tools_run():
        try:
            if request.content_type.lower().startswith('multipart/form-data'):
                action = request.forms.getunicode('action')
                options = json.loads(request.forms.getunicode('options') or '{}')
                uploads = {name: request.files.getall(name) for name in request.files}
            else:
                body = request.json
                if not isinstance(body, dict):
                    raise ValueError('Choose an audio tools operation.')
                action = body.get('action')
                options = body.get('options', {})
                uploads = {}
            return audio_tools.run(action, options, uploads, project_dir=get_import_root())
        except (LookupError, OSError, RuntimeError, TypeError, ValueError) as exc:
            response.status = 400
            return {'ok': False, 'error': str(exc)}

    @app.get('/api/audio/tools/download/<token>')
    def api_audio_tools_download(token):
        try:
            path = audio_tools.download_path(token)
        except ValueError as exc:
            response.status = 404
            return {'ok': False, 'error': str(exc)}
        return static_file(path.name, root=str(path.parent), mimetype='application/zip', download='atelier-audio-tools.zip')

    @app.get('/api/audio/tools/preview/<token>/<track>')
    def api_audio_tools_preview(token, track):
        try:
            path = audio_tools.preview_path(token, track)
        except ValueError as exc:
            response.status = 404
            return {'ok': False, 'error': str(exc)}
        return static_file(path.name, root=str(path.parent), mimetype='audio/wav')

    @app.get('/api/audio/catalog')
    def api_audio_catalog():
        response.content_type = 'application/json'
        try:
            cat = audio.scan_audio_catalog()
            edited = audio._edited_map(get_import_root(), catalog=cat)
            edited_items = [
                {
                    'game_rel': m.get('game_rel', ''),
                    'media_id': str(m.get('media_id', '')),
                    'bank_rel': m.get('bank_rel', ''),
                    'bank_id': m.get('bank_id', ''),
                    'bank_stem': m.get('bank_stem', ''),
                    'stream_id': m.get('stream_id', ''),
                    'source_folder': m.get('source_folder', ''),
                    'locale': m.get('locale', ''),
                    'hero_id': m.get('hero_id', ''),
                    'group_label': m.get('group_label', ''),
                    'label': m.get('label', ''),
                    'subtitle': m.get('subtitle', ''),
                    'subtitle_source': 'custom' if m.get('subtitle') else '',
                }
                for m in edited.values() if m.get('game_rel')
            ]
            return json.dumps({
                'ok': True,
                'catalogue_id': cat['catalogue_id'],
                'banks': cat['banks'],
                'stream_count': len(cat['streams']),
                'warnings': cat.get('warnings', []),
                'languages': sorted({b['locale'] for group in ('banks', 'streams')
                                     for b in cat[group] if b['locale']}),
                'edited_count': len(edited_items),
                'edited_rels': [m['game_rel'] for m in edited_items],
                'edited_items': edited_items,
                'has_subtitles': bool(cat.get('locres_files') or cat.get('info_files')),
                'tools': cat['tools'],
            })
        except Exception as exc:
            response.status = 500
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.get('/api/audio/search')
    def api_audio_search():
        return audio_search.search(
            request.query.getunicode('q', ''), request.query.get('language', 'all'),
            request.query.get('category', 'all'), request.query.get('cursor', '0.0'),
            hero=request.query.get('hero', ''), bank_type=request.query.get('type', ''),
            project_dir=get_import_root(),
        )

    @app.get('/api/audio/streams')
    def api_audio_streams():
        return audio.stream_page(
            request.query.getunicode('q', ''), request.query.get('language', 'all'),
            request.query.get('category', 'all'), int(request.query.get('offset', 0)),
            project_dir=get_import_root(),
        )

    @app.get('/api/audio/bank')
    def api_audio_bank():
        response.content_type = 'application/json'
        bank_rel = request.query.get('bank_rel', '')
        try:
            return json.dumps(audio.list_bank_clips(bank_rel, project_dir=get_import_root()))
        except LookupError as exc:
            response.status = 404
            return json.dumps({'ok': False, 'error': str(exc)})
        except Exception as exc:
            response.status = 500
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/audio/labels/sheet')
    def api_audio_sheet_labels():
        response.content_type = 'application/json'
        payload = request.json
        initial = isinstance(payload, dict) and payload.get('initial') is True
        try:
            return json.dumps({'ok': True, **audio_labels.refresh(initial=initial)})
        except ValueError as exc:
            response.status = 502
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.get('/api/audio/labels/clips')
    def api_audio_sheet_clips():
        response.content_type = 'application/json'
        try:
            return json.dumps({'ok': True, **audio.list_sheet_clips()})
        except (LookupError, OSError, ValueError):
            response.status = 500
            return json.dumps({'ok': False, 'error': 'Could not find clips with sheet labels.'})

    @app.get('/api/audio/clip')
    def api_audio_clip():
        response.content_type = 'application/json'
        gr = request.query.get('game_rel', '')
        try:
            return json.dumps(audio.inspect_clip(gr, project_dir=get_import_root()))
        except LookupError as exc:
            response.status = 404
            return json.dumps({'ok': False, 'error': str(exc)})
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/audio/test-build')
    def api_audio_test_build():
        try:
            body = request.json
            if not isinstance(body, dict) or not isinstance(body.get('bank_rel'), str):
                raise ValueError('Choose a soundbank for the test.')
            payload = audio_tests.build_bundle(
                body['bank_rel'], media_id=body.get('media_id'), mode=body.get('mode', 'numbered'),
                isolate=body.get('isolate') is True, project_dir=get_import_root(),
            )
            response.content_type = 'application/zip'
            response.set_header('Content-Disposition', 'attachment; filename="atelier-audio-test.zip"')
            response.set_header('Cache-Control', 'no-store')
            return payload
        except (LookupError, OSError, RuntimeError, ValueError) as exc:
            response.status = 400
            return {'ok': False, 'error': str(exc)}

    @app.get('/api/audio/wav')
    def api_audio_wav():
        gr = request.query.get('game_rel', '')
        version = request.query.get('version', 'original')
        try:
            wav_data = audio.clip_wav_bytes(gr, version=version, project_dir=get_import_root())
            response.content_type = 'audio/wav'
            response.headers['Cache-Control'] = 'no-store'
            return wav_data
        except Exception as exc:
            response.status = 404
            response.content_type = 'application/json'
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.get('/api/audio/extract')
    def api_audio_extract():
        try:
            gr = request.query.get('game_rel', '')
            kind = request.query.get('format')
            if kind not in ('wav', 'wem'):
                raise ValueError('Choose WAV or WEM.')
            source = audio._resolve_clip_source(gr, project_dir=get_import_root(), include_events=True)
            original = audio._original_wem(source)
            payload = audio._decode_original_wav_cached(original) if kind == 'wav' else original
            event = next(iter(source.get('event_names') or []), '') or source['bank_stem']
            name = re.sub(r'[^A-Za-z0-9_-]', '_', f"{source['media_id']}-{event}".rstrip('-'))[:150]
            response.content_type = 'audio/wav' if kind == 'wav' else 'application/octet-stream'
            response.set_header('Content-Disposition', f'attachment; filename="{name}.{kind}"')
            return payload
        except (LookupError, OSError, RuntimeError, ValueError) as exc:
            response.status = 400
            return {'ok': False, 'error': str(exc)}

    @app.post('/api/audio/mix')
    def api_audio_mix():
        try:
            body, wav = _mix_request()
            processed, wave = audio.preview_audio_edit(
                body.get('game_rel', ''), wav_bytes=wav, dsp=body.get('dsp'), project_dir=get_import_root())
            response.content_type = 'audio/wav'
            response.set_header('Cache-Control', 'no-store')
            response.set_header('X-Atelier-Wave', json.dumps(wave, separators=(',', ':')))
            return processed
        except (LookupError, OSError, RuntimeError, TypeError, ValueError) as exc:
            response.status = 400
            return {'ok': False, 'error': str(exc)}

    @app.post('/api/audio/save')
    def api_audio_save():
        response.content_type = 'application/json'
        try:
            body, wav = _mix_request()
            res = audio.save_audio_edit(
                body.get('game_rel', ''),
                wav_bytes=wav,
                wav_b64=body.get('wav_b64') or None,
                dsp=body.get('dsp') or None,
                label=body.get('label'),
                subtitle=body.get('subtitle'),
                project_dir=get_import_root(),
            )
            return json.dumps(res)
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/audio/reset')
    def api_audio_reset():
        response.content_type = 'application/json'
        body = request.json or {}
        try:
            return json.dumps(audio.reset_audio_edit(body.get('game_rel', ''), project_dir=get_import_root()))
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/audio/subtitle')
    def api_audio_subtitle():
        response.content_type = 'application/json'
        body = request.json or {}
        try:
            return json.dumps(audio.save_custom_subtitle(
                body.get('media_id', ''),
                game_rel=body.get('game_rel'),
                subtitle=body.get('subtitle', ''),
                label=body.get('label', ''),
                event=body.get('event', ''),
                project_dir=get_import_root(),
            ))
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.post('/api/audio/subtitles/import')
    def api_audio_subtitles_import():
        response.content_type = 'application/json'
        body = request.json or {}
        try:
            return json.dumps(audio.import_subtitles(
                body.get('content', ''),
                body.get('filename', ''),
                project_dir=get_import_root(),
            ))
        except Exception as exc:
            response.status = 400
            return json.dumps({'ok': False, 'error': str(exc)})

    @app.get('/api/audio/subtitles/search')
    def api_audio_subtitles_search():
        response.content_type = 'application/json'
        hero_id = request.query.get('hero_id', '')
        q = request.query.get('q', '')
        try:
            idx = audio.subtitle_index(project_dir=get_import_root(), find_text=True)
            return json.dumps({'ok': True, 'lines': idx.hero_subtitles(hero_id, query=q)})
        except Exception as exc:
            response.status = 500
            return json.dumps({'ok': False, 'error': str(exc)})

    return {
        'api_audio_catalog': api_audio_catalog,
        'api_audio_bank': api_audio_bank,
        'api_audio_sheet_labels': api_audio_sheet_labels,
        'api_audio_clip': api_audio_clip,
        'api_audio_wav': api_audio_wav,
        'api_audio_save': api_audio_save,
        'api_audio_reset': api_audio_reset,
        'api_audio_subtitle': api_audio_subtitle,
        'api_audio_subtitles_import': api_audio_subtitles_import,
        'api_audio_subtitles_search': api_audio_subtitles_search,
    }
