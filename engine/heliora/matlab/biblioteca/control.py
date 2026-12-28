"""Control: sistemas lineales, conexiones, respuestas en tiempo y frecuencia, márgenes y realimentación de estados."""
from __future__ import annotations

import math
import warnings

import numpy as np
import scipy.linalg
import scipy.optimize
import scipy.signal

from heliora.lib.control import lugar_raices
from heliora.matlab import sistemas
from heliora.matlab.biblioteca.base import REGISTRO, matlab, numerico
from heliora.matlab.biblioteca.celdas import fijar_opciones
from heliora.matlab.biblioteca.lineal import _salidas
from heliora.matlab.biblioteca.polinomios import _real, _vector
from heliora.matlab.biblioteca.senal import _vacio
from heliora.matlab.biblioteca.sistema import _avisar
from heliora.matlab.sistemas import Sistema, convertir
from heliora.matlab.valores import ErrorMatlab, Estructura, normalizar

# Muestras de una respuesta temporal cuyo vector de tiempos elige la función.
_MUESTRAS, _MUESTRAS_MAXIMAS = 500, 20000
# En discreto el paso es el periodo del modelo: el tope solo protege la memoria.
# shortcut: un asentamiento de más de 5e6 periodos queda cortado; submuestrear por un entero si llega a hacer falta.
_MUESTRAS_DISCRETAS, _MUESTRAS_SIN_ASENTAR = 5_000_000, 1_000_000
# Error relativo de un polo bien condicionado: unas decenas de veces la precisión de la máquina.
_REDONDEO = 1e-14


def _sistema(x, funcion):
    """Exige que el argumento sea un sistema."""
    if not isinstance(x, Sistema):
        raise ErrorMatlab("tipo", f"{funcion}: the first argument must be a tf, zpk or ss model.")
    return x


def _siso(s, funcion):
    """Exige que el sistema tenga una entrada y una salida."""
    if s.forma != (1, 1):
        raise ErrorMatlab("no_admitido", f"{funcion}: select one input and one output of the model with sys(i, j).")
    return s


def _reales(x, nombre):
    """Matriz real de un argumento.

    Raises:
        ErrorMatlab: `no_admitido` si es compleja.
    """
    m = numerico(x)
    if m.dtype.kind == "c":
        raise ErrorMatlab("no_admitido", f"{nombre} must be real.")
    return m.astype(float)


# -- creación y datos -----------------------------------------------------------------------------------


def _periodo(args, funcion):
    """Periodo de muestreo a partir de los argumentos opcionales de un constructor."""
    if not args:
        return 0.0
    if len(args) > 1 or type(args[0]) is str:
        raise ErrorMatlab("no_admitido", f"{funcion}: only the sample time is supported after the data.")
    ts = _real(args[0], "The sample time")
    if not (ts == -1 or 0 <= ts < math.inf):
        raise ErrorMatlab("dominio", "The sample time must be nonnegative, or -1 if unspecified.")
    return ts


def _datos(x, funcion):
    """Vector de coeficientes o raíces, también dentro de una celda de 1×1.

    Raises:
        ErrorMatlab: `no_admitido` si hay varios canales.
    """
    if isinstance(x, np.ndarray) and x.dtype == object:
        if x.size != 1:
            raise ErrorMatlab("no_admitido", f"'{funcion}' models with several inputs or outputs are not supported: use 'ss'.")
        x = x[0, 0]
    x = numerico(x)
    if x.size and min(x.shape) > 1:
        raise ErrorMatlab("dimensiones", f"{funcion}: the data must be vectors.")
    return x.ravel()


def _fiel(s, original, puntos=None, tolerancia=1e-6):
    """Indica si un sistema convertido conserva la respuesta del original en `puntos`, o en otros cercanos a sus polos."""
    if puntos is None:
        p = sistemas.polos(original)
        puntos = np.exp([0.5j, 1j, 2j]) if original.ts else (np.median(np.abs(p)) if p.size and p.any() else 1.0) * np.array([0.3j, 1.1j, 3j])
    a, b = (sistemas.evaluar(x, puntos) for x in (s, original))
    return bool(np.abs(a - b).max() <= tolerancia * np.abs(b).max())


def _de_un_argumento(x, args, tipo):
    """Constructor con un solo dato: conversión, variable `'s'` o `'z'`, o ganancia. Devuelve None en otro caso."""
    if isinstance(x, Sistema):
        if args:
            raise ErrorMatlab("no_admitido", f"{tipo}: a conversion takes no other arguments.")
        r = convertir(x, tipo)
        if x.tipo == "ss" != tipo and not _fiel(r, x):
            _avisar("control:conversion", "The conversion from state space loses accuracy. Keep the model in state space.")
        return r
    if type(x) is str and tipo != "ss":
        ts = _periodo(args, tipo)
        if x in ("z", "q") and not args:
            ts = -1.0
        if x not in ("s", "z", "p", "q") or (x in "zq") != bool(ts):
            raise ErrorMatlab("dominio", f"{tipo}: use {tipo}('s') or {tipo}('z', Ts).")
        return convertir(sistemas.crear_tf([1.0, 0.0], [1.0], ts), tipo)
    return None if args else sistemas.ganancia(_reales(x, "The gain"), tipo, 0.0)


@matlab("tf")
def tf(num, *args):
    """Función de transferencia: `tf(num, den, Ts)`, `tf(sys)`, `tf('s')`, `tf('z', Ts)` o `tf(ganancia)`."""
    if (s := _de_un_argumento(num, args, "tf")) is not None:
        return s
    num, den = (_reales(normalizar(_datos(v, "tf").reshape(1, -1)), "The coefficients").ravel() for v in (num, args[0]))
    return sistemas.crear_tf(num, den, _periodo(args[1:], "tf"))


@matlab("zpk")
def zpk(z, *args):
    """Sistema por ceros, polos y ganancia: `zpk(z, p, k, Ts)`, `zpk(sys)`, `zpk('s')` o `zpk(ganancia)`."""
    if (s := _de_un_argumento(z, args, "zpk")) is not None:
        return s
    if len(args) < 2:
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    return sistemas.crear_zpk(_datos(z, "zpk"), _datos(args[0], "zpk"), _real(args[1], "The gain"), _periodo(args[2:], "zpk"))


@matlab("ss")
def ss(a, *args):
    """Sistema en espacio de estados: `ss(A, B, C, D, Ts)`, `ss(sys)` o `ss(ganancia)`; `D` 0 vale para cualquier tamaño."""
    if (s := _de_un_argumento(a, args, "ss")) is not None:
        return s
    if len(args) < 3:
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    a, b, c, d = (_reales(m, "The matrices").copy() for m in (a, *args[:3]))
    if a.size == 0:
        a, b, c = np.zeros((0, 0)), np.zeros((0, d.shape[1])), np.zeros((d.shape[0], 0))
    if d.size == 1 and not d.any() or d.size == 0:
        d = np.zeros((c.shape[0], b.shape[1]))
    return sistemas.crear_ss(a, b, c, d, _periodo(args[3:], "ss"))


@matlab("tfdata", nargout=True)
def tfdata(s, forma="", nargout=1):
    """Numerador, denominador y periodo de muestreo; con `'v'`, como vectores en lugar de celdas."""
    s = convertir(_sistema(s, "tfdata"), "tf")
    datos = sistemas.coeficientes_alineados(s) if forma == "v" else [s.campo("num"), s.campo("den")]
    return _salidas((*datos, s.ts), nargout)


@matlab("zpkdata", nargout=True)
def zpkdata(s, forma="", nargout=1):
    """Ceros, polos, ganancia y periodo de muestreo; con `'v'`, como vectores en lugar de celdas."""
    s = convertir(_sistema(s, "zpkdata"), "zpk")
    z, p = (normalizar(v.reshape(-1, 1).copy()) for v in s.datos[:2]) if forma == "v" else (s.campo("z"), s.campo("p"))
    return _salidas((z, p, s.datos[2], s.ts), nargout)


@matlab("ssdata", nargout=True)
def ssdata(s, nargout=1):
    """Matrices A, B, C, D y periodo de muestreo; el escalado de los estados de un `tf` o `zpk` es propio de Heliora."""
    s = convertir(_sistema(s, "ssdata"), "ss")
    return _salidas((*(normalizar(m.copy()) for m in s.datos), s.ts), nargout)


