# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Signed GitHub releases, staged downloads and explicit restart to install."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid
import zipfile

from atelier import channel as release_channel
from atelier import update_protocol as protocol

REPOSITORY = 'clownfetus/Atelier'
# /releases/latest never returns a pre-release, and _check refuses one anyway, so normal Atelier
# never sees an experimental build. Experimental builds read the list below instead.
RELEASE_API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
EXPERIMENT_API = f'https://api.github.com/repos/{REPOSITORY}/releases?per_page=100'
MAX_METADATA = 4 * 1024 * 1024
MAX_DOWNLOAD = 8 * 1024 * 1024 * 1024


def release_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or parsed.netloc != 'github.com' or parsed.query or parsed.fragment or not parsed.path.startswith(f'/{REPOSITORY}/releases/download/'):
        raise ValueError('Update download is not an official Atelier release.')
    return url


def read_json(url, timeout=15):
    request = urllib.request.Request(url, headers={'User-Agent': 'Atelier-Updater'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError('Update metadata is too large.')
    return json.loads(raw)


def trusted_keys():
    path = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1])) / 'update_keys.json'
    return json.loads(path.read_bytes())


def signed_release(assets, version, keys, timeout=15):
    """Treat GitHub's release metadata as discovery only, for both app and tool updates."""
    url = release_url(assets[protocol.FEED]['browser_download_url'])
    envelope = read_json(url, timeout=timeout)
    feed = protocol.verify_feed(envelope, keys)
    if feed['version'] != version:
        raise ValueError('Update feed and release tag disagree.')
    return envelope, feed


def clean_environment():
    env = dict(os.environ)
    bundle = str(getattr(sys, '_MEIPASS', '')).rstrip('/\\')
    if bundle:
        for name in ('PATH', 'GI_TYPELIB_PATH', 'GIO_MODULE_DIR', 'GSETTINGS_SCHEMA_DIR',
                     'GDK_PIXBUF_MODULE_FILE', 'GDK_PIXBUF_MODULEDIR', 'GTK_DATA_PREFIX',
                     'GTK_EXE_PREFIX', 'GTK_PATH', 'XDG_DATA_DIRS'):
            kept = [entry for entry in env.get(name, '').split(os.pathsep) if entry and
                    entry != bundle and not entry.startswith((bundle + '/', bundle + '\\'))]
            if kept:
                env[name] = os.pathsep.join(kept)
            else:
                env.pop(name, None)
    for name in list(env):
        if name.startswith('_PYI_') or name in {'APPDIR', 'APPIMAGE', 'APPIMAGE_EXTRACT_AND_RUN',
                                               'ATELIER_UPDATE_ACK', 'ATELIER_UPDATE_TOKEN'}:
            env.pop(name, None)
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    original = env.pop('LD_LIBRARY_PATH_ORIG', None)
    if original is None:
        env.pop('LD_LIBRARY_PATH', None)
    else:
        env['LD_LIBRARY_PATH'] = original
    return env


def detached(command, **kwargs):
    options = {'close_fds': True, 'env': clean_environment()}
    options.update(kwargs)
    if os.name == 'nt':
        options['creationflags'] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        # A frozen app's DLL search directory is inherited by child processes.
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(command, **options)
        finally:
            if getattr(sys, 'frozen', False):
                ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))
    options['start_new_session'] = True
    return subprocess.Popen(command, **options)


def acknowledge_startup(version_file):
    """Called by the usable frontend, not merely by a listening HTTP socket."""
    token, ack = os.environ.get('ATELIER_UPDATE_TOKEN'), os.environ.get('ATELIER_UPDATE_ACK')
    if token and ack:
        protocol.atomic_json(Path(ack), {'token': token, 'version': Path(version_file).read_text().strip()})


