"""Señal: transformada de Fourier, filtros, ventanas, espectros, picos, correlación y remuestreo."""
from __future__ import annotations

import math
import warnings

import numpy as np
import scipy.signal

from heliora.matlab.biblioteca.base import REGISTRO, a_texto, entero, matlab, numerico
from heliora.matlab.biblioteca.celdas import fijar_opciones
from heliora.matlab.biblioteca.lineal import _salidas
from heliora.matlab.biblioteca.numerica import _eje
from heliora.matlab.biblioteca.polinomios import _real, _vector
from heliora.matlab.biblioteca.sistema import _avisar
from heliora.matlab.valores import ErrorMatlab, normalizar


def _vacio(x):
    """Indica si un argumento se omitió o es la matriz vacía."""
    return x is None or isinstance(x, np.ndarray) and x.size == 0


def _positivo(x, nombre, minimo=1):
    """Entero no menor que `minimo`.

    Raises:
        ErrorMatlab: `dominio` si no lo es.
    """
    n = entero(x, nombre)
    if n < minimo or n != numerico(x).item():
        raise ErrorMatlab("dominio", f"{nombre} must be {'a positive' if minimo else 'a nonnegative'} integer.")
    return n


def _por_columnas(x, dim=None):
    """Datos con la dimensión de cálculo en las filas, y si hay que trasponer el resultado.

    Raises:
        ErrorMatlab: `no_admitido` si la dimensión es mayor que 2.
    """
    a = numerico(x)
    eje = _eje(a, None) if dim is None else _positivo(dim, "The dimension") - 1
    if eje > 1:
        raise ErrorMatlab("no_admitido", "Dimensions above 2 are not supported.")
    return (a.T, True) if eje else (a, False)


def _separar(args):
    """Separa los argumentos numéricos de los textos, estos en minúsculas."""
    return [a for a in args if type(a) is not str], [a.lower() for a in args if type(a) is str]


def _un_texto(textos, admitidos):
    """Devuelve la opción presente de `admitidos`, o la primera si no hay ninguna, y la quita de `textos`."""
    elegido = admitidos[0]
    for t in [t for t in textos if t in admitidos]:
        textos.remove(t)
        elegido = t
    return elegido


def _sin_sobrantes(textos, funcion):
    """Exige que no quede ninguna opción sin interpretar."""
    if textos:
        raise ErrorMatlab("no_admitido", f"{funcion}: option '{textos[0]}' is not supported.")


# -- transformada de Fourier ----------------------------------------------------------------------------


def _transformar(funcion, x, n, dim):
    """Aplica una transformada de NumPy por columnas o por la dimensión indicada."""
    a, traspuesta = _por_columnas(x, None if _vacio(dim) else dim)
    n = a.shape[0] if _vacio(n) else _positivo(n, "The transform length", 0)
    if a.size == 0 or n == 0:
        return np.zeros((n, a.shape[1])), traspuesta
    return funcion(a, n, axis=0), traspuesta


