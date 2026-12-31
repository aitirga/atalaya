# Tocar con el Cancionero

Abre una canción en **Casa → Tools → Cancionero**. En una sola hoja puedes leer, corregir la letra, colocar acordes y ensayar. La hoja ocupa la pantalla y encima queda una sola barra (dos filas cortas en el móvil). Lo que se abre, como **Ritmo**, **Ajustes** o los acordes, se pone sobre la hoja sin moverla.

## Ensayar con la hoja

1. Pulsa **Tocar**. En **Ajustes** eliges si suena la parte en bucle, desde un punto o la canción entera. La barra muestra el acorde actual y el siguiente, y los pulsos corren por su borde. En la hoja, una sola raya a la izquierda señala la parte por la que vas y las demás se atenúan un poco. El acorde que toca va subrayado. Es experimental y se quita en **Ajustes → Punto en vivo**. El ensayo es privado. Las personas que siguen el QR permanecen en su sitio.
2. Toca la letra para situarte en esa línea. Se activa **Desde aquí**. Si ya estás tocando, el acompañamiento salta a ese compás sin repetir la cuenta de entrada. El navegador recuerda dónde empezar la próxima vez.
3. Mantén pulsada la letra para poner un acorde o corregirla ahí mismo. Sin levantar el dedo puedes llevar la marca a otra sílaba. Al soltar, el selector se abre abajo en **Acorde**: elige uno y queda puesto. Con **Letra** escribes en ese mismo renglón, con el cursor donde tocaste. Tres toques seguidos van directos a la letra. Intro abre otra línea debajo, y en una vacía termina, igual que **Listo**. **Cancelar** o Esc lo dejan como estaba.
4. Toca un acorde para cambiarlo. Arrástralo por la hoja para moverlo. La hoja no se desplaza, salvo si dejas el dedo quieto junto a un borde. El ajuste favorece los comienzos de palabra y de sílaba y evita pisar otro acorde. Suelta fuera de la hoja o pulsa Esc para cancelar.
5. En **⋯** están el tamaño de la letra, que también usarás en directo, y **Seguir**, que puedes desactivar para desplazarte a mano. **Entera** intenta encajar la canción por columnas. **Solo la hoja** deja la misma vista que en directo, donde también puedes tocar un acorde para saltar a él. Vuelve con el botón de las flechas hacia dentro o con Esc.

**Editar** convierte la hoja en el editor, sin abrir nada al lado, y se edita una cosa cada vez:

- **Acordes**, que es como se abre. Un toque elige un acorde o la sílaba donde va uno. Otro toque ahí mismo, o fuera de la letra, lo suelta. Nunca se pone a escribir texto.
- **Letra**. Un toque en cualquier renglón escribe en él. Intro abre otra línea o parte la que hay, y Borrar al principio la une a la de arriba. Una línea vacía separa dos estrofas y puedes pegar una letra entera. El título, el autor y el nombre de cada parte se cambian en su sitio. Junto al nombre están los botones para mover, duplicar, unir o eliminar la parte.

Las flechas de los lados pasan a la canción anterior o a la siguiente sin salir de **Editar**. También valen las flechas del teclado y deslizar el dedo a izquierda o derecha por la hoja, editando o no.

El semidisminuido se escribe **ø** y el disminuido **°**. Las teclas negras se llaman siempre Do♯, Mi♭, Fa♯, La♭ y Si♭, se escriban como se escriban.

Toca un hueco entre dos partes, o mantén el dedo en él, para añadir ahí una estrofa, un estribillo, acordes sin letra, una **Frase** o algo **Especial**. Estas dos van en otro color y son opcionales: el seguidor no las espera y el acompañamiento no las toca. Si no escribes nada, desaparecen.

Con un piano MIDI conectado, toca un sitio de la letra en **Editar** y toca el acorde en el piano: queda puesto ahí, y otro acorde lo sustituye. Reconoce tensiones, alteraciones y otros bajos, aunque falte la quinta, tengas el pedal pisado o el bajo suene un poco antes. Si las mismas teclas pueden llamarse de otra manera, las demás opciones salen al lado, en **O bien**. También cambia el acorde que tengas elegido. Si no aparece el piano, pulsa **Conectar piano**.

