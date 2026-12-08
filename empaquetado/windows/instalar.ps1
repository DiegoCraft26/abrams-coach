<#
.SYNOPSIS
  Instala Deadlock Coach para el usuario actual. Sin administrador, sin reinicio.

.DESCRIPTION
  Descarga (o toma de -ZipPath) deadlock-coach-windows-x64.zip, comprueba su SHA-256 contra
  SHA256SUMS.txt, lo descomprime en %LOCALAPPDATA%\DeadlockCoach\app y agrega esa carpeta al
  PATH del usuario (HKCU\Environment). Opcionalmente registra el arranque con la sesion y
  crea un acceso directo en el Menu Inicio.

  Una linea (PowerShell normal, no hace falta "Ejecutar como administrador"):

    irm https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/windows/instalar.ps1 | iex

  (Se pide el .ps1 en bruto de raw.githubusercontent.com porque los adjuntos de una release
  se sirven como application/octet-stream y `irm` los entregaria como bytes.)

  Con opciones (un `| iex` no admite parametros):

    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/windows/instalar.ps1))) -Autostart

  Que NO hace: no pide elevacion (sin UAC), solo escribe en HKCU y en tu perfil (nada de la maquina ni de Archivos de programa),
  no instala servicios ni controladores, no toca el juego ni Steam.

.PARAMETER ZipPath
  Paquete local (pruebas, CI, sin red). Si hay un SHA256SUMS.txt al lado, se verifica.

.PARAMETER Repo
  Repositorio de GitHub con la release (defecto: DiegoCraft26/abrams-coach).

.PARAMETER Version
  Etiqueta de la release (v1.2.1...). Vacio: la ultima.

.PARAMETER SkipHash
  Omite la verificacion SHA-256. Solo para pruebas: imprime un aviso.

.PARAMETER Autostart
  Registra HKCU\Software\Microsoft\Windows\CurrentVersion\Run\DeadlockCoach
  -> "<exe>" esperar  (arranca el coach solo cuando abres Deadlock).

.PARAMETER SinAccesoDirecto
  No crea el acceso directo "Deadlock Coach" del Menu Inicio.

.PARAMETER Destino
  Carpeta base (defecto: %LOCALAPPDATA%\DeadlockCoach). El programa va en <Destino>\app.
#>
param(
    [string]$ZipPath = '',
    [string]$Repo = 'DiegoCraft26/abrams-coach',
    [string]$Version = '',
    [switch]$SkipHash,
    [switch]$Autostart,
    [switch]$SinAccesoDirecto,
    [string]$Destino = ''
)

# (Set-StrictMode y $ErrorActionPreference van dentro de la funcion principal: con `| iex`
# este archivo corre en la sesion del usuario y no debe cambiarle su configuracion.)

$NombreZip = 'deadlock-coach-windows-x64.zip'
$ClaveRun = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$NombreRun = 'DeadlockCoach'

# ---------------------------------------------------------------- piezas puras (probadas)
function Get-CarpetaBase([string]$Destino) {
    if ($Destino) { return $Destino }
    $local = $env:LOCALAPPDATA
    if (-not $local) { throw 'LOCALAPPDATA no esta definida: es un perfil de Windows?' }
    return (Join-Path $local 'DeadlockCoach')
}

