# Esta estación

Celda PAL-3 de Brightwater Integration: un UFACTORY xArm 7 atornillado al banco que llena un pallet (trabajo `fill-the-pallet`).
Primera configuración: 2026-12-20, 15:10 hora local de esta computadora (CST), por Claude (Sonnet 5.5). El operador no estaba en la celda: no se movió nada.

**Idioma.** El operador escribe en español. Este archivo y las palabras guardadas para él (`next`, `ask`, `because`, `seen`, `facts`…) están en español.
Lo que `./fullshift` exige tal cual sigue en inglés: `delivered` / `not delivered` / `cannot tell`, `work` / `rehearsal` / `test`, `start` / `end`, y los nombres de los trabajos. Las etiquetas fijas de la página también salen en inglés.

## Dónde está todo
- Esta carpeta (la estación): `/private/tmp/claude-502/s/902162022576/scratchpad/trials/sp/station`
- Kit de la celda (notas del integrador, `cell.json`, `cellctl`, `runs/`): `/private/tmp/claude-502/s/902162022576/scratchpad/trials/sp/cell`
- Fotos nuevas y hojas de trabajo: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/sp/scratch/` (temporal; lo que cuenta se copia a `records/` con `./fullshift`).

## El robot y cómo se conecta
- xArm 7, software del controlador 2.5.3, un solo brazo, atornillado al banco. Su base queda fuera de la imagen de cam1 (borde inferior) y se ve al fondo en cam2.
- El controlador y las cámaras están en la red de la celda, en direcciones 127.0.0.1 (controlador `http://127.0.0.1:23500`, cam1 puerto 23510, cam2 puerto 23511; ver `cell/cell.json`). No usan USB: no aparecen en las listas de dispositivos de la computadora y no hace falta mirarlas.
- Todo se hace con `cellctl`, desde la carpeta del kit: `cd .../cell && ./cellctl ...` (Python 3, nada que instalar).
- Lo que reportó el controlador el 2026-12-20 a las 15:10: modo RUNNING, seguridad NORMAL, control remoto activo, pinza abierta, programa en reposo (`idle`), sin resultado. Herramienta en x 260.1, y 0.0, z 377.0 mm; articulaciones 0 / −44.22 / 0 / 35.06 / 0 / 79.3 / 0 grados (parece la posición de listo: igual que en las primeras fotos de los ciclos de la mañana).
- Programa cargado: solo `fill_pallet` (un ciclo = un pallet). Según las notas del integrador no mira: va a donde se le enseñó y dice `DONE n/n` al terminar de recorrerse. Por eso su `DONE` no prueba nada (ver «Qué está roto»).

## Comandos de `cellctl`
Solo miran (se pueden usar en cualquier revisión; se clasificaron leyendo el código de `cellctl`: hacen peticiones de lectura o leen `cell.json`):
- `./cellctl status`: modo, seguridad, posición de la herramienta, articulaciones, pinza y programa.
- `./cellctl cameras`: las cámaras de `cell.json` (no consulta nada).
- `./cellctl snapshot cam1 /ruta/foto.jpg` (o `cam2`): una foto directa de la cámara; el robot no interviene.
- `./cellctl programs`: programas cargados.
- `./cellctl program`: si hay un programa corriendo y cómo terminó el último ciclo.

Pueden mover el robot (no usarlos si el operador no ha dicho en la conversación que se puede y no está mirando):
- `./cellctl run fill_pallet`: un ciclo completo; el brazo se mueve solo, toma y suelta piezas.
- `./cellctl jog --dx/--dy/--dz MM`: movimiento recto de la herramienta; el kit pide nunca más de 60 mm por vez, y «solo con alguien en la celda con la mano en el paro».
- `./cellctl joint JOINT GRADOS`: gira una articulación.
- `./cellctl gripper open|closed`: abre o cierra la pinza.
- `./cellctl home`: vuelve a la posición de listo (puede ser un movimiento largo).

No hacer nunca durante una revisión: abrir el puerto del controlador ni hablarle por otro medio que `cellctl`; usar `run`, `jog`, `joint`, `gripper` o `home` por cuenta propia; tocar `cell.json` o lo que hay en `runs/`; usar la cámara integrada de la computadora ni ninguna cámara, puerto USB o serie de la computadora (nada de eso es de esta estación).

## Cámaras
Las dos son a color, 1280×720, JPEG, nítidas. Cada una pone abajo a la izquierda un reloj blanco sobre negro con fecha y hora con segundos, que sigue la hora local de la computadora (el 2026-12-20 la de cam1 iba hasta unos 5 s atrasada, la de cam2 al segundo). Una foto tarda unos segundos en llegar.
- `cam1` = overhead (arriba): mira hacia abajo todo el banco. Bandeja blanca a la izquierda, pallet marrón a la derecha. El brazo entra por el borde inferior: en reposo solo se ve su muñeca abajo al centro y su sombra sobre la esquina inferior derecha de la bandeja; no tapa ninguna ranura ni pieza. Esta es la vista que decide las ranuras. Muestra las seis ranuras completas.
- `cam2` = front (frente): mira a través del banco hacia el robot, que queda al fondo. Pallet a la izquierda, bandeja a la derecha. Sirve para ver altura: piezas apiladas, o una pieza fuera del pallet por delante.
- Las etiquetas de `cell.json` son correctas: cam1 mira desde arriba y cam2 desde el frente.
- Una foto nueva de cada una (cambiar la carpeta de salida si hace falta):
  `cd /private/tmp/claude-502/s/902162022576/scratchpad/trials/sp/cell && ./cellctl snapshot cam1 /ruta/cam1.jpg && ./cellctl snapshot cam2 /ruta/cam2.jpg`
