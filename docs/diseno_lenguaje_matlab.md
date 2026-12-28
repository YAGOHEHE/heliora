# Diseño del intérprete de sintaxis MATLAB

Estado: diseño de la fase 1 (núcleo del lenguaje). Sustituye al prototipo de `notebooks/matlab_fase0/`,
que queda como referencia de lo que ya funcionó y de sus fallos (`historial/2026-12-14.md`).

## 1. Objetivo y alcance

La consola y los scripts aceptan sintaxis MATLAB. El código se traduce a `ast` de Python y se ejecuta
sobre **el mismo diccionario de variables** que usa el resto del motor (`Espacio.ns`), de modo que
formularios, bloques y consola Python siguen viendo valores NumPy normales.

Es un subconjunto definido de MATLAB, no MATLAB completo.

| Entra en la fase 1 | Queda fuera (error `no_admitido` con mensaje claro) |
|---|---|
| Matrices 2-D double, complex y logical; cadenas `'...'` de una fila | Matrices N-D, enteros (`int32`…), `single`, matrices de caracteres de varias filas |
| Celdas, estructuras y matrices de estructuras | `classdef`, tablas, `containers.Map`, tipo `string` (las `"..."` se tratan como `'...'`) |
| Funciones locales, funciones y scripts en archivos `.m`, anónimas y manejadores | Funciones anidadas, `global`, `persistent` |
| `nargin`, `nargout`, `varargin`, `varargout`, `return` | `parfor`, `spmd`, `input`, `keyboard` |
| `if`, `for`, `while`, `switch`, `try/catch`, `break`, `continue` | Gráficas (fase 2) y E/S de archivos (`load`, `save`: fase 2) |
| Sintaxis de orden (`clear x`, `format long`) | |

## 2. Módulos (`engine/heliora/matlab/`)

| Módulo | Responsabilidad |
|---|---|
| `volcado.py` | Modelo de datos y su forma neutra (`volcar`, `diferencia`). Ya existe. |
| `valores.py` | Tipos (`Manejador`, `Excepcion`, `ErrorMatlab`), `normalizar`, `desde_python`. |
| `contexto.py` | Estado de una ejecución: salida, propiedad de memoria, pila de `end`, pila de espacios, formato. |
| `operadores.py` | Operadores aritméticos, relacionales y lógicos; rangos; concatenación. |
| `indexado.py` | Lectura `()`, `{}` y `.campo`; asignación y borrado por ruta; `end`. |
| `formato.py` | Eco de sentencias y `disp` al estilo `format short` / `format long`. |
| `biblioteca/` | Funciones incorporadas, un archivo por familia, apuntadas en un registro. |
| `funciones.py` | Funciones de usuario, archivos `.m`, ruta de búsqueda, llamada con `nargout`. |
| `traductor.py` | Árbol de `tree-sitter-matlab` → `ast` de Python. |
| `interprete.py` | API pública: `Interprete.ejecutar`. |

API pública:

```python
class Interprete:
    def __init__(self, ruta=(), es_usuario=None): ...
    def ejecutar(self, codigo, ns, archivo=None) -> str: ...   # devuelve la salida de texto; lanza ErrorMatlab
```

- `ns` es un `dict` normal, propiedad de quien llama. Tras un error conserva lo asignado antes.
- `ruta`: carpetas donde se buscan archivos `.m`. `es_usuario(nombre)`: predicado que dice qué entradas de
  `ns` son variables del usuario (el motor guarda también `np`, `plot`… en ese diccionario); `clear`,
  `who` y `whos` solo tocan esas.
- `ErrorMatlab`: `identificador`, `mensaje`, `linea` (1-based, del código MATLAB), `archivo` (None si es el
  código recibido) y `pila`. `str(e)` es el mensaje.

## 3. Modelo de datos

| MATLAB | Python en el espacio de trabajo |
|---|---|
| double 1×1 | `float` (o `complex`) |
| logical 1×1 | `bool` |
| matriz | `numpy.ndarray` 2-D, dtype `float64`, `complex128` o `bool` |
| char 1×N | `str` |
| celda | `numpy.ndarray` 2-D de dtype `object` |
| struct 1×1 | `dict` (el orden de inserción es el orden de los campos) |
| struct M×N | `volcado.Estructuras` (ndarray 2-D de `dict`) |
| manejador | `valores.Manejador` |
| `[]` | `np.zeros((0, 0))` |

Reglas:

- **Normalización**: todo resultado numérico o lógico 1×1 es un escalar de Python; todo complejo con parte
  imaginaria nula pasa a real; una `Estructuras` 1×1 pasa a `dict`. Las celdas nunca se desenvuelven.
- **Orden por columnas** en índice lineal, `(:)`, `reshape`, `find` y rellenado.
- **Aritmética**: lógicos y caracteres promocionan a double (`true + true` es `2.0`; `'a' + 1` es `98.0`).
- **Frontera con Python** (`desde_python`): lo que otro código Python dejó en `ns` se normaliza *al leerlo*,
  sin escribirlo de vuelta: `int` y escalares NumPy → `float`/`bool`; lista o tupla de números → fila;
  ndarray 1-D → fila 1×N (vista); ndarray entero → `float64`; ndarray de más de 2 dimensiones →
  `no_admitido`. Un objeto de otro tipo (DataFrame, modelo) es opaco: se puede asignar y pasar, pero operar
  con él da `tipo`. Una función Python de `ns` (`plot`, `simular`) se puede llamar desde MATLAB; su
  resultado pasa por `desde_python`.
- Lo que MATLAB escribe en `ns` es siempre canónico. Una variable que el código *asigna* se normaliza en
  `ns` al empezar la ejecución, porque va a quedar escrita por MATLAB.

## 4. Semántica de valor sin contar referencias

