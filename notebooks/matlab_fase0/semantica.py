"""Biblioteca de ejecución de la fase 0: semántica MATLAB sobre valores nativos de Python y NumPy.

Modelo de valores: escalares ``float``, ``bool`` y ``complex``; matrices ``numpy.ndarray`` siempre
de dos dimensiones (dtype float, bool o complex); cadenas ``str``; manejadores ``Manejador``.
Todo resultado de forma 1x1 se normaliza a escalar. Ninguna función devuelve memoria compartida
con sus entradas, de modo que la asignación indexada puede modificar un array en sitio.
"""

import math
import operator
import re
import types

import numpy as np

SEMILLA = 0
_RNG = np.random.default_rng(SEMILLA)


class ErrorMatlab(Exception):
    """Error de ejecución con identificador MATLAB y línea del script donde ocurrió."""

    def __init__(self, identificador, mensaje, linea=None):
        """Crea el error.

        Args:
            identificador: identificador del error (por ejemplo ``dimensiones``).
            mensaje: texto del error.
            linea: línea MATLAB (base 1); ``None`` hasta que el ejecutor la determina.
        """
        super().__init__(mensaje)
        self.identificador = identificador
        self.linea = linea


class Manejador:
    """Manejador de función (``@nombre`` o función anónima)."""

    __slots__ = ("funcion", "texto")

    def __init__(self, funcion, texto):
        """Envuelve una función de Python con el texto MATLAB que la originó."""
        self.funcion = funcion
        self.texto = texto

    def __call__(self, *args):
        """Invoca la función envuelta."""
        return self.funcion(*args)

    def __repr__(self):
        """Devuelve el texto MATLAB del manejador."""
        return self.texto


class _Singleton:
    """Marcador único con representación textual fija."""

    def __init__(self, texto):
        """Crea el marcador."""
        self.texto = texto

    def __repr__(self):
        """Devuelve el texto del marcador."""
        return self.texto


DOSPUNTOS = _Singleton(":")
INDEFINIDO = _Singleton("<indefinido>")

_salida = []
_pila_fin = []


def reiniciar():
    """Vacía el búfer de salida y la pila de contextos de ``end``."""
    _salida.clear()
    _pila_fin.clear()


def leer_salida():
    """Devuelve el texto acumulado por los ecos, ``disp`` y ``fprintf``."""
    return "".join(_salida)


# ---------------------------------------------------------------------------
# Conversión y normalización
# ---------------------------------------------------------------------------


def normalizar(r):
    """Reduce un resultado 1x1 a escalar y descarta la parte imaginaria nula."""
    if isinstance(r, np.ndarray):
        if r.dtype.kind == "c" and not r.imag.any():
            r = r.real.copy()
        return r.item() if r.shape == (1, 1) else r
    if isinstance(r, np.generic):
        r = r.item()
    if type(r) is complex and r.imag == 0:
        return r.real
    return r


def _matriz(x):
    """Devuelve el valor como ndarray 2-D sin copiar si ya lo es."""
    if type(x) is np.ndarray:
        return x
    if type(x) is str:
        return np.array([[float(ord(c)) for c in x]]).reshape(1, len(x))
    if isinstance(x, (float, bool, complex, int)):
        return np.array([[x]])
    raise ErrorMatlab("tipo", f"Operación no admitida sobre {type(x).__name__}.")


def _numerica(x):
    """Devuelve el valor como ndarray 2-D numérico (los lógicos pasan a double)."""
    m = _matriz(x)
    return m.astype(float) if m.dtype == bool else m


def _escalar(x):
    """Extrae el primer elemento de un valor como escalar de Python."""
    if type(x) is np.ndarray:
        if x.size == 0:
            raise ErrorMatlab("dimensiones", "Se esperaba un escalar y el valor está vacío.")
        return x.flat[0].item()
    return x


def _a_cadena(r):
    """Convierte un resultado numérico en cadena por códigos de carácter."""
    return "".join(chr(int(c)) for c in _matriz(r).ravel(order="F"))


def copia(x):
    """Copia un array; los demás valores son inmutables y se devuelven tal cual."""
    return x.copy() if type(x) is np.ndarray else x


def _vacia():
    """Devuelve una matriz vacía 0x0 nueva."""
    return np.zeros((0, 0))


# ---------------------------------------------------------------------------
# Operadores
# ---------------------------------------------------------------------------


def _binaria(rapida, general):
    """Crea un operador elemento a elemento con camino rápido para escalares double."""

    def operar(a, b):
        if type(a) is float and type(b) is float:
            return rapida(a, b)
        return normalizar(general(_numerica(a), _numerica(b)))

    return operar


def _dividir_escalar(a, b):
    """Divide dos escalares con la convención IEEE (división por cero da Inf o NaN)."""
    return a / b if b != 0.0 else float(np.divide(a, b))


def _potencia_escalar(a, b):
    """Eleva un escalar a otro escalar con desbordamiento IEEE."""
    try:
        return a**b
    except (ZeroDivisionError, OverflowError):
        return normalizar(np.power(a, b))


def _potencia_general(a, b):
    """Potencia elemento a elemento; una base negativa con exponente fraccionario da complejos."""
    if a.dtype.kind != "c" and b.dtype.kind != "c" and (a < 0).any() and (b != np.round(b)).any():
        a = a.astype(complex)
    return np.power(a, b)


