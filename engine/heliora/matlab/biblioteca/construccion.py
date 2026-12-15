"""Funciones de construcción de matrices, celdas y estructuras."""
from __future__ import annotations

import numpy as np

from heliora.matlab import operadores
from heliora.matlab.biblioteca.base import a_texto, entero, matlab, numerico
from heliora.matlab.contexto import ceder, ceder_hijos
from heliora.matlab.valores import ErrorMatlab, Estructura, Estructuras, normalizar

_GENERADOR = np.random.default_rng()


def _dimensiones(args, nombre):
    """Dimensiones (filas, columnas) de los argumentos de `zeros`, `ones`, `cell`..., sin clase al final."""
    args = [a for a in args if type(a) is not str]
    if not args:
        return 1, 1
    if len(args) == 1:
        m = numerico(args[0])
        if m.size == 1:
            n = max(entero(args[0], nombre), 0)
            return n, n
        if m.size == 2:
            return max(int(m.flat[0]), 0), max(int(m.flat[1]), 0)
        raise ErrorMatlab("no_admitido", "Arrays of more than 2 dimensions are not supported.")
    if len(args) > 2 and any(entero(a) != 1 for a in args[2:]):
        raise ErrorMatlab("no_admitido", "Arrays of more than 2 dimensions are not supported.")
    return max(entero(args[0], nombre), 0), max(entero(args[1], nombre), 0)


def _relleno(valor):
    """Crea una función `f(*dims)` que devuelve una matriz con ese valor."""

    def construir(*args):
        """Matriz con todos los elementos iguales."""
        return normalizar(np.full(_dimensiones(args, "size"), valor))

    return construir


matlab("zeros")(_relleno(0.0))
matlab("ones")(_relleno(1.0))


@matlab("eye")
def eye(*args):
    """Matriz identidad."""
    m, n = _dimensiones(args, "size")
    return normalizar(np.eye(m, n))


@matlab("rand")
def rand(*args):
    """Matriz de números uniformes en (0, 1)."""
    return normalizar(_GENERADOR.random(_dimensiones(args, "size")))


@matlab("randn")
def randn(*args):
    """Matriz de números normales estándar."""
    return normalizar(_GENERADOR.standard_normal(_dimensiones(args, "size")))


@matlab("rng")
def rng(semilla=0.0):
    """Reinicia el generador aleatorio con la semilla indicada."""
    global _GENERADOR
    _GENERADOR = np.random.default_rng(entero(semilla, "seed"))


@matlab("linspace")
def linspace(a, b, n=100.0):
    """Fila de `n` puntos equiespaciados entre `a` y `b`."""
    n = max(entero(n, "n"), 1)
    return normalizar(np.linspace(numerico(a)[0, 0], numerico(b)[0, 0], n).reshape(1, -1))


@matlab("repmat")
def repmat(x, *veces):
    """Repite una matriz, celda o cadena en bloques."""
    m, n = _dimensiones(veces, "count")
    if type(x) is str:
        if m > 1 and x:
            raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
        return x * n
    if isinstance(x, dict):
        a = np.array([[x]], dtype=object).view(Estructuras)
    else:
        a = x if isinstance(x, np.ndarray) else np.array([[x]])
    r = np.tile(a, (m, n))
    ceder_hijos(r)
    return normalizar(r.view(type(a)) if isinstance(a, Estructuras) else r)


@matlab("diag")
def diag(x, k=0.0):
    """Matriz diagonal a partir de un vector, o diagonal de una matriz."""
    a, k = numerico(x), entero(k, "k")
    if a.shape[0] == 1 or a.shape[1] == 1:
        return normalizar(np.diag(a.ravel(), k))
    return normalizar(np.diag(a, k).reshape(-1, 1).copy())


def _magico_impar(n):
    """Cuadrado mágico de orden impar."""
    i, j = np.mgrid[1:n + 1, 1:n + 1]
    return n * np.mod(i + j - (n + 3) / 2, n) + np.mod(i + 2 * j - 2, n) + 1


def _magico_doble_par(n):
    """Cuadrado mágico de orden múltiplo de 4."""
    i, j = np.mgrid[1:n + 1, 1:n + 1]
    m = np.arange(1, n * n + 1, dtype=float).reshape(n, n)
    k = np.fix(np.mod(i, 4) / 2) == np.fix(np.mod(j, 4) / 2)
    m[k] = n * n + 1 - m[k]
    return m


def _magico_simple_par(n):
    """Cuadrado mágico de orden 4k+2."""
    p = n // 2
    m = _magico(p)
    m = np.block([[m, m + 2 * p * p], [m + 3 * p * p, m + p * p]])
    if n == 2:
        return m
    k = (n - 2) // 4
    columnas = list(range(k)) + list(range(n - k + 1, n))
    filas = np.arange(p)
    m[np.ix_(np.r_[filas, filas + p], columnas)] = m[np.ix_(np.r_[filas + p, filas], columnas)]
    i = k
    for c in (0, i):
        m[[i, i + p], c] = m[[i + p, i], c]
    return m