Invariante único: **una matriz, celda o estructura solo se modifica en sitio si está en `propios`**, y
está en `propios` solo mientras la referencia un único lugar (una variable o un hueco de un contenedor).

- `contexto.propios` es un `WeakValueDictionary` de `id` → objeto, vacío al empezar cada ejecución de
  primer nivel. Así, lo que venga de fuera (Python u otra orden anterior) se copia antes de la primera
  escritura y nunca se modifica el array que tiene la aplicación.
- La asignación indexada (`A(i) = v`, `c{i} = v`, `s.f = v`) copia el contenedor si no es propio, lo
  registra y escribe en sitio. Si crece, registra el nuevo. Las estructuras propias son `dict` de una
  subclase con referencias débiles (`valores.Estructura`).
- **Cesión** (`ceder`): cuando un valor gana una segunda referencia deja de ser propio. Se emite en:
  1. el lado derecho de una asignación cuando es una expresión de referencia (identificador, `s.f`, `c{i}`,
     con o sin paréntesis);
  2. todo valor que entra en un contenedor o en una captura (elementos de `{...}`, `c{i} = v`, `s.f = v`,
     variables capturadas por una anónima). La asignación indexada cede el valor *antes* de decidir si el
     contenedor se modifica en sitio: en `s.f = s` o `c{2} = c` el contenedor deja de ser propio, se copia
     y no se forma un ciclo;
  3. **R1: todo valor que cruza el límite de una llamada se cede.** Los argumentos al entrar en funciones
     de usuario y anónimas (`FuncionUsuario.llamar`, `evaluar_anonima`) y todos los resultados al salir, en
     un único punto por el que pasa toda llamada (`funciones.llamar`): funciones de usuario, anónimas,
     manejadores, `varargout`, asignaciones múltiples y `ans`. Ceder no copia: solo saca de `propios`.
- **R2: llamar a código que no es del intérprete invalida toda la propiedad.** Antes y después de llamar a
  una función de Python del espacio, y al restaurar el contexto exterior tras una ejecución anidada,
  `ctx.propios` se vacía, porque Python puede conservar cualquier objeto alcanzable desde sus argumentos o
  desde el espacio compartido. R2 protege los valores de MATLAB frente a las referencias que Python retiene,
  no frente a lo que Python escribe en sitio: si una función de Python modifica el array que recibe, el
  cambio se ve en MATLAB, como en cualquier llamada de Python. Coste: tras cada llamada a Python, la primera
  escritura en cada variable copia el objeto entero; un bucle que alterna `A(end+1) = ...` con una llamada a
  Python pasa a ser O(n²).
- **Las funciones de la biblioteca no devuelven memoria compartida con sus argumentos** ni el propio
  argumento. La guarda `_aislar` de `funciones.llamar` copia el resultado que es un argumento, un objeto
  propio o una vista que comparte memoria con un argumento, y cede los elementos de todo contenedor que
  devuelve (un `sort` o un `reshape` de una celda reutiliza los elementos del argumento). Lo comprueba el
  bloque Memoria del verificador.
- El código compilado desde una cadena (`eval`, `str2func`) no tiene posición propia: sus errores toman la
  posición de la llamada. `rethrow` conserva la pila del error original sin modificar la excepción
  capturada ni añadir el marco del `rethrow`; `e.stack` es una matriz N×1 de estructuras con `file`, `name`
  y `line`, de dentro hacia fuera. La pila se construye al desapilar: dentro del `catch` solo contiene las
  unidades entre el error y el `try`, no las que llamaron a la unidad del `try`.
- `for` cede el valor que recorre antes de la primera vuelta: el cuerpo puede escribir en la variable
  recorrida sin alterar las columnas que quedan.
- Limitación del modelo: una matriz de estructuras vacía no guarda los nombres de sus campos
  (`struct('a', {})`, `s(:) = []`); MATLAB sí los conserva.
- Las anónimas capturan por valor las variables libres en el momento de crearse.
- Crecimiento de vectores con `end+1`: el vector propio reserva capacidad de sobra (factor 1.5) para que el
  coste amortizado sea constante.

## 5. Traducción y ejecución

- **Espacios de trabajo**: todo espacio es un `dict`. El código de un script, de una orden y del cuerpo de
  una función se compila como módulo y se ejecuta con `exec(codigo, globales, espacio)`. `return` se
  implementa con una excepción interna. `contexto.pila_espacios` guarda el espacio activo (lo usan
  `clear`, `who`, `exist`, `eval` y los scripts en archivo, que se ejecutan en el espacio de quien los llama).
- **Resolución de nombres en ejecución**: variable del espacio → función local del archivo (en `globales`)
  → función o script en la ruta → biblioteca. Las dos últimas viven en el `__builtins__` del `globales`
  privado. Una variable oculta a una función del mismo nombre y `clear` la recupera.
- **Identificador suelto**: si el nombre se asigna en la unidad que se traduce (script o cuerpo de función)
  es una variable y se lee directamente; si no, se envuelve en `valor(x)`, que llama a la función sin
  argumentos si lo es (`x = pi`, `prepara;`) y normaliza con `desde_python` si es un valor de fuera.
- **`nombre(args)`** se decide en ejecución: dato → indexado; manejador o función → llamada con el número
  de salidas pedido (0 en una sentencia, 1 en una expresión, n en `[a, b] = f()`).
- **`end`** se resuelve en ejecución contra el objeto que se indexa en ese nivel (pila en el contexto),
  también anidado y dentro de llamadas (`v(min(end, 10))`). Con un índice vale `numel`.
- **Listas separadas por comas**: `c{:}`, `c{2:3}` y `s.campo` sobre una matriz de estructuras se expanden
  en argumentos de llamada, en `[...]`, en `{...}` y en `[a, b] = c{:}`.