function Normalize-EntradaPath([string]$Entrada) {
    # Comparacion tolerante: sin comillas, sin barra final, en minusculas.
    return $Entrada.Trim().Trim('"').TrimEnd('\').ToLowerInvariant()
}

function Add-EntradaPath([string]$PathActual, [string]$Entrada) {
    # Devuelve el PATH con `Entrada` al final, sin duplicar (tambien si ya estaba con otra
    # capitalizacion, barra final o como %LOCALAPPDATA%\...). Conserva el resto y un ';' final.
    $objetivo = Normalize-EntradaPath $Entrada
    $sufijo = if ($PathActual -and $PathActual.EndsWith(';')) { ';' } else { '' }
    $partes = @()
    if ($PathActual) { $partes = @($PathActual -split ';' | Where-Object { $_ -ne '' }) }
    foreach ($p in $partes) {
        $n = Normalize-EntradaPath $p
        if ($n -eq $objetivo -or (Normalize-EntradaPath ([Environment]::ExpandEnvironmentVariables($p))) -eq $objetivo) {
            return (($partes -join ';') + $sufijo)
        }
    }
    return ((($partes + $Entrada) -join ';') + $sufijo)
}

function Remove-EntradaPath([string]$PathActual, [string]$Entrada) {
    # Quita exactamente esa carpeta (cualquier capitalizacion / barra final / forma con
    # variables) y nada mas, preservando un ';' final si existia.
    $objetivo = Normalize-EntradaPath $Entrada
    $sufijo = if ($PathActual -and $PathActual.EndsWith(';')) { ';' } else { '' }
    $quedan = @()
    if ($PathActual) {
        foreach ($p in ($PathActual -split ';')) {
            if ($p -eq '') { continue }
            $n = Normalize-EntradaPath $p
            $x = Normalize-EntradaPath ([Environment]::ExpandEnvironmentVariables($p))
            if ($n -ne $objetivo -and $x -ne $objetivo) { $quedan += $p }
        }
    }
    if ($quedan.Count -eq 0) { return '' }
    return (($quedan -join ';') + $sufijo)
}

function Get-SumaEsperada([string]$TextoSumas, [string]$NombreArchivo) {
    # Formato de sha256sum: "<hash>  <archivo>" (o "<hash> *<archivo>").
    foreach ($linea in ($TextoSumas -split "`r?`n")) {
        if ($linea -match '^\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*$') {
            if ($Matches[2] -eq $NombreArchivo) { return $Matches[1].ToLowerInvariant() }
        }
    }
    return $null
}

function New-ComandoRun([string]$Exe) {
    $valor = '"' + $Exe + '" esperar'
    if ($valor.Length -gt 260) {
        throw "La orden de autoarranque mide $($valor.Length) caracteres (maximo 260): instala con -Destino en una ruta mas corta."
    }
    return $valor
}

# ---------------------------------------------------------------- efectos (solo HKCU y %LOCALAPPDATA%)
function Send-CambioEntorno {
    # Avisa a los procesos abiertos (Explorer) de que cambio el entorno: sin esto el PATH
    # nuevo solo lo verian las consolas abiertas despues de cerrar sesion.
    try {
        if (-not ('DeadlockCoach.NativoEntorno' -as [type])) {
            Add-Type -Namespace DeadlockCoach -Name NativoEntorno -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll", SetLastError = true, CharSet = System.Runtime.InteropServices.CharSet.Auto)]
public static extern System.IntPtr SendMessageTimeout(System.IntPtr hWnd, uint Msg, System.UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out System.UIntPtr lpdwResult);
'@
        }
        $r = [UIntPtr]::Zero
        [void][DeadlockCoach.NativoEntorno]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$r)
    } catch {
        Write-Warning "No pude avisar del cambio de PATH ($($_.Exception.Message)); abre una consola nueva."
    }
}

function Get-PathUsuarioCrudo {
    $clave = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $false)
    if (-not $clave) { return '' }
    try {
        return [string]$clave.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    } finally { $clave.Close() }
}

