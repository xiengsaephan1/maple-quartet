[Setup]
AppId={{7D2D59AB-76AC-44F2-BB92-E9C3397FE4AA}
AppName=Maple Quartet
AppVersion=0.1.0-alpha.2
AppPublisher=Maple Quartet
DefaultDirName={localappdata}\Programs\MapleQuartet
DefaultGroupName=Maple Quartet
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=MapleQuartet-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\MapleQuartet.exe
LicenseFile=..\LICENSE

[Files]
Source: "..\dist\MapleQuartet\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\VALIDATION.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Maple Quartet"; Filename: "{app}\MapleQuartet.exe"

[Run]
Filename: "{app}\MapleQuartet.exe"; Description: "Open Maple Quartet research prerelease"; Flags: nowait postinstall skipifsilent
