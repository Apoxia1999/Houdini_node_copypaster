# Houdini_node_copypaster

**Version 2.4 · Shelf: Parsec Nodes v2.4** · historial en [CHANGELOG.md](CHANGELOG.md)

La version publicada y sus huellas van juntas: `__version__` en `parsec_nodes.py`
y en el instalador, y `SHA256SUMS` para esa misma version.

Licencia: MIT, ver [LICENSE](LICENSE). Incluye un aviso sobre las licencias de Houdini:
la herramienta no convierte derechos de licencia de SideFX.

Los botones principales ahora transportan una descripcion JSON de nodos, parametros y
conexiones. El destino crea nodos con la API de Houdini: no importa redes nativas,
HDAs ni bloques CPIO del origen. Para las curvas numericas usa segmentos ACHN de texto
(solo animacion) y los remapea exclusivamente a los nodos nuevos. El texto comprimido viaja por el portapapeles de Parsec.
Esta tecnica no convierte derechos de licencia de contenido creado en Apprentice.

Probado en Linux con Houdini Apprentice 22.0.466. Verificaciones: conexiones, parametros,
colisiones de nombres, Attribute Wrangle y VEX, parametros personalizados, expresiones y
rampas, claves numericas y de texto, tangentes separadas y automaticas, subframes,
interpolacion y extrapolacion ciclica. Las curvas se comparan en mas de mil muestras
y tambien entre escenas con FPS diferentes. Tambien probado cargando y ejecutando los scripts reales de la shelf con el
portapapeles Qt. La comprobacion de la licencia de una sesion FX comercial en Windows
queda pendiente de la prueba del usuario; no hay una licencia FX disponible aqui.

## Instalar o actualizar en Linux

Descarga el repositorio o el ZIP y extraelo. En Windows > Python Shell de Houdini,
ejecuta esta linea sustituyendo la ruta por la ubicacion del instalador:

```python
exec(open('/ruta/Houdini_node_copypaster/install_parsec_nodes.py', encoding='utf-8').read())
```

## Instalar o actualizar en Windows

Via principal: copia el ZIP al equipo Windows, extraelo y comprueba su huella (ver
Integridad). Despues, en Windows > Python Shell de Houdini, usando la ruta real:

```python
exec(open(r'C:\ruta\install_parsec_nodes.py', encoding='utf-8').read())
```

El instalador escribe `toolbar/parsec_nodes.shelf` en `$HOUDINI_USER_PREF_DIR`.
No necesita permisos de administrador ni reiniciar Houdini. Si el conjunto de shelves
activo esta protegido, la instalacion termina y explica como mostrar la pestana manualmente:
menu + a la derecha de las shelves > Shelves > Parsec Nodes.

### Alternativa: una linea por el portapapeles de Parsec

Solo si no puedes copiar archivos al equipo remoto. `INSTALAR_EN_WINDOWS.txt` contiene el
mismo instalador comprimido en una linea; no es legible a simple vista, asi que
decodificalo y revisalo antes de pegarlo. Desde la carpeta extraida:

```sh
python -c "import base64,zlib,re;print(zlib.decompress(base64.b64decode(re.search(r\"b64decode\('([^']+)'\",open('INSTALAR_EN_WINDOWS.txt').read()).group(1))).decode())"
```

La salida debe coincidir con `install_parsec_nodes.py` (mas una linea en blanco final). Despues:

1. En Linux, abre `INSTALAR_EN_WINDOWS.txt` en un editor de texto y copia la unica linea completa.
2. En Windows remoto, abre Windows > Python Shell de Houdini.
3. Pega la linea y pulsa Enter.

## Integridad

`SHA256SUMS` lista la huella SHA-256 del ZIP y de cada archivo que contiene. Se publica
junto a la descarga y en el repositorio. Para comprobarla:

```sh
sha256sum -c SHA256SUMS                                  # Linux
Get-FileHash Houdini_node_copypaster-v2.4.zip -Algorithm SHA256   # Windows PowerShell
```

El ZIP se genera con fechas fijas: las mismas fuentes producen siempre la misma huella.
Las huellas detectan una descarga alterada o incompleta; no estan firmadas, asi que
comparalas con las del repositorio, no solo con las de la pagina de descarga.

## Prueba entre equipos

1. Actualiza ambos equipos y comprueba que aparece Parsec Nodes v2.4.
2. Selecciona Box > Transform, o una cadena de nodos estandar de una sola red.
3. Pulsa Copy Nodes. El mensaje inferior indicara modo reconstruccion.
4. En Parsec, espera un segundo y entra en una red vacia del mismo tipo (SOP en SOP).
5. Pulsa Paste Nodes. Comprueba los nodos y la edicion de licencia que muestra Houdini.
6. Prueba primero en una sesion de FX nueva, sin escenas de trabajo abiertas.