function Set-PathUsuarioCrudo([string]$Valor) {
    $clave = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    if (-not $clave) { $clave = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment') }
    try {
        $clave.SetValue('Path', $Valor, [Microsoft.Win32.RegistryValueKind]::ExpandString)
    } finally { $clave.Close() }
}

function Stop-ProcesosDelCoach([string]$CarpetaApp) {
    $propios = @(Get-Process -Name 'deadlock-coach' -ErrorAction SilentlyContinue)
    foreach ($p in $propios) {
        try {
            if ($p.Id -ne $PID) { Stop-Process -Id $p.Id -Force -ErrorAction Stop }
        } catch { Write-Warning "No pude cerrar deadlock-coach (pid $($p.Id)): $($_.Exception.Message)" }
    }
    if ($propios.Count -gt 0) { Start-Sleep -Milliseconds 800 }
}

function New-AccesoDirecto([string]$Ruta, [string]$Exe, [string]$Argumentos, [string]$CarpetaTrabajo) {
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($Ruta)
    $lnk.TargetPath = $Exe
    $lnk.Arguments = $Argumentos
    $lnk.WorkingDirectory = $CarpetaTrabajo
    $lnk.Description = 'Deadlock Coach: coach de partida (abre el panel)'
    $lnk.Save()
}

function Invoke-Instalacion {
    Set-StrictMode -Version 2.0
    $ErrorActionPreference = 'Stop'
    $cronometro = [System.Diagnostics.Stopwatch]::StartNew()
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
    $ProgressPreference = 'SilentlyContinue'

    if ($PSVersionTable.PSVersion.Major -lt 5) { throw 'Hace falta PowerShell 5.1 o posterior (viene con Windows 10/11).' }
    if (-not $env:LOCALAPPDATA -and -not $Destino) { throw 'Este instalador es para Windows.' }

    $base = Get-CarpetaBase $Destino
    $app = Join-Path $base 'app'
    $temporal = Join-Path ([IO.Path]::GetTempPath()) ('deadlock-coach-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $temporal | Out-Null
    try {
        # 1. El paquete: local o de GitHub Releases.
        $zip = $ZipPath
        $sumasTexto = $null
        if ($zip) {
            if (-not (Test-Path -LiteralPath $zip)) { throw "No existe el paquete: $zip" }
            $zip = (Resolve-Path -LiteralPath $zip).Path
            $sumasLocal = Join-Path (Split-Path -Parent $zip) 'SHA256SUMS.txt'
            if (Test-Path -LiteralPath $sumasLocal) { $sumasTexto = Get-Content -LiteralPath $sumasLocal -Raw }
            Write-Host "Paquete local: $zip"
        } else {
            if ($Version) { $url = "https://github.com/$Repo/releases/download/$Version" }
            else { $url = "https://github.com/$Repo/releases/latest/download" }
            $zip = Join-Path $temporal $NombreZip
            Write-Host "Descargando $url/$NombreZip"
            Invoke-WebRequest -UseBasicParsing -Uri "$url/$NombreZip" -OutFile $zip
            if (-not $SkipHash) {
                $sumasTexto = (Invoke-WebRequest -UseBasicParsing -Uri "$url/SHA256SUMS.txt").Content
                if ($sumasTexto -is [byte[]]) { $sumasTexto = [Text.Encoding]::UTF8.GetString($sumasTexto) }
            }
        }

        # 2. SHA-256: obligatorio salvo -SkipHash.
        if ($SkipHash) {
            Write-Warning 'Verificacion SHA-256 omitida (-SkipHash): no instales asi un paquete que no construiste tu.'
        } else {
            if (-not $sumasTexto) { throw "No hay SHA256SUMS.txt para verificar el paquete. Ponlo junto al .zip o usa -SkipHash a sabiendas." }
            $esperada = Get-SumaEsperada $sumasTexto (Split-Path -Leaf $zip)
            if (-not $esperada) { $esperada = Get-SumaEsperada $sumasTexto $NombreZip }
            if (-not $esperada) { throw "SHA256SUMS.txt no lista $(Split-Path -Leaf $zip)." }
            $real = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
            if ($real -ne $esperada) { throw "SHA-256 distinto. Esperado $esperada, obtenido $real. No se instala." }
            Write-Host "SHA-256 verificado: $real"
        }

        # 3. Descomprimir aparte y cambiar de una vez (no deja una instalacion a medias).
        $nuevo = Join-Path $temporal 'app'
        # ZipFile.ExtractToDirectory es mucho mas rapido que Expand-Archive en 5.1 y valida rutas.
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $nuevo)
        $exeNuevo = Join-Path $nuevo 'deadlock-coach.exe'
        if (-not (Test-Path -LiteralPath $exeNuevo)) { throw 'El paquete no trae deadlock-coach.exe.' }

        New-Item -ItemType Directory -Force -Path $base | Out-Null
        Stop-ProcesosDelCoach $app
        if (Test-Path -LiteralPath $app) { Remove-Item -LiteralPath $app -Recurse -Force }
        Move-Item -LiteralPath $nuevo -Destination $app
        $exe = Join-Path $app 'deadlock-coach.exe'

        # 4. PATH del usuario (HKCU\Environment), sin duplicar.
        $antes = Get-PathUsuarioCrudo
        $despues = Add-EntradaPath $antes $app
        if ($despues -ne $antes) {
            Set-PathUsuarioCrudo $despues
            Send-CambioEntorno
            Write-Host "PATH de usuario: agregado $app"
        } else {
            Write-Host 'PATH de usuario: ya estaba'
        }
        $env:Path = Add-EntradaPath $env:Path $app

        # 5. Autoarranque (opcional) y acceso directo.
        if ($Autostart) {
            if (-not (Test-Path $ClaveRun)) { New-Item -Path $ClaveRun -Force | Out-Null }
            Set-ItemProperty -Path $ClaveRun -Name $NombreRun -Value (New-ComandoRun $exe)
            Write-Host 'Autoarranque: registrado (HKCU\...\Run\DeadlockCoach)'
        }
        if (-not $SinAccesoDirecto) {
            $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Deadlock Coach.lnk'
            try {
                New-AccesoDirecto $menu $exe 'jugar' $app
                Write-Host "Acceso directo: $menu"
            } catch { Write-Warning "No pude crear el acceso directo: $($_.Exception.Message)" }
        }

        # 6. Prueba de humo del programa instalado.
        $v = & $exe --version
        if ($LASTEXITCODE -ne 0) { throw "deadlock-coach --version fallo (codigo $LASTEXITCODE)." }
        $cronometro.Stop()
        Write-Host ''
        Write-Host "OK: $v"
        Write-Host ("Instalado en {0} en {1:N1} s. Abre una consola nueva y escribe: deadlock-coach demo" -f $app, $cronometro.Elapsed.TotalSeconds)
    } finally {
        Remove-Item -LiteralPath $temporal -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# Al cargarlo con `. .\instalar.ps1` (las pruebas) solo se definen las funciones.
if ($MyInvocation.InvocationName -ne '.') { Invoke-Instalacion }
