# Changelog

La version esta en `__version__` de `parsec_nodes.py`; la etiqueta de la shelf, el
instalador y el nombre del ZIP se generan a partir de ella.

## 2.4

Redes editables de los HDAs. Actualiza los dos equipos.

- Lo que construyes dentro de un Solver SOP (`d/s`) y de las demas zonas editables de los
  HDAs de SideFX (fuerzas de Pyro, FLIP, Vellum, RBD Bullet, Whitewater y MPM; SOP Create,
  SOP Modify, Component Geometry...) ya se copia. Antes se perdia sin avisar: el HDA sigue
  bloqueado y coincidiendo con su definicion, asi que su contenido no contaba como propio.
- Al pegar solo se escribe en rutas que el HDA del equipo de destino declara editables
  (seccion EditableNodes). Los nodos de dentro pasan la misma revision que el resto.
- Formato `rebuild-json-v3` cuando hay zonas editables: la 2.3 lo rechaza con un mensaje.
- Los puntos de las rampas viajan solo dentro de su rampa (antes tambien como parametros
  sueltos, que fallaban dentro de redes internas).
- Los parametros de datos con diccionario de texto (KeyValueDictionary) se transportan.
  La geometria incrustada (pinceles, pintura) sigue sin transportarse.
- Sin falso aviso de codigo en parametros de lista (multiparm) con su valor de fabrica,
  como `snippet1` del RBD Bullet Solver.
- `test_roundtrip.py` mete un nodo en cada zona editable de cada HDA estandar y comprueba
  que llega: 69 de 69 en Houdini 22.0.466.

## 2.3

Copia y pegado tolerantes, y redes dentro de los nodos. Actualiza los dos equipos.

- Las redes internas viajan con su nodo: subredes, Attribute/Volume VOP, objetos de /obj
  (geo con sus SOPs, camaras, luces, nulls), DOP Network, Solver y similares, con sus
  conexiones a las entradas de la subred. Cada nodo de dentro pasa la misma revision.
  Formato `rebuild-json-v2`: una 2.2 lo rechaza en vez de pegar los nodos vacios.
  Sin redes internas se sigue generando `rebuild-json-v1`.
- Los parametros de pestanas (FolderSet) ya no cuentan como datos especiales. Antes
  fallaban 95 nodos SOP, entre ellos Pyro, FLIP y RBD Bullet Solver, File Cache y Ray.
- Expresiones Python y textos con script que trae el propio Houdini (parametros internos de
  SideFX, scripts de creacion de camaras, Karma y Mantra): se aceptan solo si son identicos
  a los que genera el equipo de destino. Nunca se ejecuta codigo Python del portapapeles.
- Parametros personalizados con script de SideFX (luces Karma, camaras, ROPs): se conservan
  solo si el script de creacion local produce exactamente el mismo parametro.
- Los nodos TOP se siguen rechazando (lanzan procesos).
- `test_roundtrip.py`: copia y pega cada tipo de nodo estandar de SOP, OBJ, VOP, DOP, LOP,
  CHOP, COP y ROP y compara parametros, contenido y conexiones. En Houdini 22.0.466:
  2904 de 2911 tipos identicos (99,8%). Fuera quedan los nodos con pinceles o pintura
  incrustados (Sculpt, Attribute/Texture Mask Paint, Joint Capture Paint, Paint COP) y un
  nodo interno protegido del Foreach CHOP.

- Paste Nodes ya no cancela todo por un elemento: omite el nodo, parametro, conexion o
  flag que no puede aplicar (tipo o parametro que no existe en esta version de Houdini,
  valor no valido, contenido con codigo) y pega el resto. Al final, un aviso lista lo
  omitido, con el detalle completo desplegable.
- El contenido con codigo sigue sin entrar nunca: antes bloqueaba el pegado entero, ahora
  solo se omite esa pieza. Un nodo con parametros personalizados con scripts se pega sin ellos.
- Copy Nodes omite y avisa de HDAs externos, subredes con contenido y geometria bloqueada,
  y copia el resto de la seleccion con sus conexiones. Un parametro que no se puede describir
  ya no detiene la copia.
- Si un canal no se puede exportar como ACHN, la animacion viaja por sus claves.

## 2.2

Version de seguridad. Actualiza los dos equipos. El formato del portapapeles no cambia.

- Paste Nodes revisa la descripcion completa antes de crear nada y rechaza nodos que
  ejecutan codigo, expresiones Python, llamadas HScript que lanzan procesos o Python, y
  parametros personalizados con callbacks o menus con script. En la 2.1 un portapapeles
  manipulado podia ejecutar comandos al pegar.
- Aviso unico, con Cancelar por defecto, cuando hay VEX, OpenCL o parametros personalizados.
- El texto de canal (ACHN) debe contener un solo nodo y un solo canal: ya no puede
  escribir animacion sobre nodos que ya existian en la escena.
- Aviso de licencia tambien en el modo reconstruccion; la licencia declarada es solo un indicio.
- Las expresiones en menus y casillas ya se copian (antes Copy Nodes fallaba).
- El transporte nativo (.cpio) sale del modulo y de la shelf; queda solo como prueba.
- Nombres de enumeraciones y flags validados con listas cerradas.
- Instalador: escritura atomica, copias `.bak` con fecha, `uninstall()`, version visible.
- `SHA256SUMS`, ZIP reproducible, `LICENSE` (MIT) y `README.en.md`.
- Ya no se transportan expresiones Python (antes si, en claves de texto y numericas).

## 2.1

- Las curvas numericas se guardan con sus segmentos exactos de canal (ACHN), en vez de
  reconstruir unicamente los campos publicos de las claves. Conserva las aceleraciones
  implicitas de las tangentes automaticas Bezier.
- Las claves de texto se transportan mediante sus tiempos, expresiones y lenguajes.
- Hay que actualizar los dos equipos antes de copiar animaciones: la 2.0 no lee los
  nuevos campos de claves.

## 2.0

- Modo reconstruccion: los botones transportan una descripcion JSON de nodos, parametros
  y conexiones, y el destino crea los nodos con la API de Houdini. Ya no se importan
  redes nativas, HDAs ni bloques CPIO del origen.
- Prefijo de formato nuevo (`HOUDINI_PARSEC_REBUILD_V1:`): hay que volver a copiar tras actualizar.
