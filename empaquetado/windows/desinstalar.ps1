<#
.SYNOPSIS
  Desinstala Deadlock Coach del usuario actual y deja el sistema como estaba.

.DESCRIPTION
  Cierra deadlock-coach.exe si corre, quita la clave Run\DeadlockCoach, saca exactamente
  la carpeta del programa del PATH de usuario, borra el acceso directo del Menu Inicio y
  %LOCALAPPDATA%\DeadlockCoach\app. Tus datos (salida\, datos\, .cuenta, config\) se
  conservan salvo que pidas -Purgar. Sin administrador, sin reinicio.

.PARAMETER Purgar
  Borra tambien todo %LOCALAPPDATA%\DeadlockCoach (tu cuenta, tu base local, tu config)
  y los archivos temporales abrams-* .

.PARAMETER Destino
  Carpeta base (defecto: %LOCALAPPDATA%\DeadlockCoach).
#>
[CmdletBinding()]
param(
    [switch]$Purgar,
    [string]$Destino = ''
)

# (Set-StrictMode y $ErrorActionPreference van dentro de la funcion principal: con `| iex`
# este archivo corre en la sesion del usuario y no debe cambiarle su configuracion.)

$ClaveRun = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$NombreRun = 'DeadlockCoach'

function Get-CarpetaBase([string]$Destino) {
    if ($Destino) { return $Destino }
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA no esta definida: es un perfil de Windows?' }
    return (Join-Path $env:LOCALAPPDATA 'DeadlockCoach')
}

function Normalize-EntradaPath([string]$Entrada) {
    return $Entrada.Trim().Trim('"').TrimEnd('\').ToLowerInvariant()
}

function Remove-EntradaPath([string]$PathActual, [string]$Entrada) {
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

function Send-CambioEntorno {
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
        Write-Warning "No pude avisar del cambio de PATH ($($_.Exception.Message))."
    }
}

function Remove-ConReintentos([string]$Ruta) {
    # Un .exe recien cerrado puede tardar un instante en soltar sus archivos.
    for ($i = 0; $i -lt 8; $i++) {
        try {
            if (Test-Path -LiteralPath $Ruta) { Remove-Item -LiteralPath $Ruta -Recurse -Force -ErrorAction Stop }
            return
        } catch {
            if ($i -eq 7) { throw "No pude borrar $Ruta : $($_.Exception.Message)" }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Invoke-Desinstalacion {
    Set-StrictMode -Version 2.0
    $ErrorActionPreference = 'Stop'
    $base = Get-CarpetaBase $Destino
    $app = Join-Path $base 'app'

    # 1. Procesos.
    $vivos = @(Get-Process -Name 'deadlock-coach' -ErrorAction SilentlyContinue)
    foreach ($p in $vivos) {
        try { if ($p.Id -ne $PID) { Stop-Process -Id $p.Id -Force -ErrorAction Stop } }
        catch { Write-Warning "No pude cerrar deadlock-coach (pid $($p.Id))." }
    }
    if ($vivos.Count -gt 0) { Start-Sleep -Milliseconds 800; Write-Host "Procesos cerrados: $($vivos.Count)" }

    # 2. Autoarranque.
    if ((Test-Path $ClaveRun) -and (Get-ItemProperty -Path $ClaveRun -Name $NombreRun -ErrorAction SilentlyContinue)) {
        Remove-ItemProperty -Path $ClaveRun -Name $NombreRun
        Write-Host 'Autoarranque: quitado'
    }

    # 3. PATH de usuario: solo nuestra entrada.
    $clave = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    if ($clave) {
        try {
            $antes = [string]$clave.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
            $despues = Remove-EntradaPath $antes $app
            if ($despues -ne $antes) {
                $clave.SetValue('Path', $despues, [Microsoft.Win32.RegistryValueKind]::ExpandString)
                Write-Host 'PATH de usuario: entrada quitada'
            }
        } finally { $clave.Close() }
        Send-CambioEntorno
    }
    $env:Path = Remove-EntradaPath $env:Path $app

    # 4. Acceso directo.
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Deadlock Coach.lnk'
    if (Test-Path -LiteralPath $menu) { Remove-Item -LiteralPath $menu -Force; Write-Host 'Acceso directo: borrado' }

    # 5. El programa; tus datos solo con -Purgar.
    $eraCoach = ((Split-Path -Leaf $base) -ieq 'DeadlockCoach') -or (Test-Path -LiteralPath (Join-Path $app 'deadlock-coach.exe'))
    Remove-ConReintentos $app
    if ($Purgar) {
        if (-not $eraCoach) {
            throw "Se rehusa purgar '$base': no parece una carpeta de Deadlock Coach (falta deadlock-coach.exe)."
        }
        Remove-ConReintentos $base
        $tmp = [IO.Path]::GetTempPath()
        Get-ChildItem -LiteralPath $tmp -Filter 'abrams-*' -Force -ErrorAction SilentlyContinue |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
        Write-Host "Datos de usuario borrados ($base)"
    } elseif ((Test-Path -LiteralPath $base) -and -not (Get-ChildItem -LiteralPath $base -Force -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $base -Force
    } elseif (Test-Path -LiteralPath $base) {
        Write-Host "Se conservan tus datos en $base (usa -Purgar para borrarlos)."
    }
    Write-Host 'Deadlock Coach desinstalado.'
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-Desinstalacion }
