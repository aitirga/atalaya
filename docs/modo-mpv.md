# Escalado en el PC de la tele

Con el agente 0.9.0, mantén pulsado **Escalado 4K** en el Mando o en Ajustes
del PC y desliza hasta el modo que quieres. También puedes levantar el dedo
y tocar una opción. Un toque corto desactiva o recupera el último modo.

También puedes tocar el nombre del modelo debajo de los botones del mando.
Pausa un vídeo y cambia de modelo para comparar la misma imagen.

- **Automático** pide RTX VSR en Chrome. En mpv prueba Balanced Sharp y, si
  hace falta, baja a Performance Sharp, Performance y Natural. Si falta Balanced
  Sharp, usa Balanced hasta 30 fps y Performance para el resto.
- **Balanced Sharp**, **Performance Sharp**, **IA Balanced** e **IA Performance**
  abren YouTube y Twitch en mpv. Puedes pasar de uno a otro sin reabrir el vídeo.
- **GameUp 2×** se ofrece cuando está instalado TensorRT. Es experimental.

- **NVIDIA RTX VSR** funciona en Chrome y se solicita en mpv mediante Direct3D 11.
  Cambiar entre CUDA y Direct3D 11 vuelve a abrir el vídeo. Activa Superresolución
  en la app NVIDIA y usa su indicador para verificar la intervención del controlador.
- **Natural** deja el escalado convencional del reproductor.

## 1. Instalar mpv-AnimeJaNai en Windows

El agente busca `%LOCALAPPDATA%\Programs\mpv-AnimeJaNai\mpv.exe`. Los modelos
HD V3.1 vienen incluidos en 3.13.0. El antiguo modelo LiveAction SPAN que se
usaba en el perfil 1 perdía 256 de 300 fotogramas en la prueba de 1080p60.
Ya no hace falta descargarlo ni crear un perfil propio.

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

## 2. yt-dlp al día, y Deno para YouTube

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

## 3. Comprobar el resultado

Pon el PC a 3840 × 2160 y 60 Hz. En Ajustes del PC elige mpv. Repite el mismo
minuto de un vídeo 1080p60 en cada modo, y prueba un directo de Twitch.
Compara el marcador, el movimiento, los descartes de mpv y el consumo de la GPU.

El agente usa los perfiles internos 1011 (Performance) y 1010 (Balanced) para
evitar el límite de 31 fps de los perfiles normales 1003 y 1002. El perfil 0
desactiva el filtro. En RTX VSR, mpv se inicia sin el perfil CUDA y el filtro
`d3d11vpp` se ajusta al tamaño de la pantalla.

El agente usa un archivo aparte, `animejanai/atalaya-v1.conf`, para los perfiles
21 (Balanced Sharp), 22 (Performance Sharp) y 23 (GameUp). Conserva el archivo
`animejanai.conf` del usuario.

Tras seis segundos de margen, dos intervalos seguidos de cuatro segundos con
más del 5 % de descartes o sin aumento de resolución hacen que el agente baje
al siguiente modo. Si fallan Balanced o GameUp, prueba Performance. El mando
muestra el modo aplicado y conserva la selección. Vuelve a elegirla para reintentar.

## GameUp

Al seleccionarlo por primera vez, el agente descarga en el PC el modelo
[2x GameUp-TSCUNet de Kim2091](https://github.com/Kim2091/Kim2091-Models/releases/tag/2x-GameUp_TSCUNet)
(66 MB). El modelo y su adaptación para uso no comercial mantienen la licencia
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
El agente verifica el SHA-256 del original y de la copia adaptada. Cambia la
entrada, la salida y la conversión final de FP32 a FP16 para el filtro temporal
de cinco fotogramas de AnimeJaNai. Los pesos se conservan.

La primera compilación de TensorRT para cada resolución puede tardar varios
minutos. Puedes cambiar de modo mientras tanto. El mando solo confirma GameUp
cuando el registro del motor identifica el modelo y mpv indica el doble de
altura. Si la preparación falla o tarda más de diez minutos, prueba Performance.
La velocidad depende de la tarjeta y la resolución. Automático nunca descarga GameUp.
