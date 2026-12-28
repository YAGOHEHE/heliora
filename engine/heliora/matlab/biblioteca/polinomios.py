"""Polinomios, interpolación e integración numérica."""
from __future__ import annotations

import math

import numpy as np
import scipy.interpolate
import scipy.linalg
import scipy.signal

from heliora.matlab.biblioteca.base import entero, matlab, numerico
from heliora.matlab.biblioteca.lineal import _finita, _salidas
from heliora.matlab.biblioteca.sistema import _avisar
from heliora.matlab.valores import ErrorMatlab, Estructura, normalizar

_METODOS = ("linear", "nearest", "previous", "next", "pchip", "cubic", "spline")


def _es_vector(a):
    """Indica si la matriz es un vector fila o columna (o vacía)."""
    return a.shape[0] == 1 or a.shape[1] == 1 or a.size == 0


def _vector(x, nombre):
    """Elementos de un vector como arreglo 1-D nuevo.

    Raises:
        ErrorMatlab: `dimensiones` si el valor no es un vector.
    """
    a = numerico(x)
    if not _es_vector(a):
        raise ErrorMatlab("dimensiones", f"{nombre}: argument must be a vector.")
    return a.ravel().copy()


def _real(x, nombre):
    """Escalar real de Python.

    Raises:
        ErrorMatlab: `tipo` si el valor no es un escalar real.
    """
    a = numerico(x)
    if a.size != 1 or np.iscomplexobj(a):
        raise ErrorMatlab("tipo", f"{nombre} must be a real scalar.")
    return float(a[0, 0])


def _separar_opciones(args):
    """Divide los argumentos en los numéricos iniciales y las opciones desde el primer texto."""
    k = next((i for i, a in enumerate(args) if type(a) is str), len(args))
    return list(args[:k]), list(args[k:])


@matlab("polyfit", nargout=True)
def polyfit(x, y, n, nargout=1):
    """Ajuste polinómico por mínimos cuadrados.

    Con dos salidas devuelve también la estructura `S` (`R`, `df`, `normr`); con tres, `mu` = [media; desviación]
    y el ajuste se hace sobre los datos centrados y escalados. Si hay menos puntos que coeficientes, avisa y da la
    solución de norma mínima.

    Raises:
        ErrorMatlab: `dimensiones` si `x` e `y` no tienen los mismos elementos.
    """
    xs, ys = _vector(x, "polyfit"), _vector(y, "polyfit")
    grado = entero(n, "degree")
    if xs.size != ys.size:
        raise ErrorMatlab("dimensiones", "X and Y vectors must be the same size.")
    if grado < 0:
        raise ErrorMatlab("dominio", "The degree must be a non-negative integer.")
    mu = np.array([[xs.mean()], [xs.std(ddof=1) if xs.size > 1 else math.nan]])
    if nargout > 2:
        xs = (xs - mu[0, 0]) / mu[1, 0]
    v = np.vander(xs, grado + 1)
    q, r = np.linalg.qr(v)
    if grado >= xs.size:
        _avisar("MATLAB:polyfit:PolyNotUnique", "Polynomial is not unique; degree >= number of data points.")
        p = np.linalg.lstsq(v, ys, rcond=None)[0]
    else:
        p = scipy.linalg.solve_triangular(r, q.conj().T @ ys)
    s = Estructura(R=normalizar(r), df=float(max(0, xs.size - (grado + 1))), normr=normalizar(np.linalg.norm(ys - v @ p)))
    return _salidas((p.reshape(1, -1), s, mu), nargout)


@matlab("polyval")
def polyval(p, x, s=None, mu=None):
    """Evalúa un polinomio por el método de Horner; `mu` = [media, desviación] centra y escala `x`.

    Raises:
        ErrorMatlab: `no_admitido` si se pasa una estructura `S` no vacía.
    """
    coef = _vector(p, "polyval")
    xs = numerico(x)
    if s is not None and not (isinstance(s, np.ndarray) and s.size == 0):
        raise ErrorMatlab("no_admitido", "polyval with the error estimate S is not supported.")
    if mu is not None:
        m = numerico(mu).ravel()
        if m.size != 2:
            raise ErrorMatlab("dimensiones", "MU must have two elements.")
        xs = (xs - m[0]) / m[1]
    y = np.zeros(xs.shape, dtype=np.result_type(xs, coef, np.float64))
    for c in coef:
        y = y * xs + c
    return normalizar(y)


