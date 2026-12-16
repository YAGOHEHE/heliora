"""Funciones de cadenas, formato de texto y conversión entre números y texto."""
from __future__ import annotations

import math
import re

import numpy as np

from heliora.matlab import formato
from heliora.matlab.biblioteca.base import (
    a_texto,
    celda_de,
    entero,
    matlab,
    numerico,
    texto_de_celda,
)
from heliora.matlab.contexto import ctx
from heliora.matlab.valores import ErrorMatlab, normalizar

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
_ESPECIFICACION = re.compile(
    r"%(?P<banderas>[-+ 0#]*)(?P<ancho>\d+|\*)?(?:\.(?P<precision>\d+|\*))?(?P<tipo>[diouxXfeEgGcs%])")


def _escapes(texto):
    r"""Interpreta las secuencias de escape de un formato (`\n`, `\t`...)."""
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), texto)


def _aplanar(args):
    """Lista plana de valores de los argumentos de `sprintf`: un número por elemento, una cadena entera."""
    plano = []
    for a in args:
        if type(a) is str:
            plano.append(a)
        elif isinstance(a, (float, bool, complex)):
            plano.append(float(a.real) if isinstance(a, complex) else float(a))
        elif isinstance(a, np.ndarray) and a.dtype != object:
            plano.extend(float(v) for v in a.ravel(order="F").real)
        else:
            raise ErrorMatlab("tipo", "Wrong type argument 'cell array'.")
    return plano


def _especial(valor):
    """Texto de NaN o Inf, o None si el valor es finito."""
    if math.isnan(valor):
        return "NaN"
    return None if math.isfinite(valor) else ("Inf" if valor > 0 else "-Inf")


def _convertir(espec, valor):
    """Formatea un valor con una especificación `%...`, adaptando la conversión al tipo del dato como MATLAB."""
    banderas, ancho, precision, tipo = espec["banderas"], espec["ancho"] or "", espec["precision"], espec["tipo"]
    if tipo == "c" and isinstance(valor, float):
        return chr(int(valor))
    if isinstance(valor, str):
        return f"%{banderas.replace('0', '')}{ancho}s" % valor
    especial = _especial(valor)
    if especial:
        return f"%{banderas.replace('0', '')}{ancho}s" % especial
    if tipo == "s":
        return f"%{banderas}{ancho}s" % (chr(int(valor)) if valor.is_integer() else f"{valor:g}")
    if tipo in "diouxXc":
        if valor.is_integer():
            return f"%{banderas}{ancho}{'d' if tipo in 'diuc' else tipo}" % int(valor)
        tipo = "e"
    p = f".{precision}" if precision is not None else ""
    return f"%{banderas}{ancho}{p}{tipo}" % valor


def formatear(formato_, args):
    """Aplica un formato `printf` de MATLAB: se reutiliza mientras queden argumentos.

    Cuando los argumentos se agotan a mitad de una pasada, el texto termina justo antes de la primera
    especificación sin dato.

    Args:
        formato_: cadena de formato con escapes ya interpretados.
        args: valores de los argumentos (números y cadenas).

    Returns:
        Texto resultante.
    """
    valores = list(args)
    especificaciones = [m for m in _ESPECIFICACION.finditer(formato_) if m.group("tipo") != "%"]
    salida = []
    primera = True
    while primera or (valores and especificaciones):
        primera = False
        pos = 0
        for m in _ESPECIFICACION.finditer(formato_):
            salida.append(formato_[pos:m.start()])
            pos = m.end()
            if m.group("tipo") == "%":
                salida.append("%")
            elif valores:
                espec = m.groupdict()
                for clave in ("ancho", "precision"):
                    if espec[clave] == "*":
                        espec[clave] = str(int(valores.pop(0)))
                if espec["tipo"] != "s" and type(valores[0]) is str:
                    valores[:1] = [float(ord(c)) for c in valores[0]]
                salida.append(_convertir(espec, valores.pop(0)))
            elif args:
                return "".join(salida)
        salida.append(formato_[pos:])
    return "".join(salida)


@matlab("sprintf")
def sprintf(formato_, *args):
    """Texto formateado como `printf`."""
    return formatear(_escapes(a_texto(formato_)), _aplanar(args))


@matlab("fprintf")
def fprintf(*args):
    """Escribe texto formateado en la salida; un primer argumento numérico es el identificador de archivo."""
    if args and not isinstance(args[0], str):
        args = args[1:]
    ctx.salida.append(sprintf(*args))


@matlab("disp")
def disp(x):
    """Muestra un valor sin su nombre."""
    ctx.salida.append(formato.disp_texto(x) + "\n")


@matlab("display")
def display(x):
    """Muestra un valor sin su nombre."""
    disp(x)


def _g(valor, cifras):
    """`%g` con `cifras` cifras significativas."""
    return f"%.{cifras}g" % valor


@matlab("num2str")
def num2str(x, formato_=None):
    """Texto de un número o de una fila de números."""
    if type(x) is str:
        return x
    a = numerico(x)
    if a.shape[0] > 1:
        raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
    if formato_ is not None:
        if type(formato_) is str:
            return "".join(formatear(_escapes(formato_), [float(v)]) for v in a.ravel().real).strip()
        cifras = entero(formato_, "precision")
        return "  ".join(_g(v, cifras) for v in a.ravel().real)
    if np.iscomplexobj(a):
        raise ErrorMatlab("no_admitido", "num2str of complex values is not supported.")
    v = a.ravel()
    if a.dtype == np.bool_ or all(float(t).is_integer() for t in v if math.isfinite(t)):
        textos = [_g_entero(t) for t in v]
        ancho = max(len(t) for t in textos) + 2 if len(v) > 1 else 0
        return "".join(t.rjust(ancho) for t in textos).strip() if len(v) > 1 else textos[0] if textos else ""
    digitos = math.floor(math.log10(max(np.abs(v[np.isfinite(v)]).max(initial=0), 1))) + 5 if v.size else 5
    textos = [_g(t, digitos) if math.isfinite(t) else _g_entero(t) for t in v]
    ancho = max(len(t) for t in textos) + 2
    return "".join(t.rjust(ancho) for t in textos).strip() if len(v) > 1 else textos[0]