Toca la marca **bis** al final de una línea para quitarlo, cambiar cuántas líneas se repiten o cuántas veces se cantan. Para poner uno, mantén pulsada la línea y toca **Bis**. En los estribillos iguales cambia en todos.

Si varios estribillos dicen lo mismo, lo que escribes en uno va a todos. Elige **Solo aquí** para cambiar solo ese.

La letra y los acordes se guardan en la canción. La hoja y el arreglo se deshacen por separado. Los botones del arreglo están en la cabecera de **Ritmo** y de **Ajustes**. Si mantienes la estructura importada, las correcciones pasan a las partes cuyos compases siguen coincidiendo con la hoja. Cambiar el número de compases detiene la reproducción. El tempo, los instrumentos y sus volúmenes se conservan.

Cuando una parte tiene compases propios, la posición de la línea puede ser aproximada. **Usar acordes de la hoja** sustituye los compases de esa parte y permite deshacer el cambio. Si añadiste o quitaste secciones y quieres reconstruir todo el arreglo, usa **Opciones del arreglo → Volver a importar las partes de la hoja**.

Para probarlo en el ordenador, ejecuta `just ensayo-preview` y abre [Taller de piano](http://127.0.0.1:18218/#/casa/tools/canciones/e05a70000001/ensayo). La primera sesión empieza con cinco partes y trece compases a 96 BPM. Prueba **Inversiones** en bucle y después **Canción** para escuchar los cambios de instrumentación. El servidor solo escucha en este ordenador y conserva el arreglo de Taller de piano en `~/.local/share/atalaya/ensayo-preview/18218.json`. El resto de la demo se reinicia al pararla. Para probar el ejercicio inicial sin tocar tu arreglo, ejecuta `just ensayo-temporal` y usa el enlace del puerto 18220.

## Quién manda, el piano o la banda

Con **Me sigue** activo y un piano conectado manda el piano, en el ensayo y en directo. La marca va a la parte que tocas, la banda se ajusta a tu tempo compás a compás y salta contigo si cambias de parte. El botón lleva un piano si lee las teclas y un micrófono si escucha. Con el micrófono solo se mueve la hoja, porque también oiría a la banda. Sin **Me sigue**, la banda va a tempo fijo.

Si repites los dos últimos versos, el último o la parte entera, la marca sube contigo, aunque la hoja no ponga **bis**. Los bis escritos se esperan en sus propias líneas y puedes saltártelos.

Si el navegador ya tiene permiso MIDI, el piano se reconoce al abrir la canción. Mientras editas la letra o los acordes, las teclas no mueven la hoja. Toca una línea para decir por dónde vas.

## Elegir el ritmo

Pulsa el botón que lleva el nombre del ritmo y su tempo. La hoja **Ritmo** es la misma en el ensayo y en directo.

- Toca una tarjeta, por ejemplo **Zortziko** o **Villancico**, y toda la canción pasa a ese ritmo. Si está sonando, entra en el siguiente compás. La tarjeta avisa cuando cambia el compás («Pasa a 5/8»).
- Ajusta el tempo con **−**, **+** o **Marcar**. El tempo propio de cada ritmo se adopta al elegirlo, salvo que ya hubieras puesto otro en el mismo compás.
- **Suena** elige entre solo ritmo, con bajo o el grupo entero. **Fuerza** cambia la intensidad.
- **Anacrusa** aparece cuando la letra empieza antes del primer acorde. Indica cuántas corcheas se cantan antes del primer compás: la barra dice **¡Entra!**, empiezas tú y la banda entra contigo en el primer compás.
- En el ensayo, **Deshacer arreglo** recupera lo anterior sin parar la música. En directo los cambios son solo para ese día.
- Un arreglo con golpes editados a mano, o con un ritmo que ya no está en la lista, aparece como **Propio** y suena igual que cuando lo guardaste.

Todo lo demás está en **Más ajustes**. En el ensayo abre **Ajustes**, con las partes, los compases, el mezclador, los generadores y el WAV. En directo abre el mezclador.

## Probar ritmos y bajos por partes

1. En **Ajustes** pulsa **Estilo de esta parte**. Elige un compás y uno de los 24 estilos vascos, navideños y populares. Prueba **Arin-arin**, **Grupo** y **Escuchar**. Mientras suena, toca **Porrusalda**, **Trikitixa** o **Villancico**. El indicador muestra el acorde, el pulso y la base que estás oyendo. El cambio entra al comienzo del siguiente compás disponible sin volver al principio. Si tocas en el último instante, puede esperar un compás más. **Comparar con mi arreglo** permite alternar con tu versión. **Cerrar sin cambios** descarta la prueba.
2. Elige **Batería**, **Batería y bajo**, **Grupo** o **Mis pistas**. Grupo añade guitarra y reparte cuerdas y fondo según la parte. Mis pistas respeta los instrumentos activos de cada parte. Los volúmenes se conservan. Donde falten acordes solo oirás la percusión.
3. En **Bajo**, prueba **Nota base**, **Quintas**, **Octavas** o **Enlace**. El primer ataque de cada acorde respeta el bajo escrito, incluso en las inversiones. Con varios ataques, Enlace busca una nota del acorde próxima al siguiente bajo. En un bucle tiene en cuenta la vuelta al inicio.
4. Ajusta la intensidad. Subir **Swing** retrasa la segunda corchea de cada pulso, salvo en 6/8. En 5/8, al máximo da los puntillos del zortziko. Puedes activar remates de batería cada cuatro compases y al cierre de la parte. Con **Variar batería, bajo y guitarra en los compases pares**, el bombo y el bajo marcan un contratiempo y la guitarra responde en otro. La primera vuelta del patrón tiene cuatro compases. La rejilla original se conserva y el WAV incluye las variaciones. Los BPM de cada estilo son orientativos. Marca **Usar … BPM en toda la canción** para adoptar ese tempo.
5. Pulsa **Aplicar a esta parte** o elige **Toda la canción**. Puedes aligerar la introducción, los puentes y el final, y reforzar los estribillos. Si cambias de compás se adapta toda la canción. Los acordes y el número de compases se mantienen. **Deshacer arreglo** revierte la operación completa.

## Usar la misma base en otra canción

1. Ajusta la parte que quieras guardar. Si estás probando un estilo, aplícalo primero. En **Estilo de esta parte → Mis bases** escribe un nombre y pulsa **Guardar base**. Se copia la parte seleccionada del ensayo, incluso si has editado los golpes a mano.
2. En la otra canción abre **Estilo de esta parte → Mis bases**, elige la base y pulsa **Escuchar**. Los acordes proceden de esta segunda canción. Se mantienen los nombres de las partes, su duración en compases y sus niveles. Puedes conservar también sus pistas activas o usar las de la base.
3. Si quieres recuperar los niveles originales o el tempo de la base, marca cada opción por separado. Revisa el aviso cuando cambie el compás, porque en ese caso se adapta toda la canción. Pulsa **Aplicar**. **Deshacer arreglo** recupera los ajustes anteriores.

También tienes las bases del mismo compás en **Mezclador → Estilo**, tanto en ensayo como en directo. Este acceso rápido toma solo el patrón. Se mantienen los instrumentos activos, el tempo y los volúmenes de la canción que estás tocando.

La biblioteca admite 24 bases por navegador y funciona sin conexión. Guarda el nombre que elijas, los patrones y los ajustes de interpretación y mezcla. La letra y los acordes quedan fuera. Al borrar los datos del navegador se pierde esta biblioteca. Quitar una base de la lista deja intactos los arreglos en los que ya la aplicaste.

## Escucha y mezcla en directo

Al dirigir una canción, el acompañamiento empieza apagado. Pulsa **+ Acompañamiento** para mostrar los controles y **Tocar** cuando quieras empezar. Para quitarlo, pulsa **Acompañamiento** en **⋯** o **Apagar acompañamiento** en el mezclador. La banda se para y se ocultan sus controles. Puedes seguir leyendo, desplazarte y usar el seguimiento por micrófono.

La casilla **Acompañamiento en directo**, en **Ajustes**, guarda esa decisión por canción en el navegador. Si aún no has elegido y ensayas con sonido mediante **Tocar**, la próxima vez verás los controles. Abrir la hoja, guardar un arreglo, escuchar una prueba, la cuenta de entrada o tocar con el volumen a cero no los activan. Si lo apagas tú, seguirá apagado aunque vuelvas a ensayar. La reproducción siempre requiere un toque.

Con el acompañamiento activo tienes sobre la hoja la misma barra que en **Ensayo**, con **Tocar**, el ritmo y su tempo. El volumen de escucha se abre con el altavoz (en el móvil, en directo, está en **⋯**) y va del 0 al 600 %. Sube poco a poco con **+** o arrastra el deslizador. Pulsa el porcentaje para volver al 100 % y el altavoz para silenciar o recuperar el nivel anterior. El navegador recuerda tu preferencia. La amplificación se aplica a la escucha, con un limitador de picos. El volumen físico del iPad, la mezcla guardada y el archivo WAV son independientes.

- El **Mezclador** es una ventana flotante. En directo se abre con **Ritmo → Más ajustes** y en el ensayo, desde **Ajustes**. Muévela por su cabecera con el dedo o las flechas. Puedes seguir tocando, cambiar de línea o cerrar la ventana mientras suena el acompañamiento.
- Toca el nombre de una pista para activarla o silenciarla. Arrastra su control para ajustar el nivel. La cabecera indica qué parte estás mezclando. Si entra el estribillo mientras ajustas la estrofa, el control sigue ajustando la estrofa hasta que levantes el dedo. En el ensayo los cambios se guardan con esa parte siguiendo tus preferencias de guardado.
- En directo partes del último arreglo guardado en Atalaya. Si aún no tienes arreglo, puedes tocar con la propuesta inicial. Al cambiar el tono también se transporta el acompañamiento. El público sigue viendo la letra. Solo quien dirige controla la mezcla.
- En el **Mezclador** puedes cambiar el **Estilo** dentro del mismo compás tanto en ensayo como en directo. Se mantienen el tempo, las pistas activas y sus niveles. Marca **Aplicar cambios a toda la canción** para extender los próximos cambios de estilo y de instrumentos. Un deslizador solo modifica su instrumento.
- Usa **−** y **+** a los lados del tempo o pulsa **Marcar** al menos tres veces a ritmo. En 6/8 marca dos pulsos grandes por compás. El tempo afecta a toda la canción. Si está en marcha un bucle con velocidad progresiva, páralo antes de cambiarlo.
- El volumen responde al instante. Los cambios de estilo y tempo entran a compás. En directo todos estos ajustes de la mezcla son temporales. **Restaurar mezcla** recupera el arreglo del inicio, incluido el tempo. Al cambiar de canción o salir del directo se descartan estos retoques. Para conservar cambios, usa **Editar** y guárdalos en el ensayo.
- En directo pulsa **Repetir** antes de que acabe la parte para volver a su primer compás. Puedes activarlo incluso antes de tocar. Pulsa **En bucle** para continuar con la parte siguiente cuando acabe la vuelta. En una pantalla estrecha busca el botón con las dos flechas al principio de la barra. **Parar** desactiva la repetición.

## Montar un ensayo

1. **Empieza por la estructura.** La primera vez se copian las partes y los acordes de la hoja, incluidos los bises y los estribillos repetidos. Si hay cejilla se usa el sonido real. La hoja no indica duraciones exactas, así que se propone un compás por acorde y cuatro compases vacíos donde faltan acordes. La primera vez se propone **Pop suave**.
2. **Ajusta cada parte.** Elige su nombre, tipo y número de compases. En cada compás puedes poner hasta cuatro acordes separados por espacios. Se reparten por igual. Un compás vacío deja sonar solo la percusión. Al ampliar la parte se repite la secuencia. Al acortarla se quitan los últimos compases. Puedes deshacer y rehacer.
3. **Añade una variación.** Pulsa **Variación** para copiar la parte y editarla por separado. Usa las flechas para cambiar el orden y **Añadir parte** para crear una en blanco detrás de la elegida. Caben 48 partes, 64 compases por parte y 512 en total. El tempo y el compás son comunes a toda la canción.
4. **Toca encima.** Elige **En bucle** para repetir la parte, **Desde aquí** para seguir hasta el final o **Canción** para empezar por la primera. La barra queda a la vista al desplazarte y muestra el acorde que suena, el siguiente y los pulsos del compás. Cuando hay varios acordes en un compás, la indicación cambia también entre pulsos. Puedes dividir una parte al acabar el compás que marca el reproductor. En bucle también puedes fijar la duración según los compases que has tocado. Ambas operaciones paran la reproducción y se pueden deshacer.
5. **Mezcla.** Pulsa los nombres para añadir o silenciar batería, bajo, guitarra, cuerdas y fondo sostenido. Al lado de cada volumen hay una rejilla para cambiar los ataques y acentos. La guitarra admite rasgueo o arpegio. El volumen y el silencio cambian al instante. Los demás retoques del patrón entran en el siguiente compás que aún no se haya preparado.
6. **Vuelve a tu ensayo.** Al tocar por primera vez, Atalaya guarda el arreglo de esa canción aunque hayas aceptado la propuesta inicial tal cual. Al editar, espera una pausa breve para guardar todos los cambios juntos. **Guardado** confirma que la edición está en Atalaya. **Guardar**, en la cabecera de **Ajustes** y de **Ritmo**, permite adelantarlo. En la barra solo aparece si algo lleva un rato sin guardarse. Para probar cambios solo en este navegador, desactiva **Guardar automáticamente en Atalaya** en **Opciones del arreglo**. Abrir la canción, escuchar propuestas A/B o tocar notas en el panel MIDI sin aceptarlas deja intacto el arreglo.
7. **Exporta la mezcla.** **WAV** incluye toda la canción con los volúmenes de cada pista, sin cuenta de entrada, volumen de escucha ni grabación del intérprete. Editar los compases del arreglo deja intactos la hoja, el PDF y el QR.

## Repetir un pasaje y ganar velocidad

En **Inversiones**, elige **En bucle → Ajustar bucle**. Selecciona los compases **2** y **3** en **Desde** y **Hasta**. Para practicar un solo compás, pon el mismo número en ambos controles. Los compases del pasaje quedan marcados en azul. En la barra puedes ver el acorde que sonará al volver al principio del pasaje.

Activa **Subir el tempo en cada vuelta**. En el ejercicio de 96 BPM, elige 80 BPM para empezar y +4 BPM por vuelta. La entrada irá a 80 y tocarás a 80, 84, 88, 92 y 96 BPM. El bucle seguirá a 96. Si pulsas **Parar** y vuelves a tocar, empezarás de nuevo a 80. La barra muestra la vuelta y el tempo que suena en ese momento.

El navegador recuerda la última parte, el modo de reproducción y los ajustes de práctica de cada canción. Al cambiar de parte o de número de compases, el bucle vuelve a abarcar la parte entera. **Restablecer** también elimina la subida de tempo. **Desde aquí** y **Canción** reproducen el arreglo a su tempo habitual. Estos ajustes de práctica quedan fuera del WAV y de la edición compartida en Atalaya.

Si **Tocar** está desactivado, comprueba los compases elegidos. Un pasaje en blanco necesita una pista de batería activa con algún golpe y volumen. Si el indicador avanza pero el volumen de escucha está a cero, puedes seguir con la guía visual o pulsar **Subir al 30 %**. El control de escucha es independiente del volumen de las pistas del WAV.

## Generar acompañamientos

Selecciona una parte con acordes y pulsa **Generar**. Elige solo las pistas que quieras cambiar. Para probar un arreglo, activa guitarra y cuerdas, pide «Guitarra arpegiada suave y cuerdas sostenidas que dejen espacio al piano» y escucha **A** y **B**. El color marca las diferencias entre propuestas. Con **Ajustar** recuperas el texto y las pistas elegidas. Puedes aplicar una propuesta a esa parte, añadirla como variación o cerrar sin cambios. En las partes sin acordes puedes generar batería.

- **IA de Atalaya** admite una descripción de hasta 240 caracteres. Usa el asistente configurado en la casa y su cuota de peticiones rápidas. Envía la descripción, los instrumentos seleccionados, el tipo de parte, la cantidad de compases, tempo, métrica y rejilla de ataques. Evita poner datos privados en el texto. No se adjuntan título, letra, acordes, fotos ni audio. El modelo propone patrones originales de un compás, técnica de guitarra, movimiento del bajo y remates para las pistas elegidas. El servidor valida las respuestas y el navegador toca esos patrones sobre los acordes del arreglo.
- **Local** está disponible también en la demo. Puedes abrirlo desde **Estilo de esta parte → Variaciones** para partir de un estilo concreto, o elegir **Automático**. Combina acentos de la canción con el patrón elegido, coordina el bajo con el bombo y aprovecha huecos para la guitarra. Ajusta la intensidad según el tipo de parte. Pulsa **Otra pareja** para generar dos propuestas nuevas sin consultar servicios externos. La síntesis de los cinco instrumentos se realiza en el dispositivo en ambos modos.
- Con **Detectar**, empieza por el primer pulso del compás y marca al menos cinco pulsos. Si se reconocen suficientes ataques, puedes pasar los acentos al charles antes de generar la variación. La rejilla es de corcheas. Se necesita elegir el compás y revisar los acentos, en especial si hay síncopas.

## Tocar los acordes con un piano MIDI

Conecta el piano al sistema por USB o Bluetooth MIDI. Si el navegador admite [Web MIDI](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/requestMIDIAccess) en una página segura o en localhost, verás **Piano MIDI** junto a los controles de tempo. Para la reproducción antes de pulsarlo. Ese botón solicita el permiso de entrada. Si aparece **GO:PIANO MIDI**, comprueba que esté seleccionado. Si hay varios teclados, puedes escoger otro.

- En **Acordes**, toca las notas juntas y suéltalas todas antes del siguiente acorde. Ensayo propone un compás por acorde reconocido. Puedes doblar notas en otras octavas. Las inversiones pueden aparecer con el bajo tras una barra, por ejemplo, **C/E**. Si hay varias lecturas posibles, revisa el resultado. Una nota suelta, un acorde incompleto o una combinación ambigua pueden quedarse fuera.
- Revisa los compases y usa **Quitar último** para repetir una toma. **Añadir variación** conserva la parte anterior y copia su mezcla. **Sustituir los compases de la parte** conserva las pistas y cambia la secuencia completa. En ambos casos puedes deshacer o corregir las casillas antes de guardar.
- En **Pulso**, empieza en el primer tiempo y marca al menos cinco pulsos regulares. Las notas casi simultáneas cuentan como un golpe. Antes de pulsar **Usar … BPM**, elige si también quieres pasar los acentos al charles. El tempo cambia para toda la canción y el charles solo para la parte elegida.

La lectura se detiene al cerrar el panel o cambiar de aplicación. Si pierdes la conexión, conserva los acordes completos y descarta las teclas que quedaban pulsadas. Al volver, comprueba el nombre de la entrada. **Cerrar sin cambios** descarta la toma. El navegador trabaja con los eventos de las teclas sin abrir el micrófono ni guardar una grabación. La salida de sonido se elige por separado.

### Tocar con el iPad y el Roland

En el iPad, [Safari](https://caniuse.com/midi) y [Chrome](https://chromium.googlesource.com/chromium/src/+/HEAD/ios/web/) permiten oír el acompañamiento y medir el pulso con el micrófono. Para que la página reciba las teclas por Bluetooth o USB, instala [MIDIWeb Browser](https://apps.apple.com/es/app/midiweb-browser/id6757226617) en el iPad. La ficha de la app indica iPadOS 17.6 o posterior.

1. Enciende el Roland y activa el Bluetooth del iPad. Si otro equipo tiene conectado **GO:PIANO MIDI**, desconecta allí esa entrada. Para leer las teclas, elige el piano dentro de MIDIWeb. Reserva **Ajustes → Bluetooth → GO:PIANO Audio** para escuchar el acompañamiento en los altavoces del piano. [Manual del GO:PIANO, páginas 8 y 9](https://static.roland.com/assets/media/pdf/GO_PIANO_esp02_W.pdf#page=8).
2. Abre la canción en **Ensayo → Piano MIDI**. Si has editado el arreglo, espera a que se guarde o pulsa **Guardar en Atalaya**. Elige **Abrir ensayo en MIDIWeb**. Si el enlace no se abre, pulsa **Copiar enlace** y pégalo en MIDIWeb.
3. La primera vez, Atalaya puede pedirte que autorices el nuevo navegador. Si después ves la portada, vuelve a abrir el enlace. El arreglo guardado se recupera al abrir la canción. El bucle y el volumen de escucha se ajustan en cada navegador.
4. En MIDIWeb pulsa **Piano MIDI** y acepta el permiso MIDI. Pulsa **Conectar por Bluetooth** y elige **GO:PIANO MIDI**. Si no ves ese botón, usa el control Bluetooth de MIDIWeb. El [selector integrado](https://midiweb.app/developers/) requiere MIDIWeb 2.0.7 o posterior.
5. Espera a ver **Escuchando las teclas**. Pulsa do, mi y sol a la vez. Deberías ver tres teclas iluminadas y, al soltarlas, un compás. **Cerrar sin cambios** descarta la prueba. **Añadir variación** conserva la parte anterior.

## Ensayar sin red

Abre el ensayo con conexión una vez para que el navegador pueda guardar la aplicación y conserva el enlace de la canción. También funciona el enlace que acaba en `/ensayo`. Si el almacenamiento está disponible, los borradores locales se pueden reabrir desde ese enlace incluso después de cerrar la pestaña. También se puede recargar el último arreglo guardado en esa misma pestaña. Esta copia contiene el arreglo y los datos mínimos para identificarlo, sin la letra ni las fotos.

Sin conexión puedes modificar compases y pistas, probar el generador local, tocar y exportar el WAV. Si el navegador dispone de almacenamiento, cada edición deja un borrador local. Con el guardado automático activo, al recuperar la red se sincronizan los cambios pendientes sin cortar el sonido. Si cerraste la aplicación, vuelve a abrir el Cancionero.

Si hay cambios en otro dispositivo, Atalaya pausa el guardado automático. **Abrir la guardada** trae la edición de Atalaya y **Deshacer** recupera tu borrador. **Conservar mi borrador** mantiene tus cambios a la vista. Para sustituir la edición de Atalaya por el borrador, pulsa **Guardar**. Si llega una actualización de la aplicación durante el ensayo, se aplica al salir del editor cuando sea seguro.

## Salida del piano

Empareja el piano una vez en los ajustes Bluetooth del teléfono, tableta u ordenador y elige **GO:PIANO Audio** como salida. En **Salida de audio**, si el navegador permite [elegir un altavoz](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/setSinkId), puedes guardar la elección en ese navegador. Si solo ves la salida del sistema, elige el piano en los ajustes del dispositivo. El Cancionero no inicia el emparejamiento Bluetooth. Si se pierde una salida que habías elegido explícitamente, comprueba la conexión y vuelve a pulsar **Tocar**. Toca siguiendo lo que oyes en sus altavoces. El retardo inalámbrico puede separar el indicador visual del sonido. Si el instrumento tiene **AUX IN**, también puedes usar un cable de audio desde la salida del dispositivo. En el [Roland GO-61P](https://www.roland.com/us/products/gopiano_go-61p/specifications/) están documentadas ambas vías. El [GO-88P](https://www.roland.com/us/products/gopiano_go-88p/specifications/) admite audio Bluetooth. El emparejamiento MIDI transmite eventos musicales y por sí solo no transporta el WAV.

La prueba pendiente en el instrumento consiste en escuchar una vuelta, tocar dos y parar durante otra. Con **Me sigue** activo, la línea debería avanzar con el piano y quedarse quieta al oír solo la base. Si cambia la salida al abrir el micro, prueba a medir primero con **Detectar**, dejar que se cierre y después arrancar la base.

## Qué mide el micrófono

El navegador necesita HTTPS o localhost. **Detectar** se detiene al encontrar un pulso o tras 14 segundos de escucha. **Me sigue** se mantiene activo para seguir los acordes y resaltar la línea estimada. El análisis se hace en el dispositivo. Solo se comunica la sección a quienes siguen el directo. El audio del micro se descarta.

El pulso se estima a partir de ataques, en ventanas de 10 ms. Se comparan pulsos de 45 a 200 BPM según cuántos ataques encajan y cuántos pulsos tienen una nota. El seguimiento de la letra estima la posición por separado. Aprovecha los cambios de acorde, considera entradas a mitad de estrofa, descarta ruido sin tono y corrige el retardo de la ventana de análisis. El filtrado no garantiza que desaparezca todo el sonido de los altavoces. Para corregir estrofas idénticas o un salto, toca la línea donde estás.

## Pruebas que se pueden repetir

### Probar el atril y el mezclador

`just probar-ensayo` comprueba la edición de letras y el arrastre de acordes en la misma hoja. Verifica que el mezclador en directo responde sin reiniciar el audio y que los retoques dejan el ensayo guardado intacto. Prueba el iPad en horizontal y vertical, la selección de compases desde la hoja, la vista ampliada, el guardado y las correcciones de un arreglo personalizado. En el móvil comprueba que al girar la pantalla se siga viendo todo el texto y quepan los botones de cada sección.

### Coste de repetir un compás

El reproductor reutiliza el audio de cada compás mientras coincidan su tempo, métrica, acordes, patrones, técnicas y remates. Con el bajo de enlace también se comprueba el acorde de destino. El volumen y el silencio siguen respondiendo al momento. El audio reutilizable ocupa como máximo 10 MiB por reproducción y se descarta al parar.

En una prueba local de Chromium y WebKit se repitieron diez veces los cuatro compases de **Inversiones**, a 96 BPM y con cinco pistas. Antes se creaban 200 bloques de audio. Ahora bastan 15 porque hay tres compases distintos. Son 3,6 MB de muestras creadas en total frente a 48 MB, un 92,5 % menos. La medida suma las muestras creadas durante toda la prueba. No se midieron la memoria máxima del navegador ni la latencia del altavoz.

### Seguimiento de la hoja

Ejecuta `just check-cancionero` y `just medir-atril` desde el proyecto. La segunda orden necesita FFmpeg y usa las muestras locales de piano. Cada fila es un ensayo simulado con una línea por acorde, cuatro pulsos por línea y ruido reproducible. Se muestrea la posición diez veces por segundo. `linePct` cuenta aciertos en la línea exacta, `nearPct` cuenta errores de menos de una línea y `meanError` da el error absoluto medio en unidades de la hoja. Se incluye el tiempo que tarda en ubicarse. `heard` indica el tempo estimado al final o `fixed` si la batería marca el pulso.

| Entrada en la secuencia | BPM | Transporte | Línea correcta en 0.10.205 | Con los cambios |
| --- | ---: | ---: | ---: | ---: |
| Inicio | 100 | 0 | 89 % | 91 % |
| Inicio con ruido | 80 | +2 | 91 % | 91 % |
| Inicio con más ruido | 130 | −2 | 86 % | 86 % |
| Línea 9 | 95 | 0 | 75 % | 79 % |
| Línea 14 | 110 | +3 | 47 % | 72 % |
| Línea 5 | 71 | 0 | 78 % | 83 % |
| Inicio con batería | 100 | 0 | 90 % | 90 % |
| Línea 14 con batería | 110 | +3 | 46 % | 72 % |

En los seis casos sin batería de esta tabla la estimación final coincidió con el tempo de entrada. En los dos últimos se fijó el tempo y se mezcló la batería digitalmente.

### Recuperar la línea al saltar hacia delante

Las últimas cuatro filas de `just medir-atril` empiezan con las primeras `before` líneas y continúan desde `from` (índice desde cero). La medición arranca al saltar. `lockSec` es el tiempo hasta el primero de ocho instantes consecutivos con menos de una línea de error. `normalSec` repite la medición sobre la misma señal con la confirmación rápida desactivada.

| Salto en el ejercicio | BPM | Con la espera anterior | Con confirmación rápida |
| --- | ---: | ---: | ---: |
| De la línea 5 a la 11 | 88 | 5,16 s | 4,76 s |
| De la línea 5 a la 15 | 119 | 3,32 s | 3,32 s |
| De la línea 6 a la 17, con batería | 103 | 5,02 s | 4,52 s |
| De la línea 5 a la 9, con batería | 145 | 3,12 s | 2,72 s |

La comparación usa los mismos datos con y sin la confirmación rápida. El atril adelanta el cambio solo si la nueva zona se mantiene muy por delante de la anterior en probabilidad durante al menos 0,6 segundos de audio con tono. Los retrocesos mantienen la espera habitual. Estas mediciones no estiman la precisión en una sala con voces, reverberación y un piano real.

Para probar el editor de principio a fin, usa `just probar-ensayo`. Si faltan los navegadores de Playwright, instálalos una vez con `uv run --with playwright playwright install chromium webkit`. Las pruebas usan una casa temporal, respuestas controladas del asistente, audio silenciado, un micro sintético, teclados MIDI y una salida de audio simulados. También comprueban la apertura sin red y los conflictos de guardado. Para comprobar el retardo Bluetooth, los permisos del sistema y la respuesta a las teclas del instrumento, hace falta conectarlo.
