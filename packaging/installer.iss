; Inno Setup script for formatnt-<ver>-setup.exe: a per-user install (no admin prompt) of the one-folder app + FFmpeg.
;   iscc /DAppVersion=1.3.0 /DSourceDir=..\release\formatnt /DOutputDir=..\release packaging\installer.iss
; SourceDir is the PyInstaller output (formatnt.exe + _internal\), with ffmpeg\ copied in beside them.

#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\formatnt"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
; Never change AppId: it's how upgrades find the existing install.
AppId={{7A5C2F0E-3B8D-4E61-9A47-F0D2C1B8E5A3}
AppName=formatnt
AppVersion={#AppVersion}
AppVerName=formatnt {#AppVersion}
AppPublisher=skrunkleVEVO
AppPublisherURL=https://github.com/skrunkleVEVO/FormatNT
AppSupportURL=https://github.com/skrunkleVEVO/FormatNT/issues
; Per-user: installs to %LOCALAPPDATA%\Programs\formatnt with no UAC prompt, like VS Code or Discord
PrivilegesRequired=lowest
DefaultDirName={autopf}\formatnt
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=formatnt-{#AppVersion}-setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\formatnt.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; An upgrade closes a running formatnt first instead of failing on locked files
CloseApplications=force
VersionInfoVersion={#AppVersion}
VersionInfoDescription=formatnt setup

[Tasks]
Name: desktopicon; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Drop files left over from the previous version's bundle
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\formatnt"; Filename: "{app}\formatnt.exe"
Name: "{autodesktop}\formatnt"; Filename: "{app}\formatnt.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\formatnt.exe"; Description: "Launch formatnt"; Flags: nowait postinstall skipifsilent

; Settings and presets in %APPDATA%\formatnt and outputs in Downloads\formatnt are left alone on uninstall.