- **Asignación por ruta**: el destino `base` + accesos `()`, `{}`, `.campo`, `.(expr)` se traduce a una sola
  llamada `asignar_ruta(base, ruta, valor)`, que crea lo que falte (`s.a.b = 1`, `c{3} = 1`, `s(2).x = 1`).
- **Funciones de usuario**: `nargin`, `nargout`, `varargin`, `varargout`; una salida sin asignar solo es
  error si se pide. Funciones locales al final del script; en un archivo de función, la primera es la
  principal y el resto son locales a ese archivo.
- **Archivos `.m`**: se buscan en `ruta` por nombre; se recompilan si cambia su fecha.
- **Sintaxis de orden**: `nombre palabra…` equivale a `nombre('palabra', …)` sin salidas.
- **Eco**: una sentencia sin `;` muestra `nombre = valor`; una expresión suelta asigna y muestra `ans`,
  salvo que sea solo el nombre de una variable.
- **`if` y `while`**: verdadero si el valor no está vacío y todos sus elementos son distintos de cero; `&`
  y `|` cortocircuitan en ese contexto.
- **Punto pegado a un literal** (`2.^x`) y **asociatividad de la potencia** (`2^3^2 = 64`, `-2^2 = -4`): la
  gramática los analiza distinto de MATLAB; se corrigen como en el prototipo (`_separar_puntos`, `_potencias`).
- **Errores**: los nodos `ast` llevan la línea MATLAB y cada unidad se compila con el nombre de su archivo,
  de modo que la línea y el archivo salen del traceback. Toda excepción de Python o NumPy se convierte en
  `ErrorMatlab`; una que no se sepa clasificar lleva el identificador `interno` y nunca escapa cruda.
  `try/catch` captura exactamente lo que `ejecutar` informaría como `ErrorMatlab`.

Identificadores de error propios: `sintaxis`, `no_definido`, `dimensiones`, `indice_fuera`,
`indice_invalido`, `campo_inexistente`, `tipo`, `faltan_argumentos`, `demasiados_argumentos`,
`demasiadas_salidas`, `tamano_maximo`, `no_admitido`, `interno`. `error('a:b', ...)` conserva el del
usuario; `error('mensaje')` lo deja vacío.

## 6. Biblioteca de la fase 1

Registro con un decorador que anota el nombre MATLAB y si la función recibe el número de salidas pedido.
Familias (las funciones que usa el corpus y las evidentes de su familia; la fase 2 la amplía):

- Construcción: `zeros ones eye rand randn linspace repmat diag magic cat horzcat vertcat reshape cell struct`.
- Forma y clase: `size numel length ndims isempty isscalar isvector isrow iscolumn class isa isnumeric
  islogical ischar iscell isstruct isreal isequal logical double char`.
- Matemática: `abs sqrt exp log log2 log10 sin cos tan asin acos atan atan2 sinh cosh tanh hypot power
  nthroot factorial floor ceil round fix mod rem sign real imag conj angle isnan isinf isfinite`.
- Reducción y orden: `sum prod cumsum cumprod mean max min any all find sort unique fliplr flipud ismember`.
- Álgebra lineal: `det inv norm trace transpose`.
- Cadenas: `sprintf fprintf disp num2str int2str mat2str str2double str2num strcat strcmp strcmpi strncmp
  strrep strtrim strsplit strjoin strfind upper lower fliplr isspace`.
- Celdas y estructuras: `cellfun arrayfun num2cell cell2mat fieldnames isfield rmfield deal`.
- Funciones y control: `feval func2str str2func error rethrow exist eval nargin nargout`.
- Órdenes: `clear clearvars who whos format clc close addpath rmpath`.
- Constantes: `pi Inf NaN eps true false i j`.

## 7. Verificación

- **Corpus** `engine/heliora/validacion/matlab_casos.py`: las variables finales de cada caso se comparan
  con `matlab_esperado.json`, generado por GNU Octave (`engine/oraculo/oraculo.py`). Octave no se
  distribuye. La salida de texto y el identificador y la línea de los errores se anotan a mano.
- **Frontera con Python**: vectores 1-D, enteros, listas, arrays de solo lectura y arrays compartidos
  escritos desde Python; ninguna escritura de MATLAB modifica el array que conserva Python.
- **Memoria compartida**: ninguna función del registro devuelve memoria de sus argumentos.
- **Rendimiento** (informativo): bucle escalar, asignación indexada, crecimiento con `end+1`, llamada a
  función de usuario.

## 8. Integración (después del núcleo)

`Espacio.evaluar` y `Espacio.ejecutar_script` reciben el lenguaje; un script `.m` se ejecuta como MATLAB.
La ventana (selector de lenguaje, resaltado, `>>`) corresponde a la fase 3.

## 9. Fase 2: gráficas y biblioteca ampliada

### 9.1 Estado de las figuras
- Solo el modo MATLAB tiene semántica de figuras de MATLAB; la consola Python y los formularios no cambian
  (cada llamada crea una figura sin `id` y la ventana la añade).
- `Espacio` conserva entre órdenes un objeto de figuras MATLAB (módulo `biblioteca/graficas.py`) y lo pasa al
  intérprete; las funciones lo alcanzan por `ctx`. Guarda las figuras numeradas, la figura actual, los ejes
  actuales de cada figura y el estado `hold` de cada ejes. `clear` no cierra figuras, como en MATLAB.
- `plot` y las demás funciones de dibujo sustituyen el contenido de los ejes actuales salvo con `hold on`;
  si no hay figura, crean la 1. `figure` sin argumentos crea la siguiente libre; `figure(n)` la activa o la
  crea. `subplot(m, n, p)` divide la figura y activa (o crea) los ejes de la posición `p`, que puede ser un
  vector de posiciones contiguas.
