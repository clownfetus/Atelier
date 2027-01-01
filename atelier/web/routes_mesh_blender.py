# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Blender mesh export/import HTTP routes."""
import os, sys, json, subprocess, tempfile
from pathlib import Path
from bottle import HTTPError, request, response, static_file


def register(app, R):
    # ── Blender mesh editing ──────────────────────────────────────────────────────

    @app.post('/api/mesh_add')
    def api_mesh_add():
        from atelier.handlers.meshreplace import add
        return add((request.json or {}).get('game_rel',''))


    @app.post('/api/model_blender_export')
    def api_model_blender_export():
        from atelier.handlers.meshport import export
        body=request.json or {}
        selection = {'lobby_shape': body['lobby_shape']} if 'lobby_shape' in body else {}
        return R._submit_job('blender-export', 'Export model to Blender',
                             lambda job: export(body.get('game_rel', ''), body.get('weapons', []), **selection))


    @app.post('/api/model_blender_send')
    def api_model_blender_send():
        from atelier.handlers.meshport import send_to_blender
        body = request.json or {}
        selection = {'lobby_shape': body['lobby_shape']} if 'lobby_shape' in body else {}
        return R._submit_job('blender-send', 'Send model to running Blender',
                             lambda job: send_to_blender(body.get('game_rel', ''), body.get('weapons', []), **selection))


    @app.get('/api/blender_extension')
    def api_blender_extension():
        """Download only the bundled extension; installation remains explicit in Blender."""
        import sys
        from pathlib import Path
        if getattr(sys, 'frozen', False):
            archive = Path(sys._MEIPASS) / 'extensions' / 'Atelier-Live-Bridge.zip'
            payload = archive.read_bytes()
        else:
            from atelier.blender_extension import archive_bytes
            payload = archive_bytes()
        response.content_type = 'application/zip'
        response.set_header('Content-Disposition', 'attachment; filename="Atelier-Live-Bridge.zip"')
        return payload


    @app.post('/api/model_blender_open')
    def api_model_blender_open():
        from atelier.handlers.meshport import destination
        from atelier.handlers.meshedit import find_blender
        body = request.json or {}
        if not isinstance(body.get('reveal', False), bool):
            raise ValueError('reveal must be true or false')
        target = destination(body.get('game_rel', ''))
        if not target.is_file():
            raise ValueError('Export this model to Blender first')
        # Resolve from the validated project and mesh, never a client path.
        if body.get('reveal') is True:
            R.hostos.reveal(str(target), select=True)
        else:
            subprocess.Popen([find_blender(), str(target)], creationflags=R.CNW)
        return {'ok':True}


    @app.post('/api/hair_swap/choices')
    def api_hair_choices():
        from atelier.handlers.hair_swap import choices
        body = request.json or {}
        return R._submit_job('hair-choices', 'Check compatible hairstyles', lambda job: choices(
            body.get('game_rel', ''), preferred=body.get('preferred'), selected=body.get('parts'),
            match_first=body.get('match_first') is True))


    @app.post('/api/hair_swap/preview')
    def api_hair_preview():
        from atelier.handlers import hair_materials, hair_swap, meshfit_preview
        body = request.json or {}
        automatic = body.get('find_fit') is True
        target = body.get('game_rel', '')

        def prepare(job):
            fit = (hair_swap.find_fit(target) if automatic else
                   hair_swap.preview_selection(target, body.get('donor', ''), body.get('parts')))
            if not fit.get('ok'):
                return fit
            # Both ways into the same fit dialogue must resolve the exact GLB
            # bindings. The transient maps never enter the saved mesh recipe.
            token = fit['fit_token']
            try:
                materials = hair_materials.review(token, R._viewport_material_payload)
                R.jobs.checkpoint()
                return {**fit, 'hair_materials': materials}
            except (Exception, R.jobs.Cancelled) as exc:
                try:
                    meshfit_preview.discard(token)
                except (ValueError, OSError):
                    pass  # The preview may already have expired.
                if isinstance(exc, R.jobs.Cancelled):
                    raise
                raise ValueError('The hair preview could not be checked. Preview the style again.') from None

        title = 'Find a hair match' if automatic else 'Preview hair swap'
        return R._submit_job('mesh-replace', title, prepare)


    @app.post('/api/mesh_replace')
    def api_mesh_replace():
        from atelier.handlers.meshreplace import prepare,import_options,MODEL_EXTENSIONS,COMPANIONS
        game_rel=request.forms.get('game_rel','')
        review=request.forms.get('review') == '1'
        files=request.files.getall('files')
        if not game_rel or not files:return {'ok':False,'error':'Choose a mesh and replacement files'}
        import tempfile
        upload=tempfile.TemporaryDirectory(prefix='atelier-model-upload-')
        try:
            options=import_options(json.loads(request.forms.get('options','{}')))
            sources=[];companions=[];seen=set();total=0
            if len(files)>32:raise ValueError('Choose one model and at most 31 companion files')
            for entry in files:
                name=os.path.basename(entry.filename.replace('\\','/'));extension=os.path.splitext(name)[1].lower()
                from atelier.config import validate_game_rel
                validate_game_rel(name)
                if extension not in MODEL_EXTENSIONS|COMPANIONS or name.lower() in seen:raise ValueError('Unexpected or duplicate replacement file')
                seen.add(name.lower());target=os.path.join(upload.name,name)
                with open(target,'wb') as output:
                    while chunk:=entry.file.read(1024*1024):
                        total+=len(chunk)
                        if total>2*1024**3:raise ValueError('Replacement files exceed 2 GB')
                        output.write(chunk)
                if extension in MODEL_EXTENSIONS:sources.append(target)
                else:companions.append(target)
            if len(sources)!=1:raise ValueError('Choose one model file, plus its material JSON, PNG textures or cooked companions')
            def run(job):return prepare(game_rel,sources[0],options,companions,review=True) if review else prepare(game_rel,sources[0],options,companions)
            return R._submit_job('mesh-replace','Replace '+os.path.basename(game_rel),run,upload.cleanup)
        except BaseException:
            upload.cleanup();raise

    @app.get('/api/mesh_fit_preview/<token>')
    def api_mesh_fit_preview(token):
        from atelier.handlers import meshfit_preview
        try:
            with meshfit_preview.use(token) as proof:
                binary = static_file('preview.glb', root=proof.folder.name, mimetype='model/gltf-binary')
                binary.set_header('Cache-Control', 'no-store')
                return binary
        except ValueError as error:
            raise HTTPError(404, str(error)) from None

    @app.post('/api/mesh_fit_accept')
    def api_mesh_fit_accept():
        from atelier.handlers import meshfit_preview
        body = request.json or {}
        if body.get('reviewed') is not True:
            raise HTTPError(400, 'Confirm that you reviewed the fit first.')
        return R._submit_job('mesh-replace', 'Use reviewed replacement',
                             lambda job: meshfit_preview.accept(body.get('fit_token')))

    @app.post('/api/mesh_fit_discard')
    def api_mesh_fit_discard():
        from atelier.handlers import meshfit_preview
        try:
            meshfit_preview.discard((request.json or {}).get('fit_token'))
        except ValueError:
            pass
        return {'ok': True}

    @app.post('/api/mesh_fit_blender')
    def api_mesh_fit_blender():
        from atelier.handlers import meshfit_preview, meshedit
        try:
            with meshfit_preview.use((request.json or {}).get('fit_token')):
                path = meshfit_preview.blender_copy((request.json or {}).get('fit_token'))
                subprocess.Popen([meshedit.find_blender(), '--disable-autoexec', path], creationflags=R.CNW)
        except (OSError, ValueError, RuntimeError) as error:
            return {'ok': False, 'error': str(error)}
        return {'ok': True}

    @app.post("/api/mesh_blend_extract")
    def api_mesh_blend_extract():
        """Decode a SkeletalMesh into an editable .blend in the active project, with its materials'
        textures staged alongside and wired into the shader nodes.

        Refuses up front on a mesh format the rebuilder can't pack (the survey's preflight), because
        the expensive thing a user spends here is the sculpting between extract and build. The reply
        carries can_force so the UI can offer inspect-anyway."""
        body  = request.json or {}
        gr    = (body.get("game_rel") or "").strip()
        force = bool(body.get("force"))
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "no game_rel"})
        try:
            from atelier.handlers import meshedit, meshsurvey
            base = meshedit._resolve_base(gr)
            report = meshsurvey.probe(base)
            if report["status"] != "ok" and not force:
                return json.dumps({"ok": False, "can_force": True, "error": meshsurvey.verdict_text(report)})
            r = meshedit.extract_blend(gr, base_path=base, force=True, project_textures=body.get('project_textures', True))
            # probe() reports warnings as bare keys ("morphs"); expand them so the UI shows the
            # sentence rather than the code.
            warnings = [meshsurvey.WARNINGS.get(w, w) for w in r["warnings"]]
            return json.dumps({"ok": True, "blend": r["blend"].replace("\\", "/"),
                               "preflight": r["preflight"], "warnings": warnings,
                               "textures": r["textures"], "materials": r["materials"],
                               "project_textures": r.get('project_textures', True),
                               "info": r["info"]})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/open_blend")
    def api_open_blend():
        """Open a project .blend in Blender (falls back to the shell association)."""
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        path = os.path.abspath(R.project_base(gr) + ".blend") if gr else ""
        if not path or not os.path.exists(path):
            return json.dumps({"ok": False, "error": "no .blend for this mesh yet"})
        try:
            from atelier.handlers.meshedit import find_blender
            subprocess.Popen([find_blender(), path], creationflags=R.CNW)
        except Exception:
            try: R.hostos.open_path(path)
            except Exception as e: return json.dumps({"ok": False, "error": str(e)})
        return json.dumps({"ok": True})

    return {
        "api_blender_extension": api_blender_extension,
        "api_mesh_add": api_mesh_add,
        "api_mesh_blend_extract": api_mesh_blend_extract,
        "api_mesh_replace": api_mesh_replace,
        "api_model_blender_export": api_model_blender_export,
        "api_model_blender_open": api_model_blender_open,
        "api_model_blender_send": api_model_blender_send,
        "api_open_blend": api_open_blend,
    }
