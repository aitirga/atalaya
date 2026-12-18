# Nutrition

Abre **Casa → Tools → Nutrition** en un dispositivo vinculado a tu perfil. En **Life** toca «Ver resumen de ayer» para consultar los indicadores. Se ocultan al salir de la vista, al cambiar de aplicación o al cabo de un minuto.

## Empieza por los ajustes

Guarda tu altura, la meta de peso si la tienes, la duración de ayuno que quieres seguir y los minutos de entrenamiento que quieres acumular en siete días. El objetivo semanal deja espacio para descansar. Una meta vacía queda sin evaluar. El resumen de ayer muestra la energía dentro de un margen del 10 % para el perfil con calorías. El otro perfil puede fijar una meta de comidas registradas. El peso se evalúa por la dirección de la tendencia, con una tolerancia de 0,5 kg alrededor del objetivo. Tanto las tolerancias como la cobertura mínima son decisiones de diseño.

**Resumen** abre el día elegido. Semanal agrupa de lunes a domingo y Mensual usa meses naturales. En «Esta semana» y «Este mes» puedes seguir el periodo actual. Las flechas recorren el historial. Toca un indicador para cambiar el gráfico y una barra para abrir ese periodo. Las barras muestran el periodo completo o lo acumulado hasta hoy. Los cambios de un periodo en curso comparan los mismos días transcurridos, limitados al mes más corto. La media de peso usa los días con pesaje y la de ingesta los diarios cerrados. Los minutos se normalizan por siete días y la meta mensual se prorratea según la duración del mes. El detalle diario mantiene el objetivo móvil de siete días. Los resúmenes históricos aplican tus ajustes actuales.

## Foto de comida

En **Life** toca **Foto** junto a Nutrition, incluso con el resumen oculto. Desde el diario de hoy también se abre con **Foto**. El enlace directo es `/foto-comida` en el mismo servidor. La pantalla solo descarga el nombre, la fecha, el diámetro habitual si lo hay y las opciones de cámara de este perfil. Abre el enlace en un dispositivo vinculado a la persona que va a registrar el plato.

1. Pulsa **Hacer foto** para usar la cámara trasera en móviles compatibles o **Elegir de Fotos** para cargar una imagen. En el ordenador se abre el selector de archivos.
2. Encuadra el borde completo. Si quieres, despliega **Otra vista, diámetro o notas** para añadir el perfil del mismo plato, una medida del diámetro exterior o información que la cámara no ve. Comprueba que la guía verde coincida con el borde. En ajustes puedes guardar el diámetro de tu plato habitual y aplicarlo con un toque. Si tienes una báscula, puedes indicar el peso neto de toda la comida sin vajilla. Se conservan las cantidades individuales que la IA identifique como pesadas y el resto se reparte en proporción a su estimación.
3. Pulsa **Analizar plato**. Verifica los gramos y la fecha, añade lo que falte y toca **Guardar comida**. Si la conexión se interrumpe, reintenta desde esa pantalla. El mismo guardado no se duplica. **Otra comida** limpia las imágenes. Al salir se pierde el borrador.

