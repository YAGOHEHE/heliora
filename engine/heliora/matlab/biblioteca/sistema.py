"""Funciones de control, errores y espacio de trabajo."""
from __future__ import annotations

import re
import time

import numpy as np

from heliora.matlab import funciones
from heliora.matlab.biblioteca.base import a_texto, matlab
from heliora.matlab.contexto import ctx
from heliora.matlab.valores import ErrorMatlab, Excepcion, Manejador, clase_de

_IDENTIFICADOR = re.compile(r"^[A-Za-z][\w-]*(:[\w-]+)+$")
_MARCA_TIC = [time.perf_counter()]


def _marco():
    """Marco de la función activa.

    Raises:
        ErrorMatlab: `no_definido` si no hay función en ejecución.
    """
    if not ctx.marcos:
        raise ErrorMatlab("no_definido", "'nargin' and 'nargout' are only defined inside a function.")
    return ctx.marcos[-1]


@matlab("nargin")
def nargin():
    """Número de argumentos con que se llamó a la función activa."""
    return float(_marco().nargin)


@matlab("nargout")
def nargout():
    """Número de salidas pedidas a la función activa."""
    return float(_marco().nargout)


@matlab("error")
def error(*args):
    """Lanza un error; con un primer argumento de la forma `comp:id` y más argumentos, ese es el identificador."""
    if not args:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    if isinstance(args[0], dict):
        raise ErrorMatlab(str(args[0].get("identifier", "")), str(args[0].get("message", "")))
    plantilla = a_texto(args[0])
    identificador = ""
    if len(args) > 1 and _IDENTIFICADOR.match(plantilla):
        identificador, args = plantilla, args[1:]
        plantilla = a_texto(args[0])
    from heliora.matlab.biblioteca.cadenas import _aplanar, _escapes, formatear

    mensaje = formatear(_escapes(plantilla), _aplanar(args[1:])) if len(args) > 1 or "%" in plantilla \
        or "\\" in plantilla else plantilla
    raise ErrorMatlab(identificador, mensaje)


@matlab("rethrow")
def rethrow(e):
    """Vuelve a lanzar un error capturado."""
    if isinstance(e, Excepcion):
        error = ErrorMatlab(e.identifier, e.message, pila=list(e.pila))
        error.relanzado_en = e.marco
        raise error
    if isinstance(e, dict) and "message" in e:
        raise ErrorMatlab(str(e.get("identifier", "")), str(e["message"]))
    raise ErrorMatlab("tipo", "rethrow: ERR must be a struct or an MException.")


@matlab("feval", nargout=True)
def feval(f, *args, nargout=1):
    """Llama a una función dada por nombre o manejador."""
    if type(f) is str:
        f = funciones.resolver(f)
    resultado = funciones.llamar(f, list(args), nargout)
    return resultado if len(resultado) != 1 else resultado[0]


@matlab("str2func")
def str2func(texto):
    """Manejador a partir de su texto: `'@(x) x+1'` o el nombre de una función."""
    texto = a_texto(texto).strip()
    if texto.startswith("@"):
        return ctx.interprete.evaluar_expresion(texto)
    return Manejador(texto, funcion=funciones.resolver(texto))


@matlab("exist")
def exist(nombre, tipo=None):
    """Indica si un nombre existe como variable (1), archivo (2) o función incorporada (5); 0 si no."""
    nombre = a_texto(nombre)
    if nombre in ctx.pila_espacios[-1] and ctx.es_usuario(nombre):
        return 1.0
    if tipo is not None and a_texto(tipo) == "var":
        return 0.0
    from heliora.matlab.biblioteca import REGISTRO

    if ctx.interprete.buscar(nombre) is not None:
        return 2.0
    return 5.0 if nombre in REGISTRO else 0.0


@matlab("eval")
def eval_(codigo, captura=None):
    """Ejecuta código MATLAB en el espacio de trabajo activo; el segundo argumento es el código si falla."""
    try:
        ctx.interprete.ejecutar_aqui(a_texto(codigo))
    except ErrorMatlab:
        if captura is None:
            raise
        ctx.interprete.ejecutar_aqui(a_texto(captura))


@matlab("clear", "clearvars")
def clear(*nombres):
    """Elimina variables del espacio activo; sin argumentos, todas las del usuario."""
    espacio = ctx.pila_espacios[-1]
    if not nombres or nombres[0] in ("all", "-all", "variables"):
        objetivo = [n for n in espacio if ctx.es_usuario(n)]
    else:
        objetivo = []
        for patron in nombres:
            regex = re.compile("^" + re.escape(a_texto(patron)).replace(r"\*", ".*") + "$")
            objetivo.extend(n for n in espacio if regex.match(n) and ctx.es_usuario(n))
    for n in objetivo:
        espacio.pop(n, None)


@matlab("clc", "close")
def clc(*_):
    """Orden sin efecto en un intérprete sin ventana de comandos ni gráficas."""


@matlab("addpath")
def addpath(*carpetas):
    """Añade carpetas al principio de la ruta de búsqueda."""
    ctx.interprete.ruta[:0] = [a_texto(c) for c in carpetas if type(c) is str]


@matlab("rmpath")
def rmpath(*carpetas):
    """Quita carpetas de la ruta de búsqueda."""
    ctx.interprete.ruta[:] = [r for r in ctx.interprete.ruta if r not in carpetas]


@matlab("who", "whos")
def who():
    """Muestra los nombres de las variables del usuario."""
    nombres = sorted(n for n in ctx.pila_espacios[-1] if ctx.es_usuario(n))
    if nombres:
        ctx.salida.append("Variables:\n" + "  ".join(nombres) + "\n")


@matlab("format")
def format_(modo="short"):
    """Fija el formato de salida (`short` o `long`)."""
    modo = a_texto(modo)
    if modo not in ("short", "long"):
        raise ErrorMatlab("tipo", f"format: unrecognized format '{modo}'.")
    ctx.formato = modo


@matlab("tic")
def tic():
    """Inicia el cronómetro."""
    _MARCA_TIC[0] = time.perf_counter()


@matlab("toc")
def toc():
    """Segundos desde el último `tic`."""
    return time.perf_counter() - _MARCA_TIC[0]


@matlab("isvarname")
def isvarname(nombre):
    """Indica si la cadena es un nombre de variable válido."""
    return type(nombre) is str and re.fullmatch(r"[A-Za-z]\w*", nombre) is not None


@matlab("validateattributes", "assert")
def assert_(condicion, *_):
    """Lanza un error si la condición no se cumple."""
    if not (isinstance(condicion, bool) and condicion) and not (
            isinstance(condicion, np.ndarray) and condicion.size and condicion.all()) and condicion != 1.0:
        raise ErrorMatlab("aserto", "assert (cond) failed.")


__all__ = ["clase_de"]
