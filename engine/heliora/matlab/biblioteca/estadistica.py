"""Estadística descriptiva: covarianza, correlación, moda, histogramas, acumulados y percentiles."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab.biblioteca.base import entero, matlab, numerico
from heliora.matlab.biblioteca.numerica import _eje
from heliora.matlab.valores import ErrorMatlab, normalizar


def _observaciones(x, y):
    """Matriz de observaciones por filas y variables por columnas de los argumentos de `cov` y `corrcoef`.

    Raises:
        ErrorMatlab: `dimensiones` si `x` e `y` tienen distinto número de elementos.
    """
    a = numerico(x)
    if y is not None:
        b = numerico(y)
        if a.size != b.size:
            raise ErrorMatlab("dimensiones", "cov: X and Y must have the same number of observations.")
        return np.column_stack([a.ravel(order="F"), b.ravel(order="F")])
    if a.shape[0] == 1 or a.shape[1] == 1:
        return a.reshape(-1, 1, order="F")
    return a


@matlab("cov")
def cov(x, y=None):
    """Matriz de covarianza muestral de las columnas; un vector da su varianza y dos argumentos, una 2×2."""
    a = _observaciones(x, y)
    if a.size == 0:
        return math.nan
    if a.shape[0] == 1:
        return normalizar(np.zeros((a.shape[1], a.shape[1])))
    return normalizar(np.atleast_2d(np.cov(a, rowvar=False)))


@matlab("corrcoef")
def corrcoef(x, y=None):
    """Matriz de coeficientes de correlación de Pearson de las columnas."""
    a = _observaciones(x, y)
    if a.size == 0:
        return math.nan
    with np.errstate(all="ignore"):
        if a.shape[0] == 1:
            return normalizar(np.full((a.shape[1], a.shape[1]), math.nan))
        return normalizar(np.atleast_2d(np.corrcoef(a, rowvar=False)))


def _por_rodajas(a, eje, longitud, funcion):
    """Aplica `funcion` a cada rodaja 1-D de `a` según `eje`; cada resultado es un vector de `longitud` elementos.

    Raises:
        ErrorMatlab: `no_admitido` si el eje supera la segunda dimensión.
    """
    if eje > 1:
        raise ErrorMatlab("no_admitido", "Dimensions above 2 are not supported.")
    m = a if eje == 0 else a.T
    r = np.empty((longitud, m.shape[1]))
    for j in range(m.shape[1]):
        r[:, j] = funcion(m[:, j])
    return r if eje == 0 else r.T


@matlab("mode", nargout=True)
def mode(x, dim=None, nargout=1):
    """Valor más frecuente (el menor en caso de empate), ignorando NaN, y su frecuencia como segunda salida."""
    a = numerico(x)

    def moda(s):
        """Moda y frecuencia de una rodaja."""
        v = s[~np.isnan(s)]
        if v.size == 0:
            return [math.nan, 0.0]
        valores, cuentas = np.unique(v, return_counts=True)
        k = int(np.argmax(cuentas))
        return [valores[k], float(cuentas[k])]

    if a.shape == (0, 0) and dim is None:
        return (math.nan, 0.0) if nargout > 1 else math.nan
    eje = _eje(a, dim)
    r = _por_rodajas(a, eje, 2, moda)
    campo = (lambda k: r[k:k + 1, :].copy()) if eje == 0 else (lambda k: r[:, k:k + 1].copy())
    return (normalizar(campo(0)), normalizar(campo(1))) if nargout > 1 else normalizar(campo(0))


@matlab("histcounts", nargout=True)
def histcounts(x, bins=None, nargout=1):
    """Recuento por cubetas (fila) y bordes (segunda salida); `bins` es el nº de cubetas o el vector de bordes.

    Raises:
        ErrorMatlab: `no_admitido` sin `bins` o con datos sin rango; `dominio` si los bordes no crecen.
    """
    v = numerico(x).ravel(order="F")
    v = v[~np.isnan(v)]
    if bins is None:
        raise ErrorMatlab("no_admitido", "histcounts: the number of bins or the bin edges must be given.")
    b = numerico(bins)
    if b.size == 1:
        n = entero(bins, "number of bins")
        if n < 1:
            raise ErrorMatlab("dominio", "histcounts: the number of bins must be a positive integer.")
        if v.size == 0 or v.min() == v.max():
            raise ErrorMatlab("no_admitido", "histcounts: data without range needs explicit bin edges.")
        bordes = np.linspace(v.min(), v.max(), n + 1)
    else:
        bordes = b.ravel(order="F")
        if bordes.size < 2 or (np.diff(bordes) <= 0).any():
            raise ErrorMatlab("dominio", "histcounts: bin edges must be a strictly increasing vector.")
    cuentas = np.histogram(v, bordes)[0].astype(np.float64)
    r = normalizar(cuentas.reshape(1, -1))
    return (r, normalizar(bordes.reshape(1, -1).copy())) if nargout > 1 else r


def _cumulativo(nombre, funcion):
    """Registra `cummax` o `cummin`: acumulado que ignora los NaN salvo al principio."""

    def acumulado(x, dim=None):
        """Extremo acumulado a lo largo de una dimensión."""
        a = numerico(x)
        eje = _eje(a, dim)
        if eje > 1:
            return normalizar(a.copy())
        return normalizar(funcion.accumulate(a, axis=eje))

    acumulado.__doc__ = f"Acumulado `{nombre}`."
    matlab(nombre)(acumulado)


_cumulativo("cummax", np.fmax)
_cumulativo("cummin", np.fmin)


@matlab("prctile")
def prctile(x, p, dim=None):
    """Percentiles `p` (0 a 100) con interpolación lineal entre los puntos medios de las posiciones ordenadas.

    Los NaN se ignoran. El resultado tiene `numel(p)` elementos a lo largo de la dimensión de cálculo;
    si `x` es un vector y no se da `dim`, tiene la orientación de `p`.

    Raises:
        ErrorMatlab: `dominio` si algún percentil queda fuera de [0, 100].
    """
    a = numerico(x)
    q = numerico(p).ravel(order="F")
    if np.isnan(q).any() or (q < 0).any() or (q > 100).any():
        raise ErrorMatlab("dominio", "prctile: P values must range from 0 to 100.")

    def percentiles(s):
        """Percentiles de una rodaja."""
        v = np.sort(s[~np.isnan(s)])
        if v.size == 0:
            return np.full(q.size, math.nan)
        return np.interp(q / 100 * v.size + 0.5, np.arange(1, v.size + 1), v)

    r = _por_rodajas(a, _eje(a, dim), q.size, percentiles)
    if dim is None and a.size > 1 and 1 in a.shape and 1 in numerico(p).shape:
        r = r.reshape(numerico(p).shape)
    return normalizar(r)


@matlab("quantile")
def quantile(x, p, dim=None):
    """Cuantiles `p` (0 a 1) con el método de `prctile`; un entero `p` mayor que 1 da esos cuantiles equiespaciados."""
    q = numerico(p)
    if q.size == 1 and q[0, 0] > 1 and q[0, 0] == int(q[0, 0]):
        n = int(q[0, 0])
        q = np.arange(1.0, n + 1).reshape(1, -1) / (n + 1)
    if np.isnan(q).any() or (q < 0).any() or (q > 1).any():
        raise ErrorMatlab("dominio", "quantile: P values must range from 0 to 1.")
    return prctile(x, 100 * q, dim)


@matlab("normalize")
def normalize(x, dim=None):
    """Puntuación z (resta la media y divide por la desviación típica muestral) ignorando NaN."""
    a = numerico(x)
    eje = _eje(a, dim)
    if eje > 1:
        raise ErrorMatlab("no_admitido", "Dimensions above 2 are not supported.")
    valido = ~np.isnan(a)
    n = valido.sum(axis=eje, keepdims=True)
    with np.errstate(all="ignore"):
        media = np.where(valido, a, 0).sum(axis=eje, keepdims=True) / n
        desvio = np.where(valido, a - media, 0)
        sigma = np.sqrt((desvio**2).sum(axis=eje, keepdims=True) / (n - 1))
        return normalizar((a - media) / sigma)
