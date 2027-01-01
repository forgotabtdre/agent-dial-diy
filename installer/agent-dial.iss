; Built by package.ps1, which passes Version, Source and Output.
[Setup]
AppId={{6B3E2B0C-6C0B-4B57-9C0D-A6E2D1A1D146}
AppName=Agent Dial
AppVersion={#Version}
AppPublisher=Andres R.
DefaultDirName={localappdata}\Programs\Agent Dial
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Output}
OutputBaseFilename=Agent-Dial-Setup-{#Version}
SetupIconFile=..\bridge\agent-dial.ico
UninstallDisplayIcon={app}\Agent Dial.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Tasks]
Name: startup; Description: "Start Agent Dial when you sign in"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; The shortcut an earlier version put there would start a second copy.
Type: files; Name: "{userstartup}\Agent Dial.lnk"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Agent Dial"; Filename: "{app}\Agent Dial.exe"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Agent Dial"; ValueData: """{app}\Agent Dial.exe"""; Tasks: startup
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Agent Dial"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Agent Dial.exe"; Description: "Start Agent Dial"; Parameters: "--open"; Flags: postinstall nowait

[UninstallRun]
Filename: "{app}\Agent Dial.exe"; Parameters: "--quit"; RunOnceId: "Quit"; Flags: runhidden

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\Agent Dial.exe')) then
    Exec(ExpandConstant('{app}\Agent Dial.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
