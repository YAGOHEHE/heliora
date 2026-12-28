"""Eco de sentencias y `disp` al estilo `format short` / `format long`."""
from __future__ import annotations

import math

import numpy as np

from heliora.matlab.contexto import ctx
from heliora.matlab.sistemas import Sistema
from heliora.matlab.sistemas import texto as texto_de_sistema
from heliora.matlab.valores import Estructuras, Manejador, clase_de

_DECIMALES = {"short": 4, "long": 15}
# Umbral de los enteros a partir del cual MATLAB pasa a notación científica (short y long coinciden).
_ENTERO_MAXIMO = 1e9


def _decimales():
    """Decimales del formato activo."""
    return _DECIMALES.get(ctx.formato, 4)


def _es_entero(x):
    """Indica si un real finito es un entero."""
    return math.isfinite(x) and float(x).is_integer()


def _especial(x):
    """Texto de NaN o Inf, o None si el número es finito."""
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Inf" if x > 0 else "-Inf"
    return None


def _cientifico(x, d):
    """Notación científica `1.2346e+05` con `d` decimales."""
    return f"{x:.{d}e}"


def _escalar_real(x, enteros=True):
    """Texto de un real escalar en el formato activo; con `enteros` False un entero lleva decimales."""
    texto = _especial(x)
    if texto:
        return texto
    d = _decimales()
    if enteros and _es_entero(x):
        return f"{x:.0f}" if abs(x) < _ENTERO_MAXIMO else _cientifico(x, d)
    if abs(x) >= 10 ** (d + 1 if d > 4 else 3) or (0 < abs(x) < 1e-3):
        return _cientifico(x, d)
    if d > 4:
        return f"{x:.{max(d - math.floor(math.log10(abs(x))), 1) if abs(x) >= 1 else d}f}"
    return f"{x:.{d}f}"


def _escalar_complejo(z):
    """Texto de un complejo escalar; MATLAB no usa el formato de enteros en las partes de un complejo."""
    signo = "-" if (z.imag < 0 or (z.imag == 0 and math.copysign(1, z.imag) < 0)) else "+"
    return f"{_escalar_real(z.real, False)} {signo} {_escalar_real(abs(z.imag), False)}i"


def _escalar(x):
    """Texto de un escalar numérico o lógico."""
    if type(x) is bool or isinstance(x, np.bool_):
        return "1" if x else "0"
    return _escalar_complejo(x) if isinstance(x, complex) else _escalar_real(float(x))


def _columnas(m):
    """Cuerpo de una matriz numérica como líneas de texto y factor común (1 si no hay)."""
    d = _decimales()
    if m.dtype == np.bool_:
        return _alinear([[str(int(v)) for v in fila] for fila in m], 3), 1.0
    if np.iscomplexobj(m):
        texto = [[_escalar_complejo(complex(v)) for v in fila] for fila in m]
        return _alinear(texto, 3), 1.0
    finitos = np.abs(m[np.isfinite(m)])
    todos_enteros = all(_es_entero(v) for v in m.ravel() if math.isfinite(v))
    maximo = float(finitos.max()) if finitos.size else 0.0
    if todos_enteros:
        if maximo < _ENTERO_MAXIMO:
            texto = [[_especial(v) or f"{v:.0f}" for v in fila] for fila in m]
            return _alinear(texto, 3), 1.0
        exponente = math.floor(math.log10(maximo))
    else:
        exponente = math.floor(math.log10(maximo)) if maximo > 0 else 0
    escala = 1.0
    if exponente >= 3 or (exponente <= -3 and maximo > 0 and not todos_enteros):
        escala = 10.0 ** exponente if d == 4 else 1.0
    if escala != 1.0:
        m = m / escala
    texto = [[_especial(v) or f"{v:.{d}f}" for v in fila] for fila in m]
    return _alinear(texto, 3), escala


def _alinear(texto, separacion):
    """Alinea a la derecha las celdas de una tabla de textos."""
    ancho = max((len(t) for fila in texto for t in fila), default=0) + separacion
    return ["".join(t.rjust(ancho) for t in fila) for fila in texto]


def _cuerpo_matriz(m):
    """Líneas de una matriz numérica o lógica, con la cabecera de factor común si la hay."""
    lineas, escala = _columnas(m)
    if escala != 1.0:
        cabecera = f"   {_cientifico(escala, 1)} *"
        return [cabecera, "", *lineas]
    return lineas


def _texto_celda(v):
    """Contenido de una celda de una celda al estilo de MATLAB: `[1]`, `'a'`, `{1x2 cell}`."""
    if type(v) is str:
        return f"'{v}'"
    if isinstance(v, np.ndarray) and v.dtype == object:
        return f"{{{v.shape[0]}×{v.shape[1]} cell}}"
    if isinstance(v, (dict, Estructuras)):
        n = 1 if isinstance(v, dict) else v.size
        return f"[{n}×1 struct]" if n == 1 else f"[{v.shape[0]}×{v.shape[1]} struct]"
    if isinstance(v, Manejador):
        return v.texto
    if isinstance(v, Sistema):
        return f"[{v.forma[0]}×{v.forma[1]} {v.tipo}]"
    if isinstance(v, np.ndarray):
        if v.size == 0:
            return f"[{v.shape[0]}×{v.shape[1]} {clase_de(v)}]"
        return f"[{v.shape[0]}×{v.shape[1]} {clase_de(v)}]"
    return f"[{_escalar(v)}]"


