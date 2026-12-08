# Guión para el primer día en una máquina Windows

Esto es lo que hay que hacer, en orden, la primera vez que Deadlock Coach toque un Windows
físico con el juego instalado. Cada paso dice **qué ejecutar, qué número anotar y qué
resultado lo invalida**. Hasta que este guión se corra y sus números se peguen en
[WINDOWS.md](WINDOWS.md), **ninguna frase de "funciona en Windows" va al README**
(ver WINDOWS.md §6).

Lo que el CI de GitHub ya prueba (en `windows-latest`, sin GPU, sin pantalla): que el
paquete se construye, se instala con Windows PowerShell 5.1 sin Python en el PATH, arranca,
sirve `/api/estado` con una recomendación real y se desinstala sin residuos. **Nada de lo
de abajo se prueba allí**: DXGI sobre el juego, la tarjeta encima de Deadlock y el HUD
real solo existen en una máquina como la tuya.

Material: una PC con Windows 10/11, Deadlock, una cuenta de Steam con una partida contra
bots o el modo de práctica (no hace falta jugar ranked), y 90 minutos.

## 0. Antes de tocar nada (5 min)

Anota en una hoja (o en `salida\medicion-captura\NOTAS.txt`):

```powershell
winver                                                  # compilación de Windows
Get-CimInstance Win32_VideoController |
  Select-Object Name, DriverVersion, CurrentHorizontalResolution, CurrentVerticalResolution
Get-CimInstance Win32_DesktopMonitor | Select-Object Name, ScreenWidth, ScreenHeight
```

- Monitores, resolución y **escala** de cada uno (Configuración → Sistema → Pantalla).
- ¿GPU híbrida (iGPU + dGPU)? ¿HDR activado? Se anota; la prueba 6 de §4 se repite con él.
- Antivirus instalado y si **SmartScreen** o Defender dicen algo en cada paso de §1: es un
  `.exe` sin firmar hecho con PyInstaller, y esos paquetes dan falsos positivos
  [?]. Se anota el texto exacto del aviso, no "salió un aviso".

Foto del estado previo (sirve para la desinstalación de §7):

```powershell
$antes = [ordered]@{
  path   = [Environment]::GetEnvironmentVariable('Path','User')
  run    = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' | Out-String)
  local  = (Get-ChildItem $env:LOCALAPPDATA -Name | Sort-Object) -join ';'
  menu   = (Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs" -Name | Sort-Object) -join ';'
}
$antes | ConvertTo-Json | Set-Content $HOME\estado-antes.json
```

## 1. Instalación de una línea (≤ 3 min, 0 elevaciones)

Con la rama ya en `main`:

```powershell
Measure-Command { irm https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/windows/instalar.ps1 | iex }
```

Antes de que la rama esté en `main` (o si el repositorio es privado y no hay release
pública): descarga el artifact **deadlock-coach-windows-x64** de la ejecución de
*windows-build* en GitHub Actions, descomprímelo en una carpeta y:

```powershell
Measure-Command { powershell -NoProfile -ExecutionPolicy Bypass -File .\instalar.ps1 -ZipPath .\deadlock-coach-windows-x64.zip }
```

(Con `SHA256SUMS.txt` junto al `.zip`: el instalador compara con `Get-FileHash` y se niega a
instalar si no coincide. `-SkipHash` existe y avisa; no se usa aquí.)

| Medida | Umbral | Anotar |
|---|---|---|
| Tiempo del comando | ≤ 3 min | segundos |
| Ventanas de UAC ("¿Permitir cambios?") | 0 | cuántas |
| Reinicio pedido | 0 | sí/no |
| Aviso de SmartScreen / Defender / antivirus | ninguno | texto exacto |
| `deadlock-coach --version` en una **consola nueva** | imprime versión, código 0 | la línea |
| `abrams-coach --version` (alias `.cmd`) | igual | la línea |
| `deadlock-coach listo` | lo que falte se explica solo | pegar la salida |
| `deadlock-coach demo` | abre el panel (Edge/Chrome/Brave en modo app) con datos de ejemplo | sí/no, y cuál navegador |

**Invalida la fase:** una sola elevación pedida, un reinicio, o que `--version` solo
funcione tras cerrar sesión (señal de que `WM_SETTINGCHANGE` no llegó).

Opcional, mismo paso: `-Autostart` registra `HKCU\...\Run\DeadlockCoach` →
`deadlock-coach.exe esperar`. Cierra sesión, entra y comprueba con
`Get-Process deadlock-coach` que el vigilante está vivo **sin ventana de consola visible**
(`coach/rutas.py` oculta la consola si el sistema la creó solo para él) [?].

## 2. Captura: DXGI y mss, 10 min cada uno (§5-a de WINDOWS.md)