def _g_entero(t):
    """Texto de un entero o valor especial para `num2str`."""
    if math.isnan(t):
        return "NaN"
    if math.isinf(t):
        return "Inf" if t > 0 else "-Inf"
    return f"{t:.0f}"


@matlab("int2str")
def int2str(x):
    """Texto del entero más próximo."""
    a = numerico(x)
    redondeado = np.sign(a) * np.floor(np.abs(a) + 0.5)
    return num2str(normalizar(redondeado))


@matlab("mat2str")
def mat2str(x):
    """Texto que reproduce la matriz como literal MATLAB."""
    if type(x) is str:
        return f"'{x}'"
    a = numerico(x)

    def valor(v):
        """Texto de un elemento."""
        if a.dtype == np.bool_:
            return "true" if v else "false"
        return _g_entero(v) if not math.isfinite(v) or float(v).is_integer() else _g(v, 15)

    if a.size == 1:
        return valor(a.flat[0])
    filas = [" ".join(valor(v) for v in fila) for fila in a]
    return "[" + ";".join(filas) + "]"


@matlab("str2double")
def str2double(x):
    """Convierte una cadena en número; NaN si no es un número."""
    if type(x) is not str:
        return math.nan
    try:
        return float(x.strip().replace("Inf", "inf"))
    except ValueError:
        return math.nan


@matlab("str2num")
def str2num(x):
    """Evalúa una cadena como expresión numérica."""
    return ctx.interprete.evaluar_expresion(a_texto(x))


def _por_elementos(funcion):
    """Aplica una función de cadena a una cadena o a cada cadena de una celda."""

    def aplicar(x, *resto):
        """Aplica la función a una cadena o a una celda de cadenas."""
        if type(x) is str:
            return funcion(x, *resto)
        textos = texto_de_celda(x)
        r = np.empty(len(textos), dtype=object)
        for k, t in enumerate(textos):
            r[k] = funcion(t, *resto)
        return r.reshape(x.shape, order="F")

    aplicar.__doc__ = funcion.__doc__
    return aplicar


matlab("upper", "toupper")(_por_elementos(lambda s: s.upper()))
matlab("lower", "tolower")(_por_elementos(lambda s: s.lower()))
matlab("strtrim")(_por_elementos(lambda s: s.strip(" \t\n\v\f\r\0")))


@matlab("strrep")
def strrep(s, viejo, nuevo):
    """Sustituye todas las apariciones de una cadena por otra."""
    return a_texto(s).replace(a_texto(viejo), a_texto(nuevo)) if a_texto(viejo) else s


@matlab("strcat")
def strcat(*args):
    """Concatena cadenas; las de entrada de tipo carácter pierden los espacios finales."""
    return "".join(a.rstrip(" \t\n\v\f\r\0") if type(a) is str else a_texto(a) for a in args)


def _comparar(igualdad):
    """Crea una comparación de cadenas que admite una celda en cualquiera de los dos lados."""

    def comparar(a, b, *n):
        """Compara cadenas; con una celda devuelve un vector lógico."""
        cuenta = entero(n[0], "n") if n else None
        if type(a) is str and type(b) is str:
            return igualdad(a, b, cuenta)
        c, otro = (a, b) if type(a) is not str else (b, a)
        if not (isinstance(c, np.ndarray) and c.dtype == object):
            return False
        r = np.array([[type(v) is str and type(otro) is str and igualdad(v, otro, cuenta) for v in
                       c.ravel(order="F")]]).reshape(c.shape)
        return normalizar(r)

    return comparar


matlab("strcmp")(_comparar(lambda a, b, n: a == b))
matlab("strcmpi")(_comparar(lambda a, b, n: a.lower() == b.lower()))
matlab("strncmp")(_comparar(lambda a, b, n: len(a) >= n and len(b) >= n and a[:n] == b[:n]))
matlab("strncmpi")(_comparar(lambda a, b, n: len(a) >= n and len(b) >= n and a[:n].lower() == b[:n].lower()))


@matlab("strfind")
def strfind(s, patron):
    """Posiciones (base 1) donde aparece el patrón, solapadas incluidas."""
    s, patron = a_texto(s), a_texto(patron)
    pos = [i + 1.0 for i in range(len(s) - len(patron) + 1) if patron and s.startswith(patron, i)]
    return normalizar(np.array(pos).reshape(1, -1)) if pos else np.zeros((1, 0))


@matlab("strsplit")
def strsplit(s, delimitador=" "):
    """Divide una cadena en una celda fila por un delimitador."""
    partes = a_texto(s).split(_escapes(a_texto(delimitador)))
    return celda_de(partes, (1, len(partes)))


@matlab("strjoin")
def strjoin(c, delimitador=" "):
    """Une las cadenas de una celda con un delimitador."""
    return _escapes(a_texto(delimitador)).join(texto_de_celda(c))


@matlab("isspace")
def isspace(s):
    """Indica, para cada carácter, si es un espacio en blanco."""
    if type(s) is not str:
        return False if isinstance(s, float) else normalizar(np.zeros_like(numerico(s), dtype=bool))
    return normalizar(np.array([[c in " \t\n\v\f\r" for c in s]], dtype=bool)) if s else np.zeros((0, 0), dtype=bool)