def _magico(n):
    """Cuadrado mágico de orden `n` con el algoritmo de MATLAB."""
    if n % 2 == 1:
        return _magico_impar(n)
    return _magico_doble_par(n) if n % 4 == 0 else _magico_simple_par(n)


@matlab("magic")
def magic(n):
    """Cuadrado mágico de orden `n`."""
    n = entero(n, "order")
    if n < 1:
        return np.zeros((0, 0))
    if n == 2:
        return normalizar(np.array([[4.0, 3.0], [1.0, 2.0]]))
    return normalizar(_magico(n))


@matlab("cat")
def cat(dim, *items):
    """Concatena a lo largo de la dimensión 1 o 2."""
    d = entero(dim, "dim")
    if d not in (1, 2):
        raise ErrorMatlab("no_admitido", "Concatenation along more than 2 dimensions is not supported.")
    return operadores.vcat(*items) if d == 1 else operadores.hcat(*items)


matlab("horzcat")(operadores.hcat)
matlab("vertcat")(operadores.vcat)


@matlab("reshape")
def reshape(x, *dims):
    """Cambia la forma de una matriz conservando el orden por columnas."""
    if type(x) is str:
        return x
    if isinstance(x, np.ndarray):
        a = x
    else:
        a = np.empty((1, 1), dtype=object if isinstance(x, dict) else None)
        a[0, 0] = x
        if isinstance(x, dict):
            a = a.view(Estructuras)
    if len(dims) == 1:
        d = [int(v) for v in numerico(dims[0]).ravel()]
    else:
        d = [None if (isinstance(v, np.ndarray) and v.size == 0) else entero(v, "size") for v in dims]
    if len(d) > 2:
        if any(v != 1 for v in d[2:]):
            raise ErrorMatlab("no_admitido", "Arrays of more than 2 dimensions are not supported.")
        d = d[:2]
    if None in d:
        otro = d[1] if d[0] is None else d[0]
        if not otro or a.size % otro:
            raise ErrorMatlab("dimensiones", "Product of known dimensions does not divide the number of elements.")
        d = [a.size // otro if v is None else v for v in d]
    if d[0] * d[1] != a.size:
        raise ErrorMatlab("dimensiones", "To RESHAPE the number of elements must not change.")
    r = a.reshape(d, order="F").copy()
    ceder_hijos(r)
    return normalizar(r.view(type(a)) if isinstance(a, Estructuras) else r)


@matlab("cell")
def cell(*args):
    """Celda de matrices vacías."""
    m, n = _dimensiones(args, "size")
    c = np.empty((m, n), dtype=object)
    for k in range(c.size):
        c.flat[k] = np.zeros((0, 0))
    return c


def _es_celda(x):
    """Indica si `x` es una celda."""
    return isinstance(x, np.ndarray) and x.dtype == object and not isinstance(x, Estructuras)


def _campo_de(v, k):
    """Valor del campo para el elemento `k` de la matriz de estructuras: una celda aporta su elemento `k`."""
    if _es_celda(v):
        return ceder(v.flat[k if v.size != 1 else 0])
    return ceder(v)


@matlab("struct")
def struct(*pares):
    """Estructura (o matriz de estructuras si algún valor es una celda de varios elementos)."""
    if len(pares) % 2:
        raise ErrorMatlab("tipo", "Additional arguments must occur as \"field\", VALUE pairs.")
    nombres = [a_texto(p) for p in pares[::2]]
    valores = pares[1::2]
    tam = {v.shape for v in valores if _es_celda(v) and v.size != 1}
    if len(tam) > 1:
        raise ErrorMatlab("dimensiones", "Dimensions of arrays being concatenated are not consistent.")
    f, c = tam.pop() if tam else (1, 1)
    elementos = [Estructura({n: _campo_de(v, k) for n, v in zip(nombres, valores, strict=True)})
                 for k in range(f * c)]
    if f * c == 1:
        return elementos[0]
    resultado = np.empty((f, c), dtype=object).view(Estructuras)
    for k, e in enumerate(elementos):
        resultado.flat[k] = e
    return resultado


def _constante(nombre, valor):
    """Registra una constante que admite dimensiones (`NaN(2, 3)`) como `zeros`."""

    def construir(*args):
        """Constante escalar o matriz de esa constante."""
        if not args:
            return valor
        return normalizar(np.full(_dimensiones(args, "size"), valor))

    construir.__doc__ = f"Constante `{nombre}`."
    matlab(nombre)(construir)


for _nombre, _valor in (("pi", np.pi), ("Inf", np.inf), ("inf", np.inf), ("NaN", np.nan), ("nan", np.nan),
                        ("eps", float(np.finfo(float).eps)), ("realmax", float(np.finfo(float).max)),
                        ("realmin", float(np.finfo(float).tiny)), ("true", True), ("false", False)):
    _constante(_nombre, _valor if isinstance(_valor, bool) else float(_valor))

for _nombre in ("i", "j", "I", "J"):
    _constante(_nombre, 1j)
