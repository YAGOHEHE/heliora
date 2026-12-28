"""Teoría de números, combinatoria, aleatorios y funciones especiales."""
from __future__ import annotations

import itertools
import math

import numpy as np
from scipy import special

from heliora.matlab.biblioteca import construccion
from heliora.matlab.biblioteca.base import entero, matlab, numerico
from heliora.matlab.biblioteca.construccion import _dimensiones
from heliora.matlab.biblioteca.numerica import _elemental
from heliora.matlab.valores import ErrorMatlab, normalizar


def _real(x):
    """Matriz numérica real.

    Raises:
        ErrorMatlab: `tipo` si el valor es complejo.
    """
    m = numerico(x)
    if np.iscomplexobj(m):
        raise ErrorMatlab("tipo", "Wrong type of argument: expected a real array.")
    return m


def _enteros(x, nombre):
    """Matriz `int64` de un argumento cuyos valores deben ser enteros finitos.

    Raises:
        ErrorMatlab: `dominio` si algún valor no es un entero finito o no cabe en `int64`.
    """
    m = _real(x)
    if not (np.isfinite(m) & (m == np.floor(m))).all():
        raise ErrorMatlab("dominio", f"{nombre}: all values must be integers.")
    if (np.abs(m) >= 2.0 ** 63).any():
        raise ErrorMatlab("dominio", f"{nombre}: values must be smaller than 2^63.")
    return m.astype(np.int64)


def _enteros_positivos(x, nombre):
    """Matriz `int64` de un argumento cuyos valores deben ser enteros positivos.

    Raises:
        ErrorMatlab: `dominio` si algún valor no lo es.
    """
    m = _enteros(x, nombre)
    if (m < 1).any():
        raise ErrorMatlab("dominio", f"{nombre}: input arguments must contain positive integers.")
    return m


def _natural(x, nombre):
    """Entero no negativo de Python de un escalar.

    Raises:
        ErrorMatlab: `tipo` si no es un escalar real; `dominio` si no es un entero no negativo.
    """
    entero(x, nombre)
    v = float(numerico(x).ravel()[0])
    if v < 0 or v != math.floor(v):
        raise ErrorMatlab("dominio", f"{nombre}: N must be a non-negative integer.")
    return int(v)


def _binario(nombre, funcion, comprobar):
    """Registra una función de dos argumentos elemento a elemento con expansión de escalares."""

    def aplicar(a, b):
        """Aplica la función a cada par de elementos."""
        x, y = comprobar(a, nombre), comprobar(b, nombre)
        if x.size != 1 and y.size != 1 and x.shape != y.shape:
            raise ErrorMatlab("dimensiones", "All the input arguments must have the same size and shape.")
        return normalizar(funcion(x, y).astype(np.float64))

    aplicar.__doc__ = f"Función `{nombre}` elemento a elemento."
    matlab(nombre)(aplicar)


