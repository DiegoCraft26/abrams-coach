<#
.SYNOPSIS
  Prueba de punta a punta del paquete: instala, comprueba, desinstala y compara.

.DESCRIPTION
  Lo corre el CI en windows-latest (sin Python en el PATH) y se puede correr a mano en
  cualquier Windows 10/11 (docs/PRUEBA-WINDOWS.md, paso 1):

    powershell -NoProfile -ExecutionPolicy Bypass -File empaquetado\windows\probar_instalacion.ps1 -ZipPath dist\deadlock-coach-windows-x64.zip

  Comprueba, con numeros y sin adornos:
    1. instalar.ps1 -ZipPath ... -Autostart deja `deadlock-coach --version` (y el alias
       abrams-coach) funcionando desde el PATH de usuario;
    2. `listo --json` devuelve JSON valido;
    3. el coach arranca (`_run --fuente simulado`) y /api/salud + /api/estado responden con
       una recomendacion real;
    4. el programa no escribe nada dentro de su propia carpeta (los datos van a
       %LOCALAPPDATA%\DeadlockCoach);
    5. desinstalar.ps1 -Purgar deja PATH, clave Run, acceso directo y carpetas como estaban,
       sin procesos vivos.
  Sale con codigo 1 en el primer fallo.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ZipPath,
    [int]$Puerto = 8090,
    [switch]$ExigirSinPython
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$base = Join-Path $env:LOCALAPPDATA 'DeadlockCoach'
$app = Join-Path $base 'app'
$claveRun = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$resultados = New-Object System.Collections.ArrayList

function Comprobar([string]$Nombre, [bool]$Condicion, [string]$Detalle = '') {
    $estado = if ($Condicion) { 'ok  ' } else { 'FALLA' }
    Write-Host ("[{0}] {1} {2}" -f $estado, $Nombre, $Detalle)
    [void]$resultados.Add(@{ nombre = $Nombre; ok = $Condicion })
    if (-not $Condicion) { throw "Fallo: $Nombre $Detalle" }
}