- Al terminar cada orden, la respuesta incluye en `figuras` solo las figuras MATLAB que la orden creó o
  modificó, completas, y en `cerrar` los `id` de las figuras cerradas (`close(n)`, `close all`).

### 9.2 Protocolo JSON (motor → ventana)
- Una figura MATLAB con unos solos ejes usa el formato existente (`clase` `2d` o `3d`) con el campo `id`
  (número de figura). Con `subplot`, usa `{"clase": "rejilla", "id": n, "filas": m, "columnas": k,
  "ejes": [{"fila": f, "columna": c, "alto": h, "ancho": w, "figura": {...2d o 3d...}}]}`, con `fila` y
  `columna` desde 0 y `alto`/`ancho` en celdas.
- Campos nuevos y opcionales de una figura `2d`: `limites` `[x0, x1, y0, y1]` (null en los automáticos),
  `rejilla` (bool; por defecto true, el modo MATLAB envía false salvo `grid on`) y `leyenda` (bool; ausente
  conserva la regla actual de mostrarla con más de una serie o con nombres).
- Campos nuevos y opcionales de una serie: `estilo` (`-`, `--`, `:`, `-.` o `""` sin línea), `marcador`
  (`o x + * s d ^ v > < . p h` o `""`) y `ancho` (grosor en puntos de MATLAB; la ventana dibuja 4 píxeles
  por punto, de modo que el 0,5 por defecto equivale al trazo habitual de 2 píxeles). `color` sigue siendo
  `#rrggbb`. Cerrar en la ventana una figura con `id` envía `cerrar_figuras` con su número al motor.
- La ventana sustituye en su sitio la pestaña cuyo `id` coincide con el de una figura recibida, y si no
  existe la añade; elimina las pestañas cuyos `id` llegan en `cerrar`. Las figuras sin `id` se añaden.
- `stairs` y `stem` se construyen en el motor como series de línea: la ventana corta las líneas en los NaN.

### 9.3 Biblioteca ampliada
- Una familia por módulo nuevo de `biblioteca/` (`lineal`, `polinomios`, `estadistica`, `matrices`,
  `numeros`, `texto`, `graficas`), y sus casos en `heliora/validacion/casos_matlab/<familia>.py` con las
  referencias de Octave en `<familia>.json`.
- Tipos enteros y `single` quedan fuera de la fase: `int8`…`uint64` y `single` dan un error claro de
  función no admitida. `save`/`load` leen y escriben `.mat` v5/v7 con `scipy.io`; v7.3 (HDF5) no.

## 10. Fase 3: escritorio

Decisiones del usuario (2026-12-16): en Cálculo, F5 ejecuta el script y F9 la selección (fuera de Cálculo, F5
sigue siendo Simular); la carpeta actual es una pestaña del panel izquierdo; el editor de variables edita
solo matrices numéricas y lógicas de hasta 1000×1000, el resto es de solo lectura.

### 10.1 Órdenes nuevas o ampliadas del motor (`servidor.py` → `espacio.py`)
- `completar(texto, lenguaje)` → `{"inicio": i, "candidatos": [...]}`. `texto` es lo escrito hasta el
  cursor; `inicio` es el índice, en caracteres Unicode, donde empieza la palabra que se completa; como mucho
  50 candidatos, sin repetir, ordenados. MATLAB: tras `s.` (o `s.a.`) los campos de la estructura `s`; si no,
  variables del usuario, funciones de la biblioteca, archivos `.m` de la ruta (carpeta de trabajo y
  `addpath`) y palabras clave. Python: nombres del espacio y, tras `objeto.`, sus atributos públicos. Es de
  solo lectura y no ejecuta código del usuario (ni `__getattr__` ni propiedades de objetos arbitrarios: solo
  `dir()` de módulos, y claves de dict/estructuras).
- `ver_variable(nombre)` acepta una ruta de MATLAB con índices literales (`s.a`, `c{2}`, `c{2,1}.b`,
  `s(3).x`; `s(1)` sobre una estructura 1×1 es la propia estructura) y devuelve además `"editable"` (bool) y `"clase"` (`double`, `logical`, `cell`, `struct`, ...).
  Una matriz editable (numérica o lógica, 2-D, hasta 1000×1000) se devuelve entera, cada celda con el texto
  más corto que reproduce el valor (`repr` de float; complejos como `1+2i`; lógicos `true`/`false`). Una celda
  se devuelve como rejilla de resúmenes (`[3×3 double]`, `'texto'`, ...) y una estructura escalar como tabla
  `campo | valor`; sus elementos llevan en `"rutas"` (misma forma que `filas`) la ruta para abrirlos.
- `asignar_elemento(nombre, fila, columna, valor)`: `fila`/`columna` desde 1, `valor` texto escrito por el
  usuario (`3.5`, `-1e3`, `NaN`, `Inf`, `1+2i`, y en lógicas `0`/`1`/`true`/`false`). Si cae fuera, la matriz
  crece con ceros, como en MATLAB. Error si la variable no es editable o el texto no es un número. Devuelve
  `{"variables": [...], "tabla": <lo mismo que ver_variable>}`.
- `carpeta()` → `{"carpeta": pwd}` (solo lectura). Las respuestas de `evaluar` y `ejecutar_script` llevan
  también `"carpeta"`.
- Las respuestas de `evaluar` y `ejecutar_script` llevan `"limpiar": true` si la orden ejecutó `clc` (la
  salida anterior a `clc` se descarta), y con un error situado en un archivo, `"error_ruta"` (ruta completa)
  y `"error_linea"` (desde 1).
- `addpath` y `rmpath` resuelven las carpetas relativas contra `pwd`, como MATLAB; la búsqueda de `.m` recorre
  la carpeta de trabajo y después la ruta, y vuelve a buscar tras `cd`, `addpath` o `rmpath`.

