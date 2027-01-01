# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run the bundled audio engine against a private workspace and publish its outputs."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4
from zipfile import ZipFile, ZIP_STORED

from atelier import config, hostos, mod_archive
from atelier.handlers import audio, wwise_events, wwise_wem
from atelier.inflight import key_lock

_OPERATIONS = {
    'compare': (), 'extract': ('keys',), 'merge': (), 'update': ('made_for',),
    'organise': (), 'recompress': (), 'process': ('gain_db', 'mute', 'game_rel'),
    'history': (), 'snapshot': (), 'import_history': (),
    'voice_sets': ('hero_id', 'skin_id'),
    'voice_targets': ('set_key', 'item_package', 'taken_voice_ids'),
    'layer_targets': ('bank_path', 'media_id', 'event_id', 'event_name'),
    'game_preview': ('bank_path', 'source_path', 'media_id', 'event_id', 'event_name'),
    'stage_authoring': ('layers', 'voices'),
}
_INPUTS = {
    'compare': ('source',), 'extract': ('source',), 'merge': ('priority', 'secondary'),
    'update': ('source',), 'organise': ('input_dir',), 'recompress': ('source',),
    'process': ('source',), 'import_history': ('source',),
}
_HISTORY = {'history', 'snapshot', 'import_history', 'update'}
MAX_UPLOAD_BYTES = 2 * 1024**3
MAX_EXPANDED_BYTES = 4 * 1024**3
_LANGUAGES = ('English(US)', 'Japanese(JP)', 'Chinese(CN)')
_FILE_TYPES = frozenset(('.pak', '.utoc', '.ucas', '.bnk', '.wem', '.wav', '.xzh',
                         '.txt', '.json', '.csv', '.uasset', '.uexp', '.zip'))


def tool_path():
    return Path(config.TOOLS) / 'AtelierAudioTools' / 'AtelierAudioTools.exe'


def available():
    return bool(hostos.installed_tool(tool_path())) and (hostos.IS_WINDOWS or bool(hostos.native_tool(tool_path())))


def _cache():
    return Path(config._CACHE) / 'audio-tools'


