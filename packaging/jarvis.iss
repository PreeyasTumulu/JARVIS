; The installer: one file, no administrator, everything in one folder of your own (ADR-181).
; Built by scripts/build_installer.py, which passes Version, Payload, and Out.

#ifndef Version
  #error Build it with scripts/build_installer.py
#endif

[Setup]
AppId={{6A1B1C52-3B7E-4B55-9C0E-5E0C4D0E57A1}
AppName=Jarvis
AppVersion={#Version}
AppVerName=Jarvis {#Version}
AppPublisher=Preeyas Tumulu
AppPublisherURL=https://github.com/PreeyasTumulu/JARVIS
AppSupportURL=https://github.com/PreeyasTumulu/JARVIS/issues
DefaultDirName={localappdata}\Programs\Jarvis
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.22000
OutputDir={#Out}
OutputBaseFilename=JarvisSetup-{#Version}
VersionInfoVersion={#Version}
VersionInfoProductName=Jarvis
VersionInfoDescription=Jarvis Setup
SetupIconFile={#Payload}\jarvis.ico
UninstallDisplayIcon={app}\jarvis.ico
UninstallDisplayName=Jarvis
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
SetupLogging=yes
SetupMutex=JarvisSetup

[Messages]
WelcomeLabel1=Jarvis for Windows
WelcomeLabel2=Jarvis listens, answers, and works in your apps, on this PC and not in the cloud.%n%nThis fetches Python and the parts Jarvis needs, about 320 MB, into your own folder. It needs no administrator.%n%nAfterwards Jarvis shows which models fit this PC and asks before it downloads them.
FinishedLabel=Jarvis is installed. The next page asks which model this PC should use.

[Tasks]
Name: startup; Description: "Start Jarvis when Windows starts (it then listens for ""Hey Jarvis"", on this PC only)"

[InstallDelete]
Type: filesandordirs; Name: "{app}\src"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Jarvis"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m jarvis open"; WorkingDir: "{app}"; IconFilename: "{app}\jarvis.ico"; HotKey: ctrl+alt+o; Comment: "Jarvis, your local assistant"
Name: "{userstartup}\Jarvis"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m jarvis serve --tray --wake"; WorkingDir: "{app}"; IconFilename: "{app}\jarvis.ico"; Tasks: startup

[Run]
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m jarvis serve --tray --wake"; WorkingDir: "{app}"; Description: "Start Jarvis"; Flags: postinstall nowait; Check: Ready

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\cache"
Type: filesandordirs; Name: "{app}\src"
Type: files; Name: "{app}\config\machine.toml"
Type: files; Name: "{userstartup}\Jarvis.lnk"

[Code]
var
  PackagesThere: Boolean;

function Ready: Boolean;
begin
  Result := PackagesThere;
end;

function AskToLeave(App: String): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if FileExists(App + '\.venv\Scripts\python.exe') then
    if Exec(App + '\.venv\Scripts\python.exe', '-m jarvis quit', App, SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code = 0;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not AskToLeave(ExpandConstant('{app}')) then
    Result := 'Jarvis is still running. Choose Quit Jarvis in its menu next to the clock, then try again.';
end;

procedure Heard(const Line: String; const Error, FirstLine: Boolean);
begin
  Log(Line);
  if Trim(Line) <> '' then
    WizardForm.FilenameLabel.Caption := Trim(Line);
end;

procedure GetPackages;
var
  Code: Integer;
  Again: Boolean;
begin
  WizardForm.StatusLabel.Caption := 'Fetching Python and the packages. This takes a few minutes.';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  repeat
    Code := 1;
    if not ExecAndLogOutput(ExpandConstant('{cmd}'), '/c packages.cmd', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code, @Heard) then
      Code := 1;
    PackagesThere := Code = 0;
    Again := False;
    if not PackagesThere then
      Again := SuppressibleMsgBox('The packages could not be fetched. Is this PC online? If a program such as Claude uses Jarvis, close it first.',
        mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
  until not Again;
  WizardForm.ProgressGauge.Style := npbstNormal;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    GetPackages;
end;

function GetCustomSetupExitCode: Integer;
begin
  if PackagesThere then Result := 0 else Result := 20;
end;

function InitializeUninstall: Boolean;
begin
  Result := AskToLeave(ExpandConstant('{app}'));
  if not Result then
    SuppressibleMsgBox('Jarvis is still running. Choose Quit Jarvis in its menu next to the clock, then try again.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  Data := ExpandConstant('{localappdata}\Jarvis');
  if DirExists(Data) then
    if SuppressibleMsgBox('Delete what Jarvis remembers too? These are your contacts'' names, notes, history, and the speech models, in ' + Data + '. This cannot be undone.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    begin
      DelTree(Data, True, True, True);
      DelTree(ExpandConstant('{app}'), True, True, True);
    end;
end;