@matlab("roots")
def roots(p):
    """Raíces de un polinomio como valores propios de su matriz compañera; los ceros finales dan raíces nulas.

    Raises:
        ErrorMatlab: `dominio` si hay NaN o infinitos.
    """
    c = _vector(p, "roots")
    _finita(c, "ROOTS")
    r = np.roots(c)
    return normalizar(r.reshape(-1, 1) if r.size or c.any() else np.zeros((0, 0)))


@matlab("poly")
def poly(x):
    """Coeficientes (fila) del polinomio mónico con las raíces dadas, o característico de una matriz cuadrada.

    Raises:
        ErrorMatlab: `dimensiones` si el argumento no es un vector ni una matriz cuadrada.
    """
    a = numerico(x)
    if a.size == 0:
        return 1.0
    if _es_vector(a):
        a = a.ravel().copy()
    elif a.shape[0] != a.shape[1]:
        raise ErrorMatlab("dimensiones", "Argument must be a vector or a square matrix.")
    return normalizar(np.atleast_1d(np.poly(a)).reshape(1, -1))


def _como_orientacion(v, modelo):
    """Reorienta un vector 1-D como fila o columna según la forma de `modelo`."""
    return v.reshape(-1, 1) if modelo.shape[1] == 1 and modelo.shape[0] > 1 else v.reshape(1, -1)


@matlab("conv")
def conv(u, v, forma="full"):
    """Convolución de dos vectores; 'same' devuelve la parte central con el tamaño de `u`.

    El resultado completo toma la orientación del vector más largo (el segundo si empatan).

    Raises:
        ErrorMatlab: `dimensiones` si algún argumento no es un vector.
        ErrorMatlab: `no_admitido` para la forma 'valid'.
    """
    a, b = numerico(u), numerico(v)
    if not _es_vector(a) or not _es_vector(b):
        raise ErrorMatlab("dimensiones", "conv: both arguments A and B must be vectors.")
    nombre = str(forma).lower()
    if nombre == "valid":
        raise ErrorMatlab("no_admitido", "conv with shape 'valid' is not supported.")
    if nombre not in ("full", "same"):
        raise ErrorMatlab("tipo", "conv: SHAPE must be 'full' or 'same'.")
    y = np.convolve(a.ravel(), b.ravel())
    if nombre == "same":
        inicio = math.ceil((y.size - a.size) / 2)
        return normalizar(_como_orientacion(y[inicio : inicio + a.size].copy(), a))
    return normalizar(_como_orientacion(y, a if a.size > b.size else b))


@matlab("deconv", nargout=True)
def deconv(y, a, nargout=1):
    """División polinómica: cociente `q` y resto `r` (con la longitud de `y`) tales que `y = conv(a, q) + r`.

    Raises:
        ErrorMatlab: `dominio` si el primer coeficiente del divisor es cero.
    """
    dividendo, divisor = numerico(y), _vector(a, "deconv")
    ys = _vector(y, "deconv")
    if divisor.size == 0 or divisor[0] == 0:
        raise ErrorMatlab("dominio", "First coefficient of divisor must be nonzero.")
    if ys.size < divisor.size:
        q, r = np.zeros(1), ys.copy()
    else:
        impulso = np.zeros(ys.size - divisor.size + 1)
        impulso[0] = 1.0
        q = scipy.signal.lfilter(ys, divisor, impulso)
        r = ys - np.convolve(divisor, q)
    return _salidas(tuple(_como_orientacion(v, dividendo) for v in (q, r)), nargout)


