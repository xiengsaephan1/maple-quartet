[Setup]
AppId={{7D2D59AB-76AC-44F2-BB92-E9C3397FE4AA}
AppName=Maple Quartet
AppVersion=0.1.0-alpha.3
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
Source: "..\build\dependencies\TesseractSetup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsOCR

[Icons]
Name: "{group}\Maple Quartet"; Filename: "{app}\MapleQuartet.exe"

[Run]
Filename: "{tmp}\TesseractSetup.exe"; Parameters: "/S /D={localappdata}\Programs\MapleQuartetOCR"; StatusMsg: "Installing the OCR runtime required for LD monitoring..."; Flags: waituntilterminated; Check: NeedsOCR
Filename: "{app}\MapleQuartet.exe"; Description: "Open Maple Quartet"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsOCR: Boolean;
begin
  Result := not FileExists(ExpandConstant('{pf64}\Tesseract-OCR\tesseract.exe')) and
            not FileExists(ExpandConstant('{localappdata}\Programs\MapleQuartetOCR\tesseract.exe'));
end;