# -- conexiones y propiedades ---------------------------------------------------------------------------


@matlab("series")
def series(a, b):
    """Conexión en serie: la salida de `a` entra en `b`."""
    return sistemas.multiplicar(b, _alguno(a, b, "series"))


@matlab("parallel")
def parallel(a, b):
    """Conexión en paralelo."""
    return sistemas.sumar(_alguno(a, b, "parallel"), b)


def _alguno(a, b, funcion):
    """Devuelve `a` tras exigir que alguno de los dos operandos sea un sistema."""
    if not isinstance(b, Sistema):
        _sistema(a, funcion)
    return a


@matlab("feedback")
def feedback(g, h, signo=-1.0):
    """Lazo cerrado de `g` con `h` en la realimentación; `signo` 1 para realimentación positiva."""
    signo = _real(signo, "The feedback sign")
    if signo not in (-1, 1):
        raise ErrorMatlab("dominio", "The feedback sign must be 1 or -1.")
    return sistemas.realimentar(_alguno(g, h, "feedback"), h, signo)


def _columna(x):
    """Vector columna en la forma canónica."""
    return normalizar(np.array(x).reshape(-1, 1))


@matlab("pole")
def pole(s):
    """Polos del sistema."""
    return _columna(sistemas.polos(_sistema(s, "pole")))


@matlab("zero", nargout=True)
def zero(s, nargout=1):
    """Ceros invariantes del sistema y ganancia de su forma factorizada."""
    z = _columna(sistemas.ceros(_sistema(s, "zero")))
    return z if nargout < 2 else (z, convertir(s, "zpk").datos[2])


def _estable(s):
    """Indica si todos los polos están en la región de estabilidad."""
    p = sistemas.polos(s)
    return bool(np.all(np.abs(p) < 1 if s.ts else p.real < 0))


@matlab("isstable")
def isstable(s):
    """Indica si el sistema es estable."""
    return _estable(_sistema(s, "isstable"))


def _en_un_punto(s, x):
    """Matriz de la función de transferencia en un punto complejo."""
    return normalizar(sistemas.evaluar(s, [x])[:, :, 0].copy())


@matlab("dcgain")
def dcgain(s):
    """Ganancia estática."""
    return _en_un_punto(_sistema(s, "dcgain"), 1.0 if s.ts else 0.0)


@matlab("evalfr")
def evalfr(s, x):
    """Función de transferencia en un punto complejo."""
    if numerico(x).size != 1:
        raise ErrorMatlab("dimensiones", "evalfr: the point must be a scalar.")
    return _en_un_punto(_sistema(s, "evalfr"), numerico(x).item())


@matlab("minreal")
def minreal(s, tolerancia=None):
    """Realización mínima: cancela los polos con ceros a menos de `tolerancia`, o quita los estados sobrantes.

    Por omisión, 1.5e-8 para cancelar raíces y 1e-10 para los estados, una vez equilibradas las matrices.
    """
    s = _sistema(s, "minreal")
    if tolerancia is not None:
        tolerancia = _real(tolerancia, "The tolerance")
    if s.tipo == "ss":
        a, b, c, d = s.datos
        a, b, c = _alcanzable(*sistemas.equilibrar(a, b, c), tolerancia or 1e-10)
        a, c, b = (m.T for m in _alcanzable(a.T, c.T, b.T, tolerancia or 1e-10))
        return Sistema("ss", (a, b, c, d), s.ts)
    z, p, k = convertir(s, "zpk").datos
    return convertir(sistemas.crear_zpk(*sistemas.cancelar(z, p, tolerancia or 1.5e-8), k, s.ts), s.tipo)


def _alcanzable(a, b, c, tolerancia):
    """Parte del sistema que la entrada puede mover."""
    q, nuevos = np.zeros((len(a), 0)), b / (np.linalg.norm(b) or 1.0)
    while nuevos.size and q.shape[1] < len(a):
        nuevos = nuevos - q @ (q.T @ nuevos)
        u, s, _ = np.linalg.svd(nuevos, full_matrices=False)
        k = q.shape[1]
        # Normalizar un resto pequeño amplifica su componente a lo largo de q: se ortogonaliza de nuevo.
        q = np.linalg.qr(np.hstack([q, u[:, s > tolerancia][:, : len(a) - k]]))[0]
        u = q[:, k:]
        nuevos = a @ u / (np.linalg.norm(a) or 1.0)
    return q.T @ a @ q, q.T @ b, c @ q


# -- respuestas temporales ------------------------------------------------------------------------------


def _separar_sistemas(args, funcion):
    """Separa los sistemas, cada uno con su estilo de línea, de los argumentos restantes."""
    lista, resto = [], []
    for x in args:
        if isinstance(x, Sistema):
            lista.append([x, None])
        elif type(x) is str and lista and not resto:
            lista[-1][1] = x
        else:
            resto.append(x)
    if not lista:
        _sistema(None, funcion)
    return lista, resto


def _uno(lista, funcion):
    """Único sistema de una llamada con salidas."""
    if len(lista) > 1 or lista[0][1] is not None:
        raise ErrorMatlab("dominio", f"{funcion}: only one model and no line style are accepted with output arguments.")
    return lista[0][0]


def _libre(m, x, paso, n, discreto):
    """Estados `x` del sistema autónomo de matriz `m` en `n` instantes, uno por columna.

    Cada pasada duplica las muestras conocidas al avanzar todas a la vez.
    """
    avance = m if discreto else scipy.linalg.expm(m * paso)
    r = x.reshape(-1, 1)
    while r.shape[1] < n:
        r = np.hstack([r, avance @ r])
        avance = avance @ avance
    return r[:, :n]


def _responder(s, entrada, tipo, t0, paso, n):
    """Respuesta de un `ss` a un escalón o un impulso en una entrada: salidas y estados, una fila por instante."""
    a, b, c, d = s.datos
    b, d = b[:, [entrada]], d[:, [entrada]]
    orden, discreto = len(a), bool(s.ts)
    if tipo == "step":
        m, x = np.block([[a, b], [np.zeros((1, orden)), np.full((1, 1), float(discreto))]]), np.append(np.zeros(orden), 1.0)
    elif discreto:
        # El impulso tiene área uno: dura un periodo y su altura es el inverso.
        m, x = np.block([[a, b], [np.zeros((1, orden + 1))]]), np.append(np.zeros(orden), 1 / abs(s.ts))
    else:
        m, x, d = a, b.ravel(), np.zeros_like(d)
    with np.errstate(all="ignore"):
        if t0:
            x = np.linalg.matrix_power(m, round(t0 / paso)) @ x if discreto else scipy.linalg.expm(m * t0) @ x
        x = _libre(m, x, paso, n, discreto)
        y = c @ x[:orden] + (d @ x[orden:] if len(x) > orden else 0)
    return y.T, x[:orden].T


def _integradores(s):
    """Integradores de un `tf` discreto: multiplicidad de `z = 1` en el denominador, salvo redondeo. En otra forma, 0.

    Al factorizar el denominador, esa raíz se desplaza más de lo que muestra después el condicionamiento del `ss`.
    """
    if s.tipo != "tf" or not s.ts:
        return 0
    c, m = s.datos[1], 0
    grado = np.arange(c.size)[::-1]
    while m < c.size - 1 and abs(c.sum()) <= 4 * c.size * np.finfo(float).eps * np.abs(c).sum():
        c, m = c * (grado - m), m + 1
    return m


