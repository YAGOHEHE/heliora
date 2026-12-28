"""Funciones de celdas, estructuras y aplicación de funciones a colecciones."""
from __future__ import annotations

import numpy as np

from heliora.matlab import funciones
from heliora.matlab.biblioteca.base import a_texto, celda_de, matlab, texto_de_celda
from heliora.matlab.contexto import ceder, ceder_hijos
from heliora.matlab.valores import (
    ErrorMatlab,
    Estructura,
    Estructuras,
    Manejador,
    normalizar,
)


def _es_celda(x):
    """Indica si `x` es una celda."""
    return isinstance(x, np.ndarray) and x.dtype == object and not isinstance(x, Estructuras)


@matlab("num2cell")
def num2cell(x):
    """Celda con un elemento de `x` en cada hueco (el de una celda, envuelto en su propia celda 1×1)."""
    if type(x) is str:
        return celda_de(list(x), (1, len(x))) if x else np.empty((0, 0), dtype=object)
    a = x if isinstance(x, np.ndarray) else np.array([[x]])
    c = np.empty(a.shape, dtype=object)
    for k in range(a.size):
        if _es_celda(a):
            c.flat[k] = celda_de([a.flat[k]], (1, 1))
        else:
            c.flat[k] = ceder(a.flat[k] if a.dtype == object else normalizar(a.flat[k]))
    return c


@matlab("fieldnames")
def fieldnames(s):
    """Celda columna con los nombres de los campos."""
    if isinstance(s, Estructuras):
        s = s.flat[0] if s.size else {}
    if not isinstance(s, dict):
        raise ErrorMatlab("tipo", "fieldnames: Invalid input argument.")
    return celda_de(list(s), (len(s), 1))


@matlab("isfield")
def isfield(s, nombre):
    """Indica si el nombre (o cada nombre de una celda) es un campo de la estructura."""
    campos = s.flat[0] if isinstance(s, Estructuras) and s.size else s
    if not isinstance(campos, dict):
        return False if not _es_celda(nombre) else normalizar(np.zeros(nombre.shape, dtype=bool))
    if _es_celda(nombre):
        return normalizar(np.array([type(n) is str and n in campos for n in nombre.ravel(order="F")]).reshape(
            nombre.shape, order="F"))
    return type(nombre) is str and nombre in campos


@matlab("rmfield")
def rmfield(s, nombre):
    """Copia de la estructura sin los campos indicados."""
    if not isinstance(s, (dict, Estructuras)):
        raise ErrorMatlab("tipo", "rmfield: S must be a struct.")
    nombres = texto_de_celda(nombre)
    elementos = list(s.flat) if isinstance(s, Estructuras) else [s]
    for n in nombres:
        if n not in elementos[0]:
            raise ErrorMatlab("tipo", f"rmfield: structure does not contain the field '{n}'.")
    nuevos = [Estructura({k: ceder(v) for k, v in e.items() if k not in nombres}) for e in elementos]
    if isinstance(s, dict):
        return nuevos[0]
    r = np.empty(s.shape, dtype=object).view(Estructuras)
    for k, e in enumerate(nuevos):
        r.flat[k] = e
    return r


def _funcion(f):
    """Resuelve el argumento función de `cellfun` y `arrayfun`: manejador o nombre."""
    if type(f) is str:
        return funciones.resolver(f)
    return f


def evaluador(f):
    """Función de Python que invoca un argumento función con valores MATLAB.

    Args:
        f: manejador o nombre de función.

    Returns:
        Función `g(*args, nargout=1)` que devuelve la tupla con las `nargout` salidas pedidas.

    Raises:
        ErrorMatlab: `tipo` si `f` no es una función; `demasiadas_salidas`, al evaluar, si da menos salidas.
    """
    f = _funcion(f)
    if not isinstance(f, funciones.Invocable) and not callable(f):
        raise ErrorMatlab("tipo", "The function argument must be a function handle.")

    def evaluar(*args, nargout=1):
        """Invoca la función."""
        r = funciones.llamar(f, list(args), nargout)
        if len(r) < nargout:
            raise ErrorMatlab("demasiadas_salidas", "Function returned fewer outputs than requested.")
        return r

    return evaluar


def fijar_opciones(funcion, args, nombres):
    """Estructura de opciones a partir de estructuras previas y pares nombre-valor.

    Args:
        funcion: nombre de la función, para los errores.
        args: estructuras y, después, pares.
        nombres: nombre oficial de cada opción por su nombre en minúsculas.

    Raises:
        ErrorMatlab: `faltan_argumentos` si un nombre no tiene valor y `no_admitido` si la opción no existe aquí.
    """
    args, r = list(args), Estructura()
    while args and isinstance(args[0], dict):
        r.update({k: ceder(v) for k, v in args.pop(0).items()})
    if len(args) % 2:
        raise ErrorMatlab("faltan_argumentos", f"{funcion}: arguments must occur in name-value pairs.")
    for nombre, valor in zip(args[::2], args[1::2]):
        oficial = nombres.get(a_texto(nombre).lower())
        if oficial is None:
            raise ErrorMatlab("no_admitido", f"{funcion}: option '{nombre}' is not supported.")
        r[oficial] = ceder(valor)
    return r


def _separar_opciones(args):
    """Separa los pares `'UniformOutput'`, `'ErrorHandler'` del final de los argumentos de colección."""
    opciones = {}
    args = list(args)
    while len(args) >= 2 and type(args[-2]) is str and args[-2] in ("UniformOutput", "ErrorHandler"):
        valor, nombre = args.pop(), args.pop()
        opciones[nombre] = valor
    return args, opciones