mas = _binaria(operator.add, np.add)
menos = _binaria(operator.sub, np.subtract)
por = _binaria(operator.mul, np.multiply)
dividir = _binaria(_dividir_escalar, np.divide)
potencia = _binaria(_potencia_escalar, _potencia_general)
igual = _binaria(operator.eq, np.equal)
distinto = _binaria(operator.ne, np.not_equal)
menor = _binaria(operator.lt, np.less)
mayor = _binaria(operator.gt, np.greater)
menor_igual = _binaria(operator.le, np.less_equal)
mayor_igual = _binaria(operator.ge, np.greater_equal)


def menos_unario(a):
    """Cambia el signo."""
    return -a if type(a) is float else normalizar(-_numerica(a))


def mas_unario(a):
    """Operador ``+`` unario."""
    return copia(a) if type(a) is not bool else float(a)


def no(a):
    """Negación lógica ``~``."""
    if type(a) is bool:
        return not a
    if type(a) is float:
        return a == 0.0
    return normalizar(_matriz(a) == 0)


def y_logico(a, b):
    """Conjunción elemento a elemento ``&``."""
    return normalizar((_matriz(a) != 0) & (_matriz(b) != 0))


def o_logico(a, b):
    """Disyunción elemento a elemento ``|``."""
    return normalizar((_matriz(a) != 0) | (_matriz(b) != 0))


def cierto(x):
    """Evalúa la condición de ``if`` y ``while``: no vacío y todos los elementos distintos de cero."""
    if type(x) is bool:
        return x
    if type(x) is float:
        return x != 0.0
    if type(x) is np.ndarray:
        return x.size > 0 and bool(np.all(x != 0))
    if type(x) is str:
        return len(x) > 0 and all(x)
    return bool(x)


def mtimes(a, b):
    """Producto matricial ``*``."""
    if type(a) is float and type(b) is float:
        return a * b
    A, B = _numerica(a), _numerica(b)
    if A.size == 1 or B.size == 1:
        return normalizar(A * B)
    if A.shape[1] != B.shape[0]:
        raise ErrorMatlab("dimensiones", "Incorrect dimensions for matrix multiplication.")
    return normalizar(A @ B)


def mldivide(a, b):
    r"""División por la izquierda ``a \ b``: resuelve ``a x = b``."""
    A, B = _numerica(a), _numerica(b)
    if A.size == 1:
        return dividir(b, a)
    if A.shape[0] != B.shape[0]:
        raise ErrorMatlab("dimensiones", "Matrix dimensions must agree.")
    if A.shape[0] == A.shape[1]:
        return normalizar(np.linalg.solve(A, B))
    return normalizar(np.linalg.lstsq(A, B, rcond=None)[0])


def mrdivide(a, b):
    """División por la derecha ``a / b``."""
    if _numerica(b).size == 1:
        return dividir(a, b)
    return transpuesta(mldivide(transpuesta(b), transpuesta(a)))


def mpotencia(a, b):
    """Potencia ``^``: escalar con escalar, o matriz cuadrada con exponente entero."""
    A, B = _numerica(a), _numerica(b)
    if A.size == 1 and B.size == 1:
        return potencia(a, b)
    if B.size == 1 and A.shape[0] == A.shape[1] and B.item() == int(B.item()):
        return normalizar(np.linalg.matrix_power(A, int(B.item())))
    raise ErrorMatlab("dimensiones", "Potencia matricial no soportada para estos operandos.")


def transpuesta(a):
    """Transpuesta sin conjugar ``.'``; el resultado no comparte memoria con la entrada."""
    return a if type(a) is not np.ndarray else a.T.copy()


def ctranspuesta(a):
    """Transpuesta conjugada ``'``; el resultado no comparte memoria con la entrada."""
    if type(a) is complex:
        return a.conjugate()
    return np.conj(a.T) if type(a) is np.ndarray and a.dtype.kind == "c" else transpuesta(a)


def rango(inicio, fin, paso=1.0):
    """Construye el vector fila ``inicio:paso:fin``."""
    a, b, s = _escalar(inicio), _escalar(fin), _escalar(paso)
    if s == 0 or (s > 0 and a > b) or (s < 0 and a < b):
        return np.zeros((1, 0))
    razon = (b - a) / s
    # La tolerancia evita perder el último elemento por error de redondeo (0:0.1:0.3).
    n = math.floor(razon + 1e-10 * max(1.0, abs(razon))) + 1
    return normalizar((a + s * np.arange(n)).reshape(1, n))


def _concatenar(elementos, eje):
    """Concatena valores por filas (eje 0) o columnas (eje 1); las cadenas se unen."""
    if any(type(e) is str for e in elementos):
        if eje == 0:
            raise ErrorMatlab("dimensiones", "La concatenación vertical de cadenas no está soportada.")
        return "".join(e if type(e) is str else _a_cadena(e) for e in elementos)
    if all(type(e) is float for e in elementos) and eje == 1 and elementos:
        return normalizar(np.array([elementos]))
    bloques = [b for b in map(_matriz, elementos) if b.shape != (0, 0)]
    if not bloques:
        return _vacia()
    try:
        return normalizar(np.concatenate(bloques, axis=eje))
    except ValueError:
        raise ErrorMatlab("dimensiones", "Dimensions of arrays being concatenated are not consistent.") from None


