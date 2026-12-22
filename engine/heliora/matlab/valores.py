"""Tipos del modelo de datos del intérprete MATLAB y conversiones desde y hacia Python."""
from __future__ import annotations

import os

import numpy as np

from heliora.matlab.volcado import Estructuras

__all__ = ["PALABRAS_CLAVE", "ErrorMatlab", "Estructura", "Estructuras", "Excepcion", "Manejador", "clase_de",
           "como_matriz", "desde_python", "es_dato", "normalizar"]

# Límite de elementos de una matriz creada por el intérprete (1 GiB de doubles).
MAX_ELEMENTOS = 2**27

PALABRAS_CLAVE = ("break", "case", "catch", "continue", "else", "elseif", "end", "for", "function", "global", "if",
                  "otherwise", "persistent", "return", "switch", "try", "while")


class ErrorMatlab(Exception):
    """Error de ejecución con identificador, mensaje y posición en el código MATLAB."""

    def __init__(self, identificador, mensaje, linea=None, archivo=None, pila=None):
        """Crea el error.

        Args:
            identificador: identificador de error (`indice_fuera`, `mod:falta`...); vacío si no tiene.
            mensaje: texto del error.
            linea: línea MATLAB (1-based) donde se produjo, si se conoce.
            archivo: ruta del archivo `.m` donde se produjo; None si es el código recibido.
            pila: lista de pares (archivo, línea) de las unidades activas, de fuera hacia dentro.
        """
        super().__init__(mensaje)
        self.identificador = identificador
        self.mensaje = mensaje
        self.linea = linea
        self.archivo = archivo
        self.pila = pila or []
        # Marco de Python de la unidad que capturó el error que `rethrow` relanza: la pila ya contiene esa
        # unidad, y `situar` no la añade ni añade las que se ejecutan por debajo de ella.
        self.relanzado_en = None


class Estructura(dict):
    """Estructura 1×1 creada por el intérprete; la subclase admite referencias débiles (ver `contexto.propios`)."""


class Excepcion:
    """Valor que `catch ident` asigna: mensaje, identificador y pila del error capturado."""

    def __init__(self, identificador, mensaje, pila=(), marco=None):
        """Crea la excepción capturada; `marco` es el marco de Python de la unidad que la capturó."""
        self.identifier = identificador
        self.message = mensaje
        self.marco = marco
        self.pila = list(pila)
        self.stack = _pila_matlab(self.pila)


def _pila_matlab(pila):
    """Convierte los pares (archivo, línea) en la matriz N×1 de estructuras `file`, `name`, `line` de MATLAB."""
    r = np.empty((len(pila), 1), dtype=object).view(Estructuras)
    for k, (archivo, linea) in enumerate(reversed(pila)):
        archivo = archivo or ""
        r[k, 0] = Estructura(file=archivo, name=os.path.splitext(os.path.basename(archivo))[0],
                             line=float(linea or 0))
    return r


class Invocable:
    """Base de los objetos que el intérprete invoca con `llamar(args, nargout)`: manejadores, funciones y scripts."""

    __slots__ = ()


class Manejador(Invocable):
    """Manejador de función: `@nombre` (envuelve una función ya resuelta) o `@(args) expresión`."""

    es_manejador = True

    def __init__(self, texto, funcion=None, parametros=(), codigo=None, capturas=None, globales=None):
        """Crea el manejador.

        Args:
            texto: representación que devuelve `func2str`.
            funcion: objeto invocable ya resuelto (manejadores de función con nombre).
            parametros: nombres de los parámetros de una anónima.
            codigo: código compilado del cuerpo de una anónima; devuelve la tupla de salidas.
            capturas: variables capturadas por valor al crear la anónima.
            globales: globales de la unidad donde se creó la anónima.
        """
        self.texto = texto
        self.funcion = funcion
        self.parametros = tuple(parametros)
        self.codigo = codigo
        self.capturas = capturas or {}
        self.globales = globales

    def llamar(self, args, nargout):
        """Invoca el manejador y devuelve la tupla de salidas."""
        from heliora.matlab import funciones

        if self.funcion is not None:
            return funciones.llamar(self.funcion, args, nargout)
        return funciones.evaluar_anonima(self, args, nargout)


def es_dato(x):
    """Indica si `x` es un valor de datos MATLAB (no una función ni un manejador)."""
    return not isinstance(x, Invocable) and not callable(x)


def _real_si_cabe(z):
    """Devuelve la parte real de un complejo con parte imaginaria nula."""
    return z.real if z.imag == 0 else z


