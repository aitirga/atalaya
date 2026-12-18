# Nutrition

Abre **Casa → Tools → Nutrition** en un dispositivo vinculado a tu perfil. En **Life** toca «Ver resumen de ayer» para consultar los indicadores. Se ocultan al salir de la vista, al cambiar de aplicación o al cabo de un minuto.

## Empieza por los ajustes

Guarda tu altura, la meta de peso si la tienes, la duración de ayuno que quieres seguir y los minutos de entrenamiento que quieres acumular en siete días. El objetivo semanal deja espacio para descansar. Una meta vacía queda sin evaluar. El resumen de ayer muestra la energía dentro de un margen del 10 % para el perfil con calorías. El otro perfil puede fijar una meta de comidas registradas. El peso se evalúa por la dirección de la tendencia, con una tolerancia de 0,5 kg alrededor del objetivo. Tanto las tolerancias como la cobertura mínima son decisiones de diseño.

**Resumen** usa la fecha del diario como final del periodo. Diario, semanal y mensual cubren 1, 7 y 30 días. Los promedios de ingesta solo incluyen diarios cerrados. Los periodos sin actividad apuntada pueden incluir entrenamientos que faltan. Los resúmenes históricos aplican tus ajustes actuales.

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

Solo el perfil con calorías tiene acceso al enlace. Cada iPhone debe conceder los permisos de Salud localmente.

