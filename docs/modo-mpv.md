# Escalado en el PC de la tele

Con el agente 0.9.3, mantén pulsado **Escalado 4K** en el Mando o en Ajustes
del PC y desliza hasta el modo que quieres. También puedes levantar el dedo
y tocar una opción. Un toque corto desactiva o recupera el último modo.

También puedes tocar el nombre del modelo debajo de los botones del mando.
Pausa un vídeo y cambia de modelo para comparar la misma imagen.

- **Automático** pide RTX VSR en Chrome. En mpv prueba Balanced Sharp y, si
  hace falta, baja a Performance Sharp, Performance y Natural. Si falta Balanced
  Sharp, usa Balanced hasta 30 fps y Performance para el resto.
- **Balanced Sharp**, **Performance Sharp**, **IA Balanced** e **IA Performance**
  abren YouTube y Twitch en mpv. Puedes pasar de uno a otro sin reabrir el vídeo.
- **Sharp + Detalle** aplica Performance Sharp y refuerza los contornos en la salida.
  Puede acentuar la compresión. Prueba con las letras y las barras de vida.
- **Sharp + TemporalFix** usa siete fotogramas para estabilizar la imagen antes de
  Performance Sharp. Comprueba en movimiento si reduce el parpadeo. Consume más GPU
  y puede perder detalle en texturas. Requiere el modelo TemporalFix S1 instalado.
- Las dos opciones adicionales son manuales. Si no mantienen el ritmo vuelven a
  Performance Sharp. El mando indica el perfil activo y los descartes de mpv
  en el último intervalo de unos cuatro segundos mientras se reproduce el vídeo.

- **NVIDIA RTX VSR** funciona en Chrome y se solicita en mpv mediante Direct3D 11.
  Cambiar entre CUDA y Direct3D 11 vuelve a abrir el vídeo. Activa Superresolución
  en la app NVIDIA y usa su indicador para verificar la intervención del controlador.
- **Natural** deja el escalado convencional del reproductor.

## Suavizar el movimiento con LSFG 4.0

Con el agente 0.14.0, instala o actualiza Lossless Scaling en Steam en el PC
de la tele. La versión 3.3 incluye LSFG 4.0. Cierra la aplicación si la tenías
abierta. Activa **LSFG 4.0** junto a **Escalado 4K**, en el mando o en los
ajustes del PC. Atalaya guarda la elección para ese PC. De inicio está desactivada.

Chrome pide RTX VSR o mpv aplica el filtro elegido. Después, Lossless Scaling
captura la ventana con Windows Graphics Capture y genera fotogramas en modo
adaptativo. Su escalado espacial queda desactivado para evitar un segundo
escalado. Puedes cambiar el filtro o dejar la imagen en Natural sin perder LSFG.

La tele debe ser la pantalla principal de Windows. El agente usa su frecuencia
como objetivo y omite la generación si el vídeo ya alcanza el 95 % de esa
frecuencia. En una tele de 60 Hz, un vídeo de 24 fps activa LSFG y uno de
59,94 fps se reproduce directamente. El mando indica el objetivo y confirma
la aparición de la ventana de salida. Para medir los fps usa el contador de
Lossless Scaling en una prueba aparte.

El agente espera al vídeo en primer plano y a pantalla completa. Al pausar,
salir de pantalla completa, cerrar o cambiar de reproductor, detiene su copia.
También reacciona al cambio de entrada o apagado que comunique la tele.
Al reanudar, espera unos segundos a que vuelva a aparecer **Activo**.

El agente deja intacta una instancia que hayas abierto por tu cuenta. Para
iniciar la suya, guarda el archivo de preferencias en
`%LOCALAPPDATA%\Lossless Scaling\Settings.atalaya-backup`, carga un perfil
temporal con Ctrl+Alt+F24 y repone `Settings.xml` al confirmar la captura o
cancelar el arranque. Si Windows se interrumpe justo en ese momento, comprueba
la copia de seguridad antes de editar el perfil a mano.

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

El agente usa un archivo aparte, `animejanai/atalaya-v2.conf`, para los perfiles
21 (Balanced Sharp), 22 (Performance Sharp) y 24 (TemporalFix con Performance Sharp). Conserva el archivo
`animejanai.conf` del usuario.

Tras seis segundos de margen, dos intervalos seguidos de cuatro segundos con
más del 5 % de descartes o sin aumento de resolución hacen que el agente baje
al siguiente modo. Si falla Balanced, prueba Performance. El mando
muestra el modo aplicado y conserva la selección. Vuelve a elegirla para reintentar.
