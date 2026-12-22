"""Integración numérica de funciones: `integral` e `integral2`."""
from __future__ import annotations

import itertools
import warnings

import numpy as np
import scipy.integrate

from heliora.matlab.biblioteca.base import a_texto, matlab, numerico
from heliora.matlab.biblioteca.celdas import evaluador
from heliora.matlab.biblioteca.polinomios import _real, _vector
from heliora.matlab.biblioteca.sistema import _avisar
from heliora.matlab.valores import ErrorMatlab, Invocable, normalizar


def _opciones(nombre, args, admitidas):
    """Lee los pares nombre-valor de una función de integración; las claves quedan en minúsculas."""
    if len(args) % 2:
        raise ErrorMatlab("faltan_argumentos", f"{nombre}: arguments must occur in name-value pairs.")
    r = {}
    for clave, valor in zip(args[::2], args[1::2]):
        clave = a_texto(clave).lower()
        if clave not in admitidas:
            raise ErrorMatlab("no_admitido", f"{nombre}: option '{clave}' is not supported.")
        r[clave] = _vector(valor, nombre) if clave == "waypoints" else _real(valor, clave)
        if clave in ("abstol", "reltol") and r[clave] < 0:
            raise ErrorMatlab("dominio", f"{nombre}: {clave} must be nonnegative.")
    return r


class _Compleja(Exception):
    """El integrando da valores complejos: hay que integrar también la parte imaginaria."""


def _exigir_vectorizada(valor, forma, nombre):
    """Exige, como MATLAB, que el integrando opere elemento a elemento."""
    if numerico(valor).shape != forma:
        raise ErrorMatlab("dimensiones", f"{nombre}: output of the function must be the same size as the input.")


def _tolerancias(op):
    """Tolerancias absoluta y relativa; por debajo de 50 épsilon la relativa no es alcanzable."""
    return op.get("abstol", 1e-10), max(op.get("reltol", 1e-6), 1.2e-14)


def _avisar_precision(nombre):
    """Avisa de que la cuadratura no alcanzó la precisión pedida."""
    _avisar(f"MATLAB:{nombre}:MaxIntervalCountReached",
            "The requested accuracy may not have been reached. The integral may not exist, or it may be difficult to approximate.")


def _integrar(nombre, calcular):
    """Ejecuta una cuadratura y convierte sus avisos de precisión en avisos MATLAB."""
    with warnings.catch_warnings(record=True) as avisos:
        warnings.simplefilter("always", scipy.integrate.IntegrationWarning)
        r = calcular()
    if any(issubclass(a.category, scipy.integrate.IntegrationWarning) for a in avisos):
        _avisar_precision(nombre)
    return r


def _partir(a, b):
    """Puntos interiores que dividen [a, b] en diez partes, como MATLAB: menos picos perdidos y ningún nodo en el centro."""
    return np.linspace(a, b, 11)[1:-1]