El formato v2 tiene un prefijo distinto al antiguo. Hay que volver a copiar tras actualizar.
Si falla la transferencia remota, comprueba que texto normal llegue a Bloc de notas.

## Alcance actual

- Nodos estandar incluidos con Houdini, con las redes que tengan dentro (subredes, VOPs,
  objetos de /obj con sus SOPs, DOP Networks...), y lo que construyas dentro de las zonas
  editables de los HDAs de SideFX: el interior de un Solver SOP (`d/s`), las fuerzas de los
  solvers de Pyro, FLIP, Vellum y RBD, las redes de SOP Create y SOP Modify...
- Parametros estaticos, expresiones HScript (tambien en menus, casillas y enteros), VEX, rampas,
  parametros personalizados y conexiones internas.
- No se transportan expresiones Python ni llamadas HScript que ejecutan procesos o Python
  (`system`, `execute`, `run`, `pythonexpr*`): se omiten y se avisa; el resto se pega.
- Animacion: claves numericas y de texto, interpolacion, tangentes y aceleraciones,
  pendientes automaticas, valores de entrada/salida separados y extrapolacion.
- Los tiempos se conservan en segundos. Si cambia el FPS del destino, cambian los numeros
  de frame correspondientes, pero no se modifica el FPS global de la escena.
- Los HDAs estandar incluidos en la instalacion se crean desde la definicion del destino.
- Los HDAs externos, los nodos con geometria bloqueada y los parametros con datos incrustados
  (pinceles de Sculpt, pintura) no se copian: Copy Nodes los omite, avisa y copia el resto.
- Los nodos TOP no se pegan: lanzan procesos externos.
- Notas y cajas no se copian con el modo reconstruccion: selecciona los nodos que quieres pasar.
- No se transportan texturas, caches ni archivos externos. Las referencias a otros nodos
  se conservan como texto y pueden requerir ajustes, especialmente si hay nombres repetidos.
- La copia de descripciones no elimina las restricciones de archivos o HDAs no comerciales
  que se carguen despues mediante esas referencias.
- Pegado tolerante (2.3): si un tipo de nodo o un parametro no existe en el destino (otra
  version de Houdini), o un valor no se puede aplicar, se omite solo eso y se pega el resto.
  Al terminar aparece un aviso con la lista de lo omitido (y el detalle completo).
  Las conexiones con un nodo omitido quedan sin conectar. Ctrl+Z deshace el pegado entero.
- Limite interno de transporte: 32 MiB de descripcion sin comprimir. Limite real de Parsec no medido.

## Seguridad

El texto del portapapeles se trata como no fiable. Antes de crear ningun nodo,
Paste Nodes revisa la descripcion completa.

- Se omiten (no se crean ni se aplican) los nodos que ejecutan codigo (Python SOP y
  cualquier tipo con un parametro de editor Python, nodos de comandos de shell),
  expresiones Python, llamadas HScript `system`, `execute`, `run` o `pythonexpr*`
  (en claves, canales, textos con comillas invertidas o valores por defecto), o
  parametros personalizados con callbacks, menus con script o etiquetas `script_*`
  (el nodo se pega sin sus parametros personalizados). Todo lo omitido aparece en el aviso final.
  Lo mismo vale para los nodos de dentro de cada red.
- Excepcion acotada: las expresiones Python, textos con script y parametros personalizados
  que pone el propio Houdini (parametros internos de SideFX, scripts de creacion de camaras,
  Karma o Mantra) se aceptan solo si son identicos a los que genera este equipo al crear el
  nodo. Lo que se queda es lo local; nunca se aplica codigo Python del portapapeles.
- Los parametros propios de cada nodo se toman siempre de la definicion del equipo de
  destino; del portapapeles solo se aceptan los parametros personalizados.
- Si hay VEX, OpenCL, parametros de script o parametros personalizados, aparece un unico
  aviso con la lista antes de crear nada. El boton por defecto es Cancelar.
- Aviso de licencia: la licencia de origen la declara quien copia y no se puede verificar.
  Si es Apprentice, ApprenticeHD, Education, desconocida o falta, se avisa siempre. No hay
  opcion para desactivar el aviso.

Limites conocidos:

- No hay firma: la herramienta no puede saber quien genero el texto del portapapeles.
- El VEX no se analiza, solo se avisa. Revisa el codigo que no hayas escrito tu.
- El contenido viaja sin cifrar y puede quedar en historiales del portapapeles.
- El uso del portapapeles compartido de Parsec depende de la politica de cada empresa.

