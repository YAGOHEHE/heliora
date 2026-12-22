"""Operadores aritméticos, relacionales y lógicos, rangos y concatenación."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab import sistemas
from heliora.matlab.contexto import ceder, ceder_hijos
from heliora.matlab.sistemas import Sistema
from heliora.matlab.valores import (
    MAX_ELEMENTOS,
    ErrorMatlab,
    Estructuras,
    clase_de,
    como_matriz,
    normalizar,
)

_EPS = float(np.finfo(float).eps)


def _numerico(x, simbolo):
    """Valor numérico listo para NumPy: lógicos y caracteres promocionan a double."""
    t = type(x)
    if t is float or t is complex:
        return x
    if t is bool:
        return float(x)
    if t is str:
        return como_matriz(x)
    if isinstance(x, np.ndarray) and x.dtype.kind != "O":
        return x.astype(np.float64) if x.dtype.kind == "b" else x
    raise ErrorMatlab("tipo", f"Operator '{simbolo}' is not supported for operands of type '{clase_de(x)}'.")


def _es_escalar(x):
    """Indica si un valor numérico preparado es un escalar (o una matriz 1×1)."""
    return type(x) is float or type(x) is complex or x.size == 1


def _elemento(simbolo, funcion):
    """Crea un operador elemento a elemento con expansión implícita."""

    def operar(a, b):
        a, b = _numerico(a, simbolo), _numerico(b, simbolo)
        try:
            return normalizar(funcion(a, b))
        except ValueError:
            raise ErrorMatlab("dimensiones", "Arrays have incompatible sizes for this operation.") from None

    return operar


def suma(a, b):
    """Operador `+`."""
    if type(a) is float and type(b) is float:
        return a + b
    if isinstance(a, Sistema) or isinstance(b, Sistema):
        return sistemas.sumar(a, b)
    return _suma(a, b)


def resta(a, b):
    """Operador `-`."""
    if type(a) is float and type(b) is float:
        return a - b
    if isinstance(a, Sistema) or isinstance(b, Sistema):
        return sistemas.sumar(a, sistemas.negar(b) if isinstance(b, Sistema) else menos(b))
    return _resta(a, b)


def por(a, b):
    """Operador `.*`."""
    if type(a) is float and type(b) is float:
        return a * b
    return _por(a, b)


def rdiv(a, b):
    """Operador `./`."""
    if type(a) is float and type(b) is float and b != 0.0:
        return a / b
    return _rdiv(a, b)


def _potencia(a, b):
    """Potencia elemento a elemento; una base negativa con exponente no entero da resultado complejo."""
    if type(a) is not complex and type(b) is not complex and np.any(np.less(a, 0)) \
            and not np.all(np.equal(np.mod(b, 1), 0)):
        a = np.asarray(a, dtype=np.complex128)
    return np.power(a, b)


_suma = _elemento("+", np.add)
_resta = _elemento("-", np.subtract)
_por = _elemento(".*", np.multiply)
_rdiv = _elemento("./", np.divide)
ldiv = _elemento(".\\", lambda a, b: np.divide(b, a))
pot = _elemento(".^", _potencia)
igual = _elemento("==", np.equal)
distinto = _elemento("~=", np.not_equal)
menor = _elemento("<", np.less)
mayor = _elemento(">", np.greater)
menor_igual = _elemento("<=", np.less_equal)
mayor_igual = _elemento(">=", np.greater_equal)
y_ = _elemento("&", lambda a, b: np.logical_and(a, b))
o_ = _elemento("|", lambda a, b: np.logical_or(a, b))


def mtimes(a, b):
    """Operador `*`: producto matricial, o producto elemento a elemento si un operando es escalar."""
    if isinstance(a, Sistema) or isinstance(b, Sistema):
        return sistemas.multiplicar(a, b)
    a, b = _numerico(a, "*"), _numerico(b, "*")
    if _es_escalar(a) or _es_escalar(b):
        return normalizar(np.multiply(a, b))
    if a.shape[1] != b.shape[0]:
        raise ErrorMatlab("dimensiones", "Incorrect dimensions for matrix multiplication. Check that the number of "
                          "columns in the first matrix matches the number of rows in the second matrix.")
    return normalizar(a @ b)


def mldivide(a, b):
    """Operador de división izquierda: solución de `a x = b` (mínimos cuadrados si no es cuadrado)."""
    a, b = _numerico(a, "\\"), _numerico(b, "\\")
    if _es_escalar(a):
        return ldiv(a, b)
    b = como_matriz(b)
    if a.shape[0] != b.shape[0]:
        raise ErrorMatlab("dimensiones", "Matrix dimensions must agree.")
    try:
        if a.shape[0] == a.shape[1]:
            return normalizar(np.linalg.solve(a, b))
    except np.linalg.LinAlgError:
        return normalizar(np.full((a.shape[1], b.shape[1]), np.inf))
    return normalizar(np.linalg.lstsq(a, b, rcond=None)[0])


def mrdivide(a, b):
    """Operador `/`: resuelve `x b = a`; con `b` escalar divide elemento a elemento."""
    if isinstance(a, Sistema) or isinstance(b, Sistema):
        return sistemas.dividir(a, b)
    a, b = _numerico(a, "/"), _numerico(b, "/")
    if _es_escalar(b):
        return rdiv(a, b)
    return normalizar(np.asarray(mldivide(como_matriz(b).T, como_matriz(a).T)).T.copy())


def mpower(a, b):
    """Operador `^`: potencia escalar, o potencia entera de una matriz cuadrada."""
    if isinstance(a, Sistema):
        return sistemas.potencia(a, b)
    a, b = _numerico(a, "^"), _numerico(b, "^")
    if _es_escalar(a) and _es_escalar(b):
        return pot(a, b)
    n = np.asarray(b).ravel()[0] if _es_escalar(b) else math.nan
    if isinstance(a, np.ndarray) and a.shape[0] == a.shape[1] and np.isreal(n) and float(np.real(n)).is_integer():
        return normalizar(np.linalg.matrix_power(a, int(np.real(n))).copy())
    raise ErrorMatlab("dimensiones", "Incorrect dimensions for raising a matrix to a power. Check that the matrix is "
                      "square and the power is a scalar. To perform elementwise matrix powers, use '.^'.")


def menos(x):
    """Operador prefijo `-`."""
    if type(x) is float:
        return -x
    if isinstance(x, Sistema):
        return sistemas.negar(x)
    return normalizar(np.negative(_numerico(x, "-")))


def mas(x):
    """Operador prefijo `+`; no devuelve memoria del operando."""
    x = _numerico(x, "+")
    return x if type(x) is float or type(x) is complex else normalizar(x.copy())


def no_(x):
    """Operador `~`."""
    if type(x) is bool:
        return not x
    return normalizar(np.logical_not(_numerico(x, "~")))


def transpuesta(x):
    """Operador `.'`."""
    if isinstance(x, np.ndarray):
        copia = x.T.copy()
        ceder_hijos(copia)
        return normalizar(copia)
    if type(x) is str and len(x) > 1:
        raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
    if isinstance(x, Sistema):
        raise ErrorMatlab("no_admitido", "The transpose of a model is not supported.")
    return x


def ctranspuesta(x):
    """Operador `'`: transpuesta conjugada."""
    if isinstance(x, np.ndarray) and x.dtype.kind == "c":
        return normalizar(x.conj().T.copy())
    if type(x) is complex:
        return x.conjugate()
    return transpuesta(x)


def es_verdadero(x):
    """Evalúa una condición: verdadera si no está vacía y todos sus elementos son distintos de cero."""
    t = type(x)
    if t is bool:
        return x
    if t is float or t is complex:
        return x != 0
    if t is str:
        return bool(x) and all(x)
    if isinstance(x, np.ndarray) and x.dtype.kind != "O":
        return x.size > 0 and bool(np.all(x))
    raise ErrorMatlab("tipo", f"Conversion to logical from {clase_de(x)} is not possible.")


def _escalar_real(x):
    """Primer elemento real de un operando de rango."""
    x = _numerico(x, ":")
    if not isinstance(x, np.ndarray):
        return float(np.real(x))
    return float(np.real(x.ravel()[0])) if x.size else math.nan


def rango(a, b, paso=1.0):
    """Operador `:`: fila `a, a+paso, ... , b`.

    Raises:
        ErrorMatlab: `tamano_maximo` si el rango no cabe en memoria.
    """
    texto = type(a) is str and type(b) is str
    a, b, paso = _escalar_real(a), _escalar_real(b), _escalar_real(paso)
    if math.isnan(a) or math.isnan(b) or math.isnan(paso):
        return math.nan
    if texto:
        return "".join(chr(int(c)) for c in np.arange(a, b + 0.5 * paso, paso)) if paso != 0 else ""
    if paso == 0 or (paso > 0 and a > b) or (paso < 0 and a < b):
        return np.zeros((1, 0))
    n = (b - a) / paso
    if not math.isfinite(n) or n >= MAX_ELEMENTOS:
        raise ErrorMatlab("tamano_maximo", "Out of memory. The range is larger than the maximum array size.")
    n = math.floor(n + 4 * _EPS * abs(n)) + 1
    return normalizar(a + paso * np.arange(n).reshape(1, -1))


def valores_de_rango(a, b, paso=1.0):
    """Iterador de los valores de un rango (sin reservar memoria) para el bucle `for`."""
    a, b, paso = _escalar_real(a), _escalar_real(b), _escalar_real(paso)
    if math.isnan(a) or math.isnan(b) or math.isnan(paso) or paso == 0 \
            or (paso > 0 and a > b) or (paso < 0 and a < b):
        return iter(())
    n = (b - a) / paso
    if not math.isfinite(n):
        return (a + paso * k for k in _contador())
    return (a + paso * k for k in range(math.floor(n + 4 * _EPS * abs(n)) + 1))


def _contador():
    """Contador infinito de 0.0 en adelante (rangos con límite infinito en un bucle)."""
    k = 0.0
    while True:
        yield k
        k += 1.0


def _es_vacio_numerico(x):
    """Indica si `x` es una matriz de 0×0 elementos (`[]`)."""
    return isinstance(x, np.ndarray) and x.shape == (0, 0)


def _copia_de_uno(x):
    """Valor de `[x]`: una copia independiente de `x`."""
    if isinstance(x, np.ndarray):
        copia = x.copy()
        ceder_hijos(copia)
        return normalizar(copia)
    if isinstance(x, dict):
        copia = type(x)(x)
        ceder_hijos(copia)
        return copia
    return x


def hcat(*items):
    """Concatenación horizontal `[a, b, ...]`."""
    if len(items) == 1:
        return _copia_de_uno(items[0])
    if all(type(i) is float for i in items):
        return np.array([items], dtype=np.float64)
    return _concatenar(items, 1)


def vcat(*items):
    """Concatenación vertical `[a; b; ...]`."""
    if len(items) == 1:
        return _copia_de_uno(items[0])
    return _concatenar(items, 0)


def _texto_de(x):
    """Texto de un operando de una concatenación de caracteres."""
    if type(x) is str:
        return x
    a = como_matriz(x)
    if a.shape[0] > 1:
        raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
    return "".join(chr(int(v)) for v in a.ravel().real)


def _como_celda(x):
    """Operando de una concatenación de celdas: lo que no es celda se envuelve en una 1×1."""
    if isinstance(x, np.ndarray) and x.dtype == object and not isinstance(x, Estructuras):
        return x
    envuelta = np.empty((1, 1), dtype=object)
    envuelta[0, 0] = ceder(x)
    return envuelta


def _como_estructuras(x):
    """Operando de una concatenación de estructuras como ndarray 2-D de dict."""
    if isinstance(x, dict):
        e = np.empty((1, 1), dtype=object)
        e[0, 0] = ceder(x)
        return e
    if isinstance(x, Estructuras):
        return x
    raise ErrorMatlab("tipo", "Concatenation of a structure with another type is not supported.")


def _concatenar(items, eje):
    """Concatena los operandos según el tipo dominante: estructura, celda, texto o numérico."""
    if any(isinstance(i, (dict, Estructuras)) for i in items):
        piezas = [_como_estructuras(i) for i in items if not (_es_vacio_numerico(i) and not isinstance(i, dict))]
        for p in piezas:
            ceder_hijos(p)
        if len({tuple(p.flat[0]) for p in piezas if p.size}) > 1:
            raise ErrorMatlab("dimensiones", "Field names of the structures being concatenated do not match.")
        return _unir(piezas, eje, Estructuras)
    if any(isinstance(i, np.ndarray) and i.dtype == object for i in items):
        piezas = [_como_celda(i) for i in items if not _es_vacio_numerico(i)]
        for p in piezas:
            ceder_hijos(p)
        return _unir(piezas, eje, None)
    if any(type(i) is str for i in items):
        textos = [_texto_de(i) for i in items]
        if eje == 0:
            textos = [t for t in textos if t]
            if len({len(t) for t in textos}) > 1:
                raise ErrorMatlab("dimensiones", "Dimensions of arrays being concatenated are not consistent.")
            if len(textos) > 1:
                raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
        return "".join(textos)
    piezas = [_numerico_concat(i) for i in items]
    return _unir([p for p in piezas if p.shape != (0, 0)] or [np.zeros((0, 0))], eje, None)


def _numerico_concat(x):
    """Operando numérico de una concatenación como ndarray 2-D."""
    if isinstance(x, (float, bool, complex)):
        return np.array([[x]])
    if isinstance(x, np.ndarray) and x.dtype != object:
        return x
    raise ErrorMatlab("tipo", f"Concatenation of '{clase_de(x)}' with a numeric value is not supported.")


def _unir(piezas, eje, clase):
    """Concatena ndarrays 2-D a lo largo de `eje`; `clase` es la subclase del resultado."""
    piezas = [p for p in piezas if p.size or p.shape != (0, 0)] or piezas[:1] or [np.zeros((0, 0), dtype=object)]
    try:
        r = np.concatenate(piezas, axis=eje)
    except ValueError:
        raise ErrorMatlab("dimensiones", "Dimensions of arrays being concatenated are not consistent.") from None
    if r is piezas[0] or np.shares_memory(r, piezas[0]):
        r = r.copy()
    if clase is not None:
        r = r.view(clase)
    return normalizar(r)


def celda(filas):
    """Literal de celda `{a, b; c, d}` a partir de las filas ya expandidas.

    Raises:
        ErrorMatlab: `dimensiones` si las filas tienen distinta longitud.
    """
    if len({len(f) for f in filas}) > 1:
        raise ErrorMatlab("dimensiones", "Dimensions of arrays being concatenated are not consistent.")
    c = np.empty((len(filas), len(filas[0]) if filas else 0), dtype=object)
    for i, fila in enumerate(filas):
        for j, v in enumerate(fila):
            c[i, j] = ceder(v)
    return c