1. Abre Atalaya mediante **HTTPS**, entra en **Deporte y peso → Salud de Apple** y crea una clave. Copia la dirección y el valor completo de la cabecera `Authorization`. No los incluyas en capturas o enlaces compartidos.
2. En [Health Auto Export → Automations → REST API](https://help.healthyapps.dev/en/health-auto-export/automations/rest-api/) crea dos envíos POST con la misma dirección y cabecera, JSON v2 sin comprimir. Usa `Content-Type: application/json`.
3. En **Workouts** selecciona el identificador, nombre, inicio, duración y energía activa. Desactiva las rutas GPS y series detalladas. Se utiliza [activeEnergyBurned](https://help.healthyapps.dev/en/health-auto-export/export-format/workouts/), sin sumar energía de reposo.
4. En **Health Metrics** elige energía activa y en reposo en kcal y peso en kg. Activa **Summarize Data** y agrupa por **Day**. Envía ayer y hoy para reemplazar los totales parciales. Haz un primer envío manual de cada tipo. Pulsa **Actualizar** en **Qué ha llegado** para ver la fecha de recepción, el número de registros del último lote y el día más reciente de cada tipo. Un lote vacío de entrenamientos puede ser un descanso. Con el iPhone bloqueado, Salud puede retrasar los envíos. Abre Health Auto Export si la fecha no avanza.
5. Cada petición admite hasta 6 MB y 5.000 registros útiles. Para históricos, divide por fechas. El identificador del entrenamiento y la fecha de cada métrica evitan duplicados al reenviar. Cuando llega el total activo del día, sustituye la suma de las sesiones. Para peso prevalece el último registro manual sobre el dato de Apple. Revocar la clave detiene nuevos envíos y conserva el historial.

## Predicciones y gasto

El panel **Emitidas** compara la previsión para el día siguiente con el peso registrado. Se actualiza tras guardar o sincronizar y se conserva la última versión calculada antes de cambiar de día. Hace falta un pesaje el día de emisión. **Simulación** reconstruye el historial en orden temporal y puede incorporar correcciones posteriores. Un historial recién importado no crea predicciones emitidas en el pasado.

El modelo por perfil usa mínimos cuadrados recursivos con regularización, olvido exponencial, errores de aprendizaje acotados y ajustes limitados a 0,7 kg. Aprende de pares de pesajes consecutivos del último año. Excluye del entrenamiento saltos superiores a 3 kg. Empieza repitiendo el último peso hasta reunir siete pares. Evalúa cambios recientes, tendencia y minutos de deporte. El perfil con calorías añade las desviaciones de ingesta cerrada y actividad. Reduce la corrección cuando los errores recientes favorecen repetir el último peso. Las contribuciones son estadísticas. El error absoluto medio, el sesgo y la comparación con el último peso se calculan sobre las mismas fechas. La banda usa el percentil 80 de hasta 42 errores previos simulados y requiere diez. La proyección a siete días extrapola la pendiente robusta de la curva y es independiente del predictor diario.

El ajuste energético opcional parte del mantenimiento indicado. La báscula y el diario permiten estimar el gasto total con mucha incertidumbre. Se requieren 28 días entre pesajes, 20 pesajes y 90 % de diarios completos en la ventana usada. [Hall y Chow](https://pubmed.ncbi.nlm.nih.gov/21562087/) estudian lo difícil que es identificar cambios de ingesta a partir del peso. Aquí se usa una aproximación local de 7.700 kcal por kg con pendiente de Theil–Sen. La corrección hacia ese balance es parcial y se limita a 250 kcal. Se acredita la mitad de la actividad extra, hasta 300 kcal. El déficit queda limitado por ritmo, mantenimiento y disponibilidad de peso reciente. La aplicación no mide metabolismo basal. Una variación diaria de peso no equivale por sí sola a una variación de grasa. El ajuste es orientativo para adultos, fuera del embarazo y la lactancia. Para un modelo fisiológico más detallado consulta el [planificador del NIDDK](https://www.niddk.nih.gov/bwp).

## Escáner corporal

1. Guarda la altura. Puedes configurar el ancho y alto interiores de dos espejos en centímetros. Repite posición, cámara, distancia, ropa ajustada e iluminación. Usa un temporizador y coloca la cámara nivelada a la altura del ombligo.
2. Fotografía de frente, sin recortar cabeza o pies, con brazos y piernas separados. Para estimar perímetros añade un perfil a 90° con los brazos hacia delante. Comprueba el espejo sugerido. Si usas la corrección de perspectiva marca las cuatro esquinas en sentido horario desde arriba a la izquierda en cada foto.
3. Revisa las líneas superpuestas, las secciones y la comparación con la toma anterior. Si la ropa, los brazos o el teléfono ocultan el contorno, repite. Contrasta los perímetros con una cinta en el mismo nivel. Guarda solo si la lectura es coherente.

[MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/web_js) se ejecuta en un trabajador local del navegador. Se toman cortes de la máscara a varios umbrales, con secciones transversales a las extremidades. Una homografía opcional rectifica la perspectiva y la altura personal fija la escala de cada reflejo. Con dos vistas se aproximan perímetros por elipses y se integran 25 secciones del pecho a la cadera para estimar el volumen de ese tramo. Véase [medición por dos vistas](https://www.mdpi.com/2073-8994/16/1/49). Las proporciones se describen a partir de la geometría visible. Una foto no determina grasa, músculo, salud ni capacidad física. La precisión doméstica sigue sin validar.

Las fotos corporales se quedan en el dispositivo. Al guardar se conservan las dimensiones, las anchuras de las secciones, el escenario y 48 valores de color de los bordes para sugerir el espejo. La comparación superpuesta exige el mismo escenario, altura, corrección y número de vistas.

## Instalación y privacidad

La identidad se resuelve en servidor mediante el sistema de dispositivos de Atalaya. En un equipo compartido puede ver los datos quien tenga acceso al perfil vinculado. El diario SQLite se guarda bajo `/data/nutrition` en Home Assistant y puede incluirse en sus copias de seguridad. No se envía en el estado general de la casa. La clave de escritura de Salud se guarda como hash.

`just setup` prepara el entorno con uv y el modelo local. `just nutrition-preview` abre la demo con registros ficticios en memoria. `just check` ejecuta los controles. `just nutrition-index archivo.zip` reconstruye el índice a partir de [SR Legacy CSV](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip). La imagen instala el modelo y el paquete de MediaPipe con SHA-256 fijado durante la construcción. El primer escaneo descarga estos recursos desde Atalaya al navegador.