function Get-PathUsuario { [string][Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment').GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) }
function Get-RunValor { $p = Get-ItemProperty -Path $claveRun -Name 'DeadlockCoach' -ErrorAction SilentlyContinue; if ($p) { $p.DeadlockCoach } else { $null } }
function Get-Entorno { [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine') }

# --- 0. Punto de partida
if ((Test-Path $base)) { throw "$base ya existe: desinstala antes (desinstalar.ps1 -Purgar) para que la comparacion sea limpia." }
$pathAntes = Get-PathUsuario
$runAntes = Get-RunValor
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Deadlock Coach.lnk'
$envAntes = $env:Path
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "Administrador: $admin (el instalador nunca lo pide, con o sin el)"
if ($ExigirSinPython) {
    foreach ($n in 'python', 'python3') {
        $c = Get-Command $n -ErrorAction SilentlyContinue
        Comprobar "sin $n en el PATH" (-not $c -or $c.Source -match 'WindowsApps') ($(if ($c) { $c.Source } else { '' }))
    }
}

# --- 1. Instalar
$cron = [System.Diagnostics.Stopwatch]::StartNew()
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $aqui 'instalar.ps1') -ZipPath $ZipPath -Autostart
Comprobar 'instalar.ps1 termina con codigo 0' ($LASTEXITCODE -eq 0) "($LASTEXITCODE)"
$cron.Stop()
Comprobar 'instalacion en menos de 180 s' ($cron.Elapsed.TotalSeconds -lt 180) ("({0:N1} s)" -f $cron.Elapsed.TotalSeconds)
Comprobar 'deadlock-coach.exe instalado' (Test-Path (Join-Path $app 'deadlock-coach.exe'))
$pathDespues = Get-PathUsuario
Comprobar 'PATH de usuario con la carpeta del programa (una vez)' (@(($pathDespues -split ';') | Where-Object { $_.TrimEnd('\') -ieq $app }).Count -eq 1)
$run = Get-RunValor
Comprobar 'Run\DeadlockCoach apunta a "deadlock-coach.exe" esperar' ($run -eq ('"' + (Join-Path $app 'deadlock-coach.exe') + '" esperar')) $run
Comprobar 'orden de autoarranque <= 260 caracteres' ($run.Length -le 260) "($($run.Length))"
Comprobar 'acceso directo del Menu Inicio' (Test-Path -LiteralPath $menu)
if (Test-Path -LiteralPath $menu) {
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($menu)
    Comprobar 'el acceso directo abre `jugar`' ($lnk.Arguments -eq 'jugar' -and $lnk.TargetPath -eq (Join-Path $app 'deadlock-coach.exe'))
}
$archivosAntes = @(Get-ChildItem -LiteralPath $app -Recurse -File | ForEach-Object { $_.FullName.Substring($app.Length) } | Sort-Object)

# --- 2. Desde el PATH, en un proceso nuevo (como lo veria una consola recien abierta)
$env:Path = Get-Entorno
$v = (& deadlock-coach --version) -join ' '
Comprobar 'deadlock-coach --version (exit 0)' ($LASTEXITCODE -eq 0 -and $v -match 'Deadlock Coach') $v
$v2 = (& abrams-coach --version) -join ' '
Comprobar 'abrams-coach --version (alias .cmd)' ($LASTEXITCODE -eq 0 -and $v2 -match 'Deadlock Coach') $v2
$json = (& deadlock-coach listo --json) -join "`n"
$doc = $null
try { $doc = $json | ConvertFrom-Json } catch { }
Comprobar 'listo --json es JSON valido' ($null -ne $doc) "(codigo $LASTEXITCODE)"

# --- 3. El coach arranca sin Python y responde con una recomendacion real
$exe = Join-Path $app 'deadlock-coach.exe'
$log = Join-Path ([IO.Path]::GetTempPath()) 'dlc-prueba-run.log'
$proc = Start-Process -FilePath $exe -ArgumentList @('_run', '--fuente', 'simulado', '--puerto', "$Puerto") -PassThru -WindowStyle Hidden -RedirectStandardError $log -RedirectStandardOutput "$log.out"
try {
    $salud = $null; $estado = $null
    $limite = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $limite -and -not $estado) {
        if ($proc.HasExited) { break }
        try {
            $salud = Invoke-RestMethod -Uri "http://127.0.0.1:$Puerto/api/salud" -TimeoutSec 3
            $e = Invoke-RestMethod -Uri "http://127.0.0.1:$Puerto/api/estado" -TimeoutSec 3
            if ($e.recomendaciones -and @($e.recomendaciones).Count -gt 0) { $estado = $e }
        } catch { Start-Sleep -Milliseconds 700 }
    }
    if (-not $estado) { if (Test-Path $log) { Get-Content $log -Tail 30 | Write-Host } }
    Comprobar '/api/salud responde 200' ($null -ne $salud)
    Comprobar '/api/estado trae una recomendacion real' ($null -ne $estado) $(if ($estado) { "($(@($estado.recomendaciones).Count) recomendaciones)" } else { '' })
} finally {
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
}
$archivosDespues = @(Get-ChildItem -LiteralPath $app -Recurse -File | ForEach-Object { $_.FullName.Substring($app.Length) } | Sort-Object)
Comprobar 'el programa no escribio dentro de su carpeta' ((@(Compare-Object $archivosAntes $archivosDespues)).Count -eq 0)
Comprobar 'los datos van a %LOCALAPPDATA%\DeadlockCoach\salida' (Test-Path (Join-Path $base 'salida'))

# --- 4. Desinstalar y comparar
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $aqui 'desinstalar.ps1') -Purgar
Comprobar 'desinstalar.ps1 -Purgar termina con codigo 0' ($LASTEXITCODE -eq 0) "($LASTEXITCODE)"
Comprobar '%LOCALAPPDATA%\DeadlockCoach ya no existe' (-not (Test-Path $base))
$pathFinal = Get-PathUsuario
Comprobar 'PATH de usuario identico al de antes' ($pathFinal -ceq $pathAntes) "antes=[$pathAntes] despues=[$pathFinal]"
Comprobar 'clave Run como estaba' ((Get-RunValor) -eq $runAntes)
Comprobar 'acceso directo borrado' (-not (Test-Path -LiteralPath $menu))
$quedan = @(Get-Process -Name 'deadlock-coach' -ErrorAction SilentlyContinue)
Comprobar 'procesos deadlock-coach vivos: 0' ($quedan.Count -eq 0) "($($quedan.Count))"
$env:Path = $envAntes

Write-Host ''
Write-Host "Todo en orden: $($resultados.Count) comprobaciones."
exit 0