def _vacio(v):
    """Texto de una matriz vacía."""
    return f"[]({v.shape[0]}×{v.shape[1]})" if v.shape != (0, 0) else "[]"


def disp_texto(v, sangria=0):
    """Texto de `disp(v)` sin salto de línea final."""
    espacio = " " * sangria
    if type(v) is str:
        return espacio + v
    if isinstance(v, Manejador):
        return espacio + v.texto
    if isinstance(v, Sistema):
        return texto_de_sistema(v)
    if isinstance(v, np.ndarray) and v.dtype == object and not isinstance(v, Estructuras):
        return "\n".join(_lineas_celda(v, sangria))
    if isinstance(v, (dict, Estructuras)):
        return "\n".join(_lineas_estructura(v, sangria))
    if isinstance(v, np.ndarray):
        if v.size == 0:
            return espacio + _vacio(v)
        return "\n".join(espacio + linea for linea in _cuerpo_matriz(v))
    return espacio + _escalar(v)


def _lineas_celda(c, sangria):
    """Líneas del cuerpo de una celda."""
    espacio = " " * sangria
    if c.size == 0:
        return [espacio + "{}" + (f"({c.shape[0]}×{c.shape[1]})" if c.shape != (0, 0) else "")]
    texto = [[_texto_celda(v) for v in fila] for fila in c]
    ancho = max(len(t) for fila in texto for t in fila) + 4
    return [espacio + "".join(f"{{{t}}}".ljust(ancho + 2) for t in fila).rstrip() for fila in texto]


def _lineas_estructura(s, sangria):
    """Líneas del cuerpo de una estructura o matriz de estructuras."""
    espacio = " " * sangria
    if isinstance(s, Estructuras):
        campos = list(s.flat[0]) if s.size else []
        return [f"{espacio}{s.shape[0]}×{s.shape[1]} struct array with fields:", *(f"{espacio}    {c}" for c in campos)]
    lineas = [f"{espacio}struct with fields:", ""]
    for nombre, v in s.items():
        lineas.extend(_campo(nombre, v, sangria + 4))
    return lineas


def _campo(nombre, v, sangria):
    """Líneas de un campo de estructura."""
    espacio = " " * sangria
    if isinstance(v, (np.ndarray, dict)) and not (isinstance(v, np.ndarray) and v.size <= 1 and v.dtype != object):
        if isinstance(v, np.ndarray) and v.dtype != object and v.ndim == 2 and v.size > 0:
            return [f"{espacio}{nombre}:", *(" " * (sangria + 4) + t for t in _cuerpo_matriz(v)), ""]
        if isinstance(v, np.ndarray) and v.dtype == object and not isinstance(v, Estructuras):
            return [f"{espacio}{nombre}:", *_lineas_celda(v, sangria + 4), ""]
        return [f"{espacio}{nombre}:", *_lineas_estructura(v, sangria + 4), ""]
    if isinstance(v, np.ndarray):
        return [f"{espacio}{nombre}: {_vacio(v)}"]
    return [f"{espacio}{nombre}: {_texto_celda(v) if type(v) is str or isinstance(v, Sistema) else disp_texto(v)}"]


def eco(nombre, v):
    """Texto del eco de una sentencia sin punto y coma, con salto de línea final."""
    if type(v) is str:
        return f"{nombre} = '{v}'\n" if len(v) else f"{nombre} = ''\n"
    if isinstance(v, Manejador):
        return f"{nombre} =\n\n  function_handle with value:\n\n    {v.texto}\n\n"
    if isinstance(v, Sistema):
        return f"{nombre} =\n\n{texto_de_sistema(v)}\n\n"
    if isinstance(v, np.ndarray) and v.dtype == object and not isinstance(v, Estructuras):
        cabecera = f"  {v.shape[0]}×{v.shape[1]} cell array"
        cuerpo = _lineas_celda(v, 4) if v.size else []
        return f"{nombre} =\n\n{cabecera}\n\n" + "\n".join(cuerpo) + ("\n\n" if cuerpo else "\n")
    if isinstance(v, (dict, Estructuras)):
        return f"{nombre} =\n\n" + "\n".join(_lineas_estructura(v, 2)) + "\n\n"
    if isinstance(v, np.ndarray):
        if v.size == 0:
            return f"{nombre} = {_vacio(v)}\n"
        cuerpo = "\n".join(_cuerpo_matriz(v))
        etiqueta = "  logical\n\n" if v.dtype == np.bool_ else ""
        return f"{nombre} =\n\n{etiqueta}{cuerpo}\n\n"
    if type(v) is bool:
        return f"{nombre} =\n\n  logical\n\n   {int(v)}\n\n"
    return f"{nombre} = {_escalar(v)}\n"