`deadlock-coach medir-captura` hace el trabajo del script de §5-a: 2 Hz, un JSONL por
cuadro y un resumen con p50/p95, fallos, repetidos y CPU del proceso. Escribe en
`%LOCALAPPDATA%\DeadlockCoach\salida\medicion-captura\`.

```powershell
# 10 min con el juego en el MENÚ
deadlock-coach medir-captura --minutos 10 --etiqueta menu-dxgi
deadlock-coach medir-captura --minutos 10 --backend mss --etiqueta menu-mss
# 10 min con una partida (bots) en curso; repetir para cada modo de video de §3
deadlock-coach medir-captura --minutos 10 --etiqueta partida-dxgi
deadlock-coach medir-captura --minutos 10 --backend mss --etiqueta partida-mss
```

El resumen imprime `cumple: true/false` contra el umbral, pero **anota los números**:

| Criterio (§5-a) | Umbral | Anotar (menú / partida) |
|---|---|---|
| `cuadros` en 10 min | ≥ 1 150 | |
| `p50_ms` / `p95_ms` | ≤ 50 / ≤ 120, a 1080p **y** 1440p | |
| `fallos` (excepciones o cuadro vacío) | 0 | cuántos y el `error` |
| `repetidos_pct` | en el menú ≈ 100 es normal (pantalla quieta); en partida ≈ 0 | |
| `cpu_pct_de_un_nucleo` | ≤ 3 | |
| Recuperaciones tras perder la sesión (`ACCESS_LOST`) | ≤ 1, recuperada en ≤ 2 s | contar en el JSONL los `error` seguidos de un cuadro `ok` |

Dos advertencias para no engañarse:

- **Los repetidos del menú no prueban nada**: la prueba de frescura real es en partida, con el
  reloj corriendo. Si en partida `repetidos_pct` es alto, DXGI está devolviendo el cuadro
  cacheado y "2 Hz" es mentira.
- El CPU que imprime es el **del proceso de medición**, no el coste dentro del juego. Para
  eso: mismo mapa y misma escena con y sin `deadlock-coach jugar`, FPS del juego con su
  propio contador, 3 corridas de 5 min cada una. Es el número que decide si se puede decir
  "no baja los FPS" (WINDOWS.md §6.1); sin él no se dice.

Si `dxcam` no está instalado en el paquete (el CI lo instala con `continue-on-error`),
`--backend dxcam` aborta con el motivo y solo queda mss: se anota qué se midió.

## 3. Modo de video del juego: ventana sin bordes vs pantalla completa

Para cada modo (Configuración de Deadlock → Video → modo de ventana): *Ventana sin bordes*,
*Pantalla completa*, y *Ventana*. En cada uno, 60 s de `medir-captura` con la partida
abierta y anota:

- ¿Devuelve cuadros del juego o una pantalla negra/escritorio? `medir-captura` no guarda la
  imagen (solo `tam`, `ms` y una huella); la señal práctica es si el **reloj de la partida
  llega al panel** (`deadlock-coach jugar` en el segundo monitor) y si `repetidos_pct` en
  partida se acerca a 0. Una pantalla negra daría huella constante.
- ¿Cambió de modo el juego solo (FSE ↔ FSO) durante la sesión? ¿Cuántos `fallos`?

**Invalida el backend**: pantalla negra o cuadro congelado en un modo → ese modo no está
soportado y se documenta, no se esconde.

## 4. Overlay sobre Deadlock (§5-c de WINDOWS.md)

El overlay es opt-in: `deadlock-coach esperar --overlay` (abre la tarjeta cuando abres el
juego) o, con el coach ya corriendo (`deadlock-coach demo`), a mano:

```powershell
deadlock-coach _overlay --url http://127.0.0.1:8090
```

Atajo **Alt+Shift+O** oculta/muestra la tarjeta. Repite todo lo de abajo en *ventana sin
bordes* **y** en *pantalla completa*, anotando el modo:

| # | Prueba | Cómo | Umbral | Resultado |
|---|---|---|---|---|
| 1 | Visible sobre el juego | Grabar la pantalla con el **móvil** o una capturadora externa, 60 cuadros a 1 s | 60/60 | |
| 2 | Click-through | Abrir una app contadora (cualquier ventana con botón) *debajo* de la tarjeta y hacer 100 clics sobre la tarjeta | 100/100 llegan a la app de abajo | |
| 3 | No roba foco | Registrar `GetForegroundWindow()` 10 veces/s durante 60 s mientras la tarjeta refresca (snippet abajo) | un solo HWND, 20/20 ciclos mostrar-refrescar-ocultar | |
| 4 | Fuera de Alt+Tab y de la barra de tareas | Mirar | 0 apariciones | |
| 5 | Estilo estable | 50 ciclos Alt+Shift+O; `GetWindowLong(GWL_EXSTYLE)` conserva `LAYERED\|TRANSPARENT\|NOACTIVATE` | 50/50 | |
| 6 | El HUD se lee igual con la tarjeta encima | `medir-captura` con y sin tarjeta, y lectura del reloj/oro en el panel | acierto no baja > 1 pp | |

Sobre la prueba 1 (importante): la tarjeta pide `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`
para no aparecer en **nuestra propia captura** [?]. Por eso **una captura de pantalla de
Windows (Win+Impr Pant, Game Bar, OBS con captura de pantalla) tampoco la mostrará**: es
justo lo que se quiere para la prueba 6, pero obliga a verificar la prueba 1 con una cámara
externa o a mirarla a ojo y contar. Se anota también qué devuelve la llamada en esa
versión de Windows (`deadlock-coach listo` no lo dice; mirar el registro de
`%TEMP%\abrams-overlay.log`).

Snippet de la prueba 3 (solo lee el HWND en primer plano; no toca nada):

```powershell
Add-Type -Namespace W -Name U -MemberDefinition '[DllImport("user32.dll")] public static extern System.IntPtr GetForegroundWindow();'
1..600 | ForEach-Object { [W.U]::GetForegroundWindow().ToInt64(); Start-Sleep -Milliseconds 100 } |
  Group-Object | Select-Object Count, Name
