# Modo mpv (experimento): escalado neuronal SPAN en el PC de la tele

Este documento es para hacerlo **en el PC con Windows** (AITOR-PC, RTX 5070 Ti), a mano o con
Claude Code allí. Instala mpv-AnimeJaNai con el modelo **2xLiveActionV1_SPAN**, lo deja donde el
agente de Atalaya lo busca y prueba si va fluido a 60 fps. Al final hay que mandar los resultados de
vuelta.

- **Qué es:** mpv con un filtro de escalado neuronal propio. El modelo es SPAN 2×, entrenado con imagen
  real comprimida (H.264/VP9) y con texto en pantalla, que es justo lo que importa en los marcadores
  de esports.
- **Peso:** el modelo ocupa 1,6 MB. Lo grande es el paquete de mpv-AnimeJaNai (unos 335 MB de
  descarga, 1,1 GB instalado). En una RTX 30 o posterior funciona con kernels CUDA propios, así que no
  hace falta TensorRT, solo el driver de NVIDIA (R580 o más nuevo, por si acaso).
- **Dónde tiene que quedar:** `%LOCALAPPDATA%\Programs\mpv-AnimeJaNai\mpv.exe`. Es la carpeta por
  defecto del instalador y la que busca el agente de Atalaya (0.5.0 o posterior).
- **Sin administrador.** Todo va en PowerShell normal (Win + X › Terminal).

## 1. Instalar mpv-AnimeJaNai

```powershell
$dir = "$env:LOCALAPPDATA\Programs\mpv-AnimeJaNai"
$tag = (Invoke-RestMethod https://api.github.com/repos/the-database/mpv-AnimeJaNai/releases/latest).tag_name
$tag   # en diciembre de 2026: 3.13.0
$setup = "$env:TEMP\mpv-AnimeJaNai-Setup-$tag.exe"
Invoke-WebRequest "https://github.com/the-database/mpv-AnimeJaNai/releases/download/$tag/mpv-AnimeJaNai-Setup-$tag.exe" -OutFile $setup
# Silencioso, sin asociar los archivos de vídeo a mpv (!assocvideo), en la carpeta por defecto
Start-Process $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/MERGETASKS="!assocvideo"' -Wait
Test-Path "$dir\mpv.exe"   # tiene que decir True
```