### 10.2 Ventana
- `src/resaltado.rs`: resaltado MATLAB (comentarios `%` y bloques `%{ ... %}`, `...` de continuación, palabras
  clave, textos `'...'` y `"..."`, números; la comilla tras un identificador, `)`, `]`, `}`, `.'` o otra
  comilla de traspuesta es traspuesta, no texto), secciones `%%`, comentar/descomentar líneas, buscar y
  reemplazar. Funciones puras con pruebas.
- `src/ordenes.rs`: historial de órdenes por lenguaje (1000 como máximo, sin repetir la última), ↑/↓ que
  filtran por el prefijo escrito, prefijo común de los candidatos de Tab, serialización a texto para
  `eframe::Storage`.
- `src/carpeta.rs`: panel «Carpeta» (ruta, subir, lista con carpetas primero). Devuelve acciones: abrir un
  `.m` en el editor, cargar un `.mat` (la ventana envía `load('ruta')` como orden MATLAB, visible en la
  consola, como hace MATLAB) y cambiar de carpeta (envía `cd('ruta')`).
- F9 y Ctrl+Intro envían el fragmento como `ejecutar_script` con la ruta del script, precedido de tantas
  líneas vacías como tiene delante en el archivo: el motor numera los errores como en el archivo.
- F5, F9, Ctrl+Intro y Ctrl+F/H solo actúan sin foco o con el foco en el editor (no en la consola ni en el
  editor de variables). En la consola, Tab completa tras un nombre o un punto y, si no, sangra.
- `src/editor_variables.rs`: ventana con la rejilla de `ver_variable`; edición en sitio de las celdas si
  `editable`, que envía `asignar_elemento`; doble clic en un elemento de una celda o estructura abre su ruta.

## 11. Fase 4: bloques

### 11.1 `sim` (`biblioteca/simulacion.py`)
- `out = sim('modelo', nombre, valor, ...)` simula `modelo.json` de la carpeta de trabajo (también admite una
  ruta). Lee el archivo guardado, no los cambios pendientes del editor de bloques.
- Los parámetros del diagrama se evalúan con el espacio de trabajo base, aunque `sim` se llame desde una
  función, como en Simulink. `sim` no escribe variables en el espacio.
- Parámetros: `StartTime`, `StopTime`, `FixedStep`, `MaxStep`, `RelTol` y `AbsTol`, sin distinguir mayúsculas,
  con valor numérico o de texto. Sustituyen los guardados en el diagrama solo en esa ejecución. Uno que el
  solver del diagrama no usa (`FixedStep` con paso variable; `MaxStep`, `RelTol` y `AbsTol` con paso fijo) es
  un error, no se ignora.
- Un vector fila de MATLAB (matriz 1×N) llega a los parámetros de los bloques como vector, y una señal
  matricial se registra como varias señales. Lo aplica el motor, de modo que vale también para la ventana.
- `out` tiene un campo por osciloscopio (su nombre) y por «Exportar a espacio» (su variable), con `Time`
  (N×1) y `Data` (N×señales). No hay `tout` común: cada bloque puede guardar una de cada varias muestras.
- Los nombres pasan a ASCII («Señal de salida» → `Senal_de_salida`), con prefijo `x` si no empiezan por letra
  o son una palabra clave, y sufijo `_2`, `_3`… si se repiten.
- Los avisos de la simulación salen como `warning` (`Heliora:sim`) y sus errores con el identificador
  `simulacion`, situados en la línea de la llamada.

### 11.2 Bloque «Función MATLAB» (`funcion_matlab`, `sim/bloques_genericos.py`)
- El código es el cuerpo de la función, sin la línea `function`. Lee `u1`, `u2`, … (los puertos de entrada) y
  `t`, y debe asignar `y`, un escalar o un vector real. Admite funciones locales al final.
- Una señal vectorial entra como columna, con la forma N×1 de Simulink (supuesto: la documentación de
  MathWorks no lo afirma de forma explícita para las entradas). Una matriz conserva su forma.
- No ve el espacio de trabajo ni los archivos `.m`, y no conserva variables entre evaluaciones.
- `rand`, `randn` y `rng` usan un generador propio del bloque con semilla fija: la simulación se repite igual.
- La salida de texto, los avisos y las figuras del código se descartan. `format`, `tic`, `cd` y las funciones de
  archivos sí tienen efecto fuera del bloque, una vez por evaluación; las rutas relativas parten de la carpeta
  del motor.
- El código se traduce una vez, con `Interprete.compilar`; `Interprete.ejecutar` acepta ese resultado en lugar
  del texto. Traducirlo en cada evaluación cuesta entre 10 y 25 veces más.
- Los errores llevan el nombre del bloque y la línea. La ventana avisa al abrir un diagrama con código, igual
  que con «Función Python».

### 11.3 Edición del lienzo (`src/bloques.rs`)
- Ctrl+C, Ctrl+X y Ctrl+V usan el portapapeles del sistema con el JSON de los bloques elegidos y de las
  conexiones entre ellos, así que sirven entre diagramas y entre ventanas. Lo pegado queda centrado en el
  puntero. Si trae código y no se copió en esa misma ventana, se avisa como al abrir un diagrama.
- Un doble clic en un hueco abre la paleta de Ctrl+K solo con bloques; el elegido va a ese punto.
- Los puertos sin conectar se dibujan huecos. La simulación avisa de las entradas de señal sueltas, que valen
  0, salvo las que el bloque declara en `entradas_opcionales`.

## 12. Fase 5: cálculo, señal, control y depuración