```

**Invalida la fase**: un solo clic perdido o un solo cambio de foco.

## 5. Calibración del HUD a 1080p y 1440p (§5-b)

Hoy **no existe una herramienta de calibración para Windows**: `herramientas/calibrar_hud.py`
captura con `spectacle` (Linux). El camino que sí funciona es:

1. Con el juego en cada resolución (1920×1080 y 2560×1440) y el HUD visible, guarda ≥ 300
   capturas por resolución espaciadas (Game Bar `Win+Alt+Impr Pant`, o una partida grabada
   y fotogramas sacados de ahí). **Anota a mano el reloj y el oro** de cada una.
2. Lleva los PNG a una máquina con el repositorio y corre
   `python herramientas/calibrar_hud.py --imagen <png>` para ver cajas y colores, y las
   herramientas de lectura del repo para la matriz de confusión por campo.
3. Las cajas del HUD se escalan por monitor (Fase 1 en WINDOWS.md) pero **no se midieron con
   el juego**: si no encajan, se anota resolución y escala y se recalibra en el repositorio.

También con `Configuración → Pantalla → Escala` en 100 %, 125 % y 150 %, y con dos monitores
de escala distinta: la tarjeta y la lectura del reloj siguen donde deben [?].

| Criterio (§5-b) | Umbral | Anotar |
|---|---|---|
| Reloj exacto | ≥ 95 % a 1080p y a 1440p | |
| Oro exacto | ≥ 95 % en ambas | |
| "Seguro pero equivocado" (6 400 → 64) | ≤ 1 % | |
| Lectura p95 | ≤ 150 ms | |

Mientras no esté hecho: **el HUD en Windows está sin medir** y el README no dice lo contrario.

## 6. Primera partida real (30–45 min)

`deadlock-coach jugar` (o `esperar` + abrir el juego) y jugar normalmente. Al terminar,
anota: ¿arrancó solo el coach al abrir Deadlock? ¿el panel abrió en el segundo monitor?
¿alguna ventana de consola parpadeó? ¿cayeron los FPS (con el contador del propio juego)?
`salida\ultima_nota.txt` y `%TEMP%\abrams-vigilar.log` son la evidencia.

## 7. Desinstalación limpia

```powershell
& "$env:LOCALAPPDATA\DeadlockCoach\app\desinstalar.ps1" -Purgar
```

(`-Purgar` borra también tus datos de `%LOCALAPPDATA%\DeadlockCoach`; sin él se conservan
`salida\`, `datos\`, `.cuenta` y `config\`.) Después repite la foto de §0 y compara:

```powershell
$despues = [ordered]@{
  path   = [Environment]::GetEnvironmentVariable('Path','User')
  run    = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' | Out-String)
  local  = (Get-ChildItem $env:LOCALAPPDATA -Name | Sort-Object) -join ';'
  menu   = (Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs" -Name | Sort-Object) -join ';'
}
$a = Get-Content $HOME\estado-antes.json | ConvertFrom-Json
$despues.Keys | ForEach-Object { '{0}: {1}' -f $_, $(if ($a.$_ -ceq $despues[$_]) { 'IGUAL' } else { 'DISTINTO' }) }
Get-Process deadlock-coach -ErrorAction SilentlyContinue   # debe no imprimir nada
```

| Criterio (§5-d) | Umbral | Anotar |
|---|---|---|
| Diff antes/después (PATH, `Run`, `%LOCALAPPDATA%`, Menú Inicio) | vacío: 4 × IGUAL | |
| Procesos vivos tras desinstalar | 0 | |
| Archivos temporales `abrams-*` en `%TEMP%` | 0 (con `-Purgar`) | |

## Qué se escribe en WINDOWS.md después

Con los números de arriba, y solo con ellos: una sección "Medido en Windows (fecha, build,
GPU)" que sustituya a las estimaciones de §1.3 donde corresponda, y una lista de lo que
falló. Si algo de §6 de WINDOWS.md ("lo que no se puede prometer") deja de ser cierto, se
cita la medición; si no, se queda donde está.

Reglas del juego, otra vez (POLITICA.md): este guión solo mira píxeles y el HWND en primer
plano. No se usa nada que lea memoria del juego, inyecte o mande teclas ni clics. Los "clics
sintéticos" de la prueba 2 se hacen **con la mano** sobre una app propia, no con
automatización.
