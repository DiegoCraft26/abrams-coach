; Instalador grafico clasico de Deadlock Coach (Inno Setup 6). Sin administrador, sin UAC.
;
; Instala lo mismo y en el mismo sitio que instalar.ps1: %LOCALAPPDATA%\DeadlockCoach\app.
; Solo escribe en HKCU y en el perfil del usuario. Se compila despues de
; `python empaquetado/windows/build.py --sin-prueba` (que deja build\pyinstaller\dist\deadlock-coach):
;
;   ISCC.exe /DMyAppVersion=1.3.0 empaquetado\windows\instalador.iss   ->  dist\DeadlockCoach-Setup-x64.exe
;
; (ASCII puro a proposito: ISCC lee este archivo con la pagina de codigos del sistema.)

#ifndef MyAppVersion
  #define MyAppVersion "1.3.1"
#endif

[Setup]
AppName=Deadlock Coach
AppVersion={#MyAppVersion}
AppVerName=Deadlock Coach {#MyAppVersion}
AppPublisher=Deadlock Coach
AppPublisherURL=https://github.com/DiegoCraft26/abrams-coach
AppSupportURL=https://github.com/DiegoCraft26/abrams-coach/issues
AppUpdatesURL=https://github.com/DiegoCraft26/abrams-coach/releases
AppId={{6F0B3C52-5D0A-4C8E-9B7A-DEADC0AC4001}
DefaultDirName={localappdata}\DeadlockCoach\app
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=DeadlockCoach-Setup-x64
Compression=lzma2/normal
SolidCompression=yes
ChangesEnvironment=yes
LicenseFile=..\..\LICENSE
UninstallDisplayName=Deadlock Coach
UninstallDisplayIcon={app}\deadlock-coach.exe
WizardStyle=modern
ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el Escritorio"; GroupDescription: "Opciones:"
Name: "addtopath"; Description: "Agregar deadlock-coach al PATH de usuario (CLI)"; GroupDescription: "Opciones:"
Name: "autostart"; Description: "Arrancar en espera cuando abres Deadlock"; GroupDescription: "Opciones:"; Flags: unchecked

[Files]
Source: "..\..\build\pyinstaller\dist\deadlock-coach\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Deadlock Coach\Deadlock Coach"; Filename: "{app}\deadlock-coach.exe"; Parameters: "jugar"
Name: "{autoprograms}\Deadlock Coach\Deadlock Coach (Demo)"; Filename: "{app}\deadlock-coach.exe"; Parameters: "demo"
Name: "{autoprograms}\Deadlock Coach\Desinstalar Deadlock Coach"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Deadlock Coach"; Filename: "{app}\deadlock-coach.exe"; Parameters: "jugar"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DeadlockCoach"; ValueData: """{app}\deadlock-coach.exe"" esperar"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\deadlock-coach.exe"; Parameters: "jugar"; Description: "Abrir Deadlock Coach"; Flags: nowait postinstall skipifsilent

[Code]
const
  EnvKey = 'Environment';

{ Forma comparable de una entrada del PATH: sin espacios, sin comillas, sin barra final, en minusculas. }
function NormEntry(S: String): String;
begin
  while (Length(S) > 0) and (S[1] = ' ') do Delete(S, 1, 1);
  while (Length(S) > 0) and (S[Length(S)] = ' ') do Delete(S, Length(S), 1);
  if (Length(S) >= 2) and (S[1] = '"') and (S[Length(S)] = '"') then
    S := Copy(S, 2, Length(S) - 2);
  while (Length(S) > 0) and (S[Length(S)] = '\') do Delete(S, Length(S), 1);
  Result := Lowercase(S);
end;

{ Reconstruye el PATH sin la carpeta Dir (Quitar) o con ella al final sin duplicar (no Quitar).
  Conserva el resto tal cual y un ';' final si lo habia. }
function RehacerPath(const Actual, Dir: String; Quitar: Boolean): String;
var
  Resto, Item, Salida: String;
  P: Integer;
  Estaba: Boolean;
begin
  Resto := Actual;
  Salida := '';
  Estaba := False;
  while Resto <> '' do
  begin
    P := Pos(';', Resto);
    if P = 0 then
    begin
      Item := Resto;
      Resto := '';
    end
    else
    begin
      Item := Copy(Resto, 1, P - 1);
      Delete(Resto, 1, P);
    end;
    if Item = '' then Continue;
    if NormEntry(Item) = NormEntry(Dir) then
    begin
      Estaba := True;
      if Quitar then Continue;
    end;
    if Salida <> '' then Salida := Salida + ';';
    Salida := Salida + Item;
  end;
  if (not Quitar) and (not Estaba) then
  begin
    if Salida <> '' then Salida := Salida + ';';
    Salida := Salida + Dir;
  end;
  if (Salida <> '') and (Actual <> '') and (Actual[Length(Actual)] = ';') then
    Salida := Salida + ';';
  Result := Salida;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Actual: String;
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
  begin
    if not RegQueryStringValue(HKCU, EnvKey, 'Path', Actual) then Actual := '';
    RegWriteExpandStringValue(HKCU, EnvKey, 'Path', RehacerPath(Actual, ExpandConstant('{app}'), False));
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Actual, Nuevo: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if RegQueryStringValue(HKCU, EnvKey, 'Path', Actual) then
    begin
      Nuevo := RehacerPath(Actual, ExpandConstant('{app}'), True);
      if Nuevo <> Actual then
        RegWriteExpandStringValue(HKCU, EnvKey, 'Path', Nuevo);
    end;
  end;
end;