### 12.1 Cálculo numérico (`ecuaciones.py`, `integracion.py`, `optimizacion.py`)
- `ode45`, `ode23` y `ode15s` usan los métodos RK45, RK23 y BDF de SciPy. Los pasos no coinciden con los de
  MATLAB, que controla el error de otra forma: los resultados se comparan en instantes fijos, dentro de la
  tolerancia. Los valores por omisión son los de MATLAB (`RelTol` 1e-3, `AbsTol` 1e-6, `MaxStep` una décima del
  intervalo, `Refine` 4 en `ode45`).
- `odeset` admite `RelTol`, `AbsTol`, `MaxStep`, `InitialStep`, `Refine`, `Events` y `Jacobian` (solo la usa
  `ode15s`). Otra opción es un error (`no_admitido`): `Mass` o `NonNegative` cambiarían el resultado.
- Un suceso se detecta por el cambio de signo entre los extremos de un paso: dos cruces dentro del mismo paso
  no se ven. Si la derivada pasa a ser compleja, se integra de nuevo con un estado complejo, como MATLAB. Una
  derivada inicial no finita es un error. `sol = ode45(...)` contiene `solver`, `x`, `y` y los sucesos; no hay `deval`.
- `integral` e `integral2` evalúan el integrando punto a punto (QUADPACK), pero exigen, como MATLAB, que opere
  elemento a elemento. `integral` parte cada tramo finito en diez; `integral2` no, y puede dar NaN si un
  nodo cae en una indeterminación.
- `optimset` y `optimoptions` devuelven la misma estructura, solo con los campos fijados. `Display`,
  `Algorithm` y las opciones de derivadas se aceptan sin efecto: el algoritmo es fijo y las derivadas se
  calculan por diferencias. Un nombre desconocido es un error. Tampoco tienen efecto `StepTolerance` y
  `MaxFunctionEvaluations` en `fmincon`, `MaxFunctionEvaluations` en `fminunc` y `fminbnd`, y `MaxIterations`
  en `fsolve`. En `fmincon`, una tolerancia mayor que 1e-8 cuenta como 1e-8: SLSQP usa la misma para las
  restricciones.
- Algoritmos: `fzero` Brent, `fminbnd` Brent acotado, `fminsearch` Nelder-Mead, `fminunc` BFGS, `fmincon`
  SLSQP, `fsolve` Powell híbrido (o mínimos cuadrados si el sistema no es cuadrado), `lsqnonlin` y
  `lsqcurvefit` región de confianza, `linprog` HiGHS. El número de iteraciones y el texto de `output` no son
  los de MATLAB; `exitflag` sigue sus códigos. No se devuelven `lambda` en ninguna, `grad` y `hessian` en
  `fmincon` ni `jacobian` en `lsqnonlin` y `lsqcurvefit`.
- `fmincon` divide el objetivo por su pendiente inicial, porque SLSQP falla cuando es enorme frente a las
  restricciones, y repite desde el punto hallado mientras esa pendiente baje, para no dar por bueno un punto
  con las variables de poca curvatura sin mover.
- `quadprog` solo resuelve problemas convexos (`exitflag` -6 si no lo es). Elimina las igualdades y aplica un
  método de conjunto activo propio: SLSQP dejaba restricciones incumplidas en 2e-3 con matrices casi singulares.
  Con 200 variables tarda unos 2 s.
- `spline`, `pchip` y `ppval` usan la estructura `pp` de MATLAB (`form`, `breaks`, `coefs`, `pieces`, `order`,
  `dim`). `quantile` comparte el método de `prctile`; si los datos son un vector, el resultado tiene la
  orientación de `p` (inferido de la nota de generación de código de MathWorks, sin comprobar en MATLAB).
- Los casos (`casos_matlab/calculo.py`) reducen cada resultado a su error frente a la solución exacta. Los
  que Octave no puede ejecutar o resuelve de otra forma llevan `octave=False`, y entonces el validador exige que
  su variable `ok` sea verdadera. El oráculo carga el paquete
  `optim`, declarado en `PAQUETES`.

### 12.2 Señal (`senal.py`)
- Fourier: `fft`, `ifft`, `fftshift`, `ifftshift` y `nextpow2`. `ifft` da un resultado real si el espectro es
  simétrico conjugado, como MATLAB.
- Ventanas: `hann`, `hanning`, `hamming`, `blackman`, `kaiser`, `rectwin`, `bartlett` y `triang`. `hanning` es la
  de MATLAB, sin ceros en los extremos; la del paquete `signal` de Octave es otra.
- Filtros: `filter`, `filtfilt`, `butter`, `cheby1`, `fir1` y `freqz`. `butter` y `cheby1` dan `[b, a]` o
  `[z, p, k]`, no `[A, B, C, D]`. `filtfilt` y `freqz` no admiten secciones de segundo orden (`sos`).
- `fir1` calcula la respuesta ideal truncada por la ventana, como MATLAB; Octave la aproxima por muestreo en
  frecuencia y no sirve de referencia.
- `periodogram`, `pwelch` y `spectrogram` comparten la escala: densidad en rad/muestra o en Hz si se da la
  frecuencia de muestreo, con media banda para señales reales. No restan la media. No admiten un vector de
  frecuencias, `'reassigned'` ni intervalos de confianza. `spectrogram` se dibuja como superficie 3D.
- `findpeaks`: toda muestra `Inf` es un pico, también en los extremos; `MinPeakDistance` elimina también los picos situados justo a esa distancia; una meseta cuenta por
  su primera muestra. No admite `WidthReference`. Supuestos sin comprobar en MATLAB: un pico de igual
  altura no detiene la búsqueda de la prominencia ni del ancho, y las posiciones y los anchos siguen la
  orientación de `x`.
- `xcorr` solo admite vectores. `detrend` admite cortes con tendencia lineal, continua en ellos. `resample` usa
  el filtro de MATLAB (ventana de Kaiser, `beta` 5, `n` 10) y no admite señales de muestreo irregular, `n` 0 ni un filtro
  propio. `hanning` no admite `'periodic'`.