_binario("gcd", np.gcd, _enteros)
# El último producto se hace en coma flotante porque el resultado puede no caber en int64.
_binario("lcm", lambda x, y: (x // np.gcd(x, y)).astype(np.float64) * y, _enteros_positivos)
_binario("beta", lambda x, y: special.beta(x, y), lambda v, _: _real(v))


@matlab("primes")
def primes(n):
    """Fila con los primos menores o iguales que `n`."""
    limite = entero(n, "n")
    if limite < 2:
        return np.zeros((1, 0))
    criba = np.ones(limite + 1, dtype=bool)
    criba[:2] = False
    for p in range(2, math.isqrt(limite) + 1):
        if criba[p]:
            criba[p * p :: p] = False
    return normalizar(np.flatnonzero(criba).astype(np.float64).reshape(1, -1))


def _es_primo(n):
    """Indica si un entero es primo; los negativos se evalúan por su valor absoluto."""
    n = abs(int(n))
    if n < 4:
        return n >= 2
    if n % 2 == 0 or n % 3 == 0:
        return False
    return all(n % d and n % (d + 2) for d in range(5, math.isqrt(n) + 1, 6))


@matlab("isprime")
def isprime(x):
    """Indica, elemento a elemento, si el valor es primo."""
    return normalizar(np.vectorize(_es_primo, otypes=[bool])(_enteros(x, "isprime")))


@matlab("factor", nargout=True)
def factor(n, nargout=1):
    """Factores primos de `n` en una fila, o primos distintos y multiplicidades con dos salidas."""
    resto = _natural(n, "factor")
    factores = []
    if resto < 4:
        factores.append(resto)
        resto = 1
    d = 2
    while d * d <= resto:
        while resto % d == 0:
            factores.append(d)
            resto //= d
        d += 1 if d == 2 else 2
    if resto > 1:
        factores.append(resto)
    if nargout < 2:
        return normalizar(np.array([factores], dtype=np.float64))
    primos = sorted(set(factores))
    veces = [factores.count(p) for p in primos]
    return normalizar(np.array([primos], dtype=np.float64)), normalizar(np.array([veces], dtype=np.float64))


@matlab("nchoosek")
def nchoosek(v, k):
    """Coeficiente binomial `n` sobre `k`, o filas con las combinaciones de `k` elementos de un vector."""
    m = _real(v)
    k = _natural(k, "nchoosek")
    if m.size == 1:
        n = _natural(v, "nchoosek")
        if k > n:
            raise ErrorMatlab("dominio", "nchoosek: K must be between 0 and N.")
        return float(math.comb(n, k))
    if min(m.shape) != 1:
        raise ErrorMatlab("tipo", "nchoosek: the first argument must be a scalar or a vector.")
    elementos = m.ravel(order="F")
    n = elementos.size
    indices = np.fromiter(
        itertools.chain.from_iterable(itertools.combinations(range(n), k)), dtype=np.intp
    ).reshape(math.comb(n, k), k)
    return normalizar(elementos[indices])


@matlab("perms")
def perms(v):
    """Filas con todas las permutaciones de los elementos de un vector, en orden lexicográfico inverso."""
    elementos = numerico(v).ravel(order="F")
    n = elementos.size
    indices = np.fromiter(
        itertools.chain.from_iterable(itertools.permutations(range(n))), dtype=np.intp
    ).reshape(math.factorial(n), n)[::-1]
    return normalizar(elementos[indices])


@matlab("randi")
def randi(limites, *dimensiones):
    """Enteros uniformes en `[1, imax]` o en `[imin, imax]` con las dimensiones indicadas."""
    lim = _enteros(limites, "randi").ravel()
    if lim.size == 1:
        lim = np.array([1, lim[0]])
    if lim.size != 2:
        raise ErrorMatlab("tipo", "randi: the bounds must be a scalar or a two-element vector.")
    if lim[0] > lim[1]:
        raise ErrorMatlab("dominio", "randi: require IMIN <= IMAX.")
    muestra = construccion._GENERADOR.integers(lim[0], lim[1] + 1, size=_dimensiones(dimensiones, "size"))
    return normalizar(muestra.astype(np.float64))


@matlab("randperm")
def randperm(n, k=None):
    """Fila con `k` enteros distintos de `1` a `n` en orden aleatorio (`k = n` por defecto)."""
    total = _natural(n, "randperm")
    k = total if k is None else _natural(k, "randperm")
    if k > total:
        raise ErrorMatlab("dominio", "randperm: M must be less than or equal to N.")
    muestra = construccion._GENERADOR.permutation(total)[:k] + 1
    return normalizar(muestra.astype(np.float64).reshape(1, k))


def _con_real(funcion):
    """Envuelve una función especial para que rechace argumentos complejos."""

    def evaluar(a):
        """Evalúa la función sobre una matriz real."""
        return funcion(_real(a))

    return evaluar


def _gamma(a):
    """Función gamma con polos en los enteros no positivos, donde `scipy` devuelve NaN en los negativos."""
    polo = (a < 0) & (a == np.floor(a))
    return np.where(polo, np.inf, special.gamma(a))


def _rama_matlab(funcion):
    """Ajusta `arccos` o `arcsin` para que los reales fuera de [-1, 1] caigan en el lado de la rama que usa MATLAB."""

    def evaluar(z):
        """Evalúa la función y conjuga las entradas reales de módulo mayor que uno."""
        r = funcion(z)
        return np.where((z.imag == 0) & (np.abs(z.real) > 1), np.conj(r), r)

    return evaluar


for _nombre, _funcion in {
    "erf": special.erf, "erfc": special.erfc, "erfinv": special.erfinv,
    "gamma": _gamma, "gammaln": special.gammaln,
}.items():
    _elemental(_nombre, _con_real(_funcion))
_elemental("expm1", np.expm1)
_elemental("log1p", np.log1p, lambda a: not (a < -1).any())
_elemental("asinh", np.arcsinh)
_elemental("acosh", np.arccosh, lambda a: not (a < 1).any())
_elemental("atanh", np.arctanh, lambda a: not (np.abs(a) > 1).any())
_elemental("sec", lambda a: 1 / np.cos(a))
_elemental("csc", lambda a: 1 / np.sin(a))
_elemental("cot", lambda a: 1 / np.tan(a))
_elemental("asec", lambda a: _rama_matlab(np.arccos)(1 / a), lambda a: not (np.abs(a) < 1).any())
_elemental("acsc", lambda a: _rama_matlab(np.arcsin)(1 / a), lambda a: not (np.abs(a) < 1).any())
_elemental("acot", lambda a: np.arctan(1 / a))
_elemental("deg2rad", lambda a: a * np.pi / 180)
_elemental("rad2deg", lambda a: a * 180 / np.pi)
