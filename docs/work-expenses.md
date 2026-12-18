# Hojas de gastos

La herramienta está en **Casa → Tools → Hojas de gastos**. Es independiente del reparto de gastos domésticos. En Home Assistant usa la comprobación de propietario de Atalaya. En la demo local solo admite conexiones desde este equipo por localhost o 127.0.0.1.

## Preparación local

1. Ejecuta `just setup`. Para leer PDF hace falta `pdftoppm` de Poppler. El reconocimiento local de imágenes usa Tesseract con datos en inglés. En macOS se instalan con `brew install poppler tesseract`. La imagen de Home Assistant ya los incluye.
2. Ejecuta `just expenses-import` desde el Mac con los documentos. Lee la plantilla v3 de `~/Desktop/work/templates`, la firma de `~/Desktop/work/*-signature.png` y los Excel de `docs/facturas` y `gastos` bajo ese mismo directorio de trabajo. El ejemplo de las plantillas aporta proyectos. Solo las hojas archivadas aparecen en el historial. Repetir la importación actualiza los originales y mantiene las hojas creadas en Atalaya.
3. Ejecuta `just expenses-preview` y abre el enlace que imprime. La casa es de demostración, pero los gastos se guardan en disco.

La carpeta privada `.data/expenses` contiene la firma, las hojas, los justificantes y los proyectos. Queda fuera del repositorio y de la imagen. Una instalación nueva en Home Assistant necesita los datos privados en `/data/expenses` dentro del complemento antes de arrancar. Para inicializar sin reemplazar borradores, transfiere por un canal privado únicamente `profile.json`, `signature.png` y los `.xlsx` de la importación. No publiques esta carpeta.

## Uso

- Empieza directamente con una foto, archivos o una frase. Cada archivo corresponde a un gasto y puede tener hasta 12 MB y 8 páginas. En una hoja ya creada puedes cambiar el pago, el responsable y el proyecto con **Editar**. Puedes elegir otro proyecto en una línea concreta.
- Con la clave de OpenAI de Atalaya, el servidor envía la imagen, el PDF o el texto al asistente con el almacenamiento de respuesta desactivado. La lectura continúa en segundo plano. Sin clave, se usa reconocimiento local de la primera página y reglas de texto. Abre los gastos marcados para revisar y guardar. Para otras monedas indica los euros por unidad de moneda original.
- Cada hoja admite 15 gastos y una forma de pago. Crea otra para separar pagos propios y tarjeta de empresa. Las hojas anteriores importadas se descargan sin cambios.
- El Excel nuevo utiliza la plantilla v3, incorpora la firma y conserva las fórmulas. La pestaña **Justificantes** incluye las páginas como imágenes numeradas. Comprueba los importes y la imputación antes de entregar el fichero.