class UpdateClient:
    def __init__(self, installation, version_file, data_root, windows=None, image=None, keys=None,
                 before_apply=None):
        self.installation = Path(installation).absolute()
        self.version_file = Path(version_file)
        self.data_root = Path(data_root).absolute()
        self.windows = os.name == 'nt' if windows is None else windows
        self.image = Path(image or os.environ['APPIMAGE']).absolute() if image or os.environ.get('APPIMAGE') else None
        self.keys = keys
        # Runs once the update is staged and verified, before the helper or installer starts:
        # project backups (atelier.backups.before_update). It must not raise.
        self.before_apply = before_apply
        self.lock = threading.Lock()
        self.state = 'idle'
        self.error = ''
        self.progress = {'pct': 0, 'bytes': 0, 'total': 0}
        self.offer = None
        self.request = None

    def _keys(self):
        return self.keys if self.keys is not None else trusted_keys()

    def check(self):
        with self.lock:
            if self.state in {'downloading', 'ready', 'applying'} and self.offer:
                return {'available': True, 'tag': self.offer['tag'], 'ready': self.state == 'ready',
                        'patch': bool(self.offer.get('target'))}
            return self._check()

    def _check_experiment(self, meta):
        """An experimental build updates only from pre-releases of its own experiment.

        Those builds are unsigned, so the offer is always manual: Atelier opens the release page
        and the person downloads the new build. Nothing is installed automatically."""
        release = release_channel.newest_experiment(read_json(EXPERIMENT_API), meta)
        if not release:
            return {'available': False}
        tag = release['tag_name']
        page = f'https://github.com/{REPOSITORY}/releases/tag/{urllib.parse.quote(tag, safe="")}'
        self.offer = {'tag': tag, 'release_url': page, 'assets': {}, 'version': tag, 'experiment': True}
        return {'available': True, 'tag': tag, 'manual': True, 'experiment': True}

    def _check(self):
        self.offer = self.request = None
        current = self.version_file.read_text(encoding='utf-8').strip()
        protocol.version(current)
        meta = release_channel.metadata()
        if meta['channel'] == release_channel.EXPERIMENTAL:
            return self._check_experiment(meta)
        release = read_json(RELEASE_API)
        tag = release.get('tag_name', '')
        remote = tag.removeprefix('v')
        if (release.get('draft') or release.get('prerelease') or tag.startswith(release_channel.TAG_PREFIX)
                or protocol.version(remote) <= protocol.version(current)):
            return {'available': False}
        assets = {asset['name']: asset for asset in release.get('assets', [])}
        page = f'https://github.com/{REPOSITORY}/releases/tag/{urllib.parse.quote(tag, safe="")}'
        self.offer = {'tag': tag, 'release_url': page, 'assets': assets, 'version': remote}
        # Source checkouts must never replace their Python installation or source.
        frozen = getattr(sys, 'frozen', False)
        supported = platform.machine().lower() in {'amd64', 'x86_64'}
        native = frozen and supported and (self.windows or self.image is not None)
        if not self.windows and native:
            native = self.image.is_file() and not self.image.is_symlink() and os.access(self.image.parent, os.W_OK)
        manual = {'available': True, 'tag': tag, 'manual': True}
        if not native or protocol.FEED not in assets:
            return manual
        try:
            envelope, feed = signed_release(assets, remote, self._keys())
            target_platform = 'windows-x64' if self.windows else 'linux-x64'
            target = feed.get('platforms', {}).get(target_platform)
            if not target:
                return manual
            needs_installer = False
            if self.windows:
                try:
                    installed = protocol.load_inventory(self.installation)
                    needs_installer = (installed['version'] != current or
                                       installed.get('runtime_id') != target.get('runtime_id'))
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    needs_installer = True
            if needs_installer:
                self.offer['installer_descriptor'] = self._signed_installer(envelope)
            else:
                self.offer['target'] = target
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f'[update] Automatic update unavailable: {error}')
            return manual
        self.offer.update(envelope=envelope, platform=target_platform)
        result = {'available': True, 'tag': tag, 'installer' if needs_installer else 'patch': True}
        if self._restore_ready():
            result['ready'] = True
        return result

    def _signed_installer(self, envelope):
        feed = protocol.verify_feed(envelope, self._keys())
        if not self.windows or feed['version'] != self.offer['version']:
            raise ValueError('Installer does not match the selected Windows release.')
        row = feed['platforms']['windows-x64'].get('installer')
        if not row or row.get('name') != 'AtelierSetup.exe':
            raise ValueError('No signed Windows installer is available.')
        self._descriptor(row)
        return row

    def _verify_installer(self, request):
        row = self._signed_installer(request['envelope'])
        package = Path(request['package'])
        root = self.data_root / '_updates'
        if (request['version'] != self.offer['version'] or request['descriptor'] != row
                or package != protocol.safe_path(root, package.parent.name + '/' + row['name'])
                or package.stat().st_size != row['bytes'] or protocol.digest(package) != row['sha256']):
            raise ValueError('The staged installer does not match its signed release.')

    def _restore_ready(self):
        try:
            path = self.data_root / '_updates/ready.json'
            request = json.loads(path.read_bytes())
            package = Path(request['package'])
            descriptor = request['descriptor']
            target = self.offer.get('target', {})
            if request.get('envelope') != self.offer.get('envelope') or request['version'] != self.offer['version'] or not package.resolve().is_relative_to(path.parent.resolve()):
                return False
            if Path(request['installation']).resolve() != self.installation.resolve() or request.get('image') != (str(self.image) if self.image else None):
                return False
            if request['kind'] == 'installer':
                self._verify_installer(request)
            else:
                candidates = {'full': [target['full']], 'patch': target.get('patches', [])}
                if (descriptor not in candidates[request['kind']] or package.stat().st_size != descriptor['bytes']
                        or protocol.digest(package) != descriptor['sha256']):
                    return False
            if request['kind'] == 'patch':
                protocol.verify_files(self.installation, protocol.load_inventory(self.installation)['files'])
            self.request, self.state = request, 'ready'
            return True
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False

    def _descriptor(self, row):
        name = protocol.relative_name(row.get('name'))
        if '/' in name or type(row.get('bytes')) is not int or not 0 < row['bytes'] <= MAX_DOWNLOAD or not re.fullmatch(r'[a-f0-9]{64}', str(row.get('sha256'))):
            raise ValueError('Invalid update package descriptor.')
        asset = self.offer['assets'].get(name)
        if not asset or asset.get('size') != row['bytes']:
            raise ValueError('Update package is missing or has a different size.')
        return release_url(asset['browser_download_url'])

    def _download(self, row, folder):
        url = self._descriptor(row)
        path = folder / row['name']
        partial = path.with_name(path.name + '.partial')
        self.progress = {'pct': 0, 'bytes': 0, 'total': row['bytes']}
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'Atelier-Updater'})
            with urllib.request.urlopen(request, timeout=60) as source, partial.open('xb') as output:
                count = 0
                while chunk := source.read(1024 * 1024):
                    count += len(chunk)
                    if count > row['bytes']:
                        raise ValueError('Update download exceeds its expected size.')
                    output.write(chunk)
                    self.progress = {'pct': int(count * 100 / row['bytes']), 'bytes': count, 'total': row['bytes']}
            if count != row['bytes'] or protocol.digest(partial) != row['sha256']:
                raise ValueError('Update download failed its integrity check.')
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
        return path

    def start_download(self):
        with self.lock:
            if self.state in {'downloading', 'ready', 'applying'}:
                return
            if not self.offer or not (self.offer.get('target') or self.offer.get('installer_descriptor')):
                raise ValueError('Check for an update first.')
            self.state, self.error = 'downloading', ''
        threading.Thread(target=self.download, name='atelier-update-download', daemon=True).start()

    def download(self):
        try:
            folder = self.data_root / '_updates' / uuid.uuid4().hex
            folder.mkdir(parents=True, exist_ok=False)
            if 'installer_descriptor' in self.offer:
                row = self._signed_installer(self.offer['envelope'])
                package = self._download(row, folder)
                self.request = {'kind': 'installer', 'package': str(package), 'descriptor': row}
            else:
                target = self.offer['target']
                selected, kind = target['full'], 'full'
                if self.windows:
                    installed = protocol.load_inventory(self.installation)
                    for patch in target.get('patches', []):
                        if patch.get('from_version') == installed['version'] and patch['bytes'] < selected['bytes']:
                            try:
                                protocol.verify_files(self.installation, installed['files'])
                            except (OSError, ValueError):
                                break
                            selected, kind = patch, 'patch'
                            break
                installer_fallback = False
                try:
                    package = self._download(selected, folder)
                    if self.windows:
                        protocol.stage_windows(self.installation, package, folder / 'payload', kind)
                except protocol.InstallerRequired:
                    installer_fallback = True
                except (OSError, ValueError, zipfile.BadZipFile):
                    if kind != 'patch':
                        raise
                    # A rejected delta must still be able to update from the full package.
                    shutil.rmtree(folder / 'payload', ignore_errors=True)
                    selected, kind = target['full'], 'full'
                    package = self._download(selected, folder)
                    try:
                        protocol.stage_windows(self.installation, package, folder / 'payload', kind)
                    except protocol.InstallerRequired:
                        installer_fallback = True
                if installer_fallback:
                    selected = self._signed_installer(self.offer['envelope'])
                    package = self._download(selected, folder)
                    self.request = {'kind': 'installer', 'package': str(package), 'descriptor': selected}
                else:
                    self.request = {'kind': kind, 'package': str(package), 'descriptor': selected,
                                    'envelope': self.offer['envelope'], 'platform': self.offer['platform'],
                                    'installation': str(self.installation), 'image': str(self.image) if self.image else None,
                                    'version': self.offer['version']}
                shutil.rmtree(folder / 'payload', ignore_errors=True)
            self.request['folder'] = str(folder)
            self.request.update(version=self.offer['version'], installation=str(self.installation),
                                image=str(self.image) if self.image else None,
                                envelope=self.offer['envelope'])
            protocol.atomic_json(self.data_root / '_updates/ready.json', self.request)
            with self.lock:
                self.state = 'ready'
        except Exception as error:
            print('[update] ' + str(error))
            with self.lock:
                self.state, self.error = 'error', str(error)

    def apply(self):
        with self.lock:
            if self.state != 'ready' or not self.request:
                raise ValueError('The update has not finished downloading.')
        if self.before_apply:
            # Outside the lock: backing up large projects can take a while, and the status
            # routes must keep answering meanwhile.
            self.before_apply()
        with self.lock:
            if self.state != 'ready' or not self.request:
                raise ValueError('The update has not finished downloading.')
            if self.request['kind'] == 'installer':
                self._verify_installer(self.request)
                detached([self.request['package'], '/SILENT'])
            else:
                folder = Path(self.request['folder'])
                helper_name = 'AtelierUpdater.exe' if self.windows else 'AtelierUpdater'
                source = Path(sys._MEIPASS) / 'updates' / helper_name
                helper = folder / helper_name
                shutil.copy2(source, helper)
                helper.chmod(0o700)
                request = self.request | {'parent_pid': os.getpid(), 'token': uuid.uuid4().hex,
                                          'data_root': str(self.data_root)}
                protocol.atomic_json(folder / 'request.json', request)
                detached([str(helper), '--request', str(folder / 'request.json')])
            (self.data_root / '_updates/ready.json').unlink(missing_ok=True)
            self.state = 'applying'


def recover_interrupted(installation, data_root):
    """Start the preserved helper before loading application modules after a power loss."""
    pending = Path(data_root) / '_updates' / 'pending.json'
    if not pending.is_file() or os.environ.get('ATELIER_UPDATE_TOKEN'):
        return False
    data = json.loads(pending.read_bytes())
    request = Path(data['request'])
    if not request.resolve().is_relative_to(pending.parent.resolve()):
        raise ValueError('Invalid interrupted-update location.')
    helper = request.parent / ('AtelierUpdater.exe' if os.name == 'nt' else 'AtelierUpdater')
    detached([str(helper), '--recover', str(request), '--parent-pid', str(os.getpid())])
    return True