def _aplicar_extrapolacion(r, q, x, extrap):
    """Sustituye por NaN (o por el valor dado) los puntos fuera de [x[0], x[-1]] salvo con 'extrap'."""
    if extrap is True:
        return r
    fuera = ~((q >= x[0]) & (q <= x[-1]))
    r = r.copy()
    r[fuera] = math.nan if extrap is None else extrap
    return r


def _interpolar(x, y, q, metodo, extrap):
    """Interpola la columna real `y` de las muestras ordenadas `x` en los puntos `q`."""
    n = x.size
    if metodo == "linear":
        j = np.clip(np.searchsorted(x, q, side="right") - 1, 0, n - 2)
        r = y[j] + (q - x[j]) / (x[j + 1] - x[j]) * (y[j + 1] - y[j])
    elif metodo == "nearest":
        r = y[np.searchsorted((x[:-1] + x[1:]) / 2, q, side="right")]
    elif metodo == "previous":
        r = y[np.clip(np.searchsorted(x, q, side="right") - 1, 0, n - 1)]
    elif metodo == "next":
        r = y[np.clip(np.searchsorted(x, q, side="left"), 0, n - 1)]
    elif metodo in ("pchip", "cubic"):
        r = scipy.interpolate.PchipInterpolator(x, y, extrapolate=True)(q)
    else:
        r = scipy.interpolate.CubicSpline(x, y, bc_type="not-a-knot", extrapolate=True)(q)
    r = _aplicar_extrapolacion(np.asarray(r, dtype=float), q, x, extrap)
    r[np.isnan(q)] = math.nan
    return r


@matlab("interp1")
def interp1(*args):
    """Interpolación unidimensional: `interp1([x,] v, xq [, metodo [, 'extrap' | valor]])`.

    Los métodos son 'linear' (por omisión), 'nearest', 'previous', 'next', 'pchip' (o 'cubic') y 'spline'.
    Fuera del rango da NaN salvo con 'extrap' o con un valor de extrapolación. Si `v` es un vector el resultado
    tiene la forma de `xq`; si es una matriz se interpola cada columna y `xq` debe ser un vector.

    Raises:
        ErrorMatlab: `faltan_argumentos`, `demasiados_argumentos`, `dimensiones`, `dominio` o `tipo` según el fallo.
    """
    numericos, opciones = _separar_opciones(args)
    if len(numericos) not in (2, 3):
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    if len(opciones) > 2:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    v, xq = numerico(numericos[-2]), numerico(numericos[-1])
    metodo = opciones[0].lower() if opciones else "linear"
    if metodo not in _METODOS:
        raise ErrorMatlab("tipo", f"interp1: invalid METHOD '{metodo}'.")
    extrap = None
    if len(opciones) == 2:
        extrap = True if type(opciones[1]) is str and opciones[1].lower() == "extrap" else _real(opciones[1], "Extrapolation value")
    vector = _es_vector(v)
    columnas = v.reshape(-1, 1) if vector else v
    x = np.arange(1.0, columnas.shape[0] + 1) if len(numericos) == 2 else _vector(numericos[0], "interp1")
    if x.size != columnas.shape[0]:
        raise ErrorMatlab("dimensiones", "X and V must be of the same length.")
    if x.size < 2:
        raise ErrorMatlab("dimensiones", "interp1: minimum of 2 points required in each dimension.")
    if not vector and not _es_vector(xq):
        raise ErrorMatlab("no_admitido", "interp1 with a matrix V requires a vector XQ.")
    orden = np.argsort(x, kind="stable")
    x, columnas = x[orden], columnas[orden]
    if (np.diff(x) == 0).any():
        raise ErrorMatlab("dominio", "The sample points must be distinct.")
    q = xq.ravel(order="F")
    salida = np.empty((q.size, columnas.shape[1]), dtype=np.result_type(columnas, np.float64))
    for k in range(columnas.shape[1]):
        c = columnas[:, k]
        salida[:, k] = _interpolar(x, c.real, q, metodo, extrap) + (
            1j * _interpolar(x, c.imag, q, metodo, extrap) if np.iscomplexobj(c) else 0.0)
    return normalizar(salida[:, 0].reshape(xq.shape, order="F") if vector else salida)