## Atajos

Ctrl+Alt+Shift y clic en Copy Nodes abre el editor de atajos. Puedes asignar Ctrl+Shift+C.
Haz lo mismo para Paste Nodes con Ctrl+Shift+V; revisa los conflictos que indique Houdini.
Los atajos no se asignan automaticamente.

## Desinstalar

En la misma Python Shell donde ejecutaste el instalador, escribe `uninstall()`: pide
confirmacion y elimina `toolbar/parsec_nodes.shelf`. Despues quita la pestana de la shelf.
Las copias de seguridad `parsec_nodes.shelf.<fecha>.bak` no se tocan.

A mano: quita la pestana de la shelf y, con Houdini cerrado, elimina
`toolbar/parsec_nodes.shelf` de la carpeta de preferencias del usuario.

## Actualizacion v2.4

Actualiza los dos equipos. Ahora tambien viaja lo que construyes dentro de un Solver SOP y
de las demas zonas editables de los HDAs de SideFX (fuerzas de Pyro, FLIP, Vellum y RBD,
SOP Create, SOP Modify...). Antes se perdia sin avisar. Estas copias usan el formato
`rebuild-json-v3`: la 2.3 las rechaza con un mensaje en vez de pegar los solvers vacios.

## Actualizacion v2.3

Actualiza los dos equipos. Copy Nodes y Paste Nodes ya no se detienen por un nodo o
parametro que no pueden transportar: lo omiten, siguen con el resto y al final muestran que
quedo fuera. Ademas copian las redes de dentro de los nodos (subredes, VOPs, objetos de /obj).
Una copia con redes internas usa el formato `rebuild-json-v2`, que la 2.2 no lee.

## Actualizacion v2.2

Version de seguridad: actualiza los dos equipos. El formato del portapapeles no cambia,
pero la 2.2 rechaza contenido que la 2.1 aceptaba (expresiones Python, nodos de codigo).
Detalle en [CHANGELOG.md](CHANGELOG.md).

## Actualizacion v2.1

Actualiza los dos equipos antes de copiar animaciones. La v2 inicial no sabia leer
los nuevos campos de claves. Vuelve a ejecutar el instalador en cada Houdini y copia de nuevo.

Las curvas numericas se guardan con sus segmentos exactos de canal, en vez de
reconstruir unicamente los campos publicos de las claves. Esto conserva tambien
las aceleraciones implicitas de las tangentes automaticas Bezier. Las claves de
texto se transportan mediante sus tiempos, expresiones y lenguajes.

## Desarrollo y verificacion

`parsec_nodes.py` contiene la herramienta. `build.py` genera la shelf, el instalador
autonomo, la linea de instalacion por portapapeles, el ZIP distribuible y `SHA256SUMS`,
y termina comprobando que cada artefacto contiene exactamente la fuente (sale con error si no).
Estos scripts van incluidos en el ZIP.

```sh
python build.py
/path/to/houdini/bin/hython test_rebuild.py
/path/to/houdini/bin/hython test_roundtrip.py --min 0.99
/path/to/houdini/bin/hython test_bridge.py
HOUDINI_USER_PREF_DIR=/tmp/parsec_prefs/houdini__HVER__ /path/to/houdini/bin/hython test_install.py
```

`test_rebuild.py` cubre tambien la revision de seguridad del pegado (nodos y expresiones
con codigo, parametros personalizados con scripts), el aviso de licencia y las expresiones.
`test_roundtrip.py` crea cada tipo de nodo estandar de SOP, OBJ, VOP, DOP, LOP, CHOP, COP y
ROP, lo copia, lo pega y compara parametros, contenido y conexiones (unos 3000 tipos, un
minuto). `--verbose` lista cada fallo. En Houdini 22.0.466 pasan 2904 de 2911 (99,8%).
Despues mete un nodo en cada zona editable de cada HDA estandar (69 probables) y comprueba
que llega: pasan las 69.
`test_install.py` comprueba el instalador y solo se ejecuta contra una carpeta de
preferencias temporal.

Las pruebas usan escenas aisladas; no deben ejecutarse en la consola de una escena
de trabajo. Requieren una instalacion de Houdini y acceso a su servidor de licencias.
`test_rebuild.py` verifica el modo actual, incluidas las curvas animadas.
`test_bridge.py` conserva, solo como prueba, el transporte nativo inicial (.cpio):
ese codigo ya no forma parte de `parsec_nodes.py` ni de la shelf instalada.

El transporte admite texto sincronizado por Parsec; la herramienta no depende de su SDK.