class _AudioInputs:
    """Shared upload and expansion limits across all roles and authoring layers."""

    def __init__(self, work):
        self.work = work
        self.uploads = mod_archive.ImportBudget(MAX_UPLOAD_BYTES)
        self.expanded = mod_archive.ImportBudget(MAX_EXPANDED_BYTES, MAX_UPLOAD_BYTES)
        self.names = set()

    def _write(self, path, blocks):
        key = path.as_posix().casefold()
        if key in self.names:
            raise ValueError('The audio input contains conflicting file names.')
        self.names.add(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            for block in blocks:
                output.write(block)

    def _expand_zip(self, archive_path):
        found = []
        with mod_archive.open_zip(archive_path, budget=self.expanded) as archive:
            for entry in archive.infolist():
                if entry.is_dir() or Path(entry.filename).suffix.lower() not in _FILE_TYPES - {'.zip'}:
                    continue
                path = archive_path.with_suffix('').joinpath(*mod_archive.member_parts(entry.orig_filename))
                with archive.open(entry) as source:
                    self._write(path, self.expanded.blocks(source, entry.file_size))
                found.append(path)
        if not found:
            raise ValueError('The ZIP contains no supported audio mod files.')
        return found

    def save_group(self, role, uploads):
        folder = self.work / role
        files = []
        for upload in uploads:
            self.uploads.reserve()
            path = folder.joinpath(*mod_archive.member_parts(upload.raw_filename or upload.filename))
            if path.suffix.lower() not in _FILE_TYPES:
                raise ValueError(f'Unsupported audio tools input {path.name}.')
            upload.file.seek(0)
            self._write(path, self.uploads.blocks(upload.file))
            if path.suffix.lower() == '.zip':
                files.extend(self._expand_zip(path))
                path.unlink()
            else:
                files.append(path)
        if role != 'input_dir' and len(files) == 1:
            return files[0]
        if len(files) in (2, 3) and len({path.with_suffix('') for path in files}) == 1:
            utoc = next((path for path in files if path.suffix.lower() == '.utoc'), None)
            if utoc is not None and role != 'input_dir':
                return utoc
        return folder


def _settings(action, options):
    language = options.get('language', _LANGUAGES[0])
    if language not in _LANGUAGES:
        raise ValueError('Choose a supported game audio language.')
    tools = Path(config.TOOLS)
    oodle_names = ('oo2core_9_win64.dll', 'liboo2corelinux64.so.9', 'liboo2corelinux64.so')
    oodle = next((folder / name for folder in (tools / 'AtelierNative', tools) for name in oodle_names
                  if (folder / name).is_file()), None)
    decoder = wwise_wem.audio_tools_status().get('vgmstream_path') or ''
    key = config.get_aes_key().removeprefix('0x')
    return {'action': action, 'paks': str(config.PAKS), 'aes': '0x' + key if key else '',
            'usmap': str(config.USMAP or ''), 'language': language,
            'vgmstream': decoder, 'oodle': str(oodle or '')}


def _authoring_parameters(parameters, uploads, inputs):
    parameters['stage_dir'] = str(inputs.work / 'stage')
    for field in ('layers', 'voices'):
        entries = parameters.get(field) or []
        if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
            raise ValueError('Invalid audio addition.')
        staged = []
        for offset, addition in enumerate(entries):
            entry = dict(addition)
            key = entry.pop('audio_key', 'audio')
            files = uploads.get(key) or []
            if len(files) != 1:
                raise ValueError('Choose one WAV or WEM for each audio addition.')
            audio_path = inputs.save_group(f'{field}-{offset}', files)
            if not audio_path.is_file() or audio_path.suffix.lower() not in ('.wav', '.wem'):
                raise ValueError('Choose one WAV or WEM for each audio addition.')
            if audio_path.suffix.lower() == '.wem':
                wav = wwise_wem.decode_wem_to_wav(audio_path.read_bytes())
                audio_path = audio_path.with_suffix('.wav')
                audio_path.write_bytes(wav)
            staged.append({**entry, 'audio_path': str(audio_path)})
        parameters[field] = staged


def _native(request, work):
    try:
        process = hostos.run_exe([str(tool_path())], cwd=str(work), capture_output=True,
                                 input=json.dumps(request), encoding='utf-8', timeout=900)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('The audio tool took too long to finish.') from exc
    try:
        reply = json.loads(process.stdout)
    except (TypeError, ValueError):
        raise RuntimeError('The bundled audio tool did not return a valid result.') from None
    if not isinstance(reply, dict) or process.returncode or not reply.get('ok'):
        problem = str(reply.get('error') or 'The audio operation failed.') if isinstance(reply, dict) else 'Invalid audio tool reply.'
        key = request['aes'].removeprefix('0x')
        raise RuntimeError(problem.replace(key, '[redacted]') if key else problem)
    result = reply.get('result')
    if not isinstance(result, dict):
        raise RuntimeError('The bundled audio tool did not return valid operation data.')
    return result


def _publish(work, action, result):
    artifacts = result.get('artifacts') or []
    if not artifacts:
        return None
    root = _cache() / 'downloads'
    root.mkdir(parents=True, exist_ok=True)
    token = uuid4().hex
    destination = root / f'{token}.zip'
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as opened:
        temporary = Path(opened.name)
    try:
        with ZipFile(temporary, 'w', compression=ZIP_STORED) as archive:
            names = {'report.json'}
            for artifact in artifacts:
                path = (work / artifact['path']).resolve()
                if path == work or not path.is_relative_to(work):
                    raise ValueError('An audio result was outside its workspace.')
                if not path.exists():
                    raise ValueError('An audio result file is missing.')
                files = sorted(path.rglob('*')) if path.is_dir() else [path]
                for generated in files:
                    if not generated.is_file():
                        continue
                    if not generated.resolve().is_relative_to(work):
                        raise ValueError('An audio result was outside its workspace.')
                    preserve_path = artifact.get('role') in ('modded', 'original', 'unplaced')
                    name = generated.relative_to(work if preserve_path else path.parent).as_posix()
                    if name in names:
                        name = generated.relative_to(work).as_posix()
                    if name in names:
                        continue
                    archive.write(generated, name)
                    names.add(name)
            archive.writestr('report.json', json.dumps(result, ensure_ascii=False, indent=2))
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {'id': token, 'name': f'atelier-audio-{action.replace("_", "-")}.zip'}


def _preview(work, token, result):
    tracks = {}
    for artifact in result.get('artifacts', []):
        role = artifact.get('role')
        if role not in ('original', 'modded', 'game_preview') or role in tracks:
            continue
        path = (work / artifact['path']).resolve()
        if not path.is_relative_to(work) or path.suffix.lower() not in ('.wav', '.wem'):
            continue
        try:
            data = path.read_bytes()
            wav = wwise_wem.decode_wem_to_wav(data) if path.suffix.lower() == '.wem' else data
        except (ValueError, RuntimeError, OSError):
            continue
        (_cache() / 'downloads' / f'{token}-{role}.wav').write_bytes(wav)
        tracks[role] = True
    if not tracks:
        result.setdefault('warnings', []).append('No complete audio stream could be previewed for this entry.')
    return list(tracks)


def download_path(token):
    if not re.fullmatch(r'[0-9a-f]{32}', token):
        raise ValueError('Audio output not found.')
    path = _cache() / 'downloads' / f'{token}.zip'
    if not path.is_file():
        raise ValueError('Audio output not found.')
    return path


def preview_path(token, track):
    if track not in ('original', 'modded', 'game_preview'):
        raise ValueError('Audio preview not found.')
    path = download_path(token).with_name(f'{token}-{track}.wav')
    if not path.is_file():
        raise ValueError('Audio preview not found.')
    return path


def _history_files(folder):
    yield from folder.glob('*.xzh')
    yield from (folder / 'subs').rglob('*.txt')


def run(action, options, uploads, *, project_dir=None):
    if action not in _OPERATIONS or not isinstance(options, dict):
        raise ValueError('Choose an audio tools operation.')
    if not available():
        raise RuntimeError('The bundled audio tools are missing from this Atelier build.')
    with tempfile.TemporaryDirectory(prefix='atelier-audio-tools-') as folder:
        work = Path(folder).resolve()
        inputs = _AudioInputs(work)
        request = _settings(action, options)
        request.update({key: options[key] for key in _OPERATIONS[action] if key in options})
        if action in ('layer_targets', 'game_preview') and request.get('event_name') and not request.get('event_id'):
            request['event_id'] = wwise_events._event_hash(request['event_name'])
        for role in _INPUTS.get(action, ()):
            files = uploads.get(role) or []
            if files:
                request[role] = str(inputs.save_group(role, files))
        if action == 'organise' and uploads.get('rules'):
            request['rules'] = str(inputs.save_group('rules', uploads['rules']))
        if action == 'process' and not request.get('source') and request.get('game_rel'):
            source = audio._resolve_clip_source(request['game_rel'], project_dir=project_dir)
            chosen = work / 'original.wem'
            chosen.write_bytes(audio._original_wem(source))
            request['source'] = str(chosen)
        if action == 'stage_authoring':
            _authoring_parameters(request, uploads, inputs)
        with key_lock('audio-tools-native'):
            if action in _HISTORY:
                history = _cache() / 'history'
                private = work / 'history'
                private.mkdir()
                for saved in _history_files(history):
                    target = private / saved.relative_to(history)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(saved, target)
                request['history_dir'] = str(private)
            result = _native(request, work)
            if action in ('snapshot', 'import_history'):
                history.mkdir(parents=True, exist_ok=True)
                for saved in _history_files(private):
                    target = history / saved.relative_to(private)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    temporary = target.with_suffix(target.suffix + '.tmp')
                    try:
                        shutil.copy2(saved, temporary)
                        os.replace(temporary, target)
                    finally:
                        temporary.unlink(missing_ok=True)
        download = _publish(work, action, result)
        preview = action == 'game_preview' or (action == 'extract' and options.get('preview') is True)
        tracks = _preview(work, download['id'], result) if download and preview else []
        return {'ok': True, 'result': result, 'download': download, 'tracks': tracks}