def _polos_en_s(s, integradores=0):
    """Polos en el plano s de un `ss`, con los integradores en cero y las oscilaciones sin amortiguar sin parte real.

    El redondeo dispersa m integradores en un círculo cuyo radio crece como su raíz m-ésima, pero apenas mueve su media.
    Un grupo de polos es de integradores si ni su radio ni su media superan el error que corresponde a su
    condicionamiento. Los polos discretos en `z = 0` no tienen equivalente y se omiten.

    Args:
        s: sistema en espacio de estados.
        integradores: los que ya se conocen por la forma de partida del modelo.
    """
    ts, n = abs(s.ts), len(s.datos[0])
    if not n:
        return np.zeros(0, dtype=complex)
    # La permutación dejaría sin escalar el acoplamiento de una cascada, que falsea la norma y el condicionamiento.
    a = scipy.linalg.matrix_balance(s.datos[0] - (np.eye(n) if ts else 0), permute=False)[0]
    t, q = scipy.linalg.schur(a, output="complex")
    polos, norma = np.diag(t), max(np.linalg.norm(t), 1e-300)
    d = polos.copy()

    def error(grupo):
        """Error relativo de la media de los polos de las posiciones indicadas."""
        s = scipy.linalg.lapack.ztrsen(np.isin(np.arange(n), grupo), t, q, job="E", lwork=n * n)[4]
        return _REDONDEO / max(s, 1e-300)

    orden = np.argsort(np.abs(d))
    radios = np.append(np.abs(d[orden]) / norma, math.inf)
    d[orden[:integradores]] = 0
    for m in range(np.count_nonzero(radios < 1e-2), integradores, -1):
        # Un grupo que no se separa del polo siguiente no tiene un condicionamiento propio.
        if radios[m] >= 10 * radios[m - 1]:
            grupo, e = orden[:m], error(orden[:m])
            if radios[m - 1] <= e ** (1 / m) and abs(polos[grupo].mean()) <= e * norma:
                d[grupo] = 0
                break
    with np.errstate(divide="ignore"):
        p = np.log1p(d) / ts if ts else d
    for i in np.flatnonzero(np.abs(p.real) < 1e-4 * np.abs(p)):
        if abs(p[i].real) * (ts or 1.0) <= error([i]) * norma:
            p[i] = 1j * p[i].imag
    return p[np.isfinite(p)]


def _rejilla(s, fin, muestras):
    """Paso y número de muestras hasta `fin`, con veinte por ciclo de la oscilación más rápida en tiempo continuo."""
    ts = abs(s.ts)
    if ts:
        return ts, int(min(fin / ts * (1 + 1e-12), _MUESTRAS_DISCRETAS)) + 1
    ciclos = fin * np.abs(sistemas.polos(s).imag).max(initial=0.0) / (2 * math.pi)
    n = int(min(max(muestras, 20 * ciclos), max(muestras, _MUESTRAS_MAXIMAS)))
    return fin / n, n + 1


def _horizonte(s, tipo, muestras, banda, fraccion=1e-3, integradores=0):
    """Paso y número de muestras de una respuesta cuyo vector de tiempos no se indica.

    La respuesta se da por asentada cuando su error baja de `fraccion` del máximo y, si se indica, de `banda`.
    """
    p, ts = _polos_en_s(s, integradores), abs(s.ts)
    # En discreto, a menos de 1e-10 de z = 1 la constante de tiempo supera con mucho el máximo de muestras.
    nulo = 1e-10 / ts if ts else 0.0
    crece, lento = p.real.max(initial=0.0), np.abs(p.real[p.real < -nulo]).min(initial=math.inf)
    lentos = np.abs(p[np.abs(p) > nulo]).min(initial=math.inf)
    # Cada polo discreto en cero o cerca de él puede retrasar la respuesta un periodo.
    minimo = (10 + len(s.datos[0])) * ts
    if crece > nulo:
        fin = 7 / crece
    elif (np.abs(p.real) <= nulo).any():
        fin = max(20 / lento, 60 / lentos if lentos < math.inf else 10 * (ts or 1.0))
    else:
        # Los polos repetidos retrasan el asentamiento tanto más cuantos más son.
        fin = (20 + 2 * len(s.datos[0])) / lento if lento < math.inf else 0.0 if ts else 1.0
    if ts and (crece > nulo or (np.abs(p.real) <= nulo).any()):
        # Unos integradores que los coeficientes de un `tf` ya no conservan parecen polos muy lentos.
        fin = min(fin, _MUESTRAS_SIN_ASENTAR * ts)
    paso, n = _rejilla(s, fin + minimo, muestras)
    if crece > nulo or lento == math.inf:
        return paso, n
    # Puede asentarse mucho antes de lo que indica el polo más lento: se recorta a lo que se mueve.
    ultimo = 0
    for j in range(s.forma[1]):
        y = _responder(s, j, tipo, 0.0, paso, n)[0]
        error = np.abs(y - y[-1])
        mueve = np.flatnonzero((error > np.minimum(fraccion * error.max(axis=0), banda)).any(axis=1))
        ultimo = max(ultimo, mueve[-1] + 1 if mueve.size else 0)
    return _rejilla(s, max(1.2 * ultimo * paso, minimo), muestras) if ultimo else (paso, n)


def _instantes(s, t, tipo, integradores):
    """Instante inicial, paso y número de muestras de la respuesta.

    Args:
        s: sistema en espacio de estados.
        t: None, instante final, o vector equiespaciado.
        tipo: `'step'` o `'impulse'`.
        integradores: los que se conocen por la forma de partida del modelo.

    Raises:
        ErrorMatlab: `dominio` si el vector no es válido para el sistema.
    """
    ts = abs(s.ts)
    if _vacio(t):
        return 0.0, *_horizonte(s, tipo, _MUESTRAS, math.inf, integradores=integradores)
    t = _vector(t, "The time vector")
    if t.size == 1:
        if not 0 < t[0] < math.inf:
            raise ErrorMatlab("dominio", "The final time must be positive.")
        if ts and t[0] / ts > _MUESTRAS_DISCRETAS:
            raise ErrorMatlab("dominio", f"The final time needs more than {_MUESTRAS_DISCRETAS} samples.")
        return 0.0, *_rejilla(s, t[0], _MUESTRAS)
    paso = _paso_uniforme(t, ts)
    if t[0] < 0:
        raise ErrorMatlab("dominio", "The time vector must not start before 0.")
    return t[0], paso, t.size


def _paso_uniforme(t, ts):
    """Paso de un vector de tiempos.

    Raises:
        ErrorMatlab: `dominio` si no es creciente y equiespaciado, o no coincide con el periodo de muestreo `ts`.
    """
    paso = (t[-1] - t[0]) / (t.size - 1) if t.size > 1 else ts
    if not (math.isfinite(paso) and paso > 0) or np.abs(np.diff(t) - paso).max(initial=0.0) > 1e-3 * paso:
        raise ErrorMatlab("dominio", "The time vector must be increasing and evenly spaced.")
    if ts and abs(paso - ts) > 1e-6 * ts:
        raise ErrorMatlab("dominio", "The time step must match the sample time of the model.")
    return paso


def _respuesta_temporal(args, tipo, titulo, nargout):
    """Respuesta al escalón o al impulso: salidas `[y, t, x]`, o la gráfica si no se piden."""
    lista, resto = _separar_sistemas(args, tipo)
    if len(resto) > 1:
        raise ErrorMatlab("no_admitido", f"{tipo}: only the final time or the time vector is supported after the models.")
    t = resto[0] if resto else None
    curvas = []
    for s, estilo in lista:
        integradores, s = _integradores(s), convertir(s, "ss")
        t0, paso, n = _instantes(s, t, tipo, integradores)
        tiempos = t0 + paso * np.arange(n)
        if nargout:
            _uno(lista, tipo)
            if s.forma[1] > 1:
                raise ErrorMatlab("no_admitido", f"{tipo}: select one input of the model with sys(:, j) to get its response.")
            y, x = _responder(s, 0, tipo, t0, paso, n)
            return _salidas((normalizar(y), _columna(tiempos), normalizar(x)), nargout)
        curvas.append((s, estilo, tiempos, [_responder(s, j, tipo, t0, paso, n)[0] for j in range(s.forma[1])]))
    _dibujar_canales(curvas, titulo)
    return None


