; Inno Setup script. Built in CI from the PyInstaller folder in dist\LinMacro.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E0B7C1A-6F4E-4C4B-9C2A-3D5F2B7A9E11}
AppName=LinMacro
AppVersion={#AppVersion}
AppPublisher=Macro Tool contributors
AppPublisherURL=https://github.com/YatoVoid/Macro-Tool
AppSupportURL=https://github.com/YatoVoid/Macro-Tool/issues
DefaultDirName={autopf}\LinMacro
DefaultGroupName=LinMacro
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\out
OutputBaseFilename=LinMacro-Setup
SetupIconFile=..\..\build\icon.ico
UninstallDisplayIcon={app}\LinMacro.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\dist\LinMacro\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\..\dist\linmacro-cli.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\LinMacro"; Filename: "{app}\LinMacro.exe"
Name: "{autodesktop}\LinMacro"; Filename: "{app}\LinMacro.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LinMacro.exe"; Description: "Start LinMacro"; Flags: nowait postinstall skipifsilent