def _por_tramos(x, y, nombre, xq):
    """Núcleo de `spline` y `pchip`: polinomio por tramos o, si se da `xq`, sus valores.

    Una matriz `y` contiene una función por fila. En `spline`, dos valores más que puntos fijan las pendientes
    de los extremos.
    """
    x, y = _vector(x, nombre), numerico(y)
    if _es_vector(y):
        y = y.reshape(1, -1)
    if x.size < 2 or np.iscomplexobj(x) or np.iscomplexobj(y):
        raise ErrorMatlab("dimensiones", f"{nombre}: at least two real data points are required.")
    sujeta = nombre == "spline" and y.shape[1] == x.size + 2
    if not sujeta and y.shape[1] != x.size:
        raise ErrorMatlab("dimensiones", f"{nombre}: the number of sites and of values must match.")
    huecos = np.isnan(y).any(axis=0)
    if not sujeta and huecos.any() and np.count_nonzero(~huecos) > 1:
        _avisar("MATLAB:chckxy:IgnoreNaN", "All data points with NaN in their value will be ignored.")
        x, y = x[~huecos], y[:, ~huecos]
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ErrorMatlab("dominio", f"{nombre}: the data must be finite.")
    orden = np.argsort(x, kind="stable")
    if (np.diff(x[orden]) == 0).any():
        raise ErrorMatlab("dominio", "The sample points must be distinct.")
    valores = (y[:, 1:-1] if sujeta else y)[:, orden].T
    if nombre == "pchip":
        p = scipy.interpolate.PchipInterpolator(x[orden], valores)
    else:
        p = scipy.interpolate.CubicSpline(x[orden], valores, bc_type=((1, y[:, 0]), (1, y[:, -1])) if sujeta else "not-a-knot")
    d, cortes, c = y.shape[0], x[orden], p.c
    if nombre == "spline" and not sujeta and x.size < 4:
        # Con dos o tres puntos MATLAB devuelve un único polinomio, recta o parábola.
        c, cortes = c[4 - x.size:, :1], cortes[[0, -1]]
    grado, tramos = c.shape[:2]
    # Coeficientes de MATLAB: para cada tramo, una fila por función, de mayor a menor grado.
    pp = Estructura(form="pp", breaks=normalizar(cortes.reshape(1, -1)),
                    coefs=normalizar(c.reshape(grado, tramos * d).T.copy()), pieces=float(tramos), order=float(grado), dim=float(d))
    return pp if xq is None else ppval(pp, xq)


@matlab("spline")
def spline(x, y, xq=None):
    """Interpolación cúbica con segunda derivada continua: `spline(x, y, xq)` o el polinomio por tramos `spline(x, y)`."""
    return _por_tramos(x, y, "spline", xq)


@matlab("pchip")
def pchip(x, y, xq=None):
    """Interpolación cúbica que conserva la forma: `pchip(x, y, xq)` o el polinomio por tramos `pchip(x, y)`."""
    return _por_tramos(x, y, "pchip", xq)


@matlab("ppval")
def ppval(pp, xq):
    """Valores de un polinomio por tramos; fuera del rango prolonga los tramos extremos.

    Raises:
        ErrorMatlab: `tipo` si `pp` no es una estructura de `spline` o `pchip`.
    """
    if not isinstance(pp, dict) or not {"breaks", "coefs", "pieces", "order", "dim"} <= pp.keys():
        raise ErrorMatlab("tipo", "ppval: the first argument must be a piecewise polynomial structure.")
    q, d = numerico(xq), int(pp["dim"])
    cortes, coefs = numerico(pp["breaks"]).ravel(), numerico(pp["coefs"])
    c = coefs.T.reshape(coefs.shape[1], cortes.size - 1, d)
    r = scipy.interpolate.PPoly(c.copy(), cortes.copy(), extrapolate=True)(q.ravel(order="F"))
    if d == 1:
        return normalizar(r[:, 0].reshape(q.shape, order="F"))
    if not _es_vector(q):
        raise ErrorMatlab("no_admitido", "ppval of a vector-valued function requires a vector XQ.")
    return normalizar(r.T.copy())