Si Windows SmartScreen bloquea el instalador (no está firmado): botón «Más información › Ejecutar de
todas formas». Si el instalador da guerra, la alternativa portátil es el archivo
`mpv-upscale-2x_animejanai-full-package-$tag.7z.001` de la misma release, descomprimido con `7zr.exe`
(https://github.com/ip7z/7zip/releases/latest/download/7zr.exe). Deja el **contenido** de la carpeta
`mpv-upscale-2x_animejanai-v$tag\` dentro de `$dir`.

## 2. El modelo 2xLiveActionV1_SPAN

```powershell
$onnx = "$dir\animejanai\onnx\2xLiveActionV1_SPAN_490000.onnx"
Invoke-WebRequest "https://github.com/jcj83429/upscaling/raw/f73a3a02874360ec6ced18f8bdd8e43b5d7bba57/2xLiveActionV1_SPAN/2xLiveActionV1_SPAN_490000.onnx" -OutFile $onnx
(Get-FileHash $onnx -Algorithm SHA256).Hash
# Tiene que ser: BFA72F3C6347076AED140D0836CEE30C27EA434C047BEEAF9466469483836ECC
```

Datos: 1.654.748 bytes, ONNX opset 14, fp32, entrada/salida `[batch,3,alto,ancho]` dinámica, RGB.
Licencia Apache-2.0 según su repositorio (OpenModelDB dice CC-BY-NC-SA-4.0); para uso en casa da igual.

## 3. El perfil «LiveAction» (que escale también a 60 fps)

Los perfiles de serie (Quality/Balanced/Performance) **no escalan vídeo de más de 31 fps**, así que
un directo de esports a 60 fps pasaría sin escalar. Este perfil propio usa el modelo SPAN desde
cualquier resolución hasta 1080p, a cualquier fps, y queda como perfil por defecto:

```powershell
$conf = "$dir\animejanai\animejanai.conf"
Copy-Item $conf "$conf.original" -ErrorAction SilentlyContinue
@"
[global]
config_version=3
backend=CUDA
logging=yes
default_slot=1

[slot_1]
profile_name=LiveAction SPAN
chain_1_min_resolution=0x0
chain_1_max_resolution=1920x1080
chain_1_min_fps=0
chain_1_max_fps=0
chain_1_rife=no
chain_1_model_1_name=2xLiveActionV1_SPAN_490000
chain_1_model_1_resize_height_before_upscale=0
chain_1_model_1_resize_factor_before_upscale=100
"@ | Set-Content -Encoding ascii $conf
```

Así, 1080p pasa a 2160p con el modelo, y 720p pasa a 1440p con el modelo y mpv escala el resto
hasta 2160p. `model_1_name` es el nombre del archivo sin `.onnx`; si no lo encuentra, se salta la
cadena sin avisar.

## 4. yt-dlp al día, y Deno para YouTube

El paquete trae su `yt-dlp.exe`, pero no lo actualiza solo. Desde finales de 2025, para YouTube
yt-dlp necesita además un motor de JavaScript: Deno, que vale con dejarlo junto a `yt-dlp.exe`.

```powershell
& "$dir\yt-dlp.exe" -U
$zip = "$env:TEMP\deno.zip"
Invoke-WebRequest https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip -OutFile $zip
Expand-Archive $zip -DestinationPath $dir -Force
& "$dir\deno.exe" --version
& "$dir\yt-dlp.exe" -F "https://www.youtube.com/watch?v=dQw4w9WgXcQ" | Select-Object -Last 5   # que liste formatos
```

## 5. Probarlo a mano

Busca un directo de Twitch a 1080p60 (una partida de LoL o Valorant) y ábrelo así:

```powershell
& "$dir\mpv.exe" --fs --ytdl-format="bv*[height<=1080]+ba/b[height<=1080]" "https://www.twitch.tv/CANAL"
```

Mientras se ve:

1. **¿Escala de verdad, y con qué?** Abre `"$dir\animejanai\currentanimejanai.log"` y busca
   `native kernels:` (bien: kernels CUDA) o `TensorRT (native kernels not used: …)`. `Ctrl+J` en mpv
   también enseña el estado del escalador.
2. **¿Va fluido?** Pulsa `Shift+I` para ver las estadísticas y mira **Dropped frames** (y «Mistimed»)
   durante un minuto. Si suben sin parar, la tarjeta no llega a 60 fps con ese modelo.
3. **GPU:** en otra ventana, `nvidia-smi --query-gpu=utilization.gpu,power.draw,temperature.gpu --format=csv -l 2`
   (`Ctrl+C` para parar).
4. **Comparar:** abre la consola de mpv con la tecla `` ` `` y escribe `script-message aji-slot 0`
   (escalado apagado) y `script-message aji-slot 1` (SPAN), y mira el marcador, los nombres y la
   hierba/el público. Compáralo también con lo mismo en Chrome con RTX VSR.
5. Repite con un **VOD de YouTube a 1080p60** (un partido de la LVP, por ejemplo).
6. **Si se pierden fotogramas a 1080p60**, prueba la fuente a 720p (el modelo trabaja con 2,25 veces
   menos píxeles): `--ytdl-format="bv*[height<=720]+ba/b[height<=720]"`.

## 6. Mandar los resultados de vuelta

Rellena esto en un `resultados-mpv.txt` y mándalo al Mac por Taildrop:

```text
Versión de mpv-AnimeJaNai:
Escalador (native kernels / TensorRT), línea del log:
Twitch 1080p60 con SPAN: dropped frames en 1 min, uso de GPU %, W, ºC:
YouTube 1080p60 con SPAN: igual:
720p60 con SPAN (si hizo falta): igual:
YouTube funciona (sí/no, error):
Comparación a ojo, SPAN contra apagado y contra Chrome con RTX VSR (marcador, texto, hierba, movimiento):
Problemas (ventanas, avisos, cortes, retraso del directo):
```

```powershell
tailscale file cp .\resultados-mpv.txt aitors-macbook:
```

## 7. Usarlo desde Atalaya

Con el agente 0.5.0 o posterior (se actualiza solo), en **Ajustes del PC › Reproductor** elige
**mpv (experimento)**. Los enlaces de YouTube y Twitch se abren entonces en este mpv a pantalla
completa, sin controles ni duración en pantalla, y el mando sigue funcionando: pausa, saltos,
velocidad y silencio. **Escalado 4K** enciende y apaga el modelo SPAN al momento, sin reiniciar nada,
así que sirve para comparar en la tele. Lo que no hay en modo mpv: «Sin spoilers» (no hace falta,
porque no se ve nada de la web), la tabla o la agenda dibujadas encima del vídeo, y el chat. Si
`mpv.exe` no está donde se espera, Atalaya sigue usando Chrome y lo avisa en Ajustes.
