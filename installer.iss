; Inno Setup script - built by the GitHub workflow
#ifndef AppVersion
  #define AppVersion "8.10"
#endif

[Setup]
AppId={{8F1B6C2E-5A47-4D0B-9E31-0A8B0C0D0E01}
AppName=8 VPN
AppVersion={#AppVersion}
AppPublisher=Clubapp8
DefaultDirName={autopf}\8VPN
DefaultGroupName=8 VPN
DisableProgramGroupPage=yes
OutputDir=installer
OutputBaseFilename=8VPN-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\8VPN.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64
ArchitecturesAllowed=x64
WizardStyle=modern
PrivilegesRequired=admin

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\8VPN\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\8 VPN"; Filename: "{app}\8VPN.exe"
Name: "{autodesktop}\8 VPN"; Filename: "{app}\8VPN.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\8VPN.exe"; Description: "Launch 8 VPN"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "schtasks"; Parameters: "/Delete /TN 8VPN /F"; Flags: runhidden; RunOnceId: "DelTask"
Filename: "taskkill"; Parameters: "/F /IM aether.exe"; Flags: runhidden; RunOnceId: "KillAether"
Filename: "taskkill"; Parameters: "/F /IM sing-box.exe"; Flags: runhidden; RunOnceId: "KillSingbox"
Filename: "taskkill"; Parameters: "/F /IM fxcore.exe"; Flags: runhidden; RunOnceId: "KillFxcore"
Filename: "taskkill"; Parameters: "/F /IM 8VPN.exe"; Flags: runhidden; RunOnceId: "KillApp"

[Code]
// If the app crashed while connected, Windows may keep pointing at our dead local
// proxy. On uninstall, switch the system proxy off ONLY when it is a loopback proxy
// (the kind 8VPN sets); a user's own, non-local proxy is never touched.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Srv: String;
  En: Cardinal;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Internet Settings', 'ProxyServer', Srv) then
      if (Pos('127.0.0.1:', Srv) > 0) or (Pos('localhost:', Srv) > 0) then
        if RegQueryDWordValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Internet Settings', 'ProxyEnable', En) and (En = 1) then
          RegWriteDWordValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Internet Settings', 'ProxyEnable', 0);
  end;
end;