def _dibujar_canales(curvas, titulo):
    """Dibuja respuestas temporales, con unos ejes por cada par de salida y entrada."""
    salidas, entradas = curvas[0][0].forma
    for s, *_ in curvas:
        sistemas._dimensiones(s.forma == (salidas, entradas))
    for i in range(salidas):
        for j in range(entradas):
            if salidas * entradas > 1:
                REGISTRO["subplot"](float(salidas), float(entradas), float(i * entradas + j + 1))
            trazos = []
            for s, estilo, t, y in curvas:
                x, v = (np.repeat(t, 2)[1:], np.repeat(y[j][:, i], 2)[:-1]) if s.ts else (t, y[j][:, i])
                trazos += [_columna(x), _columna(v), *([estilo] if estilo else [])]
            REGISTRO["plot"](*trazos)
            _rotular(titulo if not i else None, "Time (seconds)" if i == salidas - 1 else None, "Amplitude" if not j else None)


def _rotular(titulo, eje_x, eje_y):
    """Pone la rejilla y los rótulos que no son None en los ejes actuales."""
    REGISTRO["grid"]("on")
    for orden, texto in (("title", titulo), ("xlabel", eje_x), ("ylabel", eje_y)):
        if texto:
            REGISTRO[orden](texto)


@matlab("step", nargout=True)
def step(*args, nargout=1):
    """Respuesta al escalón, o su gráfica para uno o varios sistemas si no se piden salidas.

    `[y, t, x] = step(sys, t)`; `t` es el instante final o un vector equiespaciado.
    """
    return _respuesta_temporal(args, "step", "Step Response", nargout)


@matlab("impulse", nargout=True)
def impulse(*args, nargout=1):
    """Respuesta al impulso, o su gráfica; no incluye el impulso de una transmisión directa.

    `[y, t, x] = impulse(sys, t)`.
    """
    return _respuesta_temporal(args, "impulse", "Impulse Response", nargout)


@matlab("lsim", nargout=True)
def lsim(s, u, t=None, *args, nargout=1):
    """Respuesta a una entrada cualquiera.

    `[y, t, x] = lsim(sys, u, t, x0, metodo)`. Entre muestras la entrada es lineal (`'foh'`) o constante (`'zoh'`); sin
    método, constante si alguna salta más del 75 % de su recorrido.
    """
    metodo = args[-1].lower() if args and type(args[-1]) is str else None
    resto = args[:-1] if metodo else args
    if len(resto) > 1 or metodo not in (None, "zoh", "foh"):
        raise ErrorMatlab("no_admitido", "lsim: use lsim(sys, u, t, x0, method) with method 'zoh' or 'foh'.")
    s = convertir(_sistema(s, "lsim"), "ss")
    a, b, c, d = s.datos
    u = _reales(u, "The input")
    u = u.reshape(-1, 1) if d.shape[1] == 1 and min(u.shape) == 1 else u
    if _vacio(t) and s.ts:
        t = abs(s.ts) * np.arange(len(u))
    elif _vacio(t):
        raise ErrorMatlab("faltan_argumentos", "lsim: the time vector is required for continuous-time models.")
    else:
        t = _vector(t, "The time vector")
    if u.shape != (t.size, d.shape[1]):
        raise ErrorMatlab("dimensiones", "lsim: the input must have as many rows as time samples and one column per input.")
    x = np.zeros(len(a)) if not resto or _vacio(resto[0]) else _vector(resto[0], "The initial state")
    if x.size != len(a):
        raise ErrorMatlab("dimensiones", "lsim: the initial state must have one element per state.")
    if s.ts:
        _paso_uniforme(t, abs(s.ts))
        avance, actual, siguiente = a, b, np.zeros_like(b)
    else:
        if metodo is None:
            metodo = "zoh" if (np.abs(np.diff(u, axis=0)).max(axis=0, initial=0.0) > 0.75 * np.ptp(u, axis=0)).any() else "foh"
        avance, actual, siguiente = _retener(a, b, _paso_uniforme(t, 0.0) if t.size > 1 else 1.0, metodo)
    estados = np.empty((t.size, len(a)))
    entradas = u @ actual.T
    entradas[:-1] += u[1:] @ siguiente.T
    with np.errstate(all="ignore"):
        for k in range(t.size):
            estados[k] = x
            x = avance @ x + entradas[k]
        y = estados @ c.T + u @ d.T
    if nargout:
        return _salidas((normalizar(y), _columna(t), normalizar(estados)), nargout)
    # La entrada se dibuja a trazos junto a cada salida.
    for i in range(y.shape[1]):
        if y.shape[1] > 1:
            REGISTRO["subplot"](float(y.shape[1]), 1.0, float(i + 1))
        REGISTRO["plot"](_columna(t), _columna(y[:, i]), _columna(t), normalizar(u), "--")
        _rotular(None if i else "Linear Simulation Results", "Time (seconds)" if i == y.shape[1] - 1 else None, "Amplitude")
    return None


def _exponencial(a):
    """Exponencial de una matriz, sin redondeo en las entradas que son cero por su estructura.

    En una cadena de integradores, ese redondeo los movería del origen.
    """
    alcance = (a != 0) | np.eye(len(a), dtype=bool)
    for _ in range(len(a).bit_length()):
        alcance = alcance @ alcance
    return np.where(alcance, scipy.linalg.expm(a), 0.0)


def _retener(a, b, paso, metodo):
    """Matrices de `x+ = f x + g0 u + g1 u+` para una entrada constante o lineal entre muestras."""
    n, m = b.shape
    bloque = np.zeros((n + 2 * m, n + 2 * m))
    bloque[:n, :n], bloque[:n, n:n + m], bloque[n:n + m, n + m:] = a * paso, b * paso, np.eye(m)
    e = _exponencial(bloque)
    f, g0, g1 = e[:n, :n], e[:n, n:n + m], e[:n, n + m:]
    return (f, g0, np.zeros_like(g0)) if metodo == "zoh" else (f, g0 - g1, g1)


@matlab("stepinfo")
def stepinfo(*args):
    """Características de la respuesta al escalón: `stepinfo(sys)` o `stepinfo(y, t, yfinal, yinicial)`.

    Opciones `'SettlingTimeThreshold'` (0.02) y `'RiseTimeLimits'` ([0.1 0.9]).
    """
    i = next((i for i, x in enumerate(args) if type(x) is str), len(args))
    op = fijar_opciones("stepinfo", args[i:], {n.lower(): n for n in ("SettlingTimeThreshold", "RiseTimeLimits")})
    datos = args[:i]
    if not datos:
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    inicial, umbral = 0.0, _real(op.get("SettlingTimeThreshold", 0.02), "SettlingTimeThreshold")
    if not 0 < umbral < 1:
        raise ErrorMatlab("dominio", "SettlingTimeThreshold must be between 0 and 1.")
    if isinstance(datos[0], Sistema):
        s = convertir(_siso(datos[0], "stepinfo"), "ss")
        if not _estable(s):
            return _caracteristicas(None)
        final = dcgain(s)
        paso, n = _horizonte(s, "step", 5000, abs(final) * umbral / 10 or math.inf, min(1e-3, umbral / 10))
        y, x = _responder(s, 0, "step", 0.0, paso, n)
        y, t = y.ravel(), paso * np.arange(n)
    else:
        y = _vector(datos[0], "The response")
        t = _vector(datos[1], "The time vector") if len(datos) > 1 and not _vacio(datos[1]) else np.arange(1.0, y.size + 1)
        if t.size != y.size or not y.size:
            raise ErrorMatlab("dimensiones", "stepinfo: the response and the time vector must have the same length.")
        final = _real(datos[2], "The final value") if len(datos) > 2 and not _vacio(datos[2]) else float(y[-1])
        inicial = _real(datos[3], "The initial value") if len(datos) > 3 else 0.0
    limites = op.get("RiseTimeLimits")
    limites = np.array([0.1, 0.9]) if limites is None else _vector(limites, "RiseTimeLimits")
    if limites.size != 2 or not 0 <= limites[0] < limites[1] <= 1:
        raise ErrorMatlab("dominio", "RiseTimeLimits must be two increasing values between 0 and 1.")
    if isinstance(datos[0], Sistema) and not s.ts and n > 1:
        y, t = _afinar(s, y, x, t, final, umbral, limites)
    return _caracteristicas((y, t, final, inicial), umbral, limites)