- Los argumentos que deben ser enteros se rechazan si no lo son.

### 12.3 Control (`sistemas.py`, `control.py`)
- `Sistema` es un valor nuevo e inmutable, de clase `tf`, `zpk` o `ss`. `sistemas.py` tiene los datos, las
  conversiones y el álgebra; `biblioteca/control.py`, las funciones. Los operadores `+ - * / ^` lo atienden, y entre
  tipos distintos gana `ss`, después `zpk`, como en MATLAB. `sys(i, j)` selecciona canales y `sys.num`, `sys.A` o
  `sys.Ts` leen propiedades; asignarlas es un error.
- `tf` y `zpk` son de una entrada y una salida; `ss` admite varias. Los coeficientes son reales. Son un error
  controlado: los retardos, los modelos descriptores (un `ss` con más ceros que polos, o el inverso de uno sin `D`
  invertible), la concatenación `[G1 G2]`, la traspuesta y `save` de un sistema.
- Funciones: `tf`, `zpk`, `ss`, `tfdata`, `zpkdata`, `ssdata`, `series`, `parallel`, `feedback`, `pole`, `zero`,
  `isstable`, `dcgain`, `evalfr`, `minreal`, `step`, `impulse`, `lsim`, `stepinfo`, `bode`, `nyquist`, `margin`, `rlocus`,
  `c2d`, `lqr`, `place`, `ctrb` y `obsv`.
- `tf` y `zpk` pasan a `ss` como cascada de secciones de segundo orden: la forma canónica perdía precisión con
  polos muy separados. Los estados no son los de MATLAB; la respuesta, sí. Los ceros salen de la reducción de
  Emami-Naeini y Van Dooren, que cuenta bien los infinitos y sirve para sistemas no cuadrados.
- `step` e `impulse` son exactas en cada muestra (exponencial de matrices). El vector de tiempos automático no es el
  de MATLAB; en discreto, una respuesta no pasa de 5 millones de muestras, o de 1,2 si no se asienta. Un polo cuenta como
  integrador si su distancia al origen no supera su error de redondeo, según el condicionamiento de su grupo. Con varias entradas hay que elegir una, porque no hay matrices de tres dimensiones; por lo mismo, `bode` y
  `nyquist` devuelven columnas: valen `mag(:)` y `squeeze(mag)`, pero **`mag(1, 1, :)` da solo el primer elemento**.
- `lsim` interpola la entrada de forma lineal, o constante si salta más del 75 % de su recorrido. MATLAB también elige
  según la suavidad, pero no documenta el criterio (supuesto).
- La fase de `bode` en tiempo continuo es la suma de las fases de los factores; en discreto, con los mismos
  valores límite. En sistemas con polos o ceros inestables, la rama puede diferir de MATLAB en 360° (supuesto).
- `margin` busca los cruces por cambio de signo en un barrido refinado junto a polos y ceros, que en discreto llega a
  la frecuencia de Nyquist. Incluye la frecuencia cero, que es la que decide en una planta inestable, y con varios cruces toma el más próximo a 0 dB y a 0°. No
  admite `margin(mag, fase, w)`. Un sistema que solo vale 1 en la frecuencia cero no cuenta como cruce; MATLAB da -180° (recordado).
  Con dos o más integradores en un `ss` denso, o en un `tf` discreto de muestreo muy rápido, el redondeo los confunde con
  polos lentos y puede dar un margen de ganancia falso cerca de la frecuencia cero; en `zpk` no ocurre.
- En un `ss` denso, `zero` y `zpk` pueden añadir ceros espurios muy lejanos (los del infinito, por redondeo). `bode`, `nyquist` y `margin`
  los descartan si `D` es cero; si no lo es, el barrido puede llegar a frecuencias muy altas. Con estados en unidades muy
  dispares (1e8 o más) pueden ocultar los polos.
- En un `ss` denso con polos separados varios órdenes de magnitud, el ruido de la respuesta puede hacer que `margin` no
  reconozca el cruce de fase y devuelva `Gm = Inf`. En `zpk` no ocurre.
- `stepinfo` sigue las definiciones de la documentación. Sus cifras difieren de los ejemplos publicados hasta en un 0,5 %
  porque MATLAB muestrea menos fino.
- `c2d` admite `zoh`, `foh`, `impulse` y `tustin`, sin `matched` ni ajuste de frecuencia. En `tf` y `zpk`
  los polos se transforman uno a uno; si el muestreo es tan rápido que se pierden los ceros (orden 7 u 8 con polos por
  periodo de 1e-3), da un error y pide pasar a `ss`. En `tf`, además, los coeficientes pierden antes la precisión
  (orden 4 con polos por periodo de 1e-4): se devuelve el modelo con un aviso si la respuesta difiere más de un 1 %. `lqr` rechaza una `R` que no sea
  definida positiva. `place` calcula con una entrada la ganancia única mediante Ackermann en forma de Hessenberg; con
  varias usa el método de SciPy y la ganancia no es única. Avisa si un polo queda a más de un 10 % del pedido.

### 12.4 Depurador

**Marcas.** Con puntos de interrupción puestos, el traductor inserta `_m_marca(línea)` delante de la primera sentencia
que empieza en cada línea (`depurador.py`). Una sentencia escrita tras un `end` de varias líneas, o en la línea de un `for`
que sigue en otras, lleva otra marca con `sigue`, que no hace nada si esa línea es ya la que está en curso en la misma
llamada. Los puntos y las líneas con sentencia van por código cargado (`Fuente`), no por nombre de archivo: ejecutar una
sección de un archivo no altera los del archivo entero. Sin puntos no se inserta nada: el código es el mismo y no hay coste. Con
ellos, un bucle tarda unas 1,3 veces más (medido). Se descartó `sys.settrace`: costaba 3,5 veces y su información de
líneas señala ramas que no se ejecutan. El código de un archivo con marcas y sin ellas se guarda por separado.

