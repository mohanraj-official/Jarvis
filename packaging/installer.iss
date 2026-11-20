; JARVIS per-user installer (prompt 18 §8.3). No administrator rights needed.
; Build: ISCC.exe /DAppVersion=<version> /DSourceDir=<dist\JARVIS> /DOutputDir=<folder> packaging\installer.iss
; (scripts\build_release.ps1 passes these.)

#ifndef AppVersion
  #error AppVersion is required (/DAppVersion=x.y.z)
#endif
#ifndef SourceDir
  #define SourceDir "..\build\dist\JARVIS"
#endif
#ifndef OutputDir
  #define OutputDir "..\build\release"
#endif

[Setup]
AppId={{7A8C2E4B-5D1F-4F3A-9B6E-2C0D8E1A4F57}
AppName=JARVIS
AppVersion={#AppVersion}
AppVerName=JARVIS {#AppVersion}
AppPublisher=JARVIS (personal project)
DefaultDirName={localappdata}\Programs\JARVIS
DefaultGroupName=JARVIS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir={#OutputDir}
OutputBaseFilename=JARVIS-{#AppVersion}-setup
SetupIconFile=jarvis.ico
UninstallDisplayIcon={app}\jarvis.exe
UninstallDisplayName=JARVIS {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
InfoBeforeFile=install_notes.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start JARVIS when I sign in to Windows (in the tray)"; Flags: unchecked

[Files]
; Read-only on disk (prompt 18 §10): JARVIS never writes to its program folder.
Source: "{#SourceDir}\*"; DestDir: "{app}"; Attribs: readonly; Flags: ignoreversion recursesubdirs createallsubdirs overwritereadonly uninsremovereadonly

[Icons]
Name: "{autoprograms}\JARVIS"; Filename: "{app}\jarvis.exe"; Comment: "Your personal AI assistant"
Name: "{autodesktop}\JARVIS"; Filename: "{app}\jarvis.exe"; Tasks: desktopicon

[Registry]
; The same value the app's own "Start JARVIS when I sign in" switch uses (core/autostart.py).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "JARVIS"; ValueData: """{app}\jarvis.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\jarvis.exe"; Description: "Start JARVIS now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then  { also when it was switched on from Settings }
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'JARVIS');
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\JARVIS');
    if DirExists(DataDir) and not UninstallSilent() then
      if MsgBox('Also delete your JARVIS data?' + #13#10#13#10 +
                'This removes your chats, memories, settings and downloaded models in:' + #13#10 +
                DataDir + #13#10#13#10 + 'Choose No to keep them for a later install.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