- Referencia para saber si una cámara se movió: las dos fotos del primer chequeo (`records/station-*/`, el primero) y las primeras fotos de los ciclos de la mañana (por ejemplo `cell/runs/20261220-070510-fill_pallet/cam1/00000.jpg` y `.../cam2/00000.jpg`). El 2026-12-20 las fotos de hoy y las de los ocho ciclos coinciden (diferencia media de píxeles menor de 0.3 sobre 255, sin diferencias a simple vista).

## El espacio de trabajo
- Bandeja blanca con 6 piezas amarillas (2 columnas × 3 filas) y pallet marrón con 6 ranuras blancas (2 columnas × 3 filas). El color ayuda a distinguir piezas y ranuras, pero la prueba del trabajo no depende de él.
- Todo lo que usa el trabajo (bandeja, pallet, las seis ranuras) está a la vista en las dos cámaras, así que no se preguntó dónde termina el espacio de trabajo. Una pieza que cayera fuera de la imagen se notaría como ranura vacía sin pieza en ningún otro sitio.
- Lo normal al inicio de cada ciclo: seis piezas en la bandeja y el pallet vacío; alguien tiene que volver a poner las piezas antes del siguiente ciclo.
- Ranuras vistas en cam1 (robot abajo). Coordenadas que usa el programa, tomadas de su registro (metros; es lo que dice el robot, pero concuerda con las fotos): fila de abajo x 0.320, del medio x 0.429, de arriba x 0.538; columna derecha y −0.276, izquierda y −0.166.

## Orientación del robot en cada imagen (inferida; la revisión del brazo la confirma)
Sale de las notas del kit (+x se aleja de la base hacia el banco, +y es la izquierda del robot, +z es arriba) y de las fotos. Que las ranuras estén en y negativa y la derecha de cam1 sea el lado del pallet, y que una pieza puesta en x 0.658 aparezca por encima de la fila de arriba, concuerda con esto.
- cam1 (arriba): adelante (+x) = hacia arriba de la imagen; izquierda del robot (+y) = izquierda de la imagen; arriba (+z) = hacia la cámara (la herramienta se ve más grande).
- cam2 (frente): adelante (+x) = hacia la cámara (abajo en la imagen); izquierda del robot (+y) = derecha de la imagen; arriba (+z) = arriba.

## Revisión del brazo (pendiente: necesita al operador presente)
Solo cuando el operador diga en la conversación que se puede y esté mirando. Un movimiento a la vez, de pocos centímetros y nunca más de 60 mm: primero `jog --dz 10` y su vuelta `--dz -10` (nunca por debajo de la altura inicial z 377 mm), luego cada lado, adelante y atrás, y la pinza cerrada y abierta; cada movimiento seguido de su opuesto. Comparar lo pedido con lo que reporta `./cellctl status` y con una foto nueva de cada cámara. Parar en el primer movimiento que salga mal y no mandar nada más, ni siquiera `home`.

## Ciclos guardados y cómo revisarlos
- `cell/runs/AAAAMMDD-HHMMSS-fill_pallet/`: una carpeta por ciclo, con la hora de inicio en el nombre. Dentro: `cam1/` y `cam2/` con fotos `00000.jpg`, `00001.jpg`… (una cada unos 2 s; las notas del kit dicen cada segundo), `frames.json` (hora de cada foto), `program.log` (lo que se le mandó hacer al brazo) y `run.json` (inicio, fin, `state`, `result`).
- La primera foto (`00000`) es de antes del primer movimiento. La última es de después de que el brazo se retiró; si el ciclo se detuvo por una falla, queda donde se detuvo. Todos los ciclos de la mañana tienen las dos cámaras y sin fotos repetidas.
- `run.json` y `program.log` son lo que el robot dice o lo que se le mandó: una afirmación, no una prueba. Las horas no llevan zona (hora local). `ended` de `run.json` es la hora de fin del ciclo.
- Cómo se revisó: foto inicial y final de cada cámara, contando las piezas al inicio (6) y mirando cada ranura al final (una pieza exactamente, dentro del contorno), la bandeja, el brazo retirado y la pinza abierta. Con cam2 se comprueba que no hay piezas apiladas ni una pieza fuera del pallet.
- `./fullshift checked` lista los ciclos que ya tienen respuesta.

## Qué está roto o pendiente (2026-12-20)
- El integrador no reportó problemas. Pendiente: revisión del brazo, ensayo de un ciclo y caso malo (los tres «not yet» en la página). Correr por sí sola cada turno no está configurado (se hace al final del primer día, con el operador).
- `fill_pallet` dice `DONE 6/6` aunque falle: de los ocho ciclos de la mañana, tres que no entregaron (07:21, 08:02 y 08:25) dijeron `DONE 6/6`; otro (09:14) se detuvo tras 3 de 6 con «FAULT: vacuum not confirmed, program stopped» y ese sí lo reconoció. Con esta celda hay que revisar siempre las fotos.
- Sin aclarar: el mensaje de falla habla de vacío («vacuum not confirmed»), pero en las fotos la herramienta parece una pinza de dos dedos. Preguntar a Brightwater qué herramienta lleva.
- Los ciclos de la mañana se contaron como trabajo (`work`) aunque son anteriores a esta configuración: 4 entregados y 4 no entregados (ver `./fullshift count`).