def _afinar(s, y, x, t, final, umbral, limites):
    """Intercala muestras exactas en los pasos donde se miden las características de un sistema continuo.

    Args:
        s: sistema continuo en espacio de estados, de una entrada y una salida.
        y: respuesta al escalón en los instantes `t`, equiespaciados.
        x: estados en esos instantes, una fila por instante.
        t: instantes.
        final: valor final.
        umbral: fracción de la banda de asentamiento.
        limites: fracciones del valor final entre las que se mide la subida.

    Returns:
        Respuesta e instantes, con las muestras nuevas en su sitio.
    """
    cruces, picos = [], []
    if final:
        cruces = [int(np.argmax(y / final >= nivel)) - 1 for nivel in limites]
    error = np.abs(y - final)
    for banda in (umbral * error.max(), umbral * abs(final)):
        cruces += list(np.flatnonzero(error > banda)[-1:])
    for v in (y, -y):
        maximos = np.flatnonzero((v[1:-1] >= v[:-2]) & (v[1:-1] > v[2:])) + 1
        if maximos.size:
            # El primero y los más altos: el muestreo puede invertir el orden de picos casi iguales.
            altos = maximos[v[maximos] >= v[maximos].max() - 0.02 * np.ptp(v)]
            for k in (maximos[0], *altos[np.argsort(-v[altos])][:20]):
                picos += [k - 1, k]
    a, b, c, d = s.datos
    orden = len(a)
    m = np.block([[a, b[:, :1]], [np.zeros((1, orden + 1))]])
    instantes, valores = [t], [y]
    # Un cruce puede caer en un tramo exponencial y exige más resolución que la cima de un pico.
    for pasos, dobles in ((cruces, 10), (picos, 6)):
        k = np.unique([i for i in pasos if 0 <= i < t.size - 1]).astype(int)
        if not k.size:
            continue
        h = (t[1] - t[0]) / 2 ** dobles
        avance = scipy.linalg.expm(m * h)
        estados = np.vstack([x[k].T, np.ones(k.size)])[None]
        for _ in range(dobles):
            estados = np.concatenate([estados, avance @ estados])
            avance = avance @ avance
        instantes.append((t[k] + h * np.arange(1, 2 ** dobles)[:, None]).ravel())
        valores.append((c @ estados[1:, :orden] + d[:, :1]).ravel())
    instantes, valores = np.concatenate(instantes), np.concatenate(valores)
    en_orden = np.argsort(instantes, kind="stable")
    return valores[en_orden], instantes[en_orden]


def _caracteristicas(datos, umbral=0.02, limites=(0.1, 0.9)):
    """Estructura de `stepinfo`; con `datos` None, la de un sistema inestable."""
    nombres = ("RiseTime", "TransientTime", "SettlingTime", "SettlingMin", "SettlingMax", "Overshoot", "Undershoot", "Peak", "PeakTime")
    r = Estructura.fromkeys(nombres, math.nan)
    if datos is None or not (np.isfinite(datos[0]).all() and math.isfinite(datos[2])):
        r["Peak"] = r["PeakTime"] = math.inf
        return r
    y, t, final, inicial = datos
    error, salto = np.abs(y - final), final - inicial

    def asentar(banda):
        """Instante desde el que el error no sale de la banda; NaN si no entra."""
        fuera = np.flatnonzero(error > banda)
        if not fuera.size:
            return 0.0
        k = fuera[-1]
        if k + 1 == t.size:
            return math.nan
        # El cruce se interpola sobre la señal, que puede atravesar la banda entera entre dos muestras.
        borde = final + math.copysign(banda, y[k] - final)
        return float(t[k] + (t[k + 1] - t[k]) * (borde - y[k]) / (y[k + 1] - y[k]))

    r["TransientTime"] = asentar(umbral * error.max())
    desde = 0
    if salto:
        r["SettlingTime"] = asentar(umbral * abs(salto))
        norma = (y - inicial) / salto
        cruces = []
        for nivel in limites:
            k = int(np.argmax(norma >= nivel)) if (norma >= nivel).any() else None
            desde = y.size if k is None else k
            cruces.append(math.nan if k is None else float(t[k]) if not k else
                          float(t[k - 1] + (t[k] - t[k - 1]) * (nivel - norma[k - 1]) / (norma[k] - norma[k - 1])))
        r["RiseTime"] = cruces[1] - cruces[0]
        r["Overshoot"], r["Undershoot"] = max(0.0, 100 * float(norma.max() - 1)), max(0.0, -100 * float(norma.min()))
    else:
        r["RiseTime"], se_mueve = 0.0, error.max() > 0
        r["Overshoot"] = r["Undershoot"] = math.inf if se_mueve else 0.0
    if desde < y.size:
        r["SettlingMin"], r["SettlingMax"] = float(y[desde:].min()), float(y[desde:].max())
    k = int(np.argmax(np.abs(y - inicial)))
    r["Peak"], r["PeakTime"] = float(abs(y[k] - inicial)), float(t[k])
    return r


# -- respuesta en frecuencia ----------------------------------------------------------------------------


def _puntos_de(s, w):
    """Puntos del plano complejo que corresponden a unas frecuencias."""
    return np.exp(1j * w * abs(s.ts)) if s.ts else 1j * w


def _frecuencias(lista, w):
    """Frecuencias de una gráfica: las indicadas, o un barrido que cubre los polos y ceros de los sistemas.

    Args:
        lista: sistemas.
        w: None, celda `{wmin, wmax}`, o vector.
    """
    if isinstance(w, np.ndarray) and w.dtype != object and w.size:
        w = _vector(w, "The frequencies")
        if not (np.isfinite(w).all() and (w >= 0).all()):
            raise ErrorMatlab("dominio", "The frequencies must be finite and nonnegative.")
        return w
    if type(w) is float:
        return _frecuencias(lista, np.array([[w]]))
    propias = []
    for s in lista:
        r = np.concatenate([sistemas.polos(s), sistemas.ceros(s) if s.forma[0] == s.forma[1] else []])
        if s.ts:
            with np.errstate(divide="ignore"):
                r = np.log(r[r != 0]) / abs(s.ts)
        r = np.abs(r)
        # En un `ss` denso, los ceros en el infinito pueden salir finitos y enormes: no deben ocultar los polos. Sin
        # `D`, allí la respuesta es solo redondeo y no cuentan en el barrido; con `D`, pueden ser ceros del modelo.
        tope = np.linalg.norm(s.datos[0]) or math.inf if s.tipo == "ss" and not s.ts else math.inf
        r = r[r > 1e-8 * min(r.max(initial=0.0), tope)]
        propias.append(r if tope < math.inf and s.datos[3].any() else r[r <= 1e8 * tope])
    propias = np.concatenate(propias)
    nyquist = min((math.pi / abs(s.ts) for s in lista if s.ts), default=math.inf)
    if isinstance(w, np.ndarray) and w.size == 2:
        menor, mayor = (_real(x, "The frequency limits") for x in w.ravel())
        if not 0 < menor < mayor < math.inf:
            raise ErrorMatlab("dominio", "The frequency limits must be positive and increasing.")
    else:
        menor = 10.0 ** (math.floor(math.log10(propias.min(initial=min(1.0, nyquist) if not propias.size else math.inf))) - 1)
        # En discreto el barrido llega siempre a la frecuencia de Nyquist.
        mayor = 10.0 ** (math.ceil(math.log10(propias.max(initial=0.0) or 1.0)) + 1) if nyquist == math.inf else nyquist
    mayor = min(mayor, nyquist)
    menor = min(menor, mayor / 10)
    # Junto a cada polo o cero la respuesta puede tener un pico más estrecho que el paso del barrido.
    cerca = np.outer(propias, 1 + np.concatenate([-np.logspace(-6, -1, 16), [0.0], np.logspace(-6, -1, 16)])).ravel()
    n = int(60 * math.log10(mayor / menor)) + 1
    return np.unique(np.concatenate([np.geomspace(menor, mayor, n), cerca[(cerca > menor) & (cerca < mayor)]]))