@matlab("fft")
def fft(x, n=None, dim=None):
    """Transformada discreta de Fourier; `n` recorta los datos o los completa con ceros."""

    def directa(a, n, axis):
        """Transformada directa; la de datos reales es simétrica conjugada sin error de redondeo."""
        if np.iscomplexobj(a):
            return np.fft.fft(a, n, axis=axis)
        mitad = np.fft.rfft(a, n, axis=axis)
        return np.concatenate([mitad, np.conj(mitad[1:(n + 1) // 2][::-1])])

    y, traspuesta = _transformar(directa, x, n, dim)
    return normalizar(y.T.copy() if traspuesta else y)


@matlab("ifft")
def ifft(x, *args):
    """Transformada inversa.

    `ifft(y, n, dim, 'symmetric')`; da un resultado real si `y` es simétrica conjugada. Con 'symmetric' se
    supone que lo es y solo cuenta la primera mitad.
    """
    numeros, textos = _separar(args)
    simetrica = _un_texto(textos, ("nonsymmetric", "symmetric")) == "symmetric"
    _sin_sobrantes(textos, "ifft")

    def inversa(a, n, axis):
        """Transformada inversa sin el residuo imaginario del redondeo."""
        a = np.vstack([a[:n], np.zeros((max(n - a.shape[0], 0), a.shape[1]))])
        if simetrica:
            return np.fft.irfft(a[:n // 2 + 1], n, axis=axis)
        y = np.fft.ifft(a, n, axis=axis)
        return y.real if np.array_equal(a, np.conj(a[-np.arange(n) % n])) else y

    y, traspuesta = _transformar(inversa, x, *(numeros + [None, None])[:2])
    return normalizar(y.T.copy() if traspuesta else y)


def _desplazar(funcion, x, dim):
    """Aplica `fftshift` o `ifftshift` de NumPy en todas las dimensiones o en la indicada."""
    a = numerico(x)
    eje = None if dim is None else _positivo(dim, "The dimension") - 1
    return normalizar(a.copy() if eje is not None and eje > 1 else np.array(funcion(a, eje)))


@matlab("fftshift")
def fftshift(x, dim=None):
    """Lleva la frecuencia cero al centro."""
    return _desplazar(np.fft.fftshift, x, dim)


@matlab("ifftshift")
def ifftshift(x, dim=None):
    """Deshace `fftshift`."""
    return _desplazar(np.fft.ifftshift, x, dim)


@matlab("nextpow2")
def nextpow2(x):
    """Menor exponente `p` con 2^p ≥ |x|, elemento a elemento."""
    a = np.abs(numerico(x))
    mantisa, exponente = np.frexp(a)
    return normalizar(np.where(np.isfinite(a), exponente - (mantisa == 0.5), a))


# -- ventanas -------------------------------------------------------------------------------------------


def _registrar_ventana(nombre, funcion, periodica):
    """Registra una ventana de SciPy; `periodica` indica si admite la opción 'periodic'."""

    def ventana(n, *opciones):
        """Ventana de `n` puntos, como columna."""
        n = _positivo(n, "The window length", 0)
        textos = [a_texto(o).lower() for o in opciones]
        simetrica = _un_texto(textos, ("symmetric", "periodic") if periodica else ("symmetric",)) == "symmetric"
        _sin_sobrantes(textos, nombre)
        return normalizar(funcion(n, sym=simetrica).reshape(-1, 1))

    ventana.__doc__ = f"Ventana `{nombre}` de `n` puntos, como columna" + ("; admite 'periodic'." if periodica else ".")
    matlab(nombre)(ventana)


for _nombre in ("hann", "hamming", "blackman"):
    _registrar_ventana(_nombre, getattr(scipy.signal.windows, _nombre), True)
_registrar_ventana("rectwin", scipy.signal.windows.boxcar, False)
_registrar_ventana("bartlett", scipy.signal.windows.bartlett, False)
_registrar_ventana("triang", scipy.signal.windows.triang, False)
# `hanning` es la ventana de Hann sin los ceros de los extremos.
_registrar_ventana("hanning", lambda n, sym: scipy.signal.windows.hann(n + 2)[1:-1], False)


@matlab("kaiser")
def kaiser(n, beta=0.5):
    """Ventana de Kaiser de `n` puntos, como columna."""
    n = _positivo(n, "The window length", 0)
    return normalizar(scipy.signal.windows.kaiser(n, _real(beta, "beta")).reshape(-1, 1))


# -- filtros --------------------------------------------------------------------------------------------


def _coeficientes(b, a, funcion):
    """Numerador y denominador como vectores.

    Raises:
        ErrorMatlab: `dominio` si falta alguno o el primer coeficiente del denominador es cero.
    """
    b, a = _vector(b, funcion), _vector(a, funcion)
    if b.size == 0 or a.size == 0 or a[0] == 0:
        raise ErrorMatlab("dominio", f"{funcion}: the first denominator coefficient must be nonzero.")
    return b, a


@matlab("filter", nargout=True)
def filter_(b, a, x, zi=None, dim=None, nargout=1):
    """Filtro digital.

    `[y, zf] = filter(b, a, x, zi, dim)`.

    `zi` y `zf` son los estados inicial y final de los retardos, una columna por señal; un vector `zi` vale
    para todas.

    Raises:
        ErrorMatlab: `dominio` si `a(1)` es cero y `dimensiones` si `zi` no tiene un elemento por retardo.
    """
    b, a = _coeficientes(b, a, "filter")
    datos, traspuesta = _por_columnas(x, dim)
    orden = max(b.size, a.size) - 1
    if _vacio(zi):
        estado = np.zeros((orden, datos.shape[1]))
    else:
        estado = numerico(zi)
        if min(estado.shape) == 1 and estado.size == orden:
            estado = np.repeat(estado.reshape(orden, 1), datos.shape[1], axis=1)
        elif estado.shape != (orden, datos.shape[1]):
            raise ErrorMatlab("dimensiones", "filter: the initial conditions must have length max(length(a), length(b)) - 1.")
    if datos.size == 0:
        return _salidas((numerico(x).copy(), estado.copy()), nargout)
    y, zf = scipy.signal.lfilter(b, a, datos, axis=0, zi=estado)
    return _salidas((y.T.copy() if traspuesta else y, zf), nargout)


@matlab("filtfilt")
def filtfilt(b, a, x):
    """Filtrado hacia delante y hacia atrás, sin desfase.

    Raises:
        ErrorMatlab: `dimensiones` si la señal no tiene más de tres veces el orden del filtro.
    """
    b, a = _coeficientes(b, a, "filtfilt")
    datos, traspuesta = _por_columnas(x)
    borde = max(1, 3 * (max(b.size, a.size) - 1))
    if datos.shape[0] <= borde:
        raise ErrorMatlab("dimensiones", f"filtfilt: data length must be larger than {borde} samples.")
    if b.size == a.size == 1:
        y = datos * (b[0] / a[0]) ** 2
    else:
        y = scipy.signal.filtfilt(b, a, datos, axis=0, padlen=borde)
    return normalizar(y.T.copy() if traspuesta else y)


_BANDAS = {"low": "lowpass", "high": "highpass", "bandpass": "bandpass", "stop": "bandstop"}


def _disenar(nombre, disenador, n, wn, opciones, nargout):
    """Diseña un filtro IIR: coeficientes `[b, a]` o ceros, polos y ganancia `[z, p, k]`.

    Raises:
        ErrorMatlab: `dominio` si el orden o las frecuencias no son válidos y `no_admitido` si se pide `[A, B, C, D]`.
    """
    if nargout > 3:
        raise ErrorMatlab("no_admitido", f"{nombre}: the state-space output is not supported.")
    n, wn = _positivo(n, "The filter order"), _vector(wn, nombre)
    textos = [a_texto(o).lower() for o in opciones]
    analogico = "s" in textos
    textos = [t for t in textos if t != "s"]
    banda = _un_texto(textos, ("bandpass" if wn.size == 2 else "low", *_BANDAS))
    _sin_sobrantes(textos, nombre)
    if wn.size != (2 if banda in ("bandpass", "stop") else 1):
        raise ErrorMatlab("dimensiones", f"{nombre}: the cutoff frequency does not match the filter type '{banda}'.")
    if np.iscomplexobj(wn) or not (wn > 0).all() or not (np.diff(wn) > 0).all() or not analogico and not (wn < 1).all():
        limite = "positive" if analogico else "within the interval (0, 1)"
        raise ErrorMatlab("dominio", f"{nombre}: the cutoff frequencies must be increasing and {limite}.")
    salida = "ba" if nargout < 3 else "zpk"
    r = disenador(n, wn if wn.size > 1 else wn[0], _BANDAS[banda], analogico, salida)
    if salida == "ba":
        b, a = (np.atleast_1d(v) for v in r)
        # SciPy recorta los ceros iniciales de `b` en los filtros analógicos; MATLAB la devuelve tan larga como `a`.
        return _salidas((np.concatenate([np.zeros(a.size - b.size), b]).reshape(1, -1), a.reshape(1, -1)), nargout)
    return _salidas((r[0].reshape(-1, 1), r[1].reshape(-1, 1), float(r[2])), nargout)


@matlab("butter", nargout=True)
def butter(n, wn, *opciones, nargout=1):
    """Filtro de Butterworth.

    `[b, a] = butter(n, Wn, tipo, 's')` o `[z, p, k] = butter(...)`.

    `Wn` va de 0 a 1, con 1 en la frecuencia de Nyquist, o en rad/s con 's' (analógico); con dos frecuencias
    el filtro es paso banda. `tipo` es 'low', 'high', 'bandpass' o 'stop'.
    """
    return _disenar("butter", scipy.signal.butter, n, wn, opciones, nargout)


@matlab("cheby1", nargout=True)
def cheby1(n, rizado, wn, *opciones, nargout=1):
    """Filtro de Chebyshev de tipo I con `rizado` en dB en la banda de paso; lo demás, como `butter`."""
    rizado = _real(rizado, "The passband ripple")
    if not rizado > 0:
        raise ErrorMatlab("dominio", "cheby1: the passband ripple must be positive.")
    return _disenar("cheby1", lambda n, *resto: scipy.signal.cheby1(n, rizado, *resto), n, wn, opciones, nargout)


@matlab("fir1", nargout=True)
def fir1(n, wn, *args, nargout=1):
    """Filtro FIR de orden `n` por ventana: `fir1(n, Wn, tipo, ventana, 'noscale')`.

    Sin tipo es paso bajo, paso banda con dos frecuencias y multibanda ('DC-0') con más. La ventana por omisión
    es la de Hamming. Si la ganancia en Nyquist no es cero y `n` es impar, el orden aumenta en uno.

    Raises:
        ErrorMatlab: `dominio` si las frecuencias no crecen entre 0 y 1; `dimensiones` si la ventana no tiene n+1 elementos.
    """
    n, wn = _positivo(n, "The filter order"), _vector(wn, "fir1")
    numeros, textos = _separar(args)
    escalar = _un_texto(textos, ("scale", "noscale")) == "scale"
    tipo = _un_texto(textos, ("", "low", "bandpass", "dc-0", "high", "stop", "dc-1"))
    _sin_sobrantes(textos, "fir1")
    if wn.size == 0 or np.iscomplexobj(wn) or not (np.diff(np.concatenate([[0], wn, [1]])) > 0).all():
        raise ErrorMatlab("dominio", "fir1: the cutoff frequencies must be increasing and within the interval (0, 1).")
    admitidos = {1: ("", "low", "high"), 2: ("", "bandpass", "stop", "dc-0", "dc-1")}.get(wn.size, ("", "dc-0", "dc-1"))
    if tipo not in admitidos:
        raise ErrorMatlab("dimensiones", f"fir1: the cutoff frequencies do not match the filter type '{tipo}'.")
    primera = tipo in ("low", "stop", "dc-1") or tipo == "" and wn.size == 1
    # Las bandas alternan entre pasar y no pasar.
    if primera == (wn.size % 2 == 0) and n % 2:
        n += 1
        _avisar("signal:fir1:OrderIncreased", "Odd order symmetric FIR filters must have a gain of zero at the Nyquist frequency. "
                                              "The order is being increased by one.")
    ventana = _vector(numeros[0], "fir1") if numeros else scipy.signal.windows.hamming(n + 1)
    if ventana.size != n + 1:
        raise ErrorMatlab("dimensiones", f"fir1: the window must have {n + 1} elements.")
    bordes = np.concatenate([[] if not primera else [0.0], wn, [1.0]])
    k = np.arange(n + 1) - n / 2
    pasos = [(bordes[i], bordes[i + 1]) for i in range(0, bordes.size - 1, 2)]
    b = sum(alto * np.sinc(alto * k) - bajo * np.sinc(bajo * k) for bajo, alto in pasos) * ventana
    if escalar:
        bajo, alto = pasos[0]
        centro = 0.0 if primera else 1.0 if alto == 1 else (bajo + alto) / 2
        b = b / abs(np.exp(-1j * math.pi * centro * np.arange(n + 1)) @ b)
    return _salidas((b.reshape(1, -1), 1.0), nargout)


@matlab("freqz", nargout=True)
def freqz(b, *args, nargout=1):
    """Respuesta en frecuencia.

    `[h, w] = freqz(b, a, n, 'whole')`, `[h, f] = freqz(b, a, n, fs)`.

    `n` es el número de puntos (512) o el vector de frecuencias, en rad/muestra o en Hz si se da `fs`. Sin
    salidas dibuja el módulo en dB y la fase en grados.
    """
    numeros, textos = _separar(args)
    entera = _un_texto(textos, ("half", "whole")) == "whole"
    _sin_sobrantes(textos, "freqz")
    if len(numeros) > 3:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    a, puntos, fs = numeros + [1.0, None, None][len(numeros):]
    b, a = _coeficientes(b, a, "freqz")
    ciclo = 2 * math.pi if fs is None else _frecuencia_de_muestreo(fs)
    puntos = np.array([[512.0]]) if _vacio(puntos) else numerico(puntos)
    if puntos.size == 1:
        n = _positivo(puntos, "The number of points")
        w = (np.arange(n) * (ciclo if entera else ciclo / 2) / n).reshape(-1, 1)
    else:
        w = puntos.copy()
    z = np.exp(-2j * math.pi * w / ciclo)
    with np.errstate(all="ignore"):
        h = np.polyval(b[::-1], z) / np.polyval(a[::-1], z)
    if nargout:
        return _salidas((h, w), nargout)
    f, eje = _eje_de_frecuencias(w, fs)
    with np.errstate(divide="ignore"):
        modulo = 20 * np.log10(np.abs(h))
    for k, datos, rotulo in ((1.0, modulo, "Magnitude (dB)"), (2.0, np.degrees(np.unwrap(np.angle(h.ravel()))), "Phase (degrees)")):
        REGISTRO["subplot"](2.0, 1.0, k)
        _dibujar(f, datos, eje, rotulo)
    return None


# -- espectros ------------------------------------------------------------------------------------------


def _frecuencia_de_muestreo(fs):
    """Frecuencia de muestreo positiva; vacía equivale a 1 Hz."""
    if _vacio(fs):
        return 1.0
    fs = _real(fs, "The sample rate")
    if not 0 < fs < math.inf:
        raise ErrorMatlab("dominio", "The sample rate must be positive.")
    return fs


def _eje_de_frecuencias(w, fs):
    """Frecuencias y rótulo para dibujar: en unidades de π rad/muestra si no hay frecuencia de muestreo."""
    if fs is None:
        return w / math.pi, "Normalized Frequency (×π rad/sample)"
    return w, "Frequency (Hz)"


def _dibujar(x, y, eje_x, eje_y):
    """Dibuja una curva con rejilla y rótulos en los ejes actuales."""
    REGISTRO["plot"](normalizar(np.array(x).reshape(-1, 1)), normalizar(np.array(y).reshape(np.size(x), -1)))
    REGISTRO["grid"]("on")
    REGISTRO["xlabel"](eje_x)
    REGISTRO["ylabel"](eje_y)


def _ventana(ventana, muestras, solape):
    """Ventana de los segmentos de un espectro promediado, y muestras compartidas por dos consecutivos.

    Args:
        ventana: vector, longitud de una ventana de Hamming, o vacío para ocho segmentos.
        muestras: longitud de la señal.
        solape: muestras compartidas, o vacío para la mitad del segmento.

    Raises:
        ErrorMatlab: `dimensiones` si la ventana es más larga que la señal; `dominio` si el solape no es menor que ella.
    """
    solape = None if _vacio(solape) else _positivo(solape, "The overlap", 0)
    if _vacio(ventana):
        largo = int(muestras / 4.5) if solape is None else (muestras + 7 * solape) // 8
        w = scipy.signal.windows.hamming(max(largo, 1))
    else:
        w = _vector(ventana, "The window")
        if w.size == 1:
            w = scipy.signal.windows.hamming(_positivo(float(w[0]), "The window length"))
    if w.size > muestras:
        raise ErrorMatlab("dimensiones", "The window must not be longer than the signal.")
    solape = w.size // 2 if solape is None else solape
    if solape >= w.size:
        raise ErrorMatlab("dominio", "The number of overlapped samples must be less than the window length.")
    return w, solape


def _puntos(nfft, largo):
    """Longitud de la transformada; por omisión, la potencia de dos que cubre el segmento, con 256 como mínimo."""
    if _vacio(nfft):
        return max(256, 2 ** math.ceil(math.log2(largo)))
    if numerico(nfft).size > 1:
        raise ErrorMatlab("no_admitido", "A vector of frequencies is not supported: give the number of points.")
    return _positivo(nfft, "The transform length")


def _transformar_segmentos(segmentos, w, n):
    """Transformada de `n` puntos de cada columna con su ventana; un segmento más largo se pliega sobre sí mismo."""
    s = segmentos * w[:, None]
    if w.size > n:
        s = np.concatenate([s, np.zeros((-w.size % n, s.shape[1]))]).reshape(-1, n, s.shape[1]).sum(axis=0)
    return np.fft.fft(s, n, axis=0)


def _rango(textos, real, funcion):
    """Rango de frecuencias pedido; por omisión, media banda para señales reales."""
    rango = _un_texto(textos, ("onesided" if real else "twosided", "onesided", "twosided", "centered"))
    if rango == "onesided" and not real:
        raise ErrorMatlab("dominio", f"{funcion}: a one-sided spectrum requires a real signal.")
    return rango


def _recortar(y, rango):
    """Filas de una transformada completa que corresponden al rango, y su número de orden de frecuencia."""
    n = y.shape[0]
    if rango == "onesided":
        k = np.arange(n // 2 + 1)
    elif rango == "twosided":
        k = np.arange(n)
    else:
        k = np.arange(n) - (n - 1) // 2
    return y[k % n], k


def _densidad(p, k, n, w, ciclo, rango, tipo):
    """Escala |X|² a densidad espectral o a potencia, con la mitad negativa sumada si el espectro es de media banda."""
    r = p / (ciclo * (w @ w) if tipo == "psd" else w.sum() ** 2)
    if rango == "onesided":
        r[(k > 0) & (2 * k != n)] *= 2
    return r


def _espectro(funcion, x, w, solape, nfft, fs, textos, nargout):
    """Espectro de potencia promediado por segmentos, compartido por `periodogram` y `pwelch`."""
    tipo = _un_texto(textos, ("psd", "power"))
    rango = _rango(textos, not np.iscomplexobj(x), funcion)
    _sin_sobrantes(textos, funcion)
    n, ciclo = _puntos(nfft, w.size), 2 * math.pi if fs is None else _frecuencia_de_muestreo(fs)
    p, avance = 0.0, w.size - solape
    segmentos = (x.shape[0] - solape) // avance
    for i in range(segmentos):
        p = p + np.abs(_transformar_segmentos(x[i * avance:i * avance + w.size], w, n)) ** 2
    p, k = _recortar(p / segmentos, rango)
    p, f = _densidad(p, k, n, w, ciclo, rango, tipo), (k * ciclo / n).reshape(-1, 1)
    if nargout:
        return _salidas((p, f), nargout)
    unidad = "rad/sample" if fs is None else "Hz"
    x, eje = _eje_de_frecuencias(f, fs)
    with np.errstate(divide="ignore"):
        _dibujar(x, 10 * np.log10(p), eje, "Power (dB)" if tipo == "power" else f"Power/frequency (dB/({unidad}))")
    return None


def _senal(x, funcion):
    """Señal, o una por columna, sin vacíos ni valores no finitos.

    Raises:
        ErrorMatlab: `dominio` si está vacía o contiene NaN o infinitos.
    """
    datos, _ = _por_columnas(x)
    if datos.size == 0 or not np.isfinite(datos).all():
        raise ErrorMatlab("dominio", f"{funcion}: the signal must be nonempty and finite.")
    return datos


@matlab("periodogram", nargout=True)
def periodogram(x, *args, nargout=1):
    """Densidad espectral de potencia.

    `[pxx, f] = periodogram(x, ventana, nfft, fs, rango, 'power')`.

    Sin `fs`, las frecuencias van en rad/muestra. El rango es 'onesided', 'twosided' o 'centered'. Sin salidas
    dibuja el espectro en dB.

    Raises:
        ErrorMatlab: `dimensiones` si la ventana y la señal no tienen la misma longitud.
    """
    x = _senal(x, "periodogram")
    numeros, textos = _separar(args)
    if len(numeros) > 3:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    ventana, nfft, fs = numeros + [None] * (3 - len(numeros))
    w = np.ones(x.shape[0]) if _vacio(ventana) else _vector(ventana, "The window")
    if w.size != x.shape[0]:
        raise ErrorMatlab("dimensiones", "periodogram: the window must have as many elements as the signal.")
    return _espectro("periodogram", x, w, 0, nfft, fs, textos, nargout)


@matlab("pwelch", nargout=True)
def pwelch(x, *args, nargout=1):
    """Densidad espectral por el método de Welch.

    `[pxx, f] = pwelch(x, ventana, solape, nfft, fs, rango, 'power')`.

    La ventana es un vector o la longitud de una de Hamming; por omisión hay ocho segmentos con la mitad de
    solape. No se resta la media. Lo demás, como `periodogram`.
    """
    x = _senal(x, "pwelch")
    numeros, textos = _separar(args)
    if len(numeros) > 4:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    ventana, solape, nfft, fs = numeros + [None] * (4 - len(numeros))
    return _espectro("pwelch", x, *_ventana(ventana, x.shape[0], solape), nfft, fs, textos, nargout)


@matlab("spectrogram", nargout=True)
def spectrogram(x, *args, nargout=1):
    """Espectrograma.

    `[s, f, t, ps] = spectrogram(x, ventana, solape, nfft, fs, rango, 'yaxis')`.

    `s` es la transformada de cada segmento, uno por columna; `t`, el centro de cada uno, en segundos o, sin
    `fs`, en muestras/(2π); y `ps`, su densidad espectral. Sin salidas dibuja `ps` en dB como superficie.
    """
    x = _vector(_senal(x, "spectrogram"), "spectrogram")
    numeros, textos = _separar(args)
    if len(numeros) > 4:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    ventana, solape, nfft, fs = numeros + [None] * (4 - len(numeros))
    vertical = _un_texto(textos, ("xaxis", "yaxis")) == "yaxis"
    tipo = _un_texto(textos, ("psd", "power"))
    rango = _rango(textos, not np.iscomplexobj(x), "spectrogram")
    _sin_sobrantes(textos, "spectrogram")
    w, solape = _ventana(ventana, x.size, solape)
    n, ciclo = _puntos(nfft, w.size), 2 * math.pi if fs is None else _frecuencia_de_muestreo(fs)
    inicios = np.arange((x.size - solape) // (w.size - solape)) * (w.size - solape)
    s, k = _recortar(_transformar_segmentos(x[inicios + np.arange(w.size)[:, None]], w, n), rango)
    f = (k * ciclo / n).reshape(-1, 1)
    t = (inicios + w.size / 2).reshape(1, -1) / ciclo
    ps = _densidad(np.abs(s) ** 2, k, n, w, ciclo, rango, tipo)
    if nargout:
        return _salidas((s, f, t, ps), nargout)
    f, eje = _eje_de_frecuencias(f, fs)
    z, tiempo = 10 * np.log10(np.maximum(ps, np.finfo(float).tiny)), "Time (s)"
    if fs is None:
        t, tiempo = t * ciclo, "Samples"
    REGISTRO["surf"](*((t, f, z) if vertical else (f.T, t.T, z.T)))
    REGISTRO["xlabel"](tiempo if vertical else eje)
    REGISTRO["ylabel"](eje if vertical else tiempo)
    return None


# -- análisis en el tiempo ------------------------------------------------------------------------------

_OPCIONES_PICOS = {n.lower(): n for n in ("MinPeakHeight", "MinPeakDistance", "MinPeakProminence", "MinPeakWidth", "MaxPeakWidth",
                                          "Threshold", "NPeaks", "SortStr", "Annotate")}


@matlab("findpeaks", nargout=True)
def findpeaks(y, *args, nargout=1):
    """Máximos locales.

    `[picos, posiciones, anchos, prominencias] = findpeaks(y, x, 'Nombre', valor, ...)`.

    `x` son las posiciones de las muestras o la frecuencia de muestreo. Los extremos finitos no son picos y una
    meseta cuenta por su primera muestra; toda muestra Inf es un pico, con prominencia Inf. El ancho se mide a
    media prominencia. Opciones: `MinPeakHeight`,
    `MinPeakDistance`, `MinPeakProminence`, `MinPeakWidth`, `MaxPeakWidth`, `Threshold`, `NPeaks` y `SortStr`
    ('none', 'ascend' o 'descend'). Sin salidas dibuja la señal y sus picos.

    Raises:
        ErrorMatlab: `dimensiones` si hay menos de tres muestras o `x` no tiene una posición por muestra;
            `dominio` si las posiciones no crecen.
    """
    fila = fila_x = numerico(y).shape[0] == 1
    y = _vector(y, "findpeaks")
    if y.size < 3 or np.iscomplexobj(y):
        raise ErrorMatlab("dimensiones", "findpeaks: the data must be a real vector with at least 3 elements.")
    x = np.arange(1.0, y.size + 1)
    if args and type(args[0]) is not str:
        posiciones, args = args[0], args[1:]
        x = _vector(posiciones, "findpeaks")
        if x.size == 1:
            x = np.arange(y.size) / _frecuencia_de_muestreo(float(x[0]))
        else:
            fila_x = numerico(posiciones).shape[0] == 1
        if x.size != y.size:
            raise ErrorMatlab("dimensiones", "findpeaks: X and Y must have the same number of elements.")
        if not (np.diff(x) > 0).all():
            raise ErrorMatlab("dominio", "findpeaks: X must be strictly increasing.")
    op = fijar_opciones("findpeaks", args, _OPCIONES_PICOS)
    orden = a_texto(op.pop("SortStr", "none")).lower()
    if orden not in ("none", "ascend", "descend"):
        raise ErrorMatlab("dominio", "findpeaks: SortStr must be 'none', 'ascend' or 'descend'.")
    op.pop("Annotate", None)
    op = {k: _positivo(v, k) if k == "NPeaks" else _real(v, k) for k, v in op.items() if not _vacio(v)}

    # Un pico está entre una subida y una bajada, saltando los valores repetidos.
    distintos = np.flatnonzero(np.concatenate([[True], y[1:] != y[:-1]]))
    v = y[distintos]
    i = distintos[1:-1][(v[1:-1] > v[:-2]) & (v[1:-1] > v[2:])]
    i = i[y[i] > op.get("MinPeakHeight", -math.inf)]
    i = i[y[i] - np.maximum(y[i - 1], y[i + 1]) >= op.get("Threshold", 0)]
    i = np.union1d(i, np.flatnonzero(y == math.inf))
    datos = scipy.signal.peak_prominences(y, i)
    with warnings.catch_warnings():
        # Un pico infinito no tiene ancho, y SciPy avisa de ello en la consola del motor.
        warnings.simplefilter("ignore")
        _, _, izquierda, derecha = scipy.signal.peak_widths(y, i, 0.5, datos)
    prominencias, muestras = np.where(y[i] == math.inf, math.inf, datos[0]), np.arange(y.size)
    anchos = np.interp(derecha, muestras, x) - np.interp(izquierda, muestras, x)
    bien = ((prominencias >= op.get("MinPeakProminence", 0)) & (anchos >= op.get("MinPeakWidth", 0))
            & (anchos <= op.get("MaxPeakWidth", math.inf)))
    i, anchos, prominencias = i[bien], anchos[bien], prominencias[bien]
    # Cada pico, del más alto al más bajo, elimina los que tiene a la distancia mínima o menos.
    separacion, quedan = op.get("MinPeakDistance", 0), np.ones(i.size, dtype=bool)
    if separacion > 0:
        for k in np.argsort(-y[i], kind="stable"):
            if quedan[k]:
                quedan &= np.abs(x[i] - x[i[k]]) > separacion
                quedan[k] = True
    elegidos = np.flatnonzero(quedan)
    if orden != "none":
        elegidos = elegidos[np.argsort(y[i[elegidos]] * (1 if orden == "ascend" else -1), kind="stable")]
    elegidos = elegidos[:op.get("NPeaks", y.size)]
    # Alturas y prominencias siguen la orientación de `y`; posiciones y anchos, la de `x`.
    r = [d[elegidos].reshape((1, -1) if tumbada else (-1, 1))
         for d, tumbada in ((y[i], fila), (x[i], fila_x), (anchos, fila_x), (prominencias, fila))]
    if nargout:
        return _salidas(r, nargout)
    REGISTRO["plot"](normalizar(x.reshape(-1, 1)), normalizar(y.reshape(-1, 1)), "-", *((r[1].reshape(-1, 1), r[0].reshape(-1, 1), "v") if elegidos.size else ()))
    return None


@matlab("xcorr", nargout=True)
def xcorr(x, *args, nargout=1):
    """Correlación cruzada.

    `[r, retardos] = xcorr(x, y, maximo, escala)`; sin `y`, la autocorrelación.

    La escala es 'none', 'biased', 'unbiased', 'normalized' o 'coeff' (la misma que 'normalized'). La señal más
    corta se completa con ceros.

    Raises:
        ErrorMatlab: `dimensiones` si las señales no son vectores, o si tienen distinta longitud y se pide escala.
    """
    numeros, textos = _separar(args)
    escala = _un_texto(textos, ("none", "biased", "unbiased", "normalized", "coeff"))
    _sin_sobrantes(textos, "xcorr")
    fila = numerico(x).shape[0] == 1
    x = y = _vector(x, "xcorr")
    if numeros and (len(numeros) > 1 or numerico(numeros[0]).size != 1 or x.size == 1):
        y = _vector(numeros.pop(0), "xcorr")
    if len(numeros) > 1:
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
    n = max(x.size, y.size)
    if min(x.size, y.size) == 0:
        raise ErrorMatlab("dimensiones", "xcorr: the signals must not be empty.")
    if x.size != y.size and escala != "none":
        raise ErrorMatlab("dimensiones", "xcorr: the scale option requires signals of the same length.")
    maximo = n - 1 if not numeros or _vacio(numeros[0]) else _positivo(numeros[0], "The maximum lag", 0)
    r = scipy.signal.correlate(np.pad(x, (0, n - x.size)), np.pad(y, (0, n - y.size)))
    retardos = np.arange(-maximo, maximo + 1)
    dentro = np.abs(retardos) < n
    c = np.zeros(retardos.size, dtype=r.dtype)
    c[dentro] = r[retardos[dentro] + n - 1]
    if escala == "biased":
        c = c / n
    elif escala == "unbiased":
        c = c / np.maximum(n - np.abs(retardos), 1)
    elif escala != "none":
        with np.errstate(all="ignore"):
            c = c / math.sqrt((np.abs(x) ** 2).sum() * (np.abs(y) ** 2).sum())
    return _salidas((c.reshape((1, -1) if fila else (-1, 1)), retardos.reshape(1, -1).astype(float)), nargout)


@matlab("detrend")
def detrend(x, n=1.0, cortes=None):
    """Resta el polinomio de grado `n` (1) ajustado a cada columna; `n` puede ser 'constant' o 'linear'.

    `cortes` son las muestras donde cambia la pendiente de una tendencia lineal, continua en ellas, o un vector
    lógico que las señala.

    Raises:
        ErrorMatlab: `no_admitido` si hay cortes y la tendencia no es lineal, o una opción de texto que no se
            admite; `dominio` si `n` es negativo.
    """
    datos, traspuesta = _por_columnas(x)
    if type(cortes) is str:
        raise ErrorMatlab("no_admitido", f"detrend: option '{cortes}' is not supported.")
    if type(n) is str:
        if n not in ("constant", "linear"):
            raise ErrorMatlab("no_admitido", f"detrend: option '{n}' is not supported.")
        n = float(n == "linear")
    n = _positivo(n, "The polynomial degree", 0)
    if datos.size == 0:
        return normalizar(numerico(x).copy())
    muestras = np.arange(1.0, datos.shape[0] + 1)
    # El ajuste se hace en [-1, 1] para que las potencias altas estén bien condicionadas.
    t = (2 * muestras - datos.shape[0] - 1) / max(datos.shape[0] - 1, 1)
    base = np.vander(t, n + 1)
    if not _vacio(cortes):
        if n != 1:
            raise ErrorMatlab("no_admitido", "detrend: breakpoints are only supported for a linear trend.")
        logicos = np.asarray(cortes)
        if logicos.dtype == bool:
            if logicos.size != muestras.size:
                raise ErrorMatlab("dimensiones", "detrend: logical breakpoints must have as many elements as the data.")
            cortes = muestras[logicos.ravel()].reshape(1, -1)
        base = np.column_stack([base, *(np.maximum(muestras - c, 0) / datos.shape[0] for c in np.unique(_vector(cortes, "detrend")))])
    if np.isfinite(datos).all():
        r = datos - base @ np.linalg.lstsq(base, datos, rcond=None)[0]
    else:
        r = np.column_stack([c - base @ np.linalg.lstsq(base, c, rcond=None)[0] if np.isfinite(c).all() else np.full(c.size, math.nan)
                             for c in datos.T])
    return normalizar(r.T.copy() if traspuesta else r)


@matlab("resample", nargout=True)
def resample(x, p, q, n=10.0, beta=5.0, nargout=1):
    """Cambia la frecuencia de muestreo por p/q.

    `[y, b] = resample(x, p, q, n, beta)`.

    Usa un filtro FIR `b` con ventana de Kaiser de parámetro `beta` y 2·n·max(p, q)+1 coeficientes, y compensa
    su retardo. Fuera de la señal se suponen ceros.

    Raises:
        ErrorMatlab: `dominio` si `p`, `q` o `n` no son enteros positivos.
    """
    p, q, n = _positivo(p, "P"), _positivo(q, "Q"), _positivo(n, "N")
    datos, traspuesta = _por_columnas(x)
    divisor = math.gcd(p, q)
    p, q = p // divisor, q // divisor
    if datos.size == 0 or p == q:
        return _salidas((numerico(x).copy(), 1.0), nargout)
    mayor = max(p, q)
    b = np.sinc(np.arange(-n * mayor, n * mayor + 1) / mayor) * scipy.signal.windows.kaiser(2 * n * mayor + 1, _real(beta, "beta"))
    b /= b.sum()
    y = scipy.signal.resample_poly(datos, p, q, axis=0, window=b)
    return _salidas((y.T.copy() if traspuesta else y, p * b.reshape(1, -1)), nargout)