def hcat(*elementos):
    """Concatenación horizontal ``[a, b, ...]``."""
    return _concatenar(elementos, 1)


def vcat(*filas):
    """Concatenación vertical ``[a; b; ...]``."""
    return _concatenar(filas, 0)


def columnas(x):
    """Devuelve la secuencia de columnas sobre la que itera ``for``."""
    if type(x) is np.ndarray:
        if x.shape[0] == 1:
            return x[0].tolist()
        if x.shape[0] == 0:
            return []
        return [x[:, j : j + 1].copy() for j in range(x.shape[1])]
    return [x]


def caso(sujeto, valor):
    """Compara el sujeto de un ``switch`` con el valor (o la tupla de valores) de un ``case``."""
    if type(valor) is tuple:
        return any(caso(sujeto, v) for v in valor)
    if type(sujeto) is str or type(valor) is str:
        return sujeto == valor
    return cierto(igual(sujeto, valor))


# ---------------------------------------------------------------------------
# Indexado y asignación indexada
# ---------------------------------------------------------------------------


def _fuera(n):
    """Crea el error de índice fuera de rango."""
    return ErrorMatlab("indice_fuera", f"Index exceeds the number of array elements ({n}).")


def _posiciones(i, n, limite=True):
    """Convierte un índice MATLAB en posiciones base 0 sobre una dimensión de longitud ``n``.

    Args:
        i: índice (escalar, array, máscara lógica o ``DOSPUNTOS``).
        n: longitud de la dimensión indexada.
        limite: si es verdadero, las posiciones fuera de ``n`` lanzan ``indice_fuera``.

    Returns:
        Par (array 1-D de enteros base 0, forma del índice).
    """
    if i is DOSPUNTOS:
        return np.arange(n), (n, 1)
    m = _matriz(i)
    if m.dtype == bool:
        pos = np.flatnonzero(m.ravel(order="F"))
        forma = (1, pos.size) if m.shape[0] == 1 else (pos.size, 1)
    else:
        v = m.ravel(order="F")
        if v.dtype.kind == "c":
            raise ErrorMatlab("indice_invalido", "Array indices must be positive integers or logical values.")
        ent = v.astype(np.int64)
        if v.size and (np.any(ent != v) or np.any(ent < 1)):
            raise ErrorMatlab("indice_invalido", "Array indices must be positive integers or logical values.")
        pos, forma = ent - 1, m.shape
    if limite and pos.size and pos.max() >= n:
        raise _fuera(n)
    return pos, forma


def _forma_lineal(A, forma, k):
    """Forma del resultado de ``A(i)``: un vector indexado por un vector conserva la orientación de A."""
    indice_vector = 1 in forma
    if indice_vector and A.shape[0] == 1 and A.shape[1] != 1:
        return (1, k)
    if indice_vector and A.shape[1] == 1 and A.shape[0] != 1:
        return (k, 1)
    return forma