def _fase(s, w, h):
    """Fase continua en grados de la respuesta `h` de un sistema de una entrada y una salida.

    La rama es la suma de las fases de los factores: en tiempo continuo, de 0 a 90° por cada cero del semiplano
    izquierdo y de 180 a 90° por cada uno del derecho, con el signo contrario los polos.
    """
    z, p, k = convertir(s, "zpk").datos

    def suma(raices):
        """Suma de las fases de los factores, cada una sin saltos."""
        if s.ts:
            giro = w[:, None] * abs(s.ts)
            fuera = np.abs(raices) > 1
            lejos = np.where(fuera, raices, 1)
            return np.where(fuera, np.angle(-lejos) % (2 * math.pi) + np.angle(1 - np.exp(1j * giro) / lejos),
                            giro + np.angle(1 - raices * np.exp(-1j * giro))).sum(axis=1)
        giro = np.arctan2(w[:, None] - raices.imag, np.abs(raices.real))
        return np.where(raices.real > 1e-10 * np.abs(raices), math.pi - giro, giro).sum(axis=1)

    fase, rama = np.degrees(np.angle(h)), np.degrees(suma(z) - suma(p)) + (180 if k < 0 else 0)
    return fase + 360 * np.round((rama - fase) / 360)


def _bode_de(s, w):
    """Módulo y fase en grados de un sistema de una entrada y una salida."""
    h = sistemas.evaluar(s, _puntos_de(s, w)).ravel()
    return np.abs(h), _fase(s, w, h)


@matlab("bode", nargout=True)
def bode(*args, nargout=1):
    """Diagrama de Bode, o su gráfica para uno o varios sistemas si no se piden salidas.

    `[mag, fase, w] = bode(sys, w)`; `w` es un vector o `{wmin, wmax}`. Las salidas son columnas: Heliora no tiene matrices de tres dimensiones.
    """
    lista, w = _leer_frecuencias(args, "bode")
    if nargout:
        s = _siso(_uno(lista, "bode"), "bode")
        return _salidas((*map(_columna, _bode_de(s, w)), _columna(w)), nargout)
    _dibujar_bode(lista, w, "Bode Diagram")
    return None


def _leer_frecuencias(args, funcion):
    """Sistemas de una llamada y frecuencias en las que se evalúan."""
    lista, resto = _separar_sistemas(args, funcion)
    if len(resto) > 1:
        raise ErrorMatlab("no_admitido", f"{funcion}: only the frequencies are supported after the models.")
    return lista, _frecuencias([s for s, _ in lista], resto[0] if resto else None)


def _dibujar_bode(lista, w, titulo):
    """Dibuja módulo y fase, en unos ejes por salida y entrada, de sistemas del mismo tamaño."""
    salidas, entradas = lista[0][0].forma
    for i in range(salidas):
        for j in range(entradas):
            modulos, fases = [], []
            for s, estilo in lista:
                sistemas._dimensiones(s.forma == (salidas, entradas))
                hasta = w[w <= math.pi / abs(s.ts) * (1 + 1e-9)] if s.ts else w
                modulo, fase = _bode_de(sistemas.canal(s, i, j), hasta)
                with np.errstate(divide="ignore"):
                    modulo = 20 * np.log10(modulo)
                for trazos, v in ((modulos, modulo), (fases, fase)):
                    trazos += [_columna(hasta), _columna(v), *([estilo] if estilo else [])]
            for k, trazos, rotulo in ((0, modulos, "Magnitude (dB)"), (1, fases, "Phase (deg)")):
                REGISTRO["subplot"](2.0 * salidas, float(entradas), float((2 * i + k) * entradas + j + 1))
                REGISTRO["semilogx"](*trazos)
                _rotular(titulo if not i and not k else None, "Frequency (rad/s)" if k and i == salidas - 1 else None, rotulo if not j else None)


@matlab("nyquist", nargout=True)
def nyquist(*args, nargout=1):
    """Diagrama de Nyquist, o su gráfica, también con las frecuencias negativas.

    `[re, im, w] = nyquist(sys, w)`.
    """
    lista, w = _leer_frecuencias(args, "nyquist")
    if nargout:
        h = sistemas.evaluar(_siso(_uno(lista, "nyquist"), "nyquist"), _puntos_de(lista[0][0], w)).ravel()
        return _salidas((_columna(h.real), _columna(h.imag), _columna(w)), nargout)
    trazos, visibles = [], [-1.0, 0.0]
    for s, estilo in lista:
        h = sistemas.evaluar(_siso(s, "nyquist"), _puntos_de(s, w)).ravel()
        h = np.concatenate([np.conj(h[::-1]), [math.nan], h])
        trazos += [_columna(h.real), _columna(h.imag), *([estilo] if estilo else [])]
        visibles.append(h[np.isfinite(h)])
    REGISTRO["plot"](*trazos, -1.0, 0.0, "r+")
    # Un polo en el eje imaginario lleva la curva al infinito: se encuadra la zona del punto crítico.
    h = np.concatenate([np.atleast_1d(v) for v in visibles])
    p = np.concatenate([sistemas.polos(s) for s, _ in lista])
    if (np.abs(np.abs(p) - 1 if lista[0][0].ts else p.real) < 1e-6 * np.maximum(1.0, np.abs(p))).any():
        h = h[np.abs(h) <= 5]
        ancho = 1.1 * max(np.abs(h.real).max(), np.abs(h.imag).max())
        REGISTRO["xlim"](np.array([[-ancho, ancho]]))
        REGISTRO["ylim"](np.array([[-ancho, ancho]]))
    _rotular("Nyquist Diagram", "Real Axis", "Imaginary Axis")
    return None


def _con_integrador(s):
    """Indica si un sistema de una entrada y una salida tiene un polo en la frecuencia cero.

    El criterio depende de la forma del modelo: las raíces calculadas no separan un integrador que el redondeo ha
    dispersado de unos polos lentos, ni siempre lo sitúan en su sitio.
    """
    origen = 1.0 if s.ts else 0.0
    if s.tipo == "ss":
        a, b, c, _ = s.datos
        v = np.linalg.svd(sistemas.equilibrar(a - origen * np.eye(len(a)), b, c)[0], compute_uv=False)
        return bool(v.size) and bool(v[-1] <= 20 * len(a) * np.finfo(float).eps * max(v[0], origen))
    if s.tipo == "tf" and s.ts:
        den = s.datos[1]
        return bool(abs(den.sum()) <= 4 * den.size * np.finfo(float).eps * np.abs(den).sum())
    p = sistemas.polos(s)
    lejos = (p - origen)[np.argsort(np.abs(p - origen))] / max(np.abs(p).max(initial=0.0), 1e-300)
    if not s.ts:
        return bool((np.abs(lejos) <= 10 * np.finfo(float).eps).any())
    # Al factorizar, m integradores se dispersan alrededor de z = 1 como la raíz m-ésima del redondeo, pero su media
    # apenas se mueve; la de unos polos lentos, sí.
    return any(abs(lejos[m - 1]) <= 1e-12 ** (1 / m) and abs(lejos[:m].mean()) <= 1e-12 for m in range(1, p.size + 1))


def _hasta_ganancia_uno(s, w):
    """Amplía un barrido hasta donde el módulo pasa por 1, sin superar en discreto la frecuencia de Nyquist."""
    z, p, _ = convertir(s, "zpk").datos
    origen, lenta = (1.0, w[0] * abs(s.ts)) if s.ts else (0.0, w[0])
    h = np.abs(sistemas.evaluar(s, _puntos_de(s, w[[0, -1]]))[0, 0])
    tramos = [w]
    for i, exponente in ((0, (np.abs(p - origen) < lenta).sum() - (np.abs(z - origen) < lenta).sum()), (1, 0 if s.ts else p.size - z.size)):
        if not exponente or not 0 < h[i] < math.inf:
            continue
        cruce = w[-i] * h[i] ** (1 / float(exponente))
        if cruce > w[-1] or cruce < w[0]:
            tramos.append(np.geomspace(w[-i], cruce * (10 if i else 0.1), 200))
    # Con la ganancia estática muy próxima a 1 el cruce queda por debajo del barrido, donde no hay pendiente.
    # Con un integrador, el valor en la frecuencia cero es redondeo.
    if not _con_integrador(s) and (abs(sistemas.evaluar(s, [origen])[0, 0, 0]) - 1) * (h[0] - 1) < 0:
        tramos.append(np.geomspace(w[0] * 1e-6, w[0], 200))
    w = np.unique(np.concatenate(tramos))
    return w[w <= math.pi / abs(s.ts)] if s.ts else w


