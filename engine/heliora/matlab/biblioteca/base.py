"""Registro de las funciones incorporadas, su decorador y los ayudantes comunes de las familias."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab.indexado import forma
from heliora.matlab.valores import ErrorMatlab, Estructuras, como_matriz, normalizar

REGISTRO = {}

__all__ = ["REGISTRO", "a_texto", "celda_de", "entero", "forma", "matlab", "numerico", "texto_de_celda"]


def matlab(*nombres, nargout=False):
    """Registra una función de Python con uno o varios nombres MATLAB.

    Args:
        nombres: nombres MATLAB con los que se invoca la función.
        nargout: si es True, la función recibe el número de salidas pedido en el argumento `nargout`.

    Returns:
        Decorador que anota la función y la añade a `REGISTRO`.
    """

    def registrar(funcion):
        """Anota y registra la función."""
        funcion.es_incorporada = True
        funcion.con_nargout = nargout
        for nombre in nombres:
            REGISTRO[nombre] = funcion
        return funcion

    return registrar


def numerico(x):
    """Matriz 2-D `float64`, `complex128` de un valor numérico, lógico o de texto (los lógicos pasan a double).

    Raises:
        ErrorMatlab: `tipo` si el valor es una celda, una estructura o una función.
    """
    m = como_matriz(x)
    if m.dtype == object:
        raise ErrorMatlab("tipo", "Wrong type of argument: expected a numeric array.")
    return m.astype(np.float64) if m.dtype == np.bool_ else m


def entero(x, nombre="argument"):
    """Entero de Python de un escalar real.

    Raises:
        ErrorMatlab: `tipo` si el valor no es un escalar real finito.
    """
    m = como_matriz(x)
    if m.size != 1 or m.dtype == object or np.iscomplexobj(m) or not math.isfinite(float(m.ravel()[0])):
        raise ErrorMatlab("tipo", f"The {nombre} must be a finite real scalar.")
    return int(m.ravel()[0])


def a_texto(x):
    """Cadena de un argumento de texto.

    Raises:
        ErrorMatlab: `tipo` si no es una cadena.
    """
    if type(x) is not str:
        raise ErrorMatlab("tipo", "Argument must be a character vector.")
    return x


def celda_de(filas, forma_=None):
    """Celda a partir de una lista de valores (fila) o de filas; los valores se ceden.

    Args:
        filas: lista de valores o lista de listas.
        forma_: (filas, columnas) si se parte de una lista plana.
    """
    from heliora.matlab.contexto import ceder

    if forma_ is not None:
        c = np.empty(forma_, dtype=object)
        for k, v in enumerate(filas):
            c.flat[k] = ceder(v)
        return c
    c = np.empty((len(filas), len(filas[0]) if filas else 0), dtype=object)
    for i, fila in enumerate(filas):
        for j, v in enumerate(fila):
            c[i, j] = ceder(v)
    return c


def texto_de_celda(c):
    """Lista de cadenas de una celda de cadenas.

    Raises:
        ErrorMatlab: `tipo` si algún elemento no es una cadena.
    """
    if type(c) is str:
        return [c]
    if not (isinstance(c, np.ndarray) and c.dtype == object) or isinstance(c, Estructuras):
        raise ErrorMatlab("tipo", "Argument must be a cell array of character vectors.")
    return [a_texto(v) for v in c.ravel(order="F")]


def resultado(x):
    """Normaliza el resultado de una función incorporada."""
    return normalizar(x)
