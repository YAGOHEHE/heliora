"""Lectura `()`, `{}` y `.campo`; asignación y borrado por ruta; `end`."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab.contexto import (
    ceder,
    ceder_hijos,
    copiar,
    ctx,
    es_propio,
    hacer_propio,
)
from heliora.matlab.sistemas import Sistema, crear_ss
from heliora.matlab.valores import (
    ErrorMatlab,
    Estructura,
    Estructuras,
    Excepcion,
    clase_de,
    como_matriz,
    desde_python,
    es_dato,
    normalizar,
)

COLON = ":"
PAREN, LLAVE, CAMPO = "()", "{}", "."
# Marca de una llamada a función en la pila de `end`: `end` la atraviesa hasta el objeto indexado.
TRANSPARENTE = object()
# Valor que marca la asignación `x(idx) = []`, que borra elementos en lugar de asignar una matriz vacía.
BORRAR = object()


def _vacio_numerico():
    """Matriz vacía de 0×0 (`[]`)."""
    return np.zeros((0, 0))


def _es_vacio00(x):
    """Indica si `x` es una matriz de 0×0 elementos que no es una celda ni un array de estructuras."""
    return isinstance(x, np.ndarray) and x.shape == (0, 0) and x.dtype.kind != "O"


def _es_colon(x):
    """Indica si un índice es el carácter `:`."""
    return type(x) is str and x == COLON


def _como_array(x):
    """Valor indexable como ndarray 2-D."""
    t = type(x)
    if t is float or t is bool or t is complex:
        return np.array([[x]])
    if isinstance(x, np.ndarray):
        return x
    if isinstance(x, dict):
        e = np.empty((1, 1), dtype=object).view(Estructuras)
        e[0, 0] = x
        return e
    raise ErrorMatlab("tipo", f"Indexing is not supported for values of type '{clase_de(x)}'.")


def forma(x):
    """Forma (filas, columnas) de un valor."""
    t = type(x)
    if t is str:
        return (1, len(x)) if x else (0, 0)
    if t is float or t is bool or t is complex or isinstance(x, dict):
        return (1, 1)
    if isinstance(x, np.ndarray):
        return x.shape
    if isinstance(x, Sistema):
        return x.forma
    raise ErrorMatlab("tipo", f"'end' is not defined for values of type '{clase_de(x)}'.")


def _fuera(k, tam, posicion):
    """Error de índice fuera del rango."""
    donde = "the number of array elements" if posicion is None else f"array bounds in position {posicion}"
    return ErrorMatlab("indice_fuera", f"Index exceeds {donde} (index {k:g}, size {tam}).")


def _invalido(idx):
    """Error de índice que no es entero positivo."""
    return ErrorMatlab("indice_invalido", "Array indices must be positive integers or logical values "
                       f"(index {idx!r}).")


def _indices(idx, tam, posicion=None):
    """Convierte un índice en posiciones 0-based.

    Args:
        idx: escalar, vector o máscara lógica.
        tam: número de elementos de la dimensión; con None no se comprueba el límite superior.
        posicion: posición del índice en la lista (para el mensaje); None si es lineal.

    Returns:
        Par (posiciones como ndarray 1-D de enteros en orden por columnas, forma del índice).
    """
    t = type(idx)
    if t is float:
        k = int(idx) if math.isfinite(idx) else 0
        if k != idx or k < 1:
            raise _invalido(idx)
        if tam is not None and k > tam:
            raise _fuera(k, tam, posicion)
        return np.array([k - 1]), (1, 1)
    if t is bool:
        if idx and tam is not None and tam < 1:
            raise _fuera(1, tam, posicion)
        return (np.array([0]), (1, 1)) if idx else (np.empty(0, dtype=np.int64), (0, 0))
    if t is str:
        idx = como_matriz(idx)
    if not isinstance(idx, np.ndarray) or idx.dtype.kind == "O":
        raise ErrorMatlab("tipo", f"Subscript indices must be real numbers or logical values, not '{clase_de(idx)}'.")
    if idx.dtype.kind == "b":
        ind = np.flatnonzero(idx.ravel(order="F"))
        if tam is not None and ind.size and ind[-1] >= tam:
            raise _fuera(ind[-1] + 1, tam, posicion)
        return ind, ((1, ind.size) if idx.shape[0] == 1 else (ind.size, 1))
    plano = idx.ravel(order="F")
    if plano.size == 0:
        return np.empty(0, dtype=np.int64), idx.shape
    if idx.dtype.kind == "c":
        plano = plano.real
    if not np.all(np.isfinite(plano)) or np.any(plano != np.floor(plano)) or plano.min() < 1:
        raise _invalido(plano[0])
    ind = plano.astype(np.int64) - 1
    if tam is not None and ind.max() >= tam:
        raise _fuera(ind.max() + 1, tam, posicion)
    return ind, idx.shape


def _dimension(spec, tam, posicion):
    """Posiciones 0-based de un índice de una dimensión (`:` abarca toda la dimensión)."""
    if _es_colon(spec):
        return np.arange(tam)
    return _indices(spec, tam, posicion)[0]


def _extras_validos(extras):
    """Comprueba que los índices más allá de la segunda dimensión sean `:` o 1."""
    for e in extras:
        if not (_es_colon(e) or (type(e) is float and e == 1.0)):
            raise ErrorMatlab("indice_fuera", "Index exceeds array bounds in position 3.")


def _leer(a, args):
    """Subarray `a(args)` sin postproceso (puede compartir memoria con `a`)."""
    n = len(args)
    if n == 1:
        return _leer_lineal(a, args[0])
    _extras_validos(args[2:])
    ri, ci = _dimension(args[0], a.shape[0], 1), _dimension(args[1], a.shape[1], 2)
    return a[np.ix_(ri, ci)]


def _leer_lineal(a, idx):
    """Lectura con un único índice."""
    if _es_colon(idx):
        return a.reshape(-1, 1, order="F")
    ind, forma = _indices(idx, a.size)
    r = a.reshape(-1, order="F")[ind]
    es_vector_a = a.size != 1 and (a.shape[0] == 1 or a.shape[1] == 1)
    if es_vector_a and (forma[0] == 1 or forma[1] == 1) and forma != (0, 0):
        forma = (1, ind.size) if a.shape[0] == 1 else (ind.size, 1)
    return r.reshape(forma, order="F")


def _cerrar_lectura(r):
    """Postproceso de una lectura con `()`: copia independiente y forma canónica."""
    if r.dtype == object:
        if isinstance(r, Estructuras) and r.shape == (1, 1):
            return copiar(r[0, 0])
        r = r.copy()
        ceder_hijos(r)
        return r
    return normalizar(r.copy() if r.base is not None else r)


def indexar(x, args):
    """Lectura `x(args)` de un dato; el resultado nunca comparte memoria con `x`.

    Raises:
        ErrorMatlab: `indice_fuera`, `indice_invalido` o `tipo`.
    """
    if type(x) is str:
        return _indexar_texto(x, args)
    if isinstance(x, Sistema):
        return _indexar_sistema(x, args)
    a = _como_array(x)
    if len(args) == 2 and type(args[0]) is float and type(args[1]) is float and a.dtype.kind != "O":
        i, j = int(args[0]) - 1, int(args[1]) - 1
        if i == args[0] - 1 and j == args[1] - 1 and 0 <= i < a.shape[0] and 0 <= j < a.shape[1]:
            return normalizar(a[i, j])
    elif len(args) == 1 and type(args[0]) is float and a.dtype.kind != "O":
        k = int(args[0]) - 1
        if k == args[0] - 1 and 0 <= k < a.size:
            return normalizar(a[k % a.shape[0], k // a.shape[0]])
    if not args:
        return _cerrar_lectura(a if a.dtype == object else a.copy())
    return _cerrar_lectura(_leer(a, args))


def _indexar_sistema(s, args):
    """Lectura `s(salidas, entradas)` de un sistema lineal."""
    if len(args) == 1 and s.forma != (1, 1):
        raise ErrorMatlab("dimensiones", "Use two subscripts, sys(outputs, inputs), to select channels of a model.")
    canales = np.arange(s.forma[0] * s.forma[1]).reshape(s.forma)
    elegidos = _leer(canales, args) if args else canales
    if s.tipo != "ss":
        if elegidos.shape != (1, 1):
            raise ErrorMatlab("no_admitido", f"'{s.tipo}' models with several inputs or outputs are not supported: use 'ss'.")
        return s
    if not elegidos.size:
        raise ErrorMatlab("no_admitido", "Models without inputs or outputs are not supported.")
    a, b, c, d = s.datos
    filas, columnas = elegidos[:, 0] // s.forma[1], elegidos[0] % s.forma[1]
    return crear_ss(a, b[:, columnas], c[filas], d[np.ix_(filas, columnas)], s.ts)


def _indexar_texto(s, args):
    """Lectura `s(args)` de una cadena."""
    posiciones = np.arange(len(s), dtype=np.float64).reshape(1, -1) if s else _vacio_numerico()
    r = _leer(posiciones, args) if args else posiciones
    if r.shape[0] > 1:
        raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
    return "".join(s[int(k)] for k in r.ravel())


def llaves(x, args):
    """Lista separada por comas `x{args}`: tupla con los contenidos (sin copiar).

    Raises:
        ErrorMatlab: `tipo` si `x` no es una celda.
    """
    if not (isinstance(x, np.ndarray) and x.dtype == object and not isinstance(x, Estructuras)):
        raise ErrorMatlab("tipo", f"'{{' undefined for arguments of type '{clase_de(x)}'.")
    if len(args) == 1 and type(args[0]) is float:
        k = int(args[0]) - 1
        if k == args[0] - 1 and 0 <= k < x.size:
            return (x[k % x.shape[0], k // x.shape[0]],)
    return tuple(_leer(x, args).ravel(order="F"))


def llave(x, args):
    """Contenido de `x{args}` cuando se necesita un único valor."""
    r = llaves(x, args)
    if not r:
        raise ErrorMatlab("indice_fuera", "Index exceeds the number of array elements.")
    return r[0]


def _nombre_de_campo(nombre):
    """Valida el nombre de un campo dinámico."""
    if type(nombre) is not str:
        raise ErrorMatlab("tipo", "Dynamic structure field names must be strings.")
    return nombre


def campos(x, nombre):
    """Lista separada por comas `x.nombre`: tupla con el campo de cada elemento."""
    nombre = _nombre_de_campo(nombre)
    if isinstance(x, dict):
        elementos = (x,)
    elif isinstance(x, Estructuras):
        elementos = x.ravel(order="F")
    elif isinstance(x, Excepcion) and nombre in ("message", "identifier", "stack"):
        return (getattr(x, nombre),)
    elif isinstance(x, Sistema):
        return (x.campo(nombre),)
    else:
        raise ErrorMatlab("tipo", f"Dot indexing is not supported for variables of type '{clase_de(x)}'.")
    try:
        return tuple(e[nombre] for e in elementos)
    except KeyError:
        raise ErrorMatlab("campo_inexistente", f"Reference to non-existent field '{nombre}'.") from None


def campo(x, nombre):
    """Valor de `x.nombre` cuando se necesita un único valor."""
    r = campos(x, nombre)
    if not r:
        raise ErrorMatlab("indice_fuera", "Index exceeds the number of array elements.")
    return r[0]


LECTORES = {PAREN: indexar, LLAVE: llave, CAMPO: campo}


def _extension(x, k, n):
    """Valor de `end` en la posición `k` (0-based) de `n` índices sobre `x`."""
    filas, columnas = forma(x)
    if n == 1:
        return float(filas * columnas)
    return float((filas, columnas)[k]) if k < 2 else 1.0


def abre(x):
    """Apila el objeto cuyo índice se va a evaluar (para `end`) y lo devuelve."""
    ctx.pila_fin.append(desde_python(x) if es_dato(x) else TRANSPARENTE)
    return x


def cierra(args):
    """Desapila el objeto de `abre` y devuelve los argumentos ya evaluados."""
    ctx.pila_fin.pop()
    return args


def fin(posiciones):
    """Valor de `end`.

    Args:
        posiciones: pares (posición, total) de los niveles de índice que envuelven a `end`, del más
            interno al más externo. Los niveles que son llamadas a función se saltan.
    """
    pila = ctx.pila_fin
    for j, (k, n) in enumerate(posiciones):
        if j < len(pila) and pila[-1 - j] is not TRANSPARENTE:
            return _extension(pila[-1 - j], k, n)
    raise ErrorMatlab("sintaxis", "'end' is not inside an index expression.")


def prefijo(nombre, niveles):
    """Valor actual de una variable tras aplicar `niveles`, o `[]` si no existe (para `end` en asignaciones)."""
    x = ctx.pila_espacios[-1].get(nombre)
    try:
        for tipo, args in niveles:
            x = LECTORES[tipo](x, args)
    except (ErrorMatlab, TypeError):
        return _vacio_numerico()
    return _vacio_numerico() if x is None else x


# ---------------------------------------------------------------------------------------------------------------------
# Asignación por ruta
# ---------------------------------------------------------------------------------------------------------------------


def asignar(nombre, ruta, valor):
    """Escribe `valor` en `nombre` + `ruta` creando lo que falte.

    Args:
        nombre: variable del espacio activo.
        ruta: tupla de pares (tipo de acceso, argumentos o nombre de campo).
        valor: valor ya canónico; se cede si pasa a ser parte de un contenedor.

    Raises:
        ErrorMatlab: si la ruta no es aplicable al valor actual.
    """
    # Ceder el valor antes de decidir si `actual` se modifica en sitio: si el valor es la propia variable
    # (`s.f = s`, `c{2} = c`), `actual` deja de ser propio, se copia y no se forma un ciclo.
    ceder(valor)
    espacio = ctx.pila_espacios[-1]
    actual = espacio.get(nombre)
    if actual is not None and not es_propio(actual):
        actual = desde_python(actual)
    espacio[nombre] = normalizar(_escribir(actual, ruta, 0, valor))


def _escribir(actual, ruta, i, valor):
    """Devuelve `actual` con `valor` escrito en `ruta[i:]`, en sitio si `actual` es propio."""
    tipo, args = ruta[i]
    return _ESCRITORES[tipo](actual, args, ruta, i, valor)


def _propio(x):
    """Devuelve `x` si se puede modificar en sitio, o una copia propia."""
    return x if es_propio(x) else hacer_propio(copiar(x))


def _escribir_campo(actual, nombre, ruta, i, valor):
    """Asignación `actual.nombre ...`."""
    nombre = _nombre_de_campo(nombre)
    if actual is None or _es_vacio00(actual):
        s = hacer_propio(Estructura())
    elif isinstance(actual, dict):
        s = _propio(actual)
    else:
        raise ErrorMatlab("tipo", "Scalar structure required for this assignment.")
    if i == len(ruta) - 1:
        s[nombre] = ceder(valor)
    else:
        s[nombre] = _escribir(s.get(nombre), ruta, i + 1, valor)
    return s


def _nueva_celda():
    """Celda vacía de 0×0."""
    return np.empty((0, 0), dtype=object)


def _escribir_llave(actual, args, ruta, i, valor):
    """Asignación `actual{args} ...`."""
    if actual is None or _es_vacio00(actual):
        actual = _nueva_celda()
    elif not (isinstance(actual, np.ndarray) and actual.dtype == object and not isinstance(actual, Estructuras)):
        raise ErrorMatlab("tipo", "Cell contents assignment to a non-cell array object.")
    c, sel = _seleccion(actual, args, None)
    if sel[0].size != 1:
        raise ErrorMatlab("dimensiones", "Cell contents assignment requires a single element.")
    c = _propio(c)
    pos = (int(sel[0].flat[0]), int(sel[1].flat[0]))
    c[pos] = ceder(valor) if i == len(ruta) - 1 else _escribir(c[pos], ruta, i + 1, valor)
    return c


def _campos_de(arr):
    """Nombres de campo de una matriz de estructuras."""
    return list(arr.flat[0]) if arr.size else []


def _elemento_nuevo(campos_):
    """Estructura vacía con los campos dados."""
    return Estructura({c: _vacio_numerico() for c in campos_})


def _escribir_paren(actual, args, ruta, i, valor):
    """Asignación `actual(args) ...`."""
    if i < len(ruta) - 1:
        return _escribir_elemento_de_estructuras(actual, args, ruta, i, valor)
    if valor is BORRAR:
        if actual is None:
            raise ErrorMatlab("no_definido", "Deletion of elements from an undefined variable.")
        return _borrar(actual, args)
    return _asignar_matriz(actual, args, valor)


def _escribir_elemento_de_estructuras(actual, args, ruta, i, valor):
    """Asignación `s(args).campo ...` sobre una matriz de estructuras (se crea si falta)."""
    if ruta[i + 1][0] != CAMPO:
        raise ErrorMatlab("tipo", "Only a field access can follow a parenthesized index in an assignment.")
    if actual is None or _es_vacio00(actual):
        actual = np.empty((0, 0), dtype=object).view(Estructuras)
    elif isinstance(actual, dict):
        actual = _como_array(actual)
    elif not isinstance(actual, Estructuras):
        raise ErrorMatlab("tipo", "In an assignment A(I).X = B, A must be a struct array.")
    campos_ = _campos_de(actual)
    arr, sel = _seleccion(actual, args, lambda: _elemento_nuevo(campos_))
    if sel[0].size != 1:
        raise ErrorMatlab("dimensiones", "A field assignment requires a single structure element.")
    arr = _propio(arr)
    pos = (int(sel[0].flat[0]), int(sel[1].flat[0]))
    nuevo = _escribir(arr[pos], ruta, i + 1, valor)
    arr[pos] = nuevo
    for c in nuevo:
        if c not in campos_:
            _anadir_campo(arr, c)
    return arr


def _anadir_campo(arr, nombre):
    """Añade `nombre` (vacío) a los elementos de `arr` que no lo tienen."""
    for pos in np.ndindex(arr.shape):
        if nombre not in arr[pos]:
            e = copiar(arr[pos])
            e[nombre] = _vacio_numerico()
            arr[pos] = e


def _seleccion(a, args, relleno):
    """Prepara la escritura en `a(args)`.

    Args:
        a: array de destino.
        args: índices.
        relleno: función sin argumentos que crea el elemento de relleno al crecer; None para el valor
            de relleno por defecto del tipo (0, `false` o `[]`).

    Returns:
        Par (array con el tamaño necesario, tupla de índices NumPy para escribir).
    """
    if len(args) == 1:
        return _seleccion_lineal(a, args[0], relleno)
    _extras_validos(args[2:])
    return _seleccion_doble(a, args[0], args[1], relleno)


def _seleccion_lineal(a, idx, relleno):
    """Selección con un único índice; crece como fila, columna o desde vacío."""
    ind = np.arange(a.size) if _es_colon(idx) else _indices(idx, None)[0]
    n = int(ind.max()) + 1 if ind.size else 0
    if n > a.size:
        if a.size == 0 or a.shape[0] == 1:
            a = _crecer(a, (1, n), relleno)
        elif a.shape[1] == 1:
            a = _crecer(a, (n, 1), relleno)
        else:
            raise ErrorMatlab("dimensiones", "Attempt to grow array along ambiguous dimension.")
    filas = max(a.shape[0], 1)
    return a, (ind % filas, ind // filas)


def _seleccion_doble(a, idx_f, idx_c, relleno):
    """Selección con dos índices; crece en filas y columnas."""
    ri = np.arange(a.shape[0]) if _es_colon(idx_f) else _indices(idx_f, None, 1)[0]
    ci = np.arange(a.shape[1]) if _es_colon(idx_c) else _indices(idx_c, None, 2)[0]
    filas = max(a.shape[0], int(ri.max()) + 1 if ri.size else 0)
    columnas = max(a.shape[1], int(ci.max()) + 1 if ci.size else 0)
    if (filas, columnas) != a.shape:
        a = _crecer(a, (filas, columnas), relleno)
    return a, np.ix_(ri, ci)


def _crecer(a, forma, relleno):
    """Devuelve un array propio de `forma` con el contenido de `a`; las filas con `end+1` reservan capacidad."""
    if (a.shape[0] == 1 or a.size == 0) and forma[0] == 1 and forma[1] == a.size + 1 and a.dtype.kind != "O":
        base = a.base
        if es_propio(a) and base is not None and base.ndim == 2 and base.shape[1] > a.size \
                and base.dtype == a.dtype and a.ctypes.data == base.ctypes.data:
            vista = base[:, :forma[1]]
            vista[0, a.size] = _relleno_de(a.dtype)
            return hacer_propio(vista)
        capacidad = int(forma[1] * 1.5) + 1
        nuevo = np.full((1, capacidad), _relleno_de(a.dtype), dtype=a.dtype)
        nuevo[0, :a.size] = a.ravel(order="F")
        return hacer_propio(nuevo[:, :forma[1]])
    nuevo = np.empty(forma, dtype=a.dtype) if a.dtype == object else np.full(forma, _relleno_de(a.dtype), dtype=a.dtype)
    if a.dtype == object:
        for pos in np.ndindex(forma):
            nuevo[pos] = relleno() if relleno else _vacio_numerico()
        if isinstance(a, Estructuras):
            nuevo = nuevo.view(Estructuras)
    nuevo[:a.shape[0], :a.shape[1]] = a
    ceder_hijos(nuevo)
    return hacer_propio(nuevo)


def _relleno_de(dtype):
    """Valor con el que se rellenan las posiciones nuevas de un array numérico."""
    return False if dtype == np.bool_ else 0


def _tipo_de_valor(v):
    """Clasifica un valor a asignar: `num`, `celda` o `estructura`."""
    if isinstance(v, (dict, Estructuras)):
        return "estructura"
    if isinstance(v, np.ndarray) and v.dtype == object:
        return "celda"
    return "num"


def _base_de_asignacion(actual, tipo_valor):
    """Array de destino de `A(...) = valor` a partir del valor actual (que puede no existir)."""
    if actual is None or (_es_vacio00(actual) and tipo_valor != "num"):
        if tipo_valor == "num":
            return _vacio_numerico()
        vacio = np.empty((0, 0), dtype=object)
        return vacio.view(Estructuras) if tipo_valor == "estructura" else vacio
    return _como_array(como_matriz(actual) if type(actual) is str else actual)


def _promover(a, rhs):
    """Promueve el tipo de `a` si `rhs` no cabe en él (lógico a double, double a complejo)."""
    if a.dtype.kind == "O" or rhs.dtype.kind == "O":
        return a
    if a.dtype.kind == "b" and rhs.dtype.kind != "b":
        return hacer_propio(a.astype(np.complex128 if rhs.dtype.kind == "c" else np.float64))
    if a.dtype.kind == "f" and rhs.dtype.kind == "c":
        return hacer_propio(a.astype(np.complex128))
    return a


def _como_rhs(valor):
    """Valor a asignar como ndarray 2-D."""
    if isinstance(valor, dict):
        return _como_array(valor)
    return _como_array(como_matriz(valor) if type(valor) is str else valor)


def _asignar_matriz(actual, args, valor):
    """Asignación `actual(args) = valor` sobre un array numérico, una celda o una matriz de estructuras."""
    tipo_valor = _tipo_de_valor(valor)
    a = _base_de_asignacion(actual, tipo_valor)
    if tipo_valor != _tipo_de_valor(a) and a.size:
        raise ErrorMatlab("tipo", f"Conversion to {clase_de(a)} from {clase_de(valor)} is not possible.")
    rhs = _como_rhs(valor)
    if a.size == 0 and a.dtype.kind != "O" and rhs.dtype.kind == "O":
        a = _base_de_asignacion(None, tipo_valor)
    a = _promover(a, rhs)
    relleno = (lambda: _elemento_nuevo(_campos_de(rhs))) if tipo_valor == "estructura" else None
    a, sel = _seleccion(a, _colones_vacios(a, args, rhs), relleno)
    a = _propio(a)
    a[sel] = _ajustar_rhs(rhs, sel)
    if rhs.dtype.kind == "O":
        ceder_hijos(rhs)
    return _a_texto(a, actual)


def _colones_vacios(a, args, rhs):
    """Sustituye un `:` sobre una dimensión de tamaño 0 por los índices que pide el lado derecho (`F(end+1, :) = v`)."""
    if len(args) != 2 or rhs.size == 1:
        return args
    nuevos = list(args)
    for eje in (0, 1):
        otro = args[1 - eje]
        if _es_colon(args[eje]) and a.shape[eje] == 0 and not _es_colon(otro):
            n = rhs.size if np.size(otro) == 1 else rhs.shape[eje]
            nuevos[eje] = np.arange(1.0, n + 1).reshape(1, -1)
    return tuple(nuevos)


def _a_texto(a, actual):
    """Devuelve el resultado como cadena si el destino original era una cadena."""
    if type(actual) is str:
        return "".join(chr(int(v)) for v in a.real.ravel(order="F"))
    return a


def _ajustar_rhs(rhs, sel):
    """Da al lado derecho la forma de la selección (escalar, mismo tamaño o vector con los mismos elementos)."""
    destino = (1, sel[0].size) if _es_lineal(sel) else tuple(len(s) for s in _ejes(sel))
    if rhs.size == 1:
        return rhs[0, 0] if rhs.dtype.kind != "O" else rhs
    n = int(np.prod(destino))
    if rhs.size != n:
        raise ErrorMatlab("dimensiones", "Unable to perform assignment because the size of the left side is "
                          f"{destino[0]}-by-{destino[1]} and the size of the right side is "
                          f"{rhs.shape[0]}-by-{rhs.shape[1]}.")
    if _es_lineal(sel):
        return rhs.ravel(order="F")
    if rhs.shape != destino:
        if min(rhs.shape) != 1 or min(destino) != 1:
            raise ErrorMatlab("dimensiones", "Unable to perform assignment because the size of the left side is "
                              f"{destino[0]}-by-{destino[1]} and the size of the right side is "
                              f"{rhs.shape[0]}-by-{rhs.shape[1]}.")
        return rhs.reshape(destino, order="F")
    return rhs


def _es_lineal(sel):
    """Indica si la selección procede de un único índice (pares de posiciones coordenada a coordenada)."""
    return not (isinstance(sel, tuple) and len(sel) == 2 and sel[0].ndim == 2 and sel[1].ndim == 2)


def _ejes(sel):
    """Posiciones por eje de una selección con dos índices."""
    return sel[0].ravel(), sel[1].ravel()


def _borrar(actual, args):
    """Borrado `actual(args) = []`."""
    a = _como_array(como_matriz(actual) if type(actual) is str else actual)
    if len(args) == 1:
        nuevo = _borrar_lineal(a, args[0])
    else:
        _extras_validos(args[2:])
        nuevo = _borrar_doble(a, args[0], args[1])
    if nuevo is a:
        return actual
    if isinstance(a, Estructuras) and not isinstance(nuevo, Estructuras):
        nuevo = nuevo.view(Estructuras)
    ceder_hijos(nuevo)
    return _a_texto(hacer_propio(nuevo), actual)


def _borrar_lineal(a, idx):
    """Borra elementos por índice lineal; el resultado es un vector."""
    if _es_colon(idx):
        return np.zeros((0, 0)) if a.dtype.kind != "O" else np.empty((0, 0), dtype=object)
    ind = np.unique(_indices(idx, a.size)[0])
    if ind.size == 0:
        return a
    if a.shape[1] == 1 and a.shape[0] > 1:
        return np.delete(a, ind, axis=0)
    return np.delete(a.reshape(1, -1, order="F"), ind, axis=1)


def _borrar_doble(a, idx_f, idx_c):
    """Borra filas o columnas completas."""
    ri, ci = _dimension(idx_f, a.shape[0], 1), _dimension(idx_c, a.shape[1], 2)
    todas_f, todas_c = np.unique(ri).size == a.shape[0], np.unique(ci).size == a.shape[1]
    if todas_c and not _es_colon(idx_c) or _es_colon(idx_c):
        return np.delete(a, np.unique(ri), axis=0) if ri.size else a
    if todas_f:
        return np.delete(a, np.unique(ci), axis=1) if ci.size else a
    raise ErrorMatlab("dimensiones", "A null assignment can have only one non-colon index.")


_ESCRITORES = {PAREN: _escribir_paren, LLAVE: _escribir_llave, CAMPO: _escribir_campo}
