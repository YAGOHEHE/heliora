"""Manipulación de matrices: desplazamiento, giro, ordenación por filas, recuento y acumulación."""
from __future__ import annotations

import numpy as np

from heliora.matlab import funciones
from heliora.matlab.biblioteca.base import entero, matlab, numerico
from heliora.matlab.valores import ErrorMatlab, normalizar


def _desplazamientos(n, dim, forma):
    """Pares (eje, desplazamiento) de `circshift`.

    Raises:
        ErrorMatlab: `tipo` si algún desplazamiento no es un entero.
    """
    d = numerico(n).ravel(order="F")
    if (d != np.floor(d)).any() or not np.isfinite(d).all():
        raise ErrorMatlab("tipo", "circshift: N must be an integer or a vector of integers.")
    if dim is not None:
        return [(entero(dim, "dim") - 1, int(d[0]))]
    if d.size == 1:
        return [(0 if forma[0] != 1 else 1, int(d[0]))]
    return [(k, int(v)) for k, v in enumerate(d) if k < 2]


@matlab("circshift")
def circshift(x, n, dim=None):
    """Desplaza circularmente los elementos: un escalar actúa sobre la primera dimensión no singleton."""
    a = numerico(x)
    r = a
    for eje, paso in _desplazamientos(n, dim, a.shape):
        if eje < 2 and r.shape[eje] > 0:
            r = np.roll(r, paso, axis=eje)
    return normalizar(r.copy())


@matlab("rot90")
def rot90(x, k=1.0):
    """Gira la matriz `k` veces 90 grados en sentido antihorario."""
    return normalizar(np.rot90(numerico(x), entero(k, "k")).copy())


def _claves(a, columnas):
    """Índice de ordenación estable por columnas (negativas, descendente) con los NaN al final o al principio."""
    idx = np.arange(a.shape[0])
    for c in reversed(columnas):
        col = a[idx, abs(c) - 1]
        nan = np.isnan(col)
        valor = np.where(nan, 0.0, -col if c < 0 else col)
        idx = idx[np.lexsort((valor, ~nan if c < 0 else nan))]
    return idx


@matlab("sortrows", nargout=True)
def sortrows(x, columnas=None, nargout=1):
    """Ordena las filas por una o varias columnas (negativas para descendente) y devuelve los índices.

    Raises:
        ErrorMatlab: `indice_fuera` si alguna columna es 0 o supera el número de columnas.
    """
    a = numerico(x)
    cols = [int(c) for c in numerico(columnas).ravel(order="F")] if columnas is not None else list(range(1, a.shape[1] + 1))
    if any(c == 0 or abs(c) > a.shape[1] for c in cols):
        raise ErrorMatlab("indice_fuera", "sortrows: all elements of C must be in the range [1, columns (A)].")
    idx = _claves(a, cols)
    r = normalizar(a[idx].copy())
    return (r, normalizar((idx + 1.0).reshape(-1, 1))) if nargout > 1 else r


@matlab("nnz")
def nnz(x):
    """Número de elementos distintos de cero."""
    return float(np.count_nonzero(numerico(x)))


@matlab("accumarray")
def accumarray(subs, vals, tam=None, funcion=None):
    """Acumula los valores en las posiciones `subs` (columna, o filas [i j]) con una función (suma por defecto).

    Raises:
        ErrorMatlab: `indice_invalido` si un subíndice no es un entero positivo; `dimensiones` si no casan
            las longitudes.
    """
    s = numerico(subs)
    if s.shape[0] == 1 and s.shape[1] > 2:
        s = s.T
    v = numerico(vals).ravel(order="F")
    if (s != np.floor(s)).any() or (s < 1).any():
        raise ErrorMatlab("indice_invalido", "accumarray: indices must be positive integers.")
    s = s.astype(int) - 1
    if v.size == 1:
        v = np.full(s.shape[0], v[0])
    if v.size != s.shape[0]:
        raise ErrorMatlab("dimensiones", "accumarray: dimension mismatch.")
    forma = tuple(s.max(axis=0) + 1) if s.shape[1] == 2 else (int(s.max()) + 1, 1)
    if tam is not None and numerico(tam).size:
        t = tuple(int(e) for e in numerico(tam).ravel(order="F"))
        forma = t if len(t) == 2 else (t[0], 1)
    r = np.zeros(forma)
    if s.shape[1] == 1:
        s = np.column_stack([s[:, 0], np.zeros(s.shape[0], dtype=int)])
    if funcion is None:
        np.add.at(r, (s[:, 0], s[:, 1]), v)
        return normalizar(r)
    grupos = {}
    for k in range(s.shape[0]):
        grupos.setdefault((s[k, 0], s[k, 1]), []).append(v[k])
    for pos, lista in grupos.items():
        r[pos] = numerico(funciones.llamar(funcion, [np.array(lista).reshape(-1, 1)], 1)[0])[0, 0]
    return normalizar(r)
