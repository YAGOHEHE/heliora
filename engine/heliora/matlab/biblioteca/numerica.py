"""Funciones numéricas: elementales, reducciones, redondeo y álgebra lineal."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab import operadores
from heliora.matlab.biblioteca.base import entero, matlab, numerico
from heliora.matlab.valores import ErrorMatlab, normalizar


def _elemental(nombre, funcion, dominio_real=None):
    """Registra una función elemento a elemento; `dominio_real` evalúa en complejo si el resultado real no existe."""

    def aplicar(x):
        """Aplica la función a cada elemento y devuelve un resultado nuevo."""
        a = numerico(x)
        with np.errstate(all="ignore"):
            if dominio_real is not None and not np.iscomplexobj(a) and not dominio_real(a):
                return normalizar(np.asarray(funcion(a.astype(np.complex128))))
            return normalizar(np.array(funcion(a)))

    aplicar.__doc__ = f"Función elemental `{nombre}`."
    matlab(nombre)(aplicar)


_ELEMENTALES = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan, "atan": np.arctan, "sinh": np.sinh, "cosh": np.cosh,
    "tanh": np.tanh, "exp": np.exp, "abs": np.abs, "floor": np.floor, "ceil": np.ceil, "fix": np.trunc,
    "conj": np.conj, "real": np.real, "imag": np.imag, "angle": np.angle, "sign": np.sign,
    "isnan": np.isnan, "isinf": np.isinf, "isfinite": np.isfinite,
}
for _nombre, _funcion in _ELEMENTALES.items():
    _elemental(_nombre, _funcion)
_elemental("sqrt", np.sqrt, lambda a: not (a < 0).any())
_elemental("log", np.log, lambda a: not (a < 0).any())
_elemental("log2", np.log2, lambda a: not (a < 0).any())
_elemental("log10", np.log10, lambda a: not (a < 0).any())


def _rama_superior(funcion):
    """Conjuga el resultado de `funcion` en los reales mayores que 1.

    numpy toma esos puntos como límite desde el semiplano superior; MATLAB, desde el inferior (`acos(2)` es
    `0 + 1.3170i`). En los menores que -1 ambos coinciden.
    """

    def evaluar(z):
        """Evalúa `funcion` con la rama de MATLAB."""
        r = funcion(z)
        return np.where((np.imag(z) == 0) & (np.real(z) > 1), np.conj(r), r)

    return evaluar


_elemental("asin", _rama_superior(np.arcsin), lambda a: not (np.abs(a) > 1).any())
_elemental("acos", _rama_superior(np.arccos), lambda a: not (np.abs(a) > 1).any())


@matlab("round")
def round_(x):
    """Redondea al entero más próximo, con los empates alejándose de cero."""
    a = numerico(x)
    if np.iscomplexobj(a):
        return normalizar(np.round(a.real) + 1j * np.round(a.imag))
    return normalizar(np.sign(a) * np.floor(np.abs(a) + 0.5))


@matlab("mod")
def mod(a, b):
    """Resto con el signo del divisor."""
    x, y = numerico(a), numerico(b)
    with np.errstate(all="ignore"):
        r = np.where(y == 0, x, x - np.floor(x / np.where(y == 0, 1, y)) * y)
    return normalizar(np.where(np.isfinite(y) | ~np.isfinite(x), r, x) if r.shape else r)


@matlab("rem")
def rem(a, b):
    """Resto con el signo del dividendo."""
    x, y = numerico(a), numerico(b)
    with np.errstate(all="ignore"):
        r = np.where(y == 0, x, x - np.trunc(x / np.where(y == 0, 1, y)) * y)
    return normalizar(r)


@matlab("atan2")
def atan2(y, x):
    """Arcotangente de `y/x` en el cuadrante correcto."""
    return normalizar(np.arctan2(numerico(y), numerico(x)))


@matlab("hypot")
def hypot(a, b):
    """Raíz de la suma de cuadrados."""
    return normalizar(np.hypot(numerico(a), numerico(b)))


@matlab("nthroot")
def nthroot(x, n):
    """Raíz n-ésima real."""
    a, k = numerico(x), entero(n, "n")
    if k % 2 == 0 and (a < 0).any():
        raise ErrorMatlab("dominio", "nthroot: N must be an odd integer if X contains negative values.")
    return normalizar(np.sign(a) * np.abs(a) ** (1.0 / k))


@matlab("factorial")
def factorial(x):
    """Factorial elemento a elemento."""
    a = numerico(x)
    if (a < 0).any() or (a != np.floor(a)).any():
        raise ErrorMatlab("dominio", "factorial: all N must be real non-negative integers.")
    return normalizar(np.vectorize(lambda v: float(math.gamma(v + 1)), otypes=[float])(a))


@matlab("xor")
def xor(a, b):
    """O exclusivo lógico."""
    return normalizar(np.logical_xor(numerico(a) != 0, numerico(b) != 0))


matlab("plus")(operadores.suma)
matlab("minus")(operadores.resta)
matlab("times")(operadores.por)
matlab("rdivide")(operadores.rdiv)
matlab("power")(operadores.pot)
matlab("mtimes")(operadores.mtimes)


def _eje(a, dim):
    """Dimensión sobre la que reduce una función: la indicada o la primera no singleton."""
    if dim is not None:
        return entero(dim, "dim") - 1
    return 0 if a.shape[0] != 1 else 1


def _reducir(nombre, funcion, vacio):
    """Registra una reducción por columnas (o por la dimensión indicada) con un valor para el caso vacío 0×0."""

    def reducir(x, dim=None):
        """Reduce a lo largo de una dimensión."""
        a = numerico(x)
        if a.shape == (0, 0) and dim is None:
            return vacio
        eje = _eje(a, dim)
        if eje > 1:
            return normalizar(a.copy())
        return normalizar(np.asarray(funcion(a, axis=eje, keepdims=True)))

    reducir.__doc__ = f"Reducción `{nombre}`."
    matlab(nombre)(reducir)


_reducir("sum", np.sum, 0.0)
_reducir("prod", np.prod, 1.0)
_reducir("mean", np.mean, math.nan)
_reducir("median", np.median, math.nan)


@matlab("any")
def any_(x, dim=None):
    """Indica si algún elemento es distinto de cero (por columnas)."""
    a = numerico(x)
    if a.shape == (0, 0):
        return False
    eje = _eje(a, dim)
    if eje > 1:
        return normalizar(a != 0)
    return normalizar(np.any(a != 0, axis=eje, keepdims=True))


@matlab("all")
def all_(x, dim=None):
    """Indica si todos los elementos son distintos de cero (por columnas)."""
    a = numerico(x)
    if a.shape == (0, 0):
        return True
    eje = _eje(a, dim)
    if eje > 1:
        return normalizar(a != 0)
    return normalizar(np.all(a != 0, axis=eje, keepdims=True))


def _acumular(nombre, funcion):
    """Registra una función acumulada."""

    def acumular(x, dim=None):
        """Acumulado a lo largo de una dimensión."""
        a = numerico(x)
        return normalizar(funcion(a, axis=_eje(a, dim)).copy())

    acumular.__doc__ = f"Acumulado `{nombre}`."
    matlab(nombre)(acumular)


_acumular("cumsum", np.cumsum)
_acumular("cumprod", np.cumprod)


@matlab("std")
def std(x):
    """Desviación típica muestral por columnas."""
    a = numerico(x)
    if a.size == 1:
        return 0.0
    return normalizar(np.std(a, axis=_eje(a, None), ddof=1, keepdims=True))


@matlab("var")
def var(x):
    """Varianza muestral por columnas."""
    a = numerico(x)
    if a.size == 1:
        return 0.0
    return normalizar(np.var(a, axis=_eje(a, None), ddof=1, keepdims=True))


@matlab("diff")
def diff(x):
    """Diferencias entre elementos consecutivos."""
    a = numerico(x)
    return normalizar(np.diff(a, axis=_eje(a, None)))


def _extremo(buscar, argextremo, comparar):
    """Crea `max` o `min`: ignora NaN y devuelve el índice como segunda salida."""

    def extremo(x, y=None, dim=None, nargout=1):
        """Máximo o mínimo; con dos argumentos, elemento a elemento."""
        a = numerico(x)
        if y is not None and not (isinstance(y, np.ndarray) and y.shape == (0, 0)):
            if nargout > 1:
                raise ErrorMatlab("demasiadas_salidas", "Two-argument form does not return indices.")
            b = numerico(y)
            with np.errstate(all="ignore"):
                r = np.where(np.isnan(a), b, np.where(np.isnan(b), a, comparar(a, b)))
            return normalizar(r)
        if a.shape == (0, 0) and dim is None:
            return (np.zeros((0, 0)), np.zeros((0, 0))) if nargout > 1 else np.zeros((0, 0))
        eje = _eje(a, dim)
        if eje > 1:
            return (normalizar(a.copy()), 1.0) if nargout > 1 else normalizar(a.copy())
        if np.iscomplexobj(a):
            clave = np.abs(a)
        else:
            clave = a
        sin_nan = np.where(np.isnan(clave), -np.inf if argextremo is np.argmax else np.inf, clave)
        pos = argextremo(sin_nan, axis=eje)
        todos_nan = np.all(np.isnan(clave), axis=eje)
        valor = np.take_along_axis(a, np.expand_dims(pos, eje), axis=eje)
        valor = np.where(np.expand_dims(todos_nan, eje), np.nan, valor)
        if nargout > 1:
            return normalizar(valor), normalizar(np.expand_dims(pos + 1.0, eje))
        return normalizar(valor)

    extremo.__doc__ = f"Extremo `{buscar}` ignorando NaN."
    return extremo


matlab("max", nargout=True)(_extremo("max", np.argmax, np.maximum))
matlab("min", nargout=True)(_extremo("min", np.argmin, np.minimum))


@matlab("find", nargout=True)
def find(x, n=None, nargout=1):
    """Posiciones de los elementos distintos de cero (índice lineal, o fila y columna con dos salidas)."""
    a = numerico(x)
    idx = np.flatnonzero(a.ravel(order="F") != 0)
    if n is not None:
        idx = idx[: entero(n, "n")]
    if nargout >= 2:
        f, c = np.unravel_index(idx, a.shape, order="F")
        forma = (1, -1) if a.shape[0] == 1 and a.shape[1] != 1 else (-1, 1)
        return normalizar(f.reshape(forma) + 1.0), normalizar(c.reshape(forma) + 1.0)
    if a.shape[0] == 1 and a.shape[1] != 1:
        return normalizar(idx.reshape(1, -1) + 1.0)
    return normalizar(idx.reshape(-1, 1) + 1.0)


def _invertir(x, eje):
    """Invierte el orden a lo largo de `eje` (0 filas, 1 columnas); texto y celdas conservan su tipo."""
    if type(x) is str:
        return x[::-1] if eje == 1 else x
    if isinstance(x, np.ndarray) and x.dtype == object:
        return normalizar(np.flip(x, eje).copy())
    return normalizar(np.flip(numerico(x), eje).copy())


@matlab("fliplr")
def fliplr(x):
    """Invierte el orden de las columnas."""
    return _invertir(x, 1)


@matlab("flipud")
def flipud(x):
    """Invierte el orden de las filas."""
    return _invertir(x, 0)


@matlab("transpose")
def transpose(x):
    """Transpuesta sin conjugar."""
    return operadores.transpuesta(x)


@matlab("dot")
def dot(a, b):
    """Producto escalar de dos vectores."""
    x, y = numerico(a), numerico(b)
    if x.size != y.size:
        raise ErrorMatlab("dimensiones", "Vectors must be the same length.")
    return normalizar(np.vdot(x.ravel(), y.ravel()))


@matlab("cross")
def cross(a, b):
    """Producto vectorial de dos vectores de 3 elementos."""
    x, y = numerico(a), numerico(b)
    if x.size != 3 or y.size != 3:
        raise ErrorMatlab("dimensiones", "Both vectors must have 3 elements.")
    return normalizar(np.cross(x.ravel(), y.ravel()).reshape(x.shape))


@matlab("kron")
def kron(a, b):
    """Producto de Kronecker."""
    return normalizar(np.kron(numerico(a), numerico(b)))


@matlab("triu")
def triu(x, k=0.0):
    """Parte triangular superior desde la diagonal `k` (0 principal, positiva por encima)."""
    return normalizar(np.triu(numerico(x), entero(k)))


@matlab("tril")
def tril(x, k=0.0):
    """Parte triangular inferior hasta la diagonal `k` (0 principal, negativa por debajo)."""
    return normalizar(np.tril(numerico(x), entero(k)))


@matlab("trace")
def trace(x):
    """Traza de una matriz cuadrada."""
    a = numerico(x)
    if a.shape[0] != a.shape[1]:
        raise ErrorMatlab("dimensiones", "Matrix must be square.")
    return normalizar(np.trace(a))


def _cuadrada(x):
    """Matriz cuadrada.

    Raises:
        ErrorMatlab: `dimensiones` si no es cuadrada.
    """
    a = numerico(x)
    if a.shape[0] != a.shape[1]:
        raise ErrorMatlab("dimensiones", "Matrix must be square.")
    return a


@matlab("det")
def det(x):
    """Determinante."""
    a = _cuadrada(x)
    return 1.0 if a.size == 0 else normalizar(np.linalg.det(a))


@matlab("inv")
def inv(x):
    """Inversa; una matriz singular da infinitos."""
    a = _cuadrada(x)
    try:
        return normalizar(np.linalg.inv(a))
    except np.linalg.LinAlgError:
        return normalizar(np.full(a.shape, np.inf))


@matlab("rank")
def rank(x):
    """Rango numérico."""
    return float(np.linalg.matrix_rank(numerico(x)))


@matlab("norm")
def norm(x, p=2.0):
    """Norma de un vector o de una matriz (2, 1, Inf o 'fro')."""
    a = numerico(x)
    orden = p if type(p) is str else float(numerico(p)[0, 0])
    if type(p) is str:
        orden = {"fro": "fro", "inf": np.inf}.get(p.lower())
        if orden is None:
            raise ErrorMatlab("tipo", "norm: P must be a number, 'fro' or 'inf'.")
    if a.shape[0] == 1 or a.shape[1] == 1:
        orden = None if orden == "fro" else orden
        return normalizar(np.linalg.norm(a.ravel(), orden if orden is not None else 2))
    return normalizar(np.linalg.norm(a, orden))


def _opciones_de_sort(x, args):
    """Dimensión (índice 0 o 1, o None si es mayor que 2) y sentido de `sort(x, [dim], [modo])`.

    Raises:
        ErrorMatlab: `tipo` si sobran argumentos o el modo no es 'ascend' ni 'descend'.
    """
    if len(args) > 2:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    dim, modo = None, "ascend"
    for arg in args:
        if isinstance(arg, str):
            modo = arg.lower()
            if modo not in ("ascend", "descend"):
                raise ErrorMatlab("tipo", "sort: MODE must be either 'ascend' or 'descend'.")
        else:
            dim = entero(arg, "dim")
            if dim < 1:
                raise ErrorMatlab("dominio", "Dimension argument must be a positive integer scalar.")
    a = x if isinstance(x, np.ndarray) else np.array([[x]])
    eje = (0 if a.shape[0] != 1 else 1) if dim is None else (dim - 1 if dim <= 2 else None)
    return eje, modo == "descend"


@matlab("sort", nargout=True)
def sort(x, *args, nargout=1):
    """Ordena por la primera dimensión no singleton o por `dim`; NaN al final (al principio en 'descend').

    Una dimensión mayor que 2 deja el valor como está. Devuelve también los índices si se piden.
    """
    eje, descendente = _opciones_de_sort(x, args)
    if isinstance(x, np.ndarray) and x.dtype == object:
        if not all(type(e) is str for e in x.flat):
            raise ErrorMatlab("tipo", "Only cell arrays of character vectors can be sorted.")
        if eje is None:
            return (x.copy(), np.ones(x.shape)) if nargout > 1 else x.copy()
        columnas = x if eje == 0 else x.T
        r = np.empty(columnas.shape, dtype=object)
        idx = np.zeros(columnas.shape)
        for j in range(columnas.shape[1]):
            orden = sorted(range(columnas.shape[0]), key=lambda i: columnas[i, j], reverse=descendente)
            r[:, j] = columnas[orden, j]
            idx[:, j] = np.array(orden) + 1.0
        if eje == 1:
            r, idx = r.T, idx.T
        return (r, normalizar(idx)) if nargout > 1 else r
    a = numerico(x)
    if eje is None:
        return (normalizar(a.copy()), normalizar(np.ones(a.shape))) if nargout > 1 else normalizar(a.copy())
    clave = -a if descendente else a
    idx = np.argsort(np.where(np.isnan(clave), np.inf, clave) if not np.iscomplexobj(a) else np.abs(a),
                     axis=eje, kind="stable")
    orden = np.take_along_axis(a, idx, axis=eje)
    if descendente:
        nan = np.isnan(a)
        idx = np.argsort(np.where(nan, -np.inf, -a), axis=eje, kind="stable") if not np.iscomplexobj(a) else idx
        orden = np.take_along_axis(a, idx, axis=eje)
    return (normalizar(orden), normalizar(idx + 1.0)) if nargout > 1 else normalizar(orden)


@matlab("unique")
def unique(x):
    """Valores distintos y ordenados; de una celda de cadenas, las cadenas distintas ordenadas."""
    if isinstance(x, np.ndarray) and x.dtype == object:
        r = np.empty((len(set(x.ravel())), 1), dtype=object)
        for k, v in enumerate(sorted(set(x.ravel()))):
            r[k, 0] = v
        return r.T if x.shape[0] == 1 else r
    a = numerico(x)
    u = np.unique(a)
    return normalizar(u.reshape(1, -1) if a.shape[0] == 1 and a.shape[1] != 1 else u.reshape(-1, 1))


@matlab("ismember")
def ismember(x, conjunto):
    """Indica, para cada elemento de `x`, si pertenece al conjunto (cadenas, números o celdas de cadenas)."""
    if isinstance(conjunto, np.ndarray) and conjunto.dtype == object:
        elementos = set(conjunto.ravel())
        if type(x) is str:
            return x in elementos
        if not (isinstance(x, np.ndarray) and x.dtype == object):
            raise ErrorMatlab("tipo", "ismember: A must be a string or a cell array when S is a cell array.")
        return normalizar(np.array([[v in elementos for v in x.ravel(order="F")]]).reshape(x.shape))
    a = numerico(x)
    return normalizar(np.isin(a, numerico(conjunto)))


@matlab("cell2mat")
def cell2mat(c):
    """Concatena el contenido de una celda de matrices en una matriz."""
    if not (isinstance(c, np.ndarray) and c.dtype == object):
        raise ErrorMatlab("tipo", "cell2mat: C must be a cell array.")
    if c.size == 0:
        return np.zeros((0, 0))
    filas = [operadores.hcat(*[c[i, j] for j in range(c.shape[1])]) for i in range(c.shape[0])]
    return operadores.vcat(*filas)
