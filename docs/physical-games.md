# Juegos físicos

La herramienta está en **Casa → Tools → Personal → Juegos físicos**. Solo la ve el propietario, como las hojas de gastos. El código está en `game_shelf.py` (fotos, archivo, briefing), `game_prices.py` (preguntas a la IA y cálculos) y `views/shelf.js`.

## Uso

1. Pulsa **Hacer foto** o **Elegir fotos**. Puedes seguir haciendo fotos mientras se leen las anteriores. Una foto puede tener varios juegos, también una balda con los lomos. Se leen hasta 40 por foto.
2. La IA pone título, consola, región, edición y estado. Un juego con caja se da por completo: cambia el estado si le falta el manual o está suelto, porque el precio es otro.
3. Los dudosos y los repetidos quedan en **Por revisar**. No se busca su precio hasta que los confirmas.
4. **Seguimiento** muestra la evolución de toda la estantería (pasa el dedo por la línea para leer un día) y una tarjeta por juego con sus últimos tres meses. Los juegos nuevos cuentan desde el principio con su primer precio, así que añadir juegos no parece una subida.
5. **Para vender** ordena los juegos por lo que valen, con más peso si el precio sube y menos si hay pocos precios. «No lo vendo» saca un juego del ranking.

## Precios

eBay, CeX, Wallapop y PriceCharting no admiten programas y Todocolección no permite usar su buscador, así que Atalaya no abre esas webs. Los precios los trae la búsqueda web de la IA, cada uno con su enlace. Los cálculos los hace el servidor.

- El valor de una consulta es la mediana de las ventas del último año. Con menos de dos ventas, la de lo que se pide. Lo que paga una tienda se muestra, pero no cuenta. Las divisas se pasan a euros con un cambio fijo.
- El precio que se muestra es el intermedio de las tres últimas consultas del mismo tipo. Una venta rara no lo mueve.
- Se vuelve a consultar cada 7 días desde 40 €, cada 14 desde 15 € y cada 30 los demás. Como mucho 6 consultas automáticas al día, entre las 9 y las 22 h. La primera de cada juego y las que pides van aparte.
- Ninguna subida avisa. El 1 de enero a las 10 h se guarda el **briefing** del año anterior: lo que vale la estantería, lo que más sube y baja, las ventas y los mejores para vender. Es el único aviso al iPhone. El primero es el del primer año con al menos seis meses seguidos. El del año en curso se puede abrir cuando se quiera.

Las fotos y los precios se piden primero al plan de ChatGPT o Claude conectado en Ajustes. Una búsqueda con el plan tarda alrededor de un minuto. Si el plan contesta sin buscar en la web, su respuesta se descarta. Sin plan disponible se usa la clave de OpenAI: alrededor de 1 céntimo por foto y entre 1 y 2 por consulta de precio. Si una búsqueda sale vacía se repite con más esfuerzo, y después al día siguiente, hasta tres veces.

Los datos están en `/data/shelf` y entran en las copias de Home Assistant.