@matlab("margin", nargout=True)
def margin(s, nargout=1):
    """Márgenes de ganancia y de fase, y sus frecuencias, o su gráfica.

    `[Gm, Pm, Wcg, Wcp] = margin(sys)`. De varios cruces se toma la ganancia más próxima a 1 y la fase más próxima a 0.
    """
    s = _siso(_sistema(s, "margin"), "margin")
    w = _hasta_ganancia_uno(s, _frecuencias([s], None))

    def respuesta(x):
        """Respuesta en una frecuencia."""
        return complex(sistemas.evaluar(s, _puntos_de(s, np.array([x])))[0, 0, 0])

    def cruces(funcion, w=w):
        """Frecuencias de un barrido en las que cambia de signo una función de la respuesta."""
        h = sistemas.evaluar(s, _puntos_de(s, w)).ravel()
        with np.errstate(all="ignore"):
            v = funcion(h)
        cambia = np.flatnonzero(np.isfinite(v[:-1]) & np.isfinite(v[1:]) & (v[:-1] * v[1:] < 0))
        return [*w[v == 0], *(scipy.optimize.brentq(lambda x: float(funcion(np.array([respuesta(x)]))[0]), w[i], w[i + 1], xtol=1e-14 * w[i], rtol=1e-14)
                              for i in cambia)]

    fases = [((math.degrees(np.angle(respuesta(x))) + 360) % 360 - 180, x) for x in cruces(lambda h: np.log(np.abs(h)))]
    # En la frecuencia cero y en la de Nyquist la respuesta es real sin que cambie de signo la parte imaginaria.
    # Los cruces de ganancia cuentan también: la respuesta puede ser real en todo un tramo.
    claras = w
    if s.tipo == "tf" and s.ts:
        # Con varios integradores, junto a z = 1 la parte imaginaria puede ser menor que su redondeo: allí no tiene signo.
        x, h = _puntos_de(s, w), sistemas.evaluar(s, _puntos_de(s, w)).ravel()
        with np.errstate(all="ignore"):
            ruido = sum(np.finfo(float).eps * np.abs(v).sum() / np.abs(np.polyval(v, x)) for v in s.datos)
            claras = w[~((ruido > 1e-6) & (np.abs(h.imag) <= ruido * np.abs(h)))]
    candidatas = [*cruces(np.imag, claras), *(x for _, x in fases), *([math.pi / abs(s.ts)] if s.ts else [])]
    # Con un integrador, en la frecuencia cero solo queda redondeo.
    if not _con_integrador(s):
        candidatas.append(0.0)
    ganancias = [(1 / abs(h), x) for x in candidatas if math.isfinite(abs(h := respuesta(x))) and h.real < 0 and abs(h.imag) <= 1e-6 * abs(h)]
    gm, wcg = min(ganancias, key=lambda c: abs(math.log(c[0])), default=(math.inf, math.nan))
    pm, wcp = min(fases, key=lambda c: abs(c[0]), default=(math.inf, math.nan))
    try:
        estable = _estable(sistemas.realimentar(s, 1.0))
    except ErrorMatlab:
        # El lazo algebraico es singular: la ganancia instantánea es -1.
        estable = False
    if not estable:
        _avisar("control:margin", "The closed-loop system is unstable.")
    if nargout:
        return _salidas((gm, pm, float(wcg), float(wcp)), nargout)
    db = 20 * math.log10(gm) if gm < math.inf else gm
    _dibujar_bode([(s, None)], w, f"Gm = {db:.3g} dB (at {wcg:.3g} rad/s), Pm = {pm:.3g} deg (at {wcp:.3g} rad/s)")
    return None


@matlab("rlocus", nargout=True)
def rlocus(s, k=None, nargout=1):
    """Lugar de las raíces, con una fila por rama y una columna por ganancia, o su gráfica.

    `[r, k] = rlocus(sys, k)`.
    """
    s = convertir(_siso(_sistema(s, "rlocus"), "rlocus"), "tf")
    num, den = s.datos
    if num.size > den.size:
        raise ErrorMatlab("no_admitido", "rlocus: models with more zeros than poles are not supported.")
    if _vacio(k):
        k = _ganancias(num, den)
    else:
        k = _vector(k, "The gains")
    r = lugar_raices(num, den, k)[1].T
    if nargout:
        return _salidas((normalizar(r), normalizar(k.reshape(1, -1).copy())), nargout)
    trazos = [x for rama in r for x in (_columna(rama.real), _columna(rama.imag))]
    z, p, _ = convertir(s, "zpk").datos
    for puntos, marca in ((p, "rx"), (z, "ro")):
        trazos += [_columna(puntos.real), _columna(puntos.imag), marca] if puntos.size else []
    if trazos:
        REGISTRO["plot"](*trazos)
    unidad = "" if s.ts else " (seconds⁻¹)"
    _rotular("Root Locus", "Real Axis" + unidad, "Imaginary Axis" + unidad)
    return None


def _ganancias(num, den):
    """Ganancias para dibujar el lugar de las raíces, con los puntos en los que dos ramas se encuentran."""
    z, p = np.roots(num), np.roots(den)
    exceso, radio = p.size - z.size, max(np.abs(np.concatenate([z, p])).max(initial=0.0), 1.0)
    # Con esta ganancia las ramas que van al infinito se alejan unas cinco veces el tamaño de la figura.
    mayor = (5 * radio) ** exceso * abs(den[0] / num[0]) if num.any() else 1.0
    encuentros = np.roots(np.polysub(np.polymul(np.polyder(num), den), np.polymul(num, np.polyder(den))))
    with np.errstate(all="ignore"):
        k = -np.polyval(den, encuentros) / np.polyval(num, encuentros)
    k = k.real[np.isfinite(k) & (np.abs(k.imag) <= 1e-6 * np.abs(k))]
    mayor = max(mayor, 1.5 * k.max(initial=0.0)) if exceso else 1e3 * max(mayor, k.max(initial=0.0))
    return np.unique(np.concatenate([[0.0], np.geomspace(1e-6 * mayor, mayor, 400), k[(k > 0) & (k < mayor)]]))


# -- diseño ---------------------------------------------------------------------------------------------


@matlab("c2d")
def c2d(s, ts, metodo="zoh"):
    """Sistema discreto equivalente con periodo `ts`; métodos `'zoh'`, `'foh'`, `'impulse'` y `'tustin'`."""
    s, ts = _sistema(s, "c2d"), _real(ts, "The sample time")
    if s.ts:
        raise ErrorMatlab("dominio", "c2d: the model is already discrete.")
    if not 0 < ts < math.inf:
        raise ErrorMatlab("dominio", "The sample time must be positive.")
    if type(metodo) is not str or metodo.lower() not in ("zoh", "foh", "impulse", "tustin"):
        raise ErrorMatlab("no_admitido", "c2d: the supported methods are 'zoh', 'foh', 'impulse' and 'tustin'.")
    metodo = metodo.lower()
    if s.tipo != "ss":
        d = _discretizar_raices(convertir(s, "zpk"), ts, metodo)
        r = convertir(d, s.tipo)
        # Con muestreo rápido los coeficientes pierden la precisión junto a z = 1, a la escala de los polos. Es un
        # límite del formato: se devuelve el modelo y se avisa.
        p = d.datos[1]
        # Un 10 % por encima de cada polo: sobre uno de la circunferencia unidad la respuesta no es finita.
        puntos = np.exp(1.1j * np.abs(np.log(p[(p != 0) & (p != 1)])))
        puntos = puntos if (p == 1).any() else np.append(puntos, 1.0)
        if s.tipo == "tf" and puntos.size and not _fiel(r, d, puntos, 1e-2):
            _avisar("control:c2d", "The discrete tf model is inaccurate at this sample time. Convert the model to ss or zpk first.")
        return r
    a, b, c, d = s.datos
    if metodo == "tustin":
        lado = np.eye(len(a)) - a * ts / 2
        if np.linalg.matrix_rank(lado) < len(a):
            raise ErrorMatlab("dominio", "c2d: the model has a pole at 2/Ts.")
        i = np.linalg.inv(lado)
        datos = i @ (np.eye(len(a)) + a * ts / 2), i @ b * ts, c @ i, d + c @ i @ b * ts / 2
    elif metodo == "impulse":
        e = _exponencial(a * ts)
        datos = e, e @ b * ts, c, d + c @ b * ts
    else:
        # Con la entrada lineal entre muestras se toma como estado x - g1·u, que no depende de la entrada siguiente.
        f, g0, g1 = _retener(a, b, ts, metodo)
        datos = f, g0 + f @ g1, c, d + c @ g1
    return Sistema("ss", datos, ts)


