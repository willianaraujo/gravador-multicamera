; Instalador do Gravador Multicamera (Inno Setup 6)
; Installer for Gravador Multicamera (Inno Setup 6)
; Compile com / build with:  iscc /DAppVersion=1.0.0 installer\gravador-multicamera.iss

#define AppName "Gravador Multicâmera"
#define AppExe "GravadorMulticamera.exe"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{C2E74B7D-3E9D-4425-A0DB-1DB42323BAB8}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Willian Kleber Araujo
AppPublisherURL=https://github.com/willianaraujo/gravador-multicamera
AppSupportURL=https://github.com/willianaraujo/gravador-multicamera/issues
AppUpdatesURL=https://github.com/willianaraujo/gravador-multicamera/releases
DefaultDirName={autopf}\Gravador Multicamera
DefaultGroupName=Gravador Multicâmera
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\out
OutputBaseFilename=GravadorMulticamera-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
CloseApplications=yes
ShowLanguageDialog=auto

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
brazilianportuguese.FfmpegComponent=FFmpeg (gravação, compressão Intel QSV e conversão de vídeo)
english.FfmpegComponent=FFmpeg (recording, Intel QSV compression and video conversion)
brazilianportuguese.ReadmeLink=Leia-me / documentação
english.ReadmeLink=Read me / documentation

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Programa (gerado pelo PyInstaller) / program (built by PyInstaller)
Source: "..\build\dist\GravadorMulticamera\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; FFmpeg + bibliotecas (codecs) / FFmpeg + libraries (codecs)
Source: "..\build\ffmpeg\*"; DestDir: "{app}\ffmpeg"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autoprograms}\{cm:ReadmeLink}"; Filename: "https://github.com/willianaraujo/gravador-multicamera#readme"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\ffmpeg"