def indexar(x, indices):
    """Evalúa ``x(indices...)``.

    Args:
        x: valor indexado.
        indices: tupla de índices MATLAB (base 1).

    Returns:
        Valor nuevo, sin memoria compartida con ``x``.

    Raises:
        ErrorMatlab: ``indice_fuera`` o ``indice_invalido``.
    """
    if type(x) is str:
        return _a_cadena(indexar(_matriz(x), indices))
    A = _matriz(x)
    n = len(indices)
    if n == 1:
        i = indices[0]
        if type(i) is float and type(x) is np.ndarray and i.is_integer() and 1.0 <= i <= A.size:
            k = int(i) - 1
            return A[k % A.shape[0], k // A.shape[0]].item()
        if i is DOSPUNTOS:
            return normalizar(A.reshape((-1, 1), order="F").copy())
        pos, forma = _posiciones(i, A.size)
        r = A.ravel(order="F")[pos]
        return normalizar(r.reshape(_forma_lineal(A, forma, pos.size), order="F"))
    if n == 0:
        return copia(x)
    for extra in indices[2:]:
        if extra is not DOSPUNTOS and _posiciones(extra, 1)[0].tolist() != [0]:
            raise _fuera(1)
    f, c = indices[:2]
    escalares_enteros = type(f) is float and type(c) is float and f.is_integer() and c.is_integer()
    if escalares_enteros and type(x) is np.ndarray and 1.0 <= f <= A.shape[0] and 1.0 <= c <= A.shape[1]:
        return A[int(f) - 1, int(c) - 1].item()
    pf, _ = _posiciones(f, A.shape[0])
    pc, _ = _posiciones(c, A.shape[1])
    return normalizar(A[np.ix_(pf, pc)])


def _crecer(A, filas, columnas):
    """Devuelve una copia de A ampliada con ceros a ``filas`` x ``columnas``."""
    nueva = np.zeros((filas, columnas), dtype=A.dtype)
    nueva[: A.shape[0], : A.shape[1]] = A
    return nueva


def _crecer_lineal(A, longitud):
    """Amplía A para admitir un índice lineal; solo vacíos, escalares y vectores pueden crecer."""
    if A.shape == (0, 0) or A.shape[0] == 1:
        return _crecer(A, 1, longitud)
    if A.shape[1] == 1:
        return _crecer(A, longitud, 1)
    raise ErrorMatlab("dimensiones", "Attempt to grow array along ambiguous dimension.")


def _borrar(x, indices):
    """Elimina los elementos, filas o columnas indicados (``A(idx) = []``)."""
    A = _matriz(x)
    if len(indices) == 1:
        pos, _ = _posiciones(indices[0], A.size)
        quedan = np.delete(A.ravel(order="F"), pos)
        columna = A.shape[1] == 1 and A.shape[0] != 1
        return normalizar(quedan.reshape((-1, 1) if columna else (1, -1)))
    f, c = indices
    pf, _ = _posiciones(f, A.shape[0])
    pc, _ = _posiciones(c, A.shape[1])
    if f is DOSPUNTOS or np.unique(pf).size == A.shape[0]:
        return normalizar(np.delete(A, pc, axis=1))
    if c is DOSPUNTOS or np.unique(pc).size == A.shape[1]:
        return normalizar(np.delete(A, pf, axis=0))
    raise ErrorMatlab("dimensiones", "A null assignment can have only one non-colon index.")


def _destino(x, V):
    """Prepara el array de destino de una asignación indexada, promoviendo el dtype si hace falta."""
    if x is None:
        A = _vacia()
    elif isinstance(x, (np.ndarray, float, bool, complex)):
        A = _matriz(x)
    else:
        raise ErrorMatlab("tipo", f"Asignación indexada no soportada sobre {type(x).__name__}.")
    dtype = np.result_type(A.dtype, V.dtype)
    return A if A.dtype == dtype else A.astype(dtype)


def asignar(x, indices, valor):
    """Evalúa ``x(indices...) = valor`` y devuelve el nuevo valor de ``x``.

    Modifica ``x`` en sitio cuando no hay que crecer ni cambiar de tipo.

    Args:
        x: valor actual de la variable, o ``None`` si no existe.
        indices: tupla de índices MATLAB (base 1).
        valor: valor asignado; una matriz vacía 0x0 borra los elementos indicados.

    Returns:
        Valor de la variable tras la asignación.

    Raises:
        ErrorMatlab: ``dimensiones``, ``indice_invalido`` o ``tipo``.
    """
    if (
        type(valor) is float
        and len(indices) == 1
        and type(indices[0]) is float
        and type(x) is np.ndarray
        and x.dtype == np.float64
    ):
        i = indices[0]
        if i.is_integer() and 1.0 <= i <= x.size:
            k = int(i) - 1
            x[k % x.shape[0], k // x.shape[0]] = valor
            return x
    if type(valor) is np.ndarray and valor.shape == (0, 0) and valor.dtype == np.float64:
        return _borrar(x, indices)
    V = _matriz(valor)
    A = _destino(x, V)
    if len(indices) == 1:
        pos, _ = _posiciones(indices[0], A.size, limite=False)
        if V.size != 1 and V.size != pos.size:
            raise ErrorMatlab("dimensiones", "Unable to perform assignment because the sizes do not match.")
        if pos.size and pos.max() >= A.size:
            A = _crecer_lineal(A, pos.max() + 1)
        filas, cols = np.unravel_index(pos, A.shape, order="F")
        A[filas, cols] = V.ravel(order="F")
        return normalizar(A)
    if len(indices) != 2:
        raise ErrorMatlab("indice_invalido", "Solo se admiten asignaciones con uno o dos índices.")
    f, c = indices
    pf, _ = _posiciones(f, A.shape[0], limite=False)
    pc, _ = _posiciones(c, A.shape[1], limite=False)
    if A.size == 0:
        # Un ':' sobre una dimensión vacía toma su extensión del valor asignado.
        if f is DOSPUNTOS:
            pf = np.arange(V.shape[0] if c is DOSPUNTOS or V.size == 1 else V.size // max(pc.size, 1))
        if c is DOSPUNTOS:
            pc = np.arange(V.shape[1] if f is DOSPUNTOS or V.size == 1 else V.size // max(pf.size, 1))
    filas = max(A.shape[0], pf.max() + 1 if pf.size else 0)
    cols = max(A.shape[1], pc.max() + 1 if pc.size else 0)
    if (filas, cols) != A.shape:
        A = _crecer(A, filas, cols)
    celdas = np.ix_(pf, pc)
    if V.size == 1:
        A[celdas] = V.ravel()[0]
    elif V.shape == (pf.size, pc.size):
        A[celdas] = V
    elif V.size == pf.size * pc.size and 1 in (pf.size, pc.size):
        A[celdas] = V.reshape((pf.size, pc.size), order="F")
    else:
        raise ErrorMatlab("dimensiones", "Unable to perform assignment because the sizes do not match.")
    return normalizar(A)


def apilar(x):
    """Registra el objeto indexado para resolver ``end`` en sus argumentos; las funciones no se registran."""
    if not callable(x):
        _pila_fin.append(x)
    return x


def fin(k, n):
    """Valor de ``end`` en la posición ``k`` de ``n`` índices del objeto indexado más interno."""
    if not _pila_fin or _pila_fin[-1] is None:
        raise ErrorMatlab("no_definido", "'end' no tiene un objeto indexado definido.")
    A = _matriz(_pila_fin[-1])
    if n == 1:
        return float(A.size)
    return float(A.shape[k]) if k < 2 else 1.0


def aplicar(f, *args):
    """Resuelve ``f(args)`` en ejecución: llamada si ``f`` es una función o manejador, indexado si no."""
    return f(*args) if callable(f) else indexar(f, args)


def aplicar_fin(f, *args):
    """Como ``aplicar`` para llamadas cuyos argumentos usan ``end``; retira el contexto de ``apilar``."""
    if callable(f):
        return f(*args)
    _pila_fin.pop()
    return indexar(f, args)


def asignar_fin(x, indices, valor):
    """Como ``asignar`` para destinos cuyos índices usan ``end``; retira el contexto de ``apilar``."""
    _pila_fin.pop()
    return asignar(x, indices, valor)


def valor(x):
    """Resuelve un identificador suelto: las funciones se llaman sin argumentos."""
    if type(x) is Manejador or not callable(x):
        return x
    return x()


def manejador(f, texto):
    """Crea el manejador de una función con nombre (``@nombre``)."""
    if not callable(f):
        raise ErrorMatlab("no_definido", f"{texto} no es una función.")
    return Manejador(f, texto)


def anonima(base, nombres, locales, globales, texto):
    """Crea una función anónima capturando por valor las variables libres existentes.

    Args:
        base: función compilada aparte, sin clausuras.
        nombres: variables libres del cuerpo.
        locales: variables del ámbito donde se crea (``locals()``).
        globales: globales del ámbito donde se crea (``globals()``), que contienen las variables
            capturadas cuando se crea una anónima dentro de otra.
        texto: texto MATLAB de la función, para el eco.

    Returns:
        Manejador cuya función ve una copia de cada variable libre tal y como estaba al crearla.
    """
    entorno = {"__builtins__": base.__globals__["__builtins__"]}
    for nombre in nombres:
        origen = locales if nombre in locales else globales
        if nombre in origen and not nombre.startswith("_"):
            entorno[nombre] = copia(origen[nombre])
    return Manejador(types.FunctionType(base.__code__, entorno, base.__name__), texto)


def multi(nout, f, *args):
    """Invoca ``f`` pidiendo ``nout`` salidas y devuelve siempre una tupla de ``nout`` valores."""
    f = f.funcion if type(f) is Manejador else f
    if not callable(f):
        raise ErrorMatlab("no_definido", "Se esperaba una función en una asignación múltiple.")
    if getattr(f, "multisalida", False):
        return f(*args, _nout=nout) if nout > 1 else (f(*args),)
    if nout > 1:
        raise ErrorMatlab("salidas", "Too many output arguments.")
    return (f(*args),)


def devolver(nout, *salidas):
    """Selecciona las ``nout`` primeras salidas de una función de usuario."""
    if nout > len(salidas):
        raise ErrorMatlab("salidas", "Too many output arguments.")
    return salidas[:nout]


def nargin(*parametros):
    """Cuenta los parámetros de una función de usuario que recibieron valor."""
    return float(sum(p is not INDEFINIDO for p in parametros))


class _Vertedero:
    """Destino de las salidas ignoradas (``~``) en una asignación múltiple."""

    def __setitem__(self, clave, valor):
        """Descarta el valor."""


VERTEDERO = _Vertedero()


def borrar(ns, nombres):
    """Implementa ``clear``: sin nombres vacía el espacio de trabajo."""
    if nombres:
        for nombre in nombres:
            ns.pop(nombre, None)
    else:
        ns.clear()


def respuesta(ns, resultado, mostrar):
    """Asigna ``ans`` a una expresión suelta y la muestra; las funciones sin salida no hacen nada."""
    if resultado is None:
        return
    if ns is not None:
        ns["ans"] = resultado
    if mostrar:
        eco("ans", resultado)


# ---------------------------------------------------------------------------
# Salida
# ---------------------------------------------------------------------------


def _texto_real(v):
    """Texto de un real en ``format short``."""
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "Inf" if v > 0 else "-Inf"
    if v == int(v) and abs(v) < 1e9:
        return str(int(v))
    if 1e-5 <= abs(v) < 1e5:
        return f"{v:.4f}"
    return f"{v:.4e}"


def _texto_complejo(z):
    """Texto de un complejo en ``format short``."""
    signo = "-" if z.imag < 0 or (z.imag == 0 and math.copysign(1, z.imag) < 0) else "+"
    return f"{z.real:.4f} {signo} {abs(z.imag):.4f}i"


def _texto_escalar(v):
    """Texto de un escalar real, lógico o complejo."""
    if isinstance(v, bool):
        return str(int(v))
    return _texto_complejo(v) if isinstance(v, complex) else _texto_real(v)


def _texto_matriz(A):
    """Texto de las filas de una matriz no vacía, con columnas alineadas."""
    if A.dtype == bool:
        textos = [[str(int(v)) for v in fila] for fila in A]
    elif A.dtype.kind == "c":
        textos = [[_texto_complejo(v) for v in fila] for fila in A]
    elif np.all(np.isfinite(A) & (A == np.round(A))):
        textos = [[_texto_real(v) for v in fila] for fila in A]
    else:
        textos = [[_texto_real(v) if not math.isfinite(v) else f"{v:.4f}" for v in fila] for fila in A]
    ancho = max(len(t) for fila in textos for t in fila) + 3
    return "\n".join("".join(t.rjust(ancho) for t in fila) for fila in textos)


def _descripcion_vacia(A):
    """Descripción de una matriz vacía no 0x0."""
    clase = "logical" if A.dtype == bool else "double"
    return f"{A.shape[0]}x{A.shape[1]} empty {clase} array"


def formatear(nombre, v):
    """Texto del eco ``nombre = valor`` al estilo ``format short`` de MATLAB."""
    if isinstance(v, str):
        return f"{nombre} = '{v}'\n"
    if type(v) is Manejador:
        return f"{nombre} =\n\n  {v.texto}\n\n"
    if isinstance(v, bool):
        return f"{nombre} =\n\n  logical\n\n   {int(v)}\n\n"
    if isinstance(v, (float, complex)):
        return f"{nombre} = {_texto_escalar(v)}\n"
    if v.shape == (0, 0):
        return f"{nombre} = []\n"
    if v.size == 0:
        return f"{nombre} =\n\n  {_descripcion_vacia(v)}\n\n"
    cabecera = f"  {v.shape[0]}x{v.shape[1]} logical array\n\n" if v.dtype == bool else ""
    return f"{nombre} =\n\n{cabecera}{_texto_matriz(v)}\n\n"


def eco(nombre, v):
    """Escribe el eco de una asignación sin punto y coma."""
    _salida.append(formatear(nombre, v))


def _texto_disp(v):
    """Texto de ``disp`` para un valor."""
    if isinstance(v, str):
        return v
    if isinstance(v, (float, bool, complex)):
        return _texto_escalar(v)
    if type(v) is Manejador:
        return v.texto
    return "" if v.size == 0 else _texto_matriz(v)


def disp(x):
    """Muestra un valor sin su nombre."""
    _salida.append(_texto_disp(x) + "\n")


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"', "a": "\a"}
_ESPECIFICADOR = re.compile(r"%%|%([-+ 0#]*\d*(?:\.\d+)?)([diufeEgGsc])")


def _aplanar(args):
    """Aplana los argumentos de ``sprintf``: las cadenas son un elemento; los arrays, uno por celda."""
    elementos = []
    for a in args:
        if isinstance(a, str):
            elementos.append(a)
        else:
            elementos.extend(_matriz(a).ravel(order="F").tolist())
    return elementos


def _formatear_elemento(banderas, conversion, e):
    """Formatea un elemento con un especificador, conmutando a ``%e`` si no encaja (como MATLAB)."""
    if conversion in "sc":
        if isinstance(e, str):
            return f"%{banderas}{conversion}" % (e if conversion == "s" else e[:1])
        if float(e).is_integer():
            return f"%{banderas}s" % chr(int(e))
        return f"%{banderas}e" % e
    if isinstance(e, str):
        return f"%{banderas}s" % e
    e = float(e)
    if conversion in "diu":
        return f"%{banderas}d" % e if e.is_integer() else f"%{banderas}e" % e
    return f"%{banderas}{conversion}" % e


def sprintf(formato, *args):
    """Formatea texto con la sintaxis de ``sprintf`` de MATLAB, reciclando el formato con los argumentos."""
    formato = re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), formato)
    elementos = _aplanar(args)
    especificadores = list(_ESPECIFICADOR.finditer(formato))
    salida, k = [], 0
    while True:
        previo = 0
        for m in especificadores:
            salida.append(formato[previo : m.start()])
            previo = m.end()
            if m.group(0) == "%%":
                salida.append("%")
            elif k < len(elementos):
                salida.append(_formatear_elemento(m.group(1), m.group(2), elementos[k]))
                k += 1
            elif elementos:
                return "".join(salida)
        salida.append(formato[previo:])
        if k >= len(elementos) or not especificadores:
            return "".join(salida)


def fprintf(*args):
    """Escribe texto formateado; admite un identificador de fichero inicial, que se ignora."""
    if len(args) > 1 and not isinstance(args[0], str):
        args = args[1:]
    _salida.append(sprintf(*args))


def num2str(x):
    """Convierte un número (o cada elemento de un array) en texto con la precisión por defecto de MATLAB."""
    if isinstance(x, str):
        return x
    A = _matriz(x)
    if A.size == 1:
        v = A.item()
        if isinstance(v, complex):
            return _texto_complejo(v)
        if float(v).is_integer():
            return str(int(v))
        digitos = max(math.floor(math.log10(abs(v))) + 5, 5) if v != 0 else 5
        return f"{v:.{digitos}g}"
    return "  ".join(num2str(v) for v in A.ravel(order="F").tolist())


def error(*args):
    """Lanza un ``ErrorMatlab``; el primer argumento es el identificador si tiene la forma ``a:b``."""
    if len(args) > 1 and re.fullmatch(r"[A-Za-z]\w*(:\w+)+", args[0]):
        raise ErrorMatlab(args[0], sprintf(*args[1:]))
    raise ErrorMatlab("error", sprintf(*args))


# ---------------------------------------------------------------------------
# Funciones incorporadas
# ---------------------------------------------------------------------------


def _multisalida(f):
    """Marca una función que acepta ``_nout`` para devolver varias salidas."""
    f.multisalida = True
    return f


def _elemental(f):
    """Crea una función elemento a elemento sobre valores numéricos."""

    def aplicar_elemental(x):
        return normalizar(f(_numerica(x)))

    return aplicar_elemental


def _elemental_complejo(f):
    """Como ``_elemental`` para funciones cuyo dominio real se amplía a los complejos (sqrt, log)."""

    def aplicar_elemental(x):
        A = _numerica(x)
        if A.dtype.kind != "c" and (A < 0).any():
            A = A.astype(complex)
        return normalizar(f(A))

    return aplicar_elemental


def _redondear(A):
    """Redondeo MATLAB: el empate se resuelve alejándose de cero."""
    return np.sign(A) * np.floor(np.abs(A) + 0.5)


def _dimensiones(args):
    """Interpreta los argumentos de dimensión de ``zeros``, ``ones``, ``rand`` y similares."""
    if not args:
        return (1, 1)
    if len(args) == 1:
        m = _matriz(args[0])
        if m.size == 1:
            return (max(int(m.item()), 0),) * 2
        return tuple(max(int(v), 0) for v in m.ravel(order="F")[:2])
    return tuple(max(int(_escalar(a)), 0) for a in args[:2])


def _eje(A, dim):
    """Eje de reducción: el indicado o la primera dimensión no singleton."""
    if dim is not None:
        return int(dim) - 1
    return 1 if A.shape[0] == 1 else 0


def _reduccion(f, vacio):
    """Crea una reducción por columnas (o por la dimensión indicada) con valor para ``[]``."""

    def reducir(x, dim=None):
        A = _numerica(x)
        if A.shape == (0, 0):
            return vacio
        return normalizar(f(A, axis=_eje(A, dim), keepdims=True))

    return reducir


def _acumulada(x, dim=None):
    """Suma acumulada ``cumsum``."""
    A = _numerica(x)
    return normalizar(np.cumsum(A, axis=_eje(A, dim)))


def _extremo(buscar, reducir, elemental):
    """Crea ``max`` o ``min``: reducción con posición opcional, o comparación elemento a elemento."""

    @_multisalida
    def extremo(x, y=None, dim=None, *, _nout=1):
        A = _numerica(x)
        if y is not None and not (type(y) is np.ndarray and y.size == 0):
            return normalizar(elemental(A, _numerica(y)))
        if A.size == 0:
            return _vacia()
        eje = _eje(A, dim)
        valores = normalizar(reducir(A, axis=eje, keepdims=True))
        if _nout <= 1:
            return valores
        return valores, normalizar(buscar(A, axis=eje, keepdims=True).astype(float) + 1.0)

    return extremo


def _cuantificador(f):
    """Crea ``any`` o ``all``."""

    def cuantificar(x, dim=None):
        A = _matriz(x) != 0
        if A.size == 0:
            return bool(f(A))
        return normalizar(f(A, axis=_eje(A, dim), keepdims=True))

    return cuantificar


def ceros(*args):
    """``zeros``: matriz de ceros."""
    return normalizar(np.zeros(_dimensiones(args)))


def unos(*args):
    """``ones``: matriz de unos."""
    return normalizar(np.ones(_dimensiones(args)))


def identidad(*args):
    """``eye``: matriz identidad."""
    filas, cols = _dimensiones(args)
    return normalizar(np.eye(filas, cols))


def aleatorio(*args):
    """``rand``: uniforme en [0, 1) con generador de semilla fija ``SEMILLA``."""
    return normalizar(_RNG.random(_dimensiones(args)))


def verdadero(*args):
    """``true``: lógico verdadero o matriz de lógicos verdaderos."""
    return normalizar(np.ones(_dimensiones(args), dtype=bool))


def falso(*args):
    """``false``: lógico falso o matriz de lógicos falsos."""
    return normalizar(np.zeros(_dimensiones(args), dtype=bool))


def espaciado_lineal(a, b, n=100.0):
    """``linspace``: vector fila de ``n`` puntos equiespaciados entre a y b."""
    return normalizar(np.linspace(_escalar(a), _escalar(b), int(n)).reshape(1, -1))


@_multisalida
def tamano(x, dim=None, *, _nout=1):
    """``size``: dimensiones como vector fila, una dimensión concreta o varias salidas."""
    A = _matriz(x)
    if dim is not None:
        return float(A.shape[int(dim) - 1]) if dim <= 2 else 1.0
    if _nout <= 1:
        return normalizar(np.array([A.shape], dtype=float))
    dimensiones = [float(d) for d in A.shape] + [1.0] * (_nout - 2)
    return tuple(dimensiones[:_nout])


def numel(x):
    """``numel``: número de elementos."""
    return float(_matriz(x).size)


def longitud(x):
    """``length``: mayor dimensión (0 si está vacío)."""
    A = _matriz(x)
    return float(max(A.shape)) if A.size else 0.0


def es_vacio(x):
    """``isempty``."""
    return _matriz(x).size == 0


def buscar(x):
    """``find``: posiciones (base 1, por columnas) de los elementos distintos de cero."""
    A = _matriz(x)
    pos = np.flatnonzero(A.ravel(order="F")).astype(float) + 1.0
    fila = A.shape[0] == 1 and A.shape[1] != 1
    return normalizar(pos.reshape((1, -1) if fila else (-1, 1)))


def remodelar(x, *dims):
    """``reshape``: reordena por columnas sin cambiar el número de elementos."""
    A = _matriz(x)
    forma = _dimensiones(dims)
    if forma[0] * forma[1] != A.size:
        raise ErrorMatlab("dimensiones", "Product of known dimensions must divide the number of elements.")
    return normalizar(A.reshape(forma, order="F").copy())


def modulo(a, b):
    """``mod``: resto con el signo del divisor; ``mod(a, 0)`` es ``a``."""
    if type(a) is float and type(b) is float and b != 0.0:
        return a % b
    A, B = _numerica(a), _numerica(b)
    return normalizar(np.where(B == 0, A, np.mod(A, B)))


def constante(valor_constante):
    """Crea una función sin argumentos que devuelve una constante (``pi``, ``Inf``...)."""
    return lambda: valor_constante


suma = _reduccion(np.sum, 0.0)
producto = _reduccion(np.prod, 1.0)
media = _reduccion(np.mean, math.nan)
maximo = _extremo(np.argmax, np.max, np.maximum)
minimo = _extremo(np.argmin, np.min, np.minimum)

BIBLIOTECA = {
    "zeros": ceros,
    "ones": unos,
    "eye": identidad,
    "linspace": espaciado_lineal,
    "rand": aleatorio,
    "true": verdadero,
    "false": falso,
    "pi": constante(math.pi),
    "Inf": constante(math.inf),
    "NaN": constante(math.nan),
    "size": tamano,
    "numel": numel,
    "length": longitud,
    "isempty": es_vacio,
    "sum": suma,
    "prod": producto,
    "cumsum": _acumulada,
    "max": maximo,
    "min": minimo,
    "mean": media,
    "abs": _elemental(np.abs),
    "sqrt": _elemental_complejo(np.sqrt),
    "log": _elemental_complejo(np.log),
    "sin": _elemental(np.sin),
    "cos": _elemental(np.cos),
    "tan": _elemental(np.tan),
    "exp": _elemental(np.exp),
    "floor": _elemental(np.floor),
    "ceil": _elemental(np.ceil),
    "round": _elemental(_redondear),
    "mod": modulo,
    "find": buscar,
    "any": _cuantificador(np.any),
    "all": _cuantificador(np.all),
    "reshape": remodelar,
    "disp": disp,
    "fprintf": fprintf,
    "sprintf": sprintf,
    "error": error,
    "num2str": num2str,
}

AUXILIARES = {
    "_m_mas": mas,
    "_m_menos": menos,
    "_m_por": por,
    "_m_dividir": dividir,
    "_m_dividir_izquierda": lambda a, b: dividir(b, a),
    "_m_potencia": potencia,
    "_m_igual": igual,
    "_m_distinto": distinto,
    "_m_menor": menor,
    "_m_mayor": mayor,
    "_m_menor_igual": menor_igual,
    "_m_mayor_igual": mayor_igual,
    "_m_menos_unario": menos_unario,
    "_m_mas_unario": mas_unario,
    "_m_no": no,
    "_m_y_logico": y_logico,
    "_m_o_logico": o_logico,
    "_m_cierto": cierto,
    "_m_mtimes": mtimes,
    "_m_mldivide": mldivide,
    "_m_mrdivide": mrdivide,
    "_m_mpotencia": mpotencia,
    "_m_transpuesta": transpuesta,
    "_m_ctranspuesta": ctranspuesta,
    "_m_rango": rango,
    "_m_hcat": hcat,
    "_m_vcat": vcat,
    "_m_columnas": columnas,
    "_m_caso": caso,
    "_m_indexar": indexar,
    "_m_asignar": asignar,
    "_m_asignar_fin": asignar_fin,
    "_m_apilar": apilar,
    "_m_fin": fin,
    "_m_aplicar": aplicar,
    "_m_aplicar_fin": aplicar_fin,
    "_m_valor": valor,
    "_m_manejador": manejador,
    "_m_anonima": anonima,
    "_m_multi": multi,
    "_m_devolver": devolver,
    "_m_nargin": nargin,
    "_m_borrar": borrar,
    "_m_respuesta": respuesta,
    "_m_eco": eco,
    "_m_copia": copia,
}
AUXILIARES.update(
    {
        "_m_dp": DOSPUNTOS,
        "_m_nd": INDEFINIDO,
        "_m_nada": VERTEDERO,
        "_m_Capturable": (ErrorMatlab, NameError, ValueError, TypeError, RecursionError),
    }
)


def convertir_error(exc):
    """Traduce una excepción de Python o NumPy al ``ErrorMatlab`` equivalente.

    Args:
        exc: excepción capturada.

    Returns:
        El ``ErrorMatlab`` correspondiente, o ``None`` si la excepción no es un error MATLAB
        (por ejemplo un fallo interno, que no debe enmascararse).
    """
    if isinstance(exc, ErrorMatlab):
        return exc
    if isinstance(exc, NameError):
        nombre = getattr(exc, "name", None) or (re.search(r"'(\w+)'", str(exc)) or [None, "?"])[1]
        return ErrorMatlab("no_definido", f"Undefined function or variable '{nombre}'.")
    if isinstance(exc, ValueError):
        return ErrorMatlab("dimensiones", f"Arrays have incompatible sizes for this operation ({exc}).")
    if isinstance(exc, TypeError) and re.search(r"positional argument|required", str(exc)):
        return ErrorMatlab("argumentos", "Wrong number of input arguments.")
    if isinstance(exc, RecursionError):
        return ErrorMatlab("recursion", "Maximum recursion limit reached.")
    return None
