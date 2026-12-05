; Інсталятор BANNER LAB (Inno Setup 6). Версію передає збірка: ISCC /DAppVersion=1.5.0 build_installer.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6B7E2C1A-4D5F-4A8B-9C3E-0BA11E2AB001}
AppName=BANNER LAB
AppVersion={#AppVersion}
AppVerName=BANNER LAB {#AppVersion}
AppPublisher=BANNER LAB
DefaultDirName={localappdata}\Programs\BannerLab
DefaultGroupName=BANNER LAB
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=BannerLab_Setup
SetupIconFile=assets\banner_lab.ico
UninstallDisplayIcon={app}\BannerLab.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes

[Languages]
Name: "ua"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[Files]
Source: "dist\BannerLab\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BANNER LAB"; Filename: "{app}\BannerLab.exe"
Name: "{autodesktop}\BANNER LAB"; Filename: "{app}\BannerLab.exe"

[Run]
Filename: "{app}\BannerLab.exe"; Description: "Запустити BANNER LAB"; Flags: nowait postinstall skipifsilent
