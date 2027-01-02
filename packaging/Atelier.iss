; Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
#define AppName "Atelier"
#ifndef AppVersion
  #error AppVersion must be supplied by the build pipeline
#endif
#define AppPublisher "Atelier"
#define AppExeName "Atelier.exe"

; Direct compiler invocations must reject incomplete tool staging too. scripts/build.py stages
; these from toolchain/tools.lock.json (tests/test_packaging.py keeps this list in sync).
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\UAssetTool.exe")
  #error Required tool missing: Tools\UAssetTool.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\AtelierNative\AtelierNative.exe")
  #error Required tool missing: Tools\AtelierNative\AtelierNative.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\AtelierNative\CUE4Parse-Natives.dll")
  #error Required tool missing: Tools\AtelierNative\CUE4Parse-Natives.dll. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\AtelierNative\oo2core_9_win64.dll")
  #error Required tool missing: Tools\AtelierNative\oo2core_9_win64.dll. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\AtelierAudioTools\AtelierAudioTools.exe")
  #error Required tool missing: Tools\AtelierAudioTools\AtelierAudioTools.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\retoc\retoc-rivals-cli.exe")
  #error Required tool missing: Tools\retoc\retoc-rivals-cli.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\shaders\retoc-rivals-cli.exe")
  #error Required tool missing: Tools\shaders\retoc-rivals-cli.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\shaders\oo2core_9_win64.dll")
  #error Required tool missing: Tools\shaders\oo2core_9_win64.dll. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\texconv.exe")
  #error Required tool missing: Tools\texconv.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\audio\vgmstream-cli.exe")
  #error Required tool missing: Tools\audio\vgmstream-cli.exe. Run scripts/build.py
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\dist\Atelier\Tools\MarvelRivalsCharacterIDs.md")
  #error Required tool missing: Tools\MarvelRivalsCharacterIDs.md. Run scripts/build.py
#endif

[Setup]
; This script lives in packaging/; every Source path is relative to the repository root.
SourceDir=..
AppId={{2E25ABE9-E3D5-4ABA-9E50-725BA75185AF}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=Atelier {#AppVersion}
VersionInfoVersion={#AppVersion}
SetupIconFile=icon.ico
LicenseFile=LICENSE
ArchitecturesAllowed=x64compatible
MinVersion=10.0
AppPublisher={#AppPublisher}
AppPublisherURL=https://github.com/clownfetus/Atelier
DefaultDirName={localappdata}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=AtelierSetup
Compression=lzma2
SolidCompression=yes
; Native controls retain keyboard, screen-reader, high-contrast and DPI support.
; Use the plain generated artwork until the page-specific accents are loaded (scripts/installer_art.py).
WizardStyle=modern dynamic windows11 hidebevels
WizardSizePercent=125,125
DisableWelcomePage=no
WizardBackColor=#F4F6F8
WizardBackColorDynamicDark=#0D151F
WizardImageFile=gui\brand\installer\wizard-light.png
WizardImageFileDynamicDark=gui\brand\installer\wizard-dark.png
WizardImageBackColor=#F4F6F8
WizardImageBackColorDynamicDark=#0D151F
WizardSmallImageFile=gui\brand\installer\wizard-mark.png
WizardSmallImageFileDynamicDark=gui\brand\installer\wizard-mark.png
WizardSmallImageBackColor=#F4F6F8
WizardSmallImageBackColorDynamicDark=#0D151F
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=no
SetupMutex=AtelierSetupMutex
UninstallDisplayIcon={app}\{#AppExeName}
; An upgrade keeps the exe's path, so Explorer keeps showing its cached icon; this asks it to
; refresh at the end of setup so a redrawn mark reaches existing shortcuts.
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[LangOptions]
DialogFontName=Segoe UI
DialogFontSize=10
WelcomeFontName=Segoe UI
WelcomeFontSize=20

[Messages]
WelcomeLabel1=Welcome to Atelier
WelcomeLabel2=Your workspace for Marvel Rivals mods.%n%nCreate textures, shape materials, and bring your ideas into the game.%n%nSetup will install Atelier {#AppVersion} and its editing tools for your Windows account.
WizardSelectDir=Give Atelier a home
SelectDirDesc=Choose where to install your workspace.
WizardSelectTasks=Make yourself at home
SelectTasksDesc=Choose your shortcuts.
WizardReady=Ready to install Atelier
ReadyLabel1=Your workspace is ready to be installed. Review the details below, then choose Install.
WizardInstalling=Setting up your workspace
InstallingLabel=Installing Atelier and its editing tools. Your workspace will be ready shortly.
FinishedHeadingLabel=Atelier is ready
FinishedLabelNoIcons=Your workspace is installed.%n%nOpen Atelier to find your game and start creating.
FinishedLabel=Your workspace is installed.%n%nOpen Atelier to find your game and start creating.
BeveledLabel=Atelier  /  {#AppVersion}

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

; Every source is listed by name -- never "dist\Atelier\*". Running dist\Atelier\Atelier.exe to test
; a build writes assets\, _cache\ and mr_config.json beside it, and a wildcard would ship them.
; Tools entries mirror toolchain/tools.lock.json via stage_tools.py (tests/test_packaging.py checks
; both stay in sync). None carries skipifsourcedoesntexist on purpose: a missing tool fails the
; compile instead of producing an installer without UAssetTool (TRIAGE #39).
; Mappings and AES_KEY.txt are game-derived and never ship; the app fetches both on first run.
[Files]
Source: "dist\installer-runtime.sha256"; Flags: dontcopy
Source: "gui\brand\installer\wizard-welcome-light.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-welcome-dark.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-update-light.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-update-dark.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-repair-light.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-repair-dark.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-installing.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-finished-light.png"; Flags: dontcopy
Source: "gui\brand\installer\wizard-finished-dark.png"; Flags: dontcopy
Source: "dist\Atelier\_internal\*"; DestDir: "{code:StagedRuntimeDir}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\Atelier\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\Atelier\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\Atelier\Tools\UAssetTool.exe"; DestDir: "{app}\Tools"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\AtelierNative.exe"; DestDir: "{app}\Tools\AtelierNative"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\CUE4Parse-Natives.dll"; DestDir: "{app}\Tools\AtelierNative"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oo2core_9_win64.dll"; DestDir: "{app}\Tools\AtelierNative"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\dxc.exe"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\dxcompiler.dll"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\dxil.dll"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\LICENSE-LLVM.txt"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\LICENSE-MS.txt"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierNative\oracle\LICENSE-MIT.txt"; DestDir: "{app}\Tools\AtelierNative\oracle"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierAudioTools\AtelierAudioTools.exe"; DestDir: "{app}\Tools\AtelierAudioTools"; Flags: ignoreversion
Source: "dist\Atelier\Tools\AtelierAudioTools\licenses\*"; DestDir: "{app}\Tools\AtelierAudioTools\licenses"; Flags: ignoreversion
Source: "dist\Atelier\Tools\asset-repair\AtelierAssetRepair.exe"; DestDir: "{app}\Tools\asset-repair"; Flags: ignoreversion
Source: "dist\Atelier\Tools\asset-repair\licenses\*"; DestDir: "{app}\Tools\asset-repair\licenses"; Flags: ignoreversion
Source: "dist\Atelier\Tools\retoc\retoc-rivals-cli.exe"; DestDir: "{app}\Tools\retoc"; Flags: ignoreversion
Source: "dist\Atelier\Tools\shaders\retoc-rivals-cli.exe"; DestDir: "{app}\Tools\shaders"; Flags: ignoreversion
Source: "dist\Atelier\Tools\shaders\build-inputs.json"; DestDir: "{app}\Tools\shaders"; Flags: ignoreversion
Source: "dist\Atelier\Tools\shaders\licenses\*"; DestDir: "{app}\Tools\shaders\licenses"; Flags: ignoreversion
Source: "dist\Atelier\Tools\shaders\oo2core_9_win64.dll"; DestDir: "{app}\Tools\shaders"; Flags: ignoreversion
Source: "dist\Atelier\Tools\texconv.exe"; DestDir: "{app}\Tools"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\vgmstream-cli.exe"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\avcodec-vgmstream-63.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\avformat-vgmstream-63.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\avutil-vgmstream-61.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\libcelt-0061.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\libcelt-0110.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\libmpg123-0.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\libspeex-1.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\libvorbis.dll"; DestDir: "{app}\Tools\audio"; Flags: ignoreversion
Source: "dist\Atelier\Tools\audio\licenses\*"; DestDir: "{app}\Tools\audio\licenses"; Flags: ignoreversion
; Versions of the shipped tools, for the in-app tool updater (Settings > Tools).
Source: "dist\Atelier\Tools\tools.json"; DestDir: "{app}\Tools"; Flags: ignoreversion
Source: "dist\Atelier\Tools\THIRD_PARTY_TOOLS.md"; DestDir: "{app}\Tools"; Flags: ignoreversion
; A seed only: browse._fetch_char_data writes fetched IDs back into it, so never overwrite.
Source: "dist\Atelier\Tools\MarvelRivalsCharacterIDs.md"; DestDir: "{app}\Tools"; Flags: onlyifdoesntexist uninsneveruninstall
; Ship the complete publisher template in every installer. It is staged privately,
; never committed. Missing either half must fail the build instead of reaching users.
Source: "dist\Atelier\Tools\Galacta\GAL_ConfigTemplate.uasset"; DestDir: "{app}\Tools\Galacta"; Flags: ignoreversion
Source: "dist\Atelier\Tools\Galacta\GAL_ConfigTemplate.uexp"; DestDir: "{app}\Tools\Galacta"; Flags: ignoreversion
; Verify before Setup commits its uninstall log. Activate only after Setup succeeds.
Source: "dist\Atelier\{#AppExeName}"; DestDir: "{app}"; DestName: "Atelier.next.exe"; Check: UseStandardRuntime; Flags: ignoreversion; AfterInstall: VerifyRuntime
Source: "dist\AtelierInstallerAlt.exe"; DestDir: "{app}"; DestName: "Atelier.next.exe"; Check: UseAlternateRuntime; Flags: ignoreversion; AfterInstall: VerifyRuntime

; User data lives beside the exe. These are never installed, never deleted by an upgrade, and
; uninsneveruninstall keeps even an uninstall from removing them.
[Dirs]
Name: "{app}\assets\projects"; Flags: uninsneveruninstall
Name: "{app}\assets\exported"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

; THE RULE: only list a folder the installer owns outright and the app never writes to. NEVER
; "{app}", "{app}\Tools" or anything under assets\ -- user data lives in {app} (assets\projects,
; assets\exported, _cache, mr_config.json, Tools\Mappings, Tools\AES_KEY.txt) and a wipe of a
; parent deletes every project the user has ever made. tests/test_packaging.py enforces this list.
;   Tools\AtelierNative       built by scripts/toolchain.py, shipped whole
;   Tools\retoc               upstream retoc; the in-app tool updater keeps its rollback copy inside
;   Tools\AtelierMesh, Tools\AtelierAnimation, Tools\AtelierImport, Tools\retoc-rivals-cli
;                             retired layouts (merged into AtelierNative / retoc); nothing reads them
; Keep the previous app's UAssetGUI and DXC files until the new runtime activates.
; Other Tools\shaders files stay in place or are overwritten by name above.
; Mappings must never be listed.
[InstallDelete]
; Installed copies use Setup for later upgrades. The inventory describes the portable ZIP layout.
Type: files; Name: "{app}\Atelier.update.json"
Type: filesandordirs; Name: "{app}\Tools\AtelierNative"
Type: filesandordirs; Name: "{app}\Tools\retoc"
Type: filesandordirs; Name: "{app}\Tools\AtelierMesh"
Type: filesandordirs; Name: "{app}\Tools\AtelierAnimation"
Type: filesandordirs; Name: "{app}\Tools\AtelierImport"
Type: filesandordirs; Name: "{app}\Tools\retoc-rivals-cli"

; Both runtime directories and the atomically installed executable are application-owned.
[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\_internal-alt"
Type: files; Name: "{app}\{#AppExeName}"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Check: RuntimeActivated; Flags: nowait postinstall

[Code]
var
  StageAlternate, RuntimeVerified, Activated: Boolean;
  PlainInstallerHeader: TBitmap;

function AtelierMoveFile(Source, Destination: String; Flags: DWORD): BOOL;
  external 'MoveFileExW@kernel32.dll stdcall';

function RuntimeDir(Alternate: Boolean): String;
begin
  if Alternate then
    Result := ExpandConstant('{app}\_internal-alt')
  else
    Result := ExpandConstant('{app}\_internal');
end;

function SelectStagedRuntime: String;
var
  Executable: String;
  Major, Minor, Revision, Build: Word;
begin
  Result := '';
  Executable := ExpandConstant('{app}\{#AppExeName}');
  StageAlternate := FileExists(Executable);
  if not StageAlternate then Exit;
  // The executable identifies its own runtime. Legacy builds use _internal.
  if GetVersionComponents(Executable, Major, Minor, Revision, Build) then
    StageAlternate := Build <> 1
  else if DirExists(RuntimeDir(True)) then
    Result := 'Could not identify the current Atelier runtime. Close Atelier and try the update again.';
end;

function UseAlternateRuntime: Boolean;
begin
  Result := StageAlternate;
end;

function UseStandardRuntime: Boolean;
begin
  Result := not StageAlternate;
end;

function StagedRuntimeDir(Param: String): String;
begin
  Result := RuntimeDir(UseAlternateRuntime);
end;

function MatchesRuntimeHash(Path, Expected: String): Boolean;
begin
  Result := FileExists(Path);
  if Result then
    Result := CompareText(GetSHA256OfFile(Path), Expected) = 0;
end;

procedure VerifyRuntime;
var
  Manifest: TArrayOfString;
  Runtime, Name: String;
  Index: Integer;
begin
  Runtime := StagedRuntimeDir('');
  ExtractTemporaryFile('installer-runtime.sha256');
  if not LoadStringsFromFile(ExpandConstant('{tmp}\installer-runtime.sha256'), Manifest) then
    RaiseException('Could not read the staged runtime manifest.');
  if GetArrayLength(Manifest) < 3 then
    RaiseException('The staged runtime manifest is incomplete.');
  Index := 0;
  if StageAlternate then Index := 1;
  if not MatchesRuntimeHash(ExpandConstant('{app}\Atelier.next.exe'), Manifest[Index]) then
    RaiseException('The staged Atelier executable failed verification.');
  for Index := 2 to GetArrayLength(Manifest) - 1 do begin
    Name := Copy(Manifest[Index], 66, MaxInt);
    StringChangeEx(Name, '/', '\', True);
    if not MatchesRuntimeHash(AddBackslash(Runtime) + Name, Copy(Manifest[Index], 1, 64)) then
      RaiseException('A staged runtime file failed verification: ' + Name);
  end;
  RuntimeVerified := True;
end;

procedure RemoveRetiredTool(Name: String);
var
  Path: String;
begin
  Path := ExpandConstant(Name);
  if FileExists(Path) and not DeleteFile(Path) then
    Log('Could not remove the retired tool: ' + Path);
end;

procedure ActivateRuntime;
var
  PreviousRuntime: String;
begin
  // Inno can offer to skip a failed file copy. Never activate an unchecked runtime.
  if not RuntimeVerified then
    RaiseException('The staged Atelier runtime could not be verified. Run Setup again.');
  // Same-directory replacement with MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH.
  // Inno's ordinary file replacement deletes the destination before renaming.
  if not AtelierMoveFile(ExpandConstant('{app}\Atelier.next.exe'), ExpandConstant('{app}\{#AppExeName}'), $00000009) then
    RaiseException('Could not activate the update. Close Atelier and try again.');
  Activated := True;
  Log('Activated Atelier with runtime ' + StagedRuntimeDir(''));

  RemoveRetiredTool('{app}\Tools\UAssetGUI.exe');
  RemoveRetiredTool('{app}\Tools\shaders\dxc.exe');
  RemoveRetiredTool('{app}\Tools\shaders\dxcompiler.dll');
  RemoveRetiredTool('{app}\Tools\shaders\dxil.dll');

  PreviousRuntime := RuntimeDir(not StageAlternate);
  if DirExists(PreviousRuntime) then
    if not DelTree(PreviousRuntime, True, True, True) then
      Log('Could not remove the previous runtime: ' + PreviousRuntime);
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step = ssPostInstall then begin
    // Setup has saved its uninstall log. It can no longer roll back staged files.
    try
      ActivateRuntime;
    except
      if not Activated then
        SuppressibleMsgBox(GetExceptionMessage, mbError, MB_OK, IDOK);
      Log(GetExceptionMessage);
    end;
  end;
end;

function RuntimeActivated: Boolean;
begin
  Result := Activated;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if not Activated then Result := 1;
end;

procedure LoadInstallerArtwork(Image: TBitmapImage; FileName: String);
var
  Path: String;
  Artwork: TPngImage;
begin
  Path := ExpandConstant('{tmp}\') + FileName;
  if not FileExists(Path) then
    ExtractTemporaryFile(FileName);
  // Decode separately so an invalid PNG cannot replace the native fallback.
  Artwork := TPngImage.Create;
  try
    Artwork.LoadFromFile(Path);
    Image.PngImage := Artwork;
  finally
    Artwork.Free;
  end;
end;

function InstallerPlateFile(PageName: String): String;
begin
  if IsDarkInstallMode then
    Result := 'wizard-' + PageName + '-dark.png'
  else
    Result := 'wizard-' + PageName + '-light.png';
end;

function WelcomePlate(Executable: String): String;
var
  Major, Minor, Revision, Build: Word;
begin
  Result := 'welcome';
  // The fourth component identifies the active runtime slot, not the release.
  if GetVersionComponents(Executable, Major, Minor, Revision, Build) then begin
    if Format('%d.%d.%d', [Major, Minor, Revision]) = '{#AppVersion}' then
      Result := 'repair'
    else
      Result := 'update';
  end;
end;

procedure UpdateInstallerArtwork(Page: Integer);
var
  Header: TBitmap;
begin
  try
    // /SILENT still displays progress, so always decorate the Installing page.
    if Page = wpInstalling then begin
      if PlainInstallerHeader <> nil then Exit;
      Header := TBitmap.Create;
      try
        Header.Assign(WizardForm.WizardSmallBitmapImage.Bitmap);
        LoadInstallerArtwork(WizardForm.WizardSmallBitmapImage, 'wizard-installing.png');
        PlainInstallerHeader := Header;
        Header := nil;
      finally
        if Header <> nil then Header.Free;
      end;
      Exit;
    end;

    // Other inner pages share this control and keep the native mark alone.
    if PlainInstallerHeader <> nil then begin
      WizardForm.WizardSmallBitmapImage.Bitmap := PlainInstallerHeader;
      PlainInstallerHeader.Free;
      PlainInstallerHeader := nil;
    end;

    if WizardSilent then Exit;
    if Page = wpWelcome then
      LoadInstallerArtwork(WizardForm.WizardBitmapImage, InstallerPlateFile(WelcomePlate(ExpandConstant('{app}\{#AppExeName}'))))
    else if (Page = wpFinished) and Activated then
      LoadInstallerArtwork(WizardForm.WizardBitmapImage2, InstallerPlateFile('finished'));
  except
    Log('Could not display Atelier installer artwork: ' + GetExceptionMessage);
  end;
end;

procedure DeinitializeSetup;
begin
  if PlainInstallerHeader <> nil then
    PlainInstallerHeader.Free;
end;

procedure CurPageChanged(Page: Integer);
begin
  if (Page = wpFinished) and not Activated then begin
    WizardForm.FinishedHeadingLabel.Caption := 'Atelier Setup could not finish';
    WizardForm.FinishedLabel.Caption := 'Close Atelier and run Setup again to finish the update.';
  end;
  UpdateInstallerArtwork(Page);
end;

// Atelier can outlive its window while background work finishes. Track the
// installed processes first, then ask their main windows to close normally.
// Wait for process exit before Restart Manager scans the files.
type
#if Ver < 0x07000000
  // Inno Setup 6 is a 32-bit process; version 7 adds native-width script types.
  TAtelierPointer = LongWord;
#else
  TAtelierPointer = NativeInt;
#endif
  TAtelierProcess = record
    Window: HWND;
    Process: THandle;
    ProcessId: DWORD;
  end;

var
  AtelierProcesses: array of TAtelierProcess;
  AtelierTargetExe: String;

function AtelierEnumProcesses(var FirstProcessId: DWORD; BufferBytes: DWORD; var BytesReturned: DWORD): BOOL;
  external 'K32EnumProcesses@kernel32.dll stdcall';
function AtelierEnumWindows(Callback: TAtelierPointer; Data: TAtelierPointer): BOOL;
  external 'EnumWindows@user32.dll stdcall';
function AtelierWindowProcess(Window: HWND; var ProcessId: DWORD): DWORD;
  external 'GetWindowThreadProcessId@user32.dll stdcall';
function AtelierWindowText(Window: HWND; Text: String; Count: Integer): Integer;
  external 'GetWindowTextW@user32.dll stdcall';
function AtelierOpenProcess(Access: DWORD; Inherit: BOOL; ProcessId: DWORD): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function AtelierProcessImage(Process: THandle; Flags: DWORD; Image: String; var Count: DWORD): BOOL;
  external 'QueryFullProcessImageNameW@kernel32.dll stdcall';
function AtelierPostClose(Window: HWND; Msg: UINT; WParam: TAtelierPointer; LParam: TAtelierPointer): BOOL;
  external 'PostMessageW@user32.dll stdcall';
function AtelierWait(Process: THandle; Milliseconds: DWORD): DWORD;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function AtelierCloseHandle(Handle: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

procedure RetainAtelierProcess(ProcessId: DWORD);
var
  Count: DWORD;
  Process: THandle;
  Image: String;
  Index: Integer;
  Retained: Boolean;
begin
  if ProcessId = 0 then Exit;
  // SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION; never PROCESS_TERMINATE.
  Process := AtelierOpenProcess($00101000, False, ProcessId);
  if Process = 0 then Exit;
  Retained := False;
  try
    Count := 32768;
    SetLength(Image, Count);
    if not AtelierProcessImage(Process, 0, Image, Count) then Exit;
    SetLength(Image, Count);
    if CompareText(ExpandFileName(Image), AtelierTargetExe) <> 0 then Exit;
    Index := GetArrayLength(AtelierProcesses);
    SetArrayLength(AtelierProcesses, Index + 1);
    AtelierProcesses[Index].Window := 0;
    AtelierProcesses[Index].Process := Process;
    AtelierProcesses[Index].ProcessId := ProcessId;
    Retained := True;
  finally
    if not Retained then AtelierCloseHandle(Process);
  end;
end;

function CollectAtelierProcesses: Boolean;
var
  ProcessIds: array of DWORD;
  BufferBytes, BytesReturned: DWORD;
  I: Integer;
begin
  Result := False;
  SetArrayLength(ProcessIds, 256);
  repeat
    BufferBytes := GetArrayLength(ProcessIds) * SizeOf(BytesReturned);
    // K32EnumProcesses writes DWORDs into the contiguous array starting at element zero.
    if not AtelierEnumProcesses(ProcessIds[0], BufferBytes, BytesReturned) then Exit;
    if BytesReturned < BufferBytes then Break;
    SetArrayLength(ProcessIds, GetArrayLength(ProcessIds) * 2);
  until False;
  for I := 0 to Integer(BytesReturned div SizeOf(BytesReturned)) - 1 do
    RetainAtelierProcess(ProcessIds[I]);
  Result := True;
end;

function CollectAtelierWindow(Window: HWND; Data: TAtelierPointer): BOOL;
var
  ProcessId: DWORD;
  Title: String;
  I: Integer;
begin
  Result := True;
  ProcessId := 0;
  AtelierWindowProcess(Window, ProcessId);
  for I := 0 to GetArrayLength(AtelierProcesses) - 1 do
    if (AtelierProcesses[I].ProcessId = ProcessId) and (AtelierProcesses[I].Window = 0) then begin
      SetLength(Title, 256);
      SetLength(Title, AtelierWindowText(Window, Title, 256));
      if Title = '{#AppName}' then AtelierProcesses[I].Window := Window;
      Exit;
    end;
end;

function CloseRunningAtelier: String;
var
  I, Poll: Integer;
  Window: HWND;
  ProcessId, WindowOwner, WaitResult: DWORD;
  AllExited: Boolean;
begin
  Result := '';
  // Preserve the documented command-line choice to leave applications alone.
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/NOCLOSEAPPLICATIONS') = 0 then Exit;
  AtelierTargetExe := ExpandFileName(ExpandConstant('{app}\{#AppExeName}'));
  SetArrayLength(AtelierProcesses, 0);
  try
    if not CollectAtelierProcesses then begin
      Result := 'Could not inspect running applications. Close Atelier and try again.';
      Exit;
    end;
    if GetArrayLength(AtelierProcesses) = 0 then Exit;
    if not AtelierEnumWindows(CreateCallback(@CollectAtelierWindow), 0) then begin
      Result := 'Could not inspect application windows. Close Atelier and try again.';
      Exit;
    end;
    if not WizardSilent then
      if SuppressibleMsgBox('Atelier must close before updating. Active jobs will be allowed to finish shutting down. Close Atelier now?',
          mbConfirmation, MB_YESNO, IDYES) <> IDYES then begin
        Result := 'Close Atelier when ready, then try the update again.';
        Exit;
      end;
    for I := 0 to GetArrayLength(AtelierProcesses) - 1 do begin
      if AtelierWait(AtelierProcesses[I].Process, 0) = 0 then Continue;
      ProcessId := AtelierProcesses[I].ProcessId;
      Window := AtelierProcesses[I].Window;
      if Window <> 0 then begin
        WindowOwner := 0;
        AtelierWindowProcess(Window, WindowOwner);
        if WindowOwner = ProcessId then begin
          if AtelierPostClose(Window, $0010, 0, 0) then
            Log(Format('Requested graceful close of %s (PID %d).', [AtelierTargetExe, ProcessId]))
          else begin
            // The app can destroy its window between the owner check and WM_CLOSE.
            WindowOwner := 0;
            AtelierWindowProcess(Window, WindowOwner);
            if (WindowOwner = ProcessId) and (AtelierWait(AtelierProcesses[I].Process, 0) = $00000102) then begin
              Result := 'Could not request a normal Atelier shutdown. Close Atelier and try again.';
              Exit;
            end;
          end;
        end;
      end;
      Log(Format('Waiting for Atelier process (PID %d) to close.', [ProcessId]));
    end;
    // Retained process handles avoid confusing recycled PIDs with the old app.
    // One shared 90-second budget; a timeout aborts BEFORE any payload changes.
    for Poll := 1 to 900 do begin
      AllExited := True;
      for I := 0 to GetArrayLength(AtelierProcesses) - 1 do begin
        WaitResult := AtelierWait(AtelierProcesses[I].Process, 0);
        if WaitResult = $00000102 then
          AllExited := False
        else if WaitResult <> 0 then begin
          Result := 'Could not verify Atelier shutdown. Close Atelier and try again.';
          Exit;
        end;
      end;
      if AllExited then begin
        Log('Atelier completed graceful shutdown before the Restart Manager scan.');
        Exit;
      end;
      Sleep(100);
    end;
    Result := 'Atelier is still running after 90 seconds. Finish any active work, close Atelier and try the update again.';
  finally
    for I := 0 to GetArrayLength(AtelierProcesses) - 1 do
      AtelierCloseHandle(AtelierProcesses[I].Process);
    SetArrayLength(AtelierProcesses, 0);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Staging: String;
begin
  Result := SelectStagedRuntime;
  if Result <> '' then Exit;
  Result := CloseRunningAtelier;
  if Result <> '' then Exit;
  // A retry starts with an empty inactive slot. Never remove the live runtime here.
  Staging := StagedRuntimeDir('');
  if DirExists(Staging) then
    if not DelTree(Staging, True, True, True) then
      Result := 'Could not clear the staging folder. Close Atelier and try the update again.';
end;