def _eje_creciente(a, nombre):
    """Vector de un eje de `interp2` (o primera fila/columna de una malla), estrictamente creciente."""
    eje = a.ravel().copy() if _es_vector(a) else None
    if eje is None or eje.size < 2 or (np.diff(eje) <= 0).any():
        raise ErrorMatlab("dominio", f"interp2: {nombre} must be a strictly increasing vector with at least 2 points.")
    return eje


@matlab("interp2")
def interp2(*args):
    """Interpolación bilineal o por vecino más próximo: `interp2([X, Y,] V, Xq, Yq [, metodo [, valor]])`.

    `X` e `Y` pueden ser vectores o mallas de `meshgrid`. Si `Xq` e `Yq` son vectores de orientación distinta
    definen una malla de consulta. Fuera del rango da NaN o el valor de extrapolación.

    Raises:
        ErrorMatlab: `dimensiones` si los tamaños no son coherentes; `no_admitido` para métodos distintos de
            'linear' y 'nearest'.
    """
    numericos, opciones = _separar_opciones(args)
    if len(numericos) not in (3, 5):
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    if len(opciones) > 2:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    metodo = opciones[0].lower() if opciones else "linear"
    if metodo not in ("linear", "nearest"):
        raise ErrorMatlab("no_admitido", f"interp2 with method '{metodo}' is not supported.")
    v = numerico(numericos[-3])
    if len(numericos) == 5:
        xm, ym = numerico(numericos[0]), numerico(numericos[1])
        x = _eje_creciente(xm if _es_vector(xm) else xm[:1, :], "X")
        y = _eje_creciente(ym if _es_vector(ym) else ym[:, :1], "Y")
    else:
        x, y = np.arange(1.0, v.shape[1] + 1), np.arange(1.0, v.shape[0] + 1)
    if v.shape != (y.size, x.size):
        raise ErrorMatlab("dimensiones", "interp2: X and Y size must match the dimensions of V.")
    relleno = _real(opciones[1], "Extrapolation value") if len(opciones) == 2 else math.nan
    xq, yq = numerico(numericos[-2]), numerico(numericos[-1])
    if xq.shape != yq.shape and _es_vector(xq) and _es_vector(yq) and (xq.shape[0] == 1) != (yq.shape[0] == 1):
        xq, yq = np.meshgrid(xq.ravel(), yq.ravel())
    elif xq.shape != yq.shape:
        raise ErrorMatlab("dimensiones", "interp2: XQ and YQ must have the same size.")
    qx, qy = xq.ravel(order="F"), yq.ravel(order="F")
    if metodo == "nearest":
        r = v[np.searchsorted((y[:-1] + y[1:]) / 2, qy, side="right"),
              np.searchsorted((x[:-1] + x[1:]) / 2, qx, side="right")]
    else:
        jx = np.clip(np.searchsorted(x, qx, side="right") - 1, 0, x.size - 2)
        jy = np.clip(np.searchsorted(y, qy, side="right") - 1, 0, y.size - 2)
        tx, ty = (qx - x[jx]) / (x[jx + 1] - x[jx]), (qy - y[jy]) / (y[jy + 1] - y[jy])
        r = (1 - ty) * ((1 - tx) * v[jy, jx] + tx * v[jy, jx + 1]) + ty * ((1 - tx) * v[jy + 1, jx] + tx * v[jy + 1, jx + 1])
    fuera = ~((qx >= x[0]) & (qx <= x[-1]) & (qy >= y[0]) & (qy <= y[-1]))
    r = np.where(fuera, relleno, r)
    r = np.where(np.isnan(qx) | np.isnan(qy), math.nan, r)
    return normalizar(r.reshape(xq.shape, order="F"))