def normalizar(x):
    """Reduce un resultado a su forma canónica: escalares de Python, sin parte imaginaria nula, sin enteros.

    Args:
        x: escalar de Python o NumPy, o ndarray.

    Returns:
        Escalar `float`, `bool` o `complex` si el valor es 1×1 numérico o lógico; ndarray `float64`,
        `complex128`, `bool` u `object` en otro caso; una `Estructuras` 1×1 pasa a `Estructura`.
    """
    t = type(x)
    if t is float or t is bool or t is str:
        return x
    if t is complex:
        return _real_si_cabe(x)
    if isinstance(x, np.ndarray):
        return _normalizar_matriz(x)
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, (np.floating, np.integer)):
        return float(x)
    if isinstance(x, np.complexfloating):
        return _real_si_cabe(complex(x))
    if t is int:
        return float(x)
    return x


def _normalizar_matriz(x):
    """Forma canónica de un ndarray."""
    if isinstance(x, Estructuras):
        if x.shape == (1, 1):
            return x[0, 0]
        return x
    kind = x.dtype.kind
    if kind == "O":
        return x
    if x.shape == (1, 1):
        return normalizar(x[0, 0])
    if kind == "c":
        if not x.imag.any():
            return np.ascontiguousarray(x.real)
        return x if x.dtype == np.complex128 else x.astype(np.complex128)
    if kind == "b" or x.dtype == np.float64:
        return x
    return x.astype(np.float64)


def como_matriz(x):
    """Convierte un valor numérico, lógico o de texto en un ndarray 2-D (los escalares pasan a 1×1).

    Raises:
        ErrorMatlab: `tipo` si el valor no es numérico, lógico ni de texto.
    """
    t = type(x)
    if t is float or t is bool or t is complex:
        return np.array([[x]])
    if t is str:
        return np.array([[float(ord(c)) for c in x]]) if x else np.zeros((0, 0))
    if isinstance(x, np.ndarray):
        return x
    raise ErrorMatlab("tipo", f"Wrong type of argument: '{clase_de(x)}'.")


def clase_de(x):
    """Nombre de clase MATLAB de un valor."""
    t = type(x)
    if t is float or t is complex:
        return "double"
    if t is bool:
        return "logical"
    if t is str:
        return "char"
    if isinstance(x, (dict, Estructuras)):
        return "struct"
    if isinstance(x, np.ndarray):
        return {"O": "cell", "b": "logical"}.get(x.dtype.kind, "double")
    if isinstance(x, Manejador):
        return "function_handle"
    if isinstance(x, Excepcion):
        return "MException"
    return getattr(x, "clase_matlab", type(x).__name__)


def desde_python(x):
    """Normaliza un valor que dejó otro código Python en el espacio de trabajo, sin modificar el original.

    Args:
        x: valor leído de `ns`.

    Returns:
        El valor en el modelo de datos (vista del mismo array cuando es posible). Los objetos de otro
        tipo se devuelven intactos y son opacos para las operaciones.

    Raises:
        ErrorMatlab: `no_admitido` si es un array de más de 2 dimensiones.
    """
    t = type(x)
    if t is float or t is bool or t is str:
        return x
    if isinstance(x, np.ndarray):
        return _desde_array(x)
    if isinstance(x, (int, float, complex, np.generic)):
        return normalizar(x)
    if t is list or t is tuple:
        return _desde_lista(x)
    return x


def _desde_array(x):
    """Normaliza un ndarray de Python."""
    if x.ndim > 2:
        raise ErrorMatlab("no_admitido", f"Arrays of {x.ndim} dimensions are not supported.")
    if x.ndim == 0:
        return normalizar(x[()])
    if x.ndim == 1:
        x = x.reshape(1, -1)
    if x.dtype.kind in "iuf" and x.dtype != np.float64 or x.dtype.kind == "c" and x.dtype != np.complex128:
        x = x.astype(np.complex128 if x.dtype.kind == "c" else np.float64)
    elif x.dtype.kind not in "bifcO":
        return x
    return normalizar(x) if x.shape == (1, 1) or x.dtype.kind == "c" else x


def _desde_lista(x):
    """Lista o tupla de números (o de listas de números) como matriz; otra cosa se deja opaca."""
    try:
        a = np.array(x, dtype=np.float64)
    except (TypeError, ValueError):
        return x
    if a.size == 0:
        return np.zeros((0, 0))
    return _desde_array(a) if a.ndim <= 2 else x