def _discretizar_raices(s, ts, metodo):
    """Discretiza un `zpk` llevando cada polo a su valor exacto, sin pasar por los valores propios de una matriz."""
    z, p, k = s.datos
    if metodo == "tustin":
        lado = 2 / ts
        if (p == lado).any():
            raise ErrorMatlab("dominio", "c2d: the model has a pole at 2/Ts.")
        # La segunda forma lleva un integrador exactamente a z = 1; la primera, -2/Ts exactamente a z = 0.
        zd, pd = (np.where(np.abs(r) > lado / 2, (lado + r) / (lado - r), 1 + 2 * r / (lado - r)) for r in (z[z != lado], p))
        # Los ceros en el infinito pasan a z = -1; uno en 2/Ts pasa al infinito.
        zd = np.append(zd, np.full(max(p.size - z.size, 0), -1.0))
        pd = np.append(pd, np.full(max(z.size - p.size, 0), -1.0))
        ganancia = k * np.prod(np.where(z == lado, -2 * lado, lado - z)) / np.prod(lado - p)
        return sistemas.crear_zpk(zd, pd, float(np.real(ganancia)), ts)
    d = c2d(convertir(s, "ss"), ts, metodo)
    zd, pd = sistemas.ceros(d), np.exp(p * ts)
    lejos = 2 * max(np.abs(np.append(zd, pd)).max(initial=0.0), 0.5)
    ganancia = _en_un_punto(d, lejos) * np.prod(lejos - pd) / np.prod(lejos - zd) if k else 0.0
    r = sistemas.crear_zpk(zd, pd, float(np.real(ganancia)), ts)
    if not _fiel(r, d):
        raise ErrorMatlab("dominio", "c2d: the sample time is too small for a tf or zpk model of this order. Convert it to ss first.")
    return r


def _realimentacion(a, b, nombre):
    """Matrices A y B de un problema de realimentación de estados."""
    a, b = _reales(a, "A").copy(), _reales(b, "B").copy()
    if a.shape[0] != a.shape[1] or b.shape[0] != a.shape[0] or not a.size:
        raise ErrorMatlab("dimensiones", f"{nombre}: A must be square and B must have as many rows as A.")
    if not (np.isfinite(a).all() and np.isfinite(b).all()):
        raise ErrorMatlab("dominio", f"{nombre}: the matrices must be finite.")
    return a, b


@matlab("lqr", nargout=True)
def lqr(*args, nargout=1):
    """Regulador cuadrático `u = -K·x`.

    `[K, S, P] = lqr(A, B, Q, R, N)` o `lqr(sys, Q, R, N)`. `S` resuelve la ecuación de Riccati y `P` son los polos del lazo cerrado.
    """
    discreto = False
    if args and isinstance(args[0], Sistema):
        s = convertir(args[0], "ss")
        args, discreto = (*s.datos[:2], *args[1:]), bool(s.ts)
    if len(args) not in (4, 5):
        raise ErrorMatlab("faltan_argumentos", "lqr: use lqr(A, B, Q, R, N) or lqr(sys, Q, R, N).")
    a, b = _realimentacion(*args[:2], "lqr")
    q, r = (_reales(m, n) for m, n in zip(args[2:4], "QR", strict=True))
    n = _reales(args[4], "N") if len(args) > 4 and not _vacio(args[4]) else np.zeros(b.shape)
    if q.shape != a.shape or r.shape != (b.shape[1],) * 2 or n.shape != b.shape:
        raise ErrorMatlab("dimensiones", "lqr: the sizes of Q, R and N do not match those of A and B.")
    if not all(np.allclose(m, m.T, rtol=0, atol=1e-10 * np.abs(m).max()) for m in (q, r)):
        raise ErrorMatlab("dominio", "lqr: Q and R must be symmetric.")
    peso = np.block([[q, n], [n.T, r]])
    if np.linalg.eigvalsh(r).min() <= 0 or np.linalg.eigvalsh(peso).min() < -1e-10 * np.abs(peso).max():
        raise ErrorMatlab("dominio", "lqr: R must be positive definite and [Q N; N' R] positive semidefinite.")
    resolver = scipy.linalg.solve_discrete_are if discreto else scipy.linalg.solve_continuous_are
    try:
        x = resolver(a, b, q, r, s=n)
    except np.linalg.LinAlgError:
        raise ErrorMatlab("dominio", "lqr: no stabilizing solution: check that (A, B) is stabilizable and that Q penalizes "
                          "the modes on the stability boundary.") from None
    k = np.linalg.solve(r + b.T @ x @ b, b.T @ x @ a + n.T) if discreto else np.linalg.solve(r, b.T @ x + n.T)
    return _salidas((normalizar(k), normalizar(x), _columna(np.linalg.eigvals(a - b @ k))), nargout)


@matlab("place")
def place(a, b, p):
    """Ganancia `K` que lleva los polos de `A - B·K` a `p`; con varias entradas, la de asignación más robusta que se halla."""
    a, b = _realimentacion(a, b, "place")
    p = sistemas.conjugar(numerico(p))
    if p.size != len(a):
        raise ErrorMatlab("dimensiones", "place: there must be one pole per state.")
    if _alcanzable(*sistemas.equilibrar(a, b, np.zeros((1, len(a)))), 1e-12)[0].shape != a.shape:
        raise ErrorMatlab("dominio", "place: the pair (A, B) is not controllable.")
    try:
        if b.shape[1] == 1:
            if np.unique(p).size < p.size:
                raise ValueError
            k = _asignar(a, b, p)
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                k = np.real(scipy.signal.place_poles(a, b, p).gain_matrix)
    except ValueError:
        raise ErrorMatlab("dominio", "place: a pole cannot be repeated more times than the rank of B.") from None
    logrados = list(np.linalg.eigvals(a - b @ k))
    for x in sorted(p, key=abs, reverse=True):
        cercano = logrados.pop(int(np.argmin(np.abs(np.array(logrados) - x))))
        if x and abs(cercano - x) > 0.1 * abs(x):
            _avisar("control:place", "Some closed-loop poles are more than 10% off from the desired location.")
            break
    return normalizar(k.copy())


def _asignar(a, b, p):
    """Ganancia, única con una entrada, que lleva los polos de un par controlable a `p`.

    Aplica la fórmula de Ackermann en la forma de Hessenberg, donde la matriz de controlabilidad es triangular y no
    hace falta formarla ni invertirla.
    """
    q, r = np.linalg.qr(b, mode="complete")
    h, giro = scipy.linalg.hessenberg(q.T @ a @ q, calc_q=True)
    fila = np.eye(len(a))[-1].astype(complex)
    for i, x in zip(range(len(a) - 1, -1, -1), p):
        fila = (fila @ h - x * fila) / (h[i, i - 1] if i else r[0, 0])
    return np.real(fila @ (q @ giro).T).reshape(1, -1)


@matlab("ctrb")
def ctrb(a, b=None):
    """Matriz de controlabilidad de `(A, B)` o de un sistema."""
    a, b = _realimentacion(*(convertir(a, "ss").datos[:2] if isinstance(a, Sistema) else (a, b)), "ctrb")
    bloques = [b]
    for _ in range(len(a) - 1):
        bloques.append(a @ bloques[-1])
    return normalizar(np.hstack(bloques))


@matlab("obsv")
def obsv(a, c=None):
    """Matriz de observabilidad de `(A, C)` o de un sistema."""
    a, c = convertir(a, "ss").datos[::2] if isinstance(a, Sistema) else (_reales(a, "A"), _reales(c, "C"))
    m = ctrb(a.T.copy(), c.T.copy())
    return normalizar(m.T.copy()) if isinstance(m, np.ndarray) else m