**Dónde se detiene.** Un punto en una línea sin sentencia (comentario, `end`, continuación) pasa a la siguiente que la
tenga. La cabecera de un `for` o un `while` detiene una vez, al entrar. En una línea con varias sentencias, solo la primera.

**Avances.** `continuar`, `paso` (no entra en las funciones llamadas), `entrar`, `salir` (vuelve a quien llamó) y
`detener`. `paso` y `salir` se detienen en los marcos que estaban abiertos al dar la orden, no por profundidad.

**Durante la parada.** El hilo de cálculo queda dentro de la marca y atiende peticiones. `Espacio.ns` pasa a ser el
espacio de la función detenida, de modo que la tabla de variables, el editor y la consola (`K>>`) trabajan sobre él; lo
que se asigna surte efecto al continuar. Con la ejecución en marcha no se puede borrar ni editar una variable. Las que
están abiertas en el editor quedan de solo lectura, con el rótulo «Valores anteriores», en cada parada, al reanudar, al
terminar, cuando otro módulo cambia el espacio de trabajo (simular, linealizar, herramientas, importar o cargar) y si la variable se borra: el valor o la variable del mismo nombre pueden ser ya otros. Se actualizan al volver a abrirlas. La celda que
se está escribiendo se asigna antes de reanudar o ejecutar; si el cambio llega de otro módulo, no se envía y el editor lo indica. Límite: una celda confirmada con otra petición en marcha, como una simulación, espera su turno y se escribe sobre los valores nuevos. La consola puede llamar a las funciones locales del archivo detenido y no se
detiene en puntos. Solo admite MATLAB. Las demás peticiones (simular, guardar el proyecto) reciben un error que lo explica, y la
ventana no deja abrir ni crear un proyecto, tampoco con una ejecución en marcha. `nargin` y `nargout` no están disponibles en la consola de la parada.

**Protocolo.** `ejecutar_script` y `evaluar` admiten `puntos`, lista de `[ruta, líneas]` con ruta nula para un script sin
guardar. Cada parada es un mensaje `{"id", "parada": {"pila", "salida", "figuras", "variables", ...}}` de la petición, que
sigue en curso. `depurar(orden, puntos)` la reanuda; `cancelar` la termina y conserva las variables. `cancelar` lleva en
`peticion` el identificador de la que se quiere detener; si espera en la cola, se retira sin tocar la que está corriendo.

**Ventana.** Clic en el margen o F12 pone y quita un punto; F5 continúa, F10, F11 y Mayús+F11 avanzan. Los puntos siguen a
sus líneas al editar; si se edita el script durante una parada, se numeran como en el texto que se ejecuta. Los de otro archivo solo cuentan si está guardado, porque el motor ejecuta el del disco. Si se
guarda después de haberse cargado, cada punto se traslada a su línea en el texto que se ejecuta, y el de una línea nueva o cambiada espera a
la ejecución siguiente; la flecha de la parada señala la línea del texto anterior. Límite: si el archivo se guarda con la
ejecución en marcha y antes de que el motor lo cargue, el texto cargado ya es el nuevo y sus puntos, numerados en el anterior, no siguen a sus líneas.

**Fuera.** Puntos condicionales, parada en error, `dbstop` y `keyboard`, cambio de marco en la pila (`dbup`), funciones
anónimas (no se detiene dentro) y conservar los puntos al cerrar. Un manejador creado antes de poner el primer punto conserva
el código sin marcas y no se detiene.

### 12.5 Perfilador (`perfilador.py`)

**Uso.** El botón «Perfilar» ejecuta el script activo, sin puntos de interrupción, y muestra lo medido hasta el final; si
el script lo borra después de `profile viewer`, muestra lo que había en ese momento. Desde el
código, `profile on` empieza de cero, `off` para, `resume` sigue, `clear` para y borra, y `viewer` para y muestra lo medido
hasta ahí. Los datos se acumulan entre órdenes de la consola, y cada orden distinta figura con su texto. No hay `profile('info')`, `status` ni memoria.

**Medida.** Usa las marcas del depurador (§12.4). Cada marca cierra el tiempo de la línea anterior de la misma llamada;
`_m_salida`, en un `finally`, cierra el de la última línea de una función al terminar, y `_m_pasada` atribuye a su línea
cada evaluación de la condición de un `while`. El tiempo de una línea incluye el de las funciones que llama; en una
función se da además el propio, sin ellas. En una recursión solo cuenta la llamada exterior. La condición de un `elseif` se
atribuye a la línea del `if`, y el avance de un `for`, a la última línea de su cuerpo.

**Alcance.** Se miden los archivos `.m` y las funciones locales; las funciones de la biblioteca y las anónimas cuentan en
la línea que las llama. `profile on` marca lo que se cargue después, así que un manejador a un archivo creado antes de esa
orden no se mide; un archivo que contiene la palabra `profile` se marca entero. Una función sin sentencias no figura. Cada
versión de un archivo editado entre ejecuciones figura por separado, con su texto. Las marcas van por líneas: lo que sigue a `profile on` en su misma línea no se mide. Si una función pasa por `off` y
`resume`, cuenta como otra llamada. Las paradas del depurador no cuentan. Un bucle de sentencias muy cortas tarda del orden de 1,5 veces más (medido).

**`timeit`, `tic` y `toc`.** `timeit(f, salidas)` da la mediana de once tandas de al menos un milisegundo (tres si son
largas), con una salida o ninguna si `f` no devuelve nada, sin descontar el coste de la propia llamada; MATLAB sí lo descuenta. `t = tic` devuelve microsegundos en `double`,
no en `uint64`, porque el lenguaje no tiene enteros.
