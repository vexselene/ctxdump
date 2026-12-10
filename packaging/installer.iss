; Inno Setup script. Built by packaging\build_windows.ps1 after the PyInstaller step.
#ifndef AppVersion
  #define AppVersion "1.2.2"
#endif

[Setup]
AppId={{A6B87C80-A25D-4F57-90E2-146AFC2B25F7}
AppName=ctxdump
AppVersion={#AppVersion}
AppPublisher=ctxdump
DefaultDirName={autopf}\ctxdump
DefaultGroupName=ctxdump
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=ctxdump-setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\ctxdump.exe
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=..\packaging\icons\ctxdump.ico

[Tasks]
Name: "folderverb"; Description: "Add ""Open with ctxdump"" to the folder right-click menu"; GroupDescription: "Explorer:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\ctxdump\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ctxdump"; Filename: "{app}\ctxdump.exe"
Name: "{group}\Uninstall ctxdump"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ctxdump"; Filename: "{app}\ctxdump.exe"; Tasks: desktopicon

[Registry]
; Right-click a folder -> Open with ctxdump (HKA is the current user for a per-user install).
Root: HKA; Subkey: "Software\Classes\Directory\shell\ctxdump"; ValueType: string; ValueName: ""; ValueData: "Open with ctxdump"; Flags: uninsdeletekey; Tasks: folderverb
Root: HKA; Subkey: "Software\Classes\Directory\shell\ctxdump"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\ctxdump.exe"; Tasks: folderverb
Root: HKA; Subkey: "Software\Classes\Directory\shell\ctxdump\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ctxdump.exe"" --gui ""%1"""; Tasks: folderverb
; ...and right-click the empty space inside a folder window.
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\ctxdump"; ValueType: string; ValueName: ""; ValueData: "Open with ctxdump"; Flags: uninsdeletekey; Tasks: folderverb
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\ctxdump"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\ctxdump.exe"; Tasks: folderverb
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\ctxdump\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ctxdump.exe"" --gui ""%V"""; Tasks: folderverb

[Run]
Filename: "{app}\ctxdump.exe"; Description: "Start ctxdump now"; Flags: nowait postinstall skipifsilent