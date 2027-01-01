# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Assemble a release only from artifacts that passed every platform gate."""
import argparse,hashlib,json,os,re,shutil,subprocess,zipfile
from pathlib import Path
import release_screenshots
import toolchain
from verify_portable import verify as verify_portable

ROOT=Path(__file__).resolve().parents[1]

def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def one(root,suffix):
    found=[p for p in root.rglob('*') if p.is_file() and p.as_posix().endswith(suffix)]
    if len(found)!=1:raise RuntimeError(f'Expected one {suffix} beneath {root}, got {len(found)}')
    return found[0]

def load(path):return json.loads(path.read_text(encoding='utf-8'))

def backend(path):
    data=load(path);rows=data['results']
    if not rows or any(row['exit_code'] for row in rows):raise RuntimeError(f'Backend gate failed: {path}')
    return {'suites':len(rows),'results':rows,'platform':data['platform'],'python':data['python']}

def browser(path):
    data=load(path)
    if not data.get('checks') or data.get('page_errors'):raise RuntimeError(f'UI gate failed: {path}')
    return data

def release_copy(root, version):
    # A partially migrated version is an error, not permission to mix files.
    # Watch both layouts later: an uncommitted deletion must not enable fallback.
    if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) is None:
        raise RuntimeError(f'Invalid release copy version: {version!r}')
    grouped = root / 'docs' / 'releases' / version
    canonical = {'RELEASE_NOTES.md': grouped / 'release-notes.md',
                 'DISCORD.md': grouped / 'discord.md'}
    legacy = {'RELEASE_NOTES.md': root / 'docs' / f'release-{version}.md',
              'DISCORD.md': root / 'docs' / f'discord-{version}.md'}
    candidates = [*canonical.values(), *legacy.values()]
    grouped_present = any(path.exists() or path.is_symlink() for path in canonical.values())
    selected = canonical if grouped_present else legacy
    missing = [path.name for path in selected.values() if not path.is_file()]
    if missing:
        problem = 'Incomplete grouped release copy' if grouped_present else 'Missing release copy'
        raise RuntimeError(f'{problem} for {version}: {", ".join(missing)}')
    return selected, [path.relative_to(root).as_posix() for path in candidates]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifacts',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();art=args.artifacts.resolve();out=args.output.resolve()
    if out.exists():raise RuntimeError('Use a new release output directory')
    version=(ROOT/'version').read_text().strip()
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    manifest=load(one(art/'windows-installer','installer-manifest.json'))
    inputs=load(ROOT/'tests/fixtures/installer'/f'release-{version}-inputs.json')
    if manifest['source_commit']!=commit or manifest['application_version']!=version:
        raise RuntimeError('Windows payload came from another source commit/version')
    installer=one(art/'windows-installer','AtelierSetup.exe')
    if sha(installer)!=manifest['installer_sha256'] or installer.stat().st_size!=manifest['installer_bytes']:
        raise RuntimeError('Windows installer does not match the verified manifest')
    linux=one(art/'linux-appimage',f'Atelier-{version}-x86_64.AppImage')
    portable=one(art/'windows-portable',f'Atelier-Windows-{version}.zip')
    portable_files=verify_portable(portable,manifest)
    screenshot_receipt=release_screenshots.verify(ROOT,version)
    copy_paths, copy_inputs = release_copy(ROOT, version)
    version_token = re.compile(rf'(?<![0-9.]){re.escape(version)}(?![0-9]|\.[0-9])')
    for name,path in copy_paths.items():
        copy=path.read_text(encoding='utf-8')
        if not version_token.search(copy):raise RuntimeError('Release copy is missing its version: '+name)
        if name=='DISCORD.md' and len(copy)>2000:raise RuntimeError('Discord paste exceeds 2000 characters')
    checks={
        'windows_backend':backend(one(art/'windows-backend-report','backend/results.json')),
        'windows_browser':browser(one(art/'windows-backend-report','browser/results.json')),
        'windows_frozen':browser(one(art/'windows-backend-report','frozen/results.json')),
        'linux_backend':backend(one(art/'linux-reports','backend/results.json')),
    }
    executable=next((item for item in manifest['files'] if item['path']=='Atelier.exe'),None)
    if not executable or checks['windows_frozen'].get('exe_sha256')!=executable['sha256']:
        raise RuntimeError('Frozen application report does not match the installer executable')
    for os_name in ['windows-2022','windows-2025']:
        data=load(one(art/f'installer-report-{os_name}','results.json'))
        if not data.get('ok') or data.get('page_errors') or data['installer_sha256']!=sha(installer):
            raise RuntimeError(f'Installer gate failed: {os_name}')
        if data.get('previous_installer_sha256')!=inputs['previous_windows_sha256']:
            raise RuntimeError(f'Windows upgrade gate did not use the pinned previous release: {os_name}')
        checks[f'installer_{os_name}']=data
    data=load(one(art/'linux-reports','appimage-smoke/results.json'))
    if not data.get('ok') or data['appimage_sha256']!=sha(linux):raise RuntimeError('Linux desktop gate failed')
    if data.get('previous_appimage_sha256')!=inputs['linux_seed_sha256']:
        raise RuntimeError('Linux upgrade gate did not use the pinned previous release')
    checks['linux_appimage']=data
    input_paths=['version','CHANGELOG.md','gui','atelier','main.py','window.py','io_lib.py',
                 'requirements.txt','requirements-build.txt','requirements-dev.txt',
                 'scripts','native','toolchain','packaging','images',
                 *copy_inputs,
                 f'tests/fixtures/installer/release-{version}-inputs.json']
    changed=subprocess.check_output(['git','status','--porcelain','--untracked-files=all','--',*input_paths],cwd=ROOT,text=True)
    if changed.strip():raise RuntimeError('Release inputs differ from committed HEAD; commit before packaging')
    corresponding_sources = toolchain.corresponding_sources(toolchain.load_lock(ROOT / 'toolchain/tools.lock.json'))
    out.mkdir(parents=True)
    for path in [installer,linux,portable]:shutil.copy2(path,out/path.name)
    for name,path in copy_paths.items():shutil.copy2(path,out/name)
    screenshots=out/f'Atelier-{version}-screenshots.zip'
    release_screenshots.archive(ROOT,version,screenshots)
    source=out/f'Atelier-{version}-source.zip'
    subprocess.run(['git','archive','--format=zip','--prefix=Atelier-source/','--output',str(source),commit],cwd=ROOT,check=True)
    with zipfile.ZipFile(source, 'a') as archive:
        for path, name in corresponding_sources:
            archive.write(path, name, compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(source) as archive:
        if archive.testzip():raise RuntimeError('Source archive failed integrity verification')
    assets=[out/installer.name,out/linux.name,out/portable.name,source,screenshots,
            *[out/name for name in copy_paths]]
    files=[{'name':p.name,'bytes':p.stat().st_size,'sha256':sha(p)} for p in assets]
    info={'version':version,'source_commit':commit,'workflow_url':f"https://github.com/{os.environ.get('GITHUB_REPOSITORY','clownfetus/Atelier')}/actions/runs/{os.environ.get('GITHUB_RUN_ID','local')}",
          'files':files,'checks':checks,'portable_files_verified':portable_files,
          'screenshots':screenshot_receipt,'game_appearance_verified':False,
          'linux_wine_workflows_verified':False,'release_state_at_build':'candidate'}
    verification=out/'VERIFICATION.json';verification.write_text(json.dumps(info,indent=2)+'\n',encoding='utf-8')
    (out/'SHA256SUMS.txt').write_text(''.join(f'{sha(p)}  {p.name}\n' for p in [*assets,verification]),encoding='utf-8')
    print(json.dumps({'version':version,'source_commit':commit,'files':files,'passed_gates':list(checks)},indent=2))

if __name__=='__main__':main()