def _preparar_trapz(args, nombre):
    """Interpreta `(y)`, `(x, y)`, `(y, dim)`, `(x, y, dim)`; devuelve `y` por columnas, `dx` y si hay que transponer.

    Returns:
        Tupla (ym, dx, transpuesta): `ym` con la dimensión de integración en el eje 0, `dx` con la separación
        entre muestras (columna 1-D, o matriz del tamaño de `ym` menos una fila) o None si es unitaria.

    Raises:
        ErrorMatlab: `faltan_argumentos`, `demasiados_argumentos`, `dimensiones` o `no_admitido`.
    """
    if not 1 <= len(args) <= 3:
        raise ErrorMatlab("faltan_argumentos" if not args else "demasiados_argumentos", "Wrong number of arguments.")
    x, dim = None, None
    if len(args) == 1:
        y = numerico(args[0])
    elif len(args) == 3:
        x, y, dim = numerico(args[0]), numerico(args[1]), entero(args[2], "dimension")
    else:
        a, b = numerico(args[0]), numerico(args[1])
        if b.size == 1 and a.size != 1:
            y, dim = a, entero(b, "dimension")
        else:
            x, y = a, b
    if dim is None:
        dim = 2 if y.shape[0] == 1 and y.shape[1] != 1 else 1
    if dim not in (1, 2):
        raise ErrorMatlab("no_admitido", f"{nombre} along dimension {dim} is not supported.")
    ym = y.T if dim == 2 else y
    dx = None
    if x is not None:
        if _es_vector(x) and x.size == ym.shape[0]:
            dx = np.diff(x.ravel()).reshape(-1, 1)
        elif x.shape == y.shape:
            dx = np.diff(x.T if dim == 2 else x, axis=0)
        else:
            raise ErrorMatlab("dimensiones", f"{nombre}: length of X and length of Y along DIM must match.")
    return ym, dx, dim == 2


@matlab("trapz")
def trapz(*args):
    """Integral trapezoidal por columnas (o a lo largo de `dim`): `trapz(y)`, `trapz(x, y)`, `trapz(x, y, dim)`."""
    ym, dx, transpuesta = _preparar_trapz(args, "trapz")
    tramos = (ym[1:] + ym[:-1]) / 2 * (1.0 if dx is None else dx)
    r = tramos.sum(axis=0, keepdims=True)
    return normalizar(r.T if transpuesta else r)


@matlab("cumtrapz")
def cumtrapz(*args):
    """Integral trapezoidal acumulada con la forma de `y`: `cumtrapz(y)`, `cumtrapz(x, y)`, `cumtrapz(x, y, dim)`."""
    ym, dx, transpuesta = _preparar_trapz(args, "cumtrapz")
    tramos = (ym[1:] + ym[:-1]) / 2 * (1.0 if dx is None else dx)
    r = np.vstack([np.zeros((1, ym.shape[1])), np.cumsum(tramos, axis=0)])
    return normalizar(r.T if transpuesta else r)


@matlab("meshgrid", nargout=True)
def meshgrid(x, y=None, nargout=1):
    """Mallas bidimensionales `X` e `Y` a partir de dos vectores (o de uno repetido).

    Raises:
        ErrorMatlab: `no_admitido` si se piden tres salidas.
    """
    if nargout > 2:
        raise ErrorMatlab("no_admitido", "meshgrid with three outputs is not supported.")
    xs = _vector(x, "meshgrid")
    ys = xs if y is None else _vector(y, "meshgrid")
    return _salidas((np.tile(xs, (ys.size, 1)), np.tile(ys.reshape(-1, 1), (1, xs.size))), nargout)


@matlab("logspace")
def logspace(a, b, n=50.0):
    """`n` puntos espaciados logarítmicamente entre 10^a y 10^b; si `b` es pi, el extremo superior es pi."""
    inicio, fin = _real(a, "A"), _real(b, "B")
    puntos = math.floor(_real(n, "N"))
    if fin == math.pi:
        fin = math.log10(math.pi)
    if puntos < 1:
        return normalizar(np.zeros((1, 0)))
    exponentes = np.array([fin]) if puntos == 1 else np.linspace(inicio, fin, puntos)
    return normalizar(10.0 ** exponentes.reshape(1, -1))