def _aplicar(f, colecciones, elemento, nargout, opciones):
    """Núcleo de `cellfun` y `arrayfun`: aplica `f` a cada posición y reúne las salidas.

    Sin salidas pedidas admite funciones que no devuelven nada; en ese caso devuelve None.
    """
    f = _funcion(f)
    gestor = _funcion(opciones["ErrorHandler"]) if "ErrorHandler" in opciones else None
    tam = colecciones[0].shape
    if any(c.shape != tam for c in colecciones):
        raise ErrorMatlab("dimensiones", "All the input arguments must have the same size and shape.")
    uniforme = opciones.get("UniformOutput", True)
    uniforme = bool(uniforme) if not isinstance(uniforme, np.ndarray) else bool(uniforme.all())
    salidas = max(nargout, 1)
    resultados = [[] for _ in range(salidas)]
    for k in range(colecciones[0].size):
        args = [elemento(c, k) for c in colecciones]
        r = funciones.llamar(f, args, nargout) if gestor is None else _con_gestor(f, gestor, args, nargout, k)
        if not nargout and not r:
            continue
        if len(r) < salidas:
            raise ErrorMatlab("demasiadas_salidas", "Function returned fewer outputs than requested.")
        for i in range(salidas):
            resultados[i].append(r[i])
    if len(resultados[0]) < colecciones[0].size:
        if resultados[0]:
            raise ErrorMatlab("demasiadas_salidas", "The function returned a value for some elements only.")
        return None
    finales = [_reunir(valores, tam, uniforme) for valores in resultados]
    return tuple(finales) if salidas > 1 else finales[0]


def _con_gestor(f, gestor, args, nargout, k):
    """Llama a `f` y, si falla en la posición `k`, a la función de `ErrorHandler` con la descripción del error."""
    funciones.marcar()
    try:
        return funciones.llamar(f, args, nargout)
    except Exception:  # noqa: BLE001 - `capturar` lo convierte en ErrorMatlab, como en un `catch`
        e = funciones.capturar()
        return funciones.llamar(gestor, [Estructura(message=e.message, identifier=e.identifier, index=k + 1.0), *args], nargout)
    finally:
        funciones.desmarcar()


def _reunir(valores, tam, uniforme):
    """Reúne los resultados en una celda o, si son escalares compatibles, en una matriz."""
    if not uniforme:
        c = np.empty(len(valores), dtype=object)
        for k, v in enumerate(valores):
            c[k] = ceder(v)
        return c.reshape(tam, order="F")
    if any(not isinstance(v, (float, bool, complex)) for v in valores):
        raise ErrorMatlab("tipo", "Function must return scalar values when UniformOutput is true.")
    if not valores:
        return np.zeros(tam)
    todos_logicos = all(isinstance(v, bool) for v in valores)
    r = np.array(valores, dtype=bool if todos_logicos else None).reshape(tam, order="F")
    return normalizar(r.astype(np.float64) if r.dtype.kind in "iu" else r)


@matlab("cellfun", nargout=True)
def cellfun(f, *args, nargout=1):
    """Aplica una función a cada elemento de una o varias celdas."""
    colecciones, opciones = _separar_opciones(args)
    for c in colecciones:
        if not _es_celda(c):
            raise ErrorMatlab("tipo", "cellfun: C must be a cell array.")
    return _aplicar(f, colecciones, lambda c, k: c.ravel(order="F")[k], nargout, opciones)


@matlab("arrayfun", nargout=True)
def arrayfun(f, *args, nargout=1):
    """Aplica una función a cada elemento de una o varias matrices."""
    colecciones, opciones = _separar_opciones(args)
    colecciones = [c if isinstance(c, np.ndarray) else np.array([[c]]) for c in colecciones]

    def elemento(c, k):
        """Elemento `k` (orden por columnas) como valor MATLAB."""
        v = c.ravel(order="F")[k]
        return ceder(v) if c.dtype == object else normalizar(v)

    resultado = _aplicar(f, colecciones, elemento, nargout, opciones)
    return resultado


@matlab("cell2struct")
def cell2struct(c, campos, dim=1.0):
    """Estructura con los valores de la celda columna `c` y los nombres de `campos`."""
    if not _es_celda(c):
        raise ErrorMatlab("tipo", "cell2struct: C must be a cell array.")
    nombres = texto_de_celda(campos)
    if c.size != len(nombres):
        raise ErrorMatlab("dimensiones", "Number of fields does not match the cell.")
    return Estructura({n: ceder(v) for n, v in zip(nombres, c.ravel(order="F"), strict=True)})


@matlab("struct2cell")
def struct2cell(s):
    """Celda columna con los valores de los campos."""
    if not isinstance(s, dict):
        raise ErrorMatlab("tipo", "struct2cell: S must be a struct.")
    return celda_de(list(s.values()), (len(s), 1))


@matlab("iscellstr")
def iscellstr(c):
    """Indica si es una celda de cadenas."""
    return _es_celda(c) and all(type(v) is str for v in c.flat)


@matlab("cellstr")
def cellstr(x):
    """Celda con una cadena."""
    return x if _es_celda(x) else celda_de([a_texto(x)], (1, 1))


@matlab("func2str")
def func2str(f):
    """Texto de un manejador."""
    if not isinstance(f, Manejador):
        raise ErrorMatlab("tipo", "func2str: FCN_HANDLE argument must be a valid function handle.")
    return f.texto


__all__ = ["ceder_hijos"]
