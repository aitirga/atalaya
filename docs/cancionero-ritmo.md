# Tocar con el Cancionero

En **Casa → Tools → Cancionero**, abre una canción en **Acordes** para ensayar a solas. Si diriges **En directo**, encontrarás **Ritmo** junto al tono en el iPad o en la barra inferior del móvil. La base solo suena en el dispositivo que la inicia y en la salida de audio que tenga elegida.

1. Elige **Marcar** al menos tres veces a pulso, mueve el deslizador o pulsa **Detectar** y toca cinco o más pulsos regulares. Si ya tienes **Me sigue** activo, toca **Usar … BPM** para tomar su medida sin abrir otro micro.
2. Elige el compás. Pop y Balada van en 4/4, Vals en 3/4 y Balanceo en 6/8. En 6/8 marca dos pulsos grandes por compás. Si el micro cuenta las subdivisiones, usa **½**. Si agrupa dos pulsos, usa **×2**.
3. Edita el bombo, la caja y el charles. Cada toque en una casilla alterna silencio, golpe y acento. Al tocar el estilo se restaura su patrón. El dispositivo recuerda el último ajuste por canción.
4. Activa **Un compás de entrada** y pulsa **Tocar en bucle**. Puedes cerrar el panel y seguir leyendo la hoja. Pulsa el botón rojo para parar. El tempo queda fijo desde el arranque para que el micro no se persiga a sí mismo. Si quieres otro, para y vuelve a medir.
5. Para llevarte la base, elige 1, 8, 32 o 64 compases y pulsa **WAV**. El archivo mono PCM de 16 bits a 24 kHz contiene la base a nivel fijo. La entrada y el volumen de escucha solo se aplican al tocar en la página.

## Salida del piano

Elige el piano como salida de **audio Bluetooth** en el teléfono o tableta. Toca siguiendo lo que oyes en sus altavoces. El retardo inalámbrico puede separar el indicador visual del sonido. Si el instrumento tiene **AUX IN**, también puedes usar un cable de audio desde la salida del dispositivo. En el [Roland GO-61P](https://www.roland.com/us/products/gopiano_go-61p/specifications/) están documentadas ambas vías. El [GO-88P](https://www.roland.com/us/products/gopiano_go-88p/specifications/) admite audio Bluetooth. El emparejamiento MIDI transmite eventos musicales y por sí solo no transporta el WAV.

La prueba pendiente en el instrumento consiste en escuchar una vuelta, tocar dos y parar durante otra. Con **Me sigue** activo, la línea debería avanzar con el piano y quedarse quieta al oír solo la base. Si cambia la salida al abrir el micro, prueba a medir primero con **Detectar**, dejar que se cierre y después arrancar la base.

## Qué mide el micrófono

El navegador necesita HTTPS o localhost. **Detectar** se detiene al encontrar un pulso o tras 14 segundos de escucha. **Me sigue** se mantiene activo para seguir los acordes y resaltar la línea estimada. El análisis se hace en el dispositivo. Solo se comunica la sección a quienes siguen el directo. El audio del micro se descarta.

El pulso se estima a partir de ataques, en ventanas de 10 ms. Se comparan pulsos de 45 a 200 BPM según cuántos ataques encajan y cuántos pulsos tienen una nota. El seguimiento de la letra estima la posición por separado. Aprovecha los cambios de acorde, considera entradas a mitad de estrofa, descarta ruido sin tono y corrige el retardo de la ventana de análisis. El filtrado no garantiza que desaparezca todo el sonido de los altavoces. Para corregir estrofas idénticas o un salto, toca la línea donde estás.

## Pruebas que se pueden repetir

Ejecuta `just check-cancionero` y `just medir-atril` desde el proyecto. La segunda orden necesita FFmpeg y usa las muestras locales de piano. Cada fila es un ensayo simulado con una línea por acorde, cuatro pulsos por línea y ruido reproducible. Se muestrea la posición diez veces por segundo. `linePct` cuenta aciertos en la línea exacta, `nearPct` cuenta errores de menos de una línea y `meanError` da el error absoluto medio en unidades de la hoja. Se incluye el tiempo que tarda en ubicarse. El valor de BPM es el estimado al final de la prueba.

| Entrada en la secuencia | BPM | Transporte | Línea correcta en 0.10.205 | Con los cambios |
| --- | ---: | ---: | ---: | ---: |
| Inicio | 100 | 0 | 89 % | 91 % |
| Inicio con ruido | 80 | +2 | 91 % | 91 % |
| Inicio con más ruido | 130 | −2 | 86 % | 86 % |
| Línea 9 | 95 | 0 | 75 % | 78 % |
| Línea 14 | 110 | +3 | 47 % | 72 % |
| Línea 5 | 71 | 0 | 78 % | 82 % |
| Inicio con batería | 100 | 0 | 90 % | 90 % |
| Línea 14 con batería | 110 | +3 | 46 % | 72 % |

En los seis casos sin batería la estimación final coincidió con el tempo de entrada. En los dos últimos se fijó el tempo y se mezcló la batería digitalmente. Estas mediciones no estiman la precisión en una sala con voces, reverberación y un piano real.

## Propuesta de IA

La primera prueba que haría es **proponer dos variaciones editables**. Al marcar el ritmo, se podrían recoger dos compases de tiempos e intensidades normalizados. La persona elegiría el compás y el carácter, por ejemplo «suave» o «más animado». Un modelo propondría las casillas de las tres pistas. El mismo reproductor local se encargaría del tempo, la entrada y la exportación. Se podría escuchar cada propuesta antes de aceptarla y volver al patrón anterior.

[Drumify y Groove de Magenta Studio](https://magenta.withgoogle.com/studio) documentan dos tareas útiles para este diseño. La primera convierte una secuencia rítmica en un acompañamiento y la segunda ajusta el momento y la fuerza de los golpes. Habría que comprobar por separado el rendimiento en 3/4 y 6/8. La rejilla actual representa intensidades y corcheas, así que los pequeños desplazamientos de tiempo requerirían ampliar el formato.

Para evaluar el prototipo usaría la misma entrada con el patrón manual y las dos propuestas. Comprobaría si respetan el primer pulso, si dejan sitio para la mano izquierda y si el intérprete puede mantener el tempo al repetir 16 compases. La aceptación sería explícita y los datos de entrada se limitarían a golpes, sin grabaciones ni letras.

Esta función de IA sigue siendo una propuesta. Sound bloqueó la prueba de generación de audio. Los patrones que hay en la aplicación se editan y se reproducen localmente.