**Atajo del iPhone.** Abre el archivo firmado `Foto de comida.shortcut` en Atajos y añádelo. Puedes pedir «Siri, Foto de comida» o añadir el atajo a la pantalla de inicio. Contiene una única acción que abre el enlace en el navegador. El teléfono sigue pidiendo acceso a Atalaya si falta vincularlo. Para generarlo en macOS, usa `just nutrition-shortcut https://tu-servidor`. La [firma de Apple](https://support.apple.com/es-es/guide/shortcuts-mac/apdf01f8c054/mac) valida una copia del atajo con la dirección del servidor. No lleva credenciales, fotos ni un perfil fijo.

## Comidas y ayuno

- Busca un alimento, indica los gramos y revisa la preparación cruda o cocida. Los valores del catálogo se expresan por 100 g y la cantidad inicial se puede cambiar. Se incluyen accesos en español y un índice en inglés de [USDA FoodData Central, SR Legacy](https://fdc.nal.usda.gov/download-datasets/). Los códigos de barras se consultan en [Open Food Facts](https://world.openfoodfacts.org/) (ODbL). Comprueba la etiqueta y las unidades del producto.
- **Foto o texto** genera un borrador con la IA de Atalaya. Fotografía el plato entero desde arriba. Añade una vista baja del mismo plato y el diámetro exterior para el contraste de volumen. Incluye detalles invisibles, como aceite o salsas. El navegador reexporta la foto sin metadatos. El servidor comprueba tamaño, exposición y detalle y envía el texto y las imágenes a OpenAI al pulsar «Analizar plato». La petición usa `store: false`. Atalaya no archiva las imágenes. Revisa cada porción y luego guarda.
- **Mis platos** permite guardar ingredientes y preparación por ración. Ajusta las raciones al registrar. Para Thermomix, abre el enlace asociado o copia la receta y completa [Recetas creadas de Cookidoo](https://cookidoo.es/foundation/tutorials/es-ES/courses/how-to-cook/cook-thermomix). [Home Assistant](https://www.home-assistant.io/integrations/cookidoo/) permite añadir ingredientes a Compras adicionales tras confirmar. La lista se comparte con quienes tengan acceso a la cuenta. El calendario de recetas no permite cargar ni arrancar la máquina desde esta integración.
- Inicia y detén el ayuno o corrige sus horas manualmente. El resumen lo cuenta al terminar. No se admiten intervalos solapados.
- Al acabar, marca el **día completo** para que la ingesta pueda usarse en la calibración. Editar o eliminar una comida vuelve a abrir el día.

### Límites de la fotografía de alimentos

[La revisión de métodos de estimación por imagen](https://pmc.ncbi.nlm.nih.gov/articles/PMC9776640/) describe el valor de las vistas superior y lateral. [Nutrition5k](https://openaccess.thecvf.com/content/CVPR2021/papers/Thames_Nutrition5k_Towards_Automatic_Nutritional_Understanding_of_Generic_Food_CVPR_2021_paper.pdf) incluye imágenes con profundidad y pesos de componentes. Aquí las fotos normales carecen de profundidad medida. En el navegador, el detector busca el borde sobre 96 radios y ajusta una elipse mediante muestreo robusto y mínimos cuadrados. Se exige apoyo de al menos 66 radios y presencia en los cuatro cuadrantes. La primera toma debe ser casi circular, la segunda más oblicua. Esta comprobación se inspira en la [geometría de referencias circulares](https://pmc.ncbi.nlm.nih.gov/articles/PMC3328298/). El contraste contra el color del borde sirve de pista visual. Puede perder arroz blanco o incluir sombras. El servidor descarta una segunda vista casi idéntica.

Si hay un diámetro conocido, dos ángulos compatibles y la IA confirma el contorno, se aproxima el volumen multiplicando área del plato, fracción ocupada y altura media. Se usa una densidad aparente para contrastar la masa. Si difiere en más de un factor dos se descarta la corrección. La mezcla de 65 % de la porción inicial y 35 % del contraste es heurística. La fracción de superficie, la altura y la densidad siguen dependiendo de la IA. La comprobación óptica del borde no mide profundidad. Los rangos son orientativos, sin validación frente a una báscula.

## Salud de Apple

En el **iPhone de Aitor**, abre Atalaya por HTTPS con el dispositivo vinculado. Entra en **Casa → Tools → Nutrition → Deporte y peso → Salud de Apple**. También puedes abrir la ruta `/#/casa/tools/nutrition/salud` en tu servidor. Solo Aitor tiene esta opción.

La opción principal es **Home Assistant**. En el iPhone abre Ajustes → Aplicación complementaria → Sensores → Sensores de Apple Health. Activa energía activa y en reposo, minutos de ejercicio, pasos y peso. Autoriza la lectura en Salud. El dispositivo debe estar vinculado a tu persona en Home Assistant. Si hay un único móvil compatible se selecciona automáticamente. Puedes cambiarlo o pausar la sincronización sin borrar el diario.

Atalaya comprueba los sensores cada 30 segundos, incluso con Nutrition cerrado. Los totales son los últimos que recibió Home Assistant en el día local de la casa. Si el iPhone estuvo bloqueado o sin conexión pueden estar incompletos. Los minutos de ejercicio se usan cuando no hay sesiones ese día. La primera lectura de peso sirve de referencia porque puede ser antigua. Solo se anotan cambios posteriores, con la fecha del cambio en Home Assistant. Puedes registrar el peso manualmente si repites valor. Sueño, grasa y masa magra se muestran sin guardarlos en el diario. La pausa detiene la importación a Nutrition. Para dejar de compartir con Home Assistant desactiva los sensores en el iPhone.

### Health Auto Export opcional

Para importar históricos y entrenamientos individuales puedes usar **Health Auto Export**. Con Home Assistant activo basta con automatizar entrenamientos. Para sustituirlo por completo configura los dos envíos siguientes. El primero trae los totales diarios y el peso. El segundo añade el nombre, las calorías activas disponibles y la duración de cada entrenamiento. El iPhone envía los datos directamente a Atalaya mediante **API REST**. No hace falta configurar el destino «Home Assistant», generar una clave de Home Assistant ni instalar nada en el Apple Watch.

### 1 · Prepara el iPhone y crea una clave

1. Instala y abre [Health Auto Export – JSON+CSV](https://apps.apple.com/es/app/health-auto-export-json-csv/id1115567069). Para el envío automático a una API REST, el desarrollador ofrece siete días de prueba y después requiere [Premium](https://help.healthyapps.dev/es/health-auto-export/purchases/pricing/). El plan Basic cubre exportaciones manuales.
2. Permite **leer** entrenamientos, energía activa, energía en reposo y peso. Para revisarlo, ve a **Salud → Resumen → tu foto → Privacidad → Apps → Health Auto Export**. Si no aparece, abre primero Health Auto Export y solicita el acceso a Salud. [Permisos de Salud en iOS](https://support.apple.com/es-es/108779).
3. En Health Auto Export, revisa **Ajustes → Preferencias de unidades**. Selecciona kcal y kg. Desactiva «Localizar unidades» para mantener las abreviaturas de la exportación. [Ayuda de unidades](https://help.healthyapps.dev/es/health-auto-export/getting-started/unit-preferences/).
4. Vuelve a Atalaya y pulsa **Crear clave y continuar**. Deja el panel abierto mientras cambias entre apps. La clave permanece disponible en esta ventana durante la configuración y Atalaya solo guarda su huella. No la pongas en capturas, enlaces ni mensajes.

### 2 y 3 · Prepara un envío de cada tipo

En **Métricas** y luego en **Deporte**, repite estos pasos. Una única clave sirve para los dos.

1. Pulsa **Copiar valor de Authorization** y luego **Crear plantilla en el iPhone**. Acepta abrir Health Auto Export. Cada [plantilla](https://help.healthyapps.dev/en/health-auto-export/automations/deep-link/) propone la URL y los ajustes de su envío. Se abre desactivada, sin la clave. Si ya existe, elige **Editar** en esa configuración para evitar duplicados.
2. En **Editar → Encabezados HTTP** añade una fila. Escribe exactamente `Authorization` en **Clave**. En **Valor** pega el contenido completo del portapapeles. Ya contiene `Bearer`, un espacio y la clave. No añadas comillas ni repitas la palabra `Bearer`. Comprueba que la URL es la de tu Atalaya y termina en `/api/nutrition/apple`.
3. Comprueba la columna correspondiente. La aplicación puede estar en inglés.

| Opción | Atalaya · Métricas | Atalaya · Entrenamientos |
| --- | --- | --- |
| Tipo de datos | Métricas de salud / Health Metrics | Entrenamientos / Workouts |
| Selección | Energía activa / Active Energy, Energía basal quemada / Basal Energy Burned, Peso y masa corporal / Weight & Body Mass | Los tipos de entrenamiento que quieras registrar |
| Detalle | Activa Resumir datos / Summarize Data. Agrupación temporal / Time Grouping en Día / Days | Desactiva Incluir datos de ruta e Incluir métricas del entrenamiento. Basta el resumen de la sesión |
| Destino y formato | API REST, JSON, versión 2 | API REST, JSON, versión 2 |
| Intervalo de fechas | Predeterminado / Default | Predeterminado / Default |
| Frecuencia sugerida | 1 hora | 1 hora |

4. Activa el envío, pulsa **Guardar** o **Actualizar** y luego **Ejecutar ahora** con el iPhone desbloqueado. Tras probar Métricas, vuelve a Atalaya y pulsa **Configurar entrenamientos**. Prueba también este segundo envío.

**Si la plantilla no se abre**, sigue [la configuración manual de API REST](https://help.healthyapps.dev/es/health-auto-export/automations/rest-api/). En el paso correspondiente, despliega **Configuración manual y URL → Copiar dirección**. En el iPhone abre **Health Auto Export → Exportar → Automatizado → Nueva automatización**. Escribe el nombre de la columna, elige **API REST → JSON → Continuar** y pega la dirección en URL. Vuelve a Atalaya para copiar el valor de Authorization y completa la fila y los ajustes anteriores. La app envía por POST y establece el tipo de contenido de JSON. Usa los datos sin comprimir.

### 4 · Comprueba el resultado

Pulsa **Prueba → Actualizar** en Atalaya. Deben aparecer dos recepciones independientes. **Recibido** indica cuándo llegó el último lote de ese tipo y **Datos hasta** señala el día más reciente de ese lote. Comprueba las fechas además del número de registros. Un día de descanso puede llegar sin sesiones. Para probarlo, usa **Carga manual** con un día en que sí entrenaste.

- La energía activa diaria sustituye las kcal de las sesiones al calcular el total. La energía de reposo se muestra por separado. De cada sesión se toma [activeEnergyBurned](https://help.healthyapps.dev/en/health-auto-export/export-format/workouts/) cuando está disponible.
- El intervalo **Predeterminado** actualiza ayer y hoy. «Desde la última sincronización» puede reemplazar el total de hoy por una fracción del día. La frecuencia elegida es orientativa. iOS puede retrasar la lectura en segundo plano.
- El peso necesita un registro en Salud para esas fechas. Health Auto Export puede promediar varios pesajes al resumir por día. Si introduces el peso manualmente en Nutrition, prevalece tu registro para ese día.
- Para traer el historial o rellenar huecos, abre **cada envío → Carga manual → Inicio y Fin → Iniciar exportación** y selecciona días completos. Puedes repetir fechas. Las métricas se actualizan por día y los entrenamientos por identificador. Cada petición admite hasta 6 MB y 5.000 registros útiles.

### Si falla la prueba

Abre el envío que falla y consulta **Registros de actividad** en Health Auto Export. Toca la fila correspondiente en Atalaya para revisar sus ajustes.

| Síntoma | Qué revisar |
| --- | --- |
| Pendiente o más de 48 horas sin recibir | Revisa la URL, la red y los permisos. Prueba «Ejecutar ahora» con la app abierta y el teléfono desbloqueado. Activa la actualización en segundo plano y comprueba el modo de bajo consumo. |
| Envío vacío o falta una métrica | Confirma que Salud tiene datos ese día. Comprueba las tres métricas y los orígenes preferidos. Un peso ausente no bloquea la energía ni los entrenamientos. |
| 401 | Verifica que el destino sea el correcto y que la clave del encabezado sea `Authorization`. El valor empieza por `Bearer` y un espacio. Si renovaste la clave, sustituye el valor en ambos envíos. |
| 400 o 415 | Revisa JSON v2, las unidades y la agrupación diaria de las métricas. Desactiva compresión si aparece esa opción. |
| 413 o espera agotada | Reduce las fechas, desactiva rutas y muestras de entrenamientos o activa «Solicitudes por lotes». |

Si cerraste el panel, puedes reutilizar el valor ya pegado en el primer envío. Si lo has perdido, abre **Gestionar la clave → Renovar clave**, confirma y cambia el valor en las dos configuraciones. **Revocar clave** corta el acceso de escritura y conserva el historial. Para detener también los intentos, desactiva ambos envíos en el iPhone.

## Predicciones y gasto

El panel **Emitidas** compara la previsión para el día siguiente con el peso registrado. Se actualiza tras guardar o sincronizar y se conserva la última versión calculada antes de cambiar de día. Hace falta un pesaje el día de emisión. **Simulación** reconstruye el historial en orden temporal y puede incorporar correcciones posteriores. Un historial recién importado no crea predicciones emitidas en el pasado.

El modelo por perfil usa mínimos cuadrados recursivos con regularización, olvido exponencial, errores de aprendizaje acotados y ajustes limitados a 0,7 kg. Aprende de pares de pesajes consecutivos del último año. Excluye del entrenamiento saltos superiores a 3 kg. Empieza repitiendo el último peso hasta reunir siete pares. Evalúa cambios recientes, tendencia y minutos de deporte. El perfil con calorías añade las desviaciones de ingesta cerrada y actividad. La versión 2 compara un ajuste normal con otro que añade seno y coseno del día de la semana. El segundo solo participa cuando acumula al menos 28 comparaciones tras el arranque y aporta ventaja. La contribución del ajuste combinado frente a repetir el último peso se revisa tras 12 comparaciones. Se usa la suma de las mejoras de error absoluto dividida por su norma cuadrática, con un máximo de 56 observaciones recientes. Este criterio heurístico pondera el resultado y no es una prueba de significación. La ficha de cada previsión muestra el modelo y los términos aplicados. Las contribuciones son estadísticas. El error absoluto medio, el sesgo y la comparación con el último peso se calculan sobre las mismas fechas. La banda usa el percentil 80 de hasta 42 errores previos simulados y requiere diez. La proyección a siete días extrapola la pendiente robusta de la curva y es independiente del predictor diario.

En **Ajuste a tus pesajes** elige 7, 30 o 90 días. Toca la curva o usa las flechas. Un sesgo positivo significa que el modelo anticipó un peso mayor que el observado. Las barras violetas muestran el margen estimado antes de conocer cada pesaje. La cobertura cuenta solo pares con margen. Las previsiones sin peso real no puntúan.

`just nutrition-benchmark` ejecuta 128 series sintéticas de 180 días y compara el error del día siguiente con el de repetir el último pesaje. En la prueba local, el modelo mejoró la referencia en siete de ocho escenarios. En la deriva aleatoria el error fue 176 g frente a 175 g. Estas cifras prueban el comportamiento del código bajo las hipótesis del simulador. La evaluación personal se obtiene en **Emitidas**.

El ajuste energético opcional parte del mantenimiento indicado. La báscula y el diario permiten estimar el gasto total con mucha incertidumbre. Se requieren 28 días entre pesajes, 20 pesajes y 90 % de diarios completos en la ventana usada. [Hall y Chow](https://pubmed.ncbi.nlm.nih.gov/21562087/) estudian lo difícil que es identificar cambios de ingesta a partir del peso. Aquí se usa una aproximación local de 7.700 kcal por kg con pendiente de Theil–Sen. La corrección hacia ese balance es parcial y se limita a 250 kcal. Se acredita la mitad de la actividad extra, hasta 300 kcal, a partir de siete días de referencia de la misma fuente. Se puede elegir de 0 a 1 kg/semana en pasos de 0,05. El déficit requiere peso reciente y se limita al 18 % del mantenimiento corregido. La meta diaria respeta el mayor de dos mínimos, 1.200 kcal y el 80 % del mantenimiento indicado. Si estos límites reducen el ritmo solicitado, los ajustes muestran el equivalente aplicado. La predicción de mañana se basa en los registros y no presupone que se cumpla la meta. La aplicación no mide metabolismo basal. Una variación diaria de peso no equivale por sí sola a una variación de grasa. El ajuste es orientativo para adultos, fuera del embarazo y la lactancia. Para un modelo fisiológico más detallado consulta el [planificador del NIDDK](https://www.niddk.nih.gov/bwp).

## Escáner corporal

1. Guarda la altura. Puedes configurar el ancho y alto interiores de dos espejos en centímetros. Repite posición, cámara, distancia, ropa ajustada e iluminación. Usa un temporizador y coloca la cámara nivelada a la altura del ombligo.
2. Fotografía de frente, sin recortar cabeza o pies, con brazos y piernas separados. Para estimar perímetros añade un perfil a 90° con los brazos hacia delante. Comprueba el espejo sugerido. Si usas la corrección de perspectiva marca las cuatro esquinas en sentido horario desde arriba a la izquierda en cada foto.
3. Revisa las líneas superpuestas, las secciones y la comparación con la toma anterior. Si la ropa, los brazos o el teléfono ocultan el contorno, repite. Contrasta los perímetros con una cinta en el mismo nivel. Guarda solo si la lectura es coherente.

[MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/web_js) se ejecuta en un trabajador local del navegador. Se toman cortes de la máscara a varios umbrales, con secciones transversales a las extremidades. Una homografía opcional rectifica la perspectiva y la altura personal fija la escala de cada reflejo. Con dos vistas se aproximan perímetros por elipses y se integran 25 secciones del pecho a la cadera para estimar el volumen de ese tramo. Véase [medición por dos vistas](https://www.mdpi.com/2073-8994/16/1/49). Las proporciones se describen a partir de la geometría visible. Una foto no determina grasa, músculo, salud ni capacidad física. La precisión doméstica sigue sin validar.

Las fotos corporales se quedan en el dispositivo. Al guardar se conservan las dimensiones, las anchuras de las secciones y, si usas dos vistas, las profundidades y la longitud del tramo, además del escenario y 48 valores de color de los bordes para sugerir el espejo. Si se obtienen todos los cortes, el control de giro muestra una aproximación elíptica del pecho a la cadera. Los contornos anteriores aparecen en ámbar. La diferencia local entre cortes describe la sensibilidad a la posición y el umbral de segmentación. La comparación superpuesta exige el mismo escenario, altura, corrección y número de vistas.

## Instalación y privacidad

La identidad se resuelve en servidor mediante el sistema de dispositivos de Atalaya. En un equipo compartido puede ver los datos quien tenga acceso al perfil vinculado. El diario SQLite se guarda bajo `/data/nutrition` en Home Assistant y puede incluirse en sus copias de seguridad. No se envía en el estado general de la casa. La clave de escritura de Salud se guarda como hash.

`just setup` prepara el entorno con uv y el modelo local. `just nutrition-preview` abre la demo con registros ficticios en memoria. `just check` ejecuta los controles. `just nutrition-index archivo.zip` reconstruye el índice a partir de [SR Legacy CSV](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip). La imagen instala el modelo y el paquete de MediaPipe con SHA-256 fijado durante la construcción. El primer escaneo descarga estos recursos desde Atalaya al navegador.