@matlab("integral")
def integral(f, a, b, *args):
    """Integral de `f` entre `a` y `b`, que pueden ser infinitos.

    Opciones: `AbsTol` (1e-10), `RelTol` (1e-6), `Waypoints` (puntos interiores donde partir el intervalo) y
    `ArrayValued`. Sin esta última, `f` debe aceptar vectores, aunque se evalúa punto a punto.

    Raises:
        ErrorMatlab: `dimensiones` si `f` no opera elemento a elemento; `tipo` o `no_admitido` en los argumentos.
    """
    op = _opciones("integral", args, ("abstol", "reltol", "arrayvalued", "waypoints"))
    funcion, a, b = evaluador(f), _real(a, "A"), _real(b, "B")
    abstol, reltol = _tolerancias(op)
    cortes = op.get("waypoints", np.zeros(0))
    if np.iscomplexobj(cortes) or not np.isfinite(cortes).all():
        raise ErrorMatlab("no_admitido", "integral: Waypoints must be finite real values.")
    if op.get("arrayvalued"):
        if a == b:
            return normalizar(0.0 * numerico(funcion(a)[0]))
        # Los puntos de corte solo se aplican con los límites en orden creciente.
        signo, a, b = (1, a, b) if a < b else (-1, b, a)
        if np.isfinite([a, b]).all():
            cortes = np.concatenate([cortes, _partir(a, b)])
        r, _, info = scipy.integrate.quad_vec(lambda x: numerico(funcion(float(x))[0]).copy(), a, b, epsabs=abstol, epsrel=reltol,
                                              norm="max", points=cortes if cortes.size else None, full_output=True)
        if not info.success:
            _avisar_precision("integral")
        return normalizar(signo * r)
    if a == b:
        return 0.0
    # Dos puntos interiores cualesquiera; con límites infinitos valen los más cercanos al finito, o a cero.
    izquierda, derecha = sorted((a, b))
    if np.isinf(izquierda):
        izquierda = min(derecha, 0.0) - 1
    if np.isinf(derecha):
        derecha = max(izquierda, 0.0) + 1
    prueba = izquierda + (derecha - izquierda) * np.array([[0.4, 0.6]])
    _exigir_vectorizada(funcion(prueba)[0], (1, 2), "integral")

    def punto(x):
        """Valor real del integrando en un punto."""
        y = numerico(funcion(float(x))[0])[0, 0]
        if isinstance(y, complex):
            raise _Compleja
        return y

    def tramos(g, **extra):
        """Suma de las cuadraturas entre puntos de corte consecutivos."""
        extremos = [a, *cortes, b]
        total = 0.0
        for p, q in itertools.pairwise(extremos):
            # Los puntos interiores de QUADPACK exigen límites en orden creciente.
            signo, p, q = (1, p, q) if p <= q else (-1, q, p)
            partes = _partir(p, q) if p < q and np.isfinite([p, q]).all() else None
            total += signo * scipy.integrate.quad(g, p, q, epsabs=abstol, epsrel=reltol, limit=650, points=partes, **extra)[0]
        return total

    try:
        return normalizar(_integrar("integral", lambda: tramos(punto)))
    except _Compleja:
        return normalizar(_integrar("integral", lambda: tramos(lambda x: complex(numerico(funcion(float(x))[0])[0, 0]), complex_func=True)))


@matlab("integral2")
def integral2(f, xmin, xmax, ymin, ymax, *args):
    """Integral doble de `f(x, y)`; `ymin` e `ymax` pueden ser números o funciones de `x`.

    Opciones: `AbsTol` (1e-10) y `RelTol` (1e-6). `f` debe aceptar matrices, aunque se evalúa punto a punto.

    Raises:
        ErrorMatlab: `dimensiones` si `f` no opera elemento a elemento; `tipo` o `no_admitido` en los argumentos.
    """
    op = _opciones("integral2", args, ("abstol", "reltol"))
    funcion, xmin, xmax = evaluador(f), _real(xmin, "XMIN"), _real(xmax, "XMAX")
    abstol, reltol = _tolerancias(op)

    def limite(y, nombre):
        """Límite interior como función de `x`."""
        if isinstance(y, Invocable) or type(y) is str:
            g = evaluador(y)
            return lambda x: _real(g(float(x))[0], nombre)
        valor = _real(y, nombre)
        return lambda x: valor

    abajo, arriba = limite(ymin, "YMIN"), limite(ymax, "YMAX")
    if np.isfinite([xmin, xmax]).all():
        x = xmin + (xmax - xmin) * np.array([[0.4, 0.6], [0.4, 0.6]])
        y0, y1 = abajo(x[0, 0]), arriba(x[0, 0])
        if np.isfinite([y0, y1]).all():
            _exigir_vectorizada(funcion(x, y0 + (y1 - y0) * np.array([[0.4, 0.4], [0.6, 0.6]]))[0], (2, 2), "integral2")
    r = _integrar("integral2", lambda: scipy.integrate.dblquad(
        lambda y, x: _real(funcion(float(x), float(y))[0], "The integrand"), xmin, xmax, abajo, arriba, epsabs=abstol, epsrel=reltol))
    return normalizar(r[0])
