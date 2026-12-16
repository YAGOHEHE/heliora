"""Expresiones regulares, búsqueda y conversión de texto."""
from __future__ import annotations

import math
import re

import numpy as np

from heliora.matlab.biblioteca.base import (
    a_texto,
    celda_de,
    entero,
    matlab,
    numerico,
    texto_de_celda,
)
from heliora.matlab.biblioteca.cadenas import _ESCAPES, _por_elementos
from heliora.matlab.valores import ErrorMatlab, Estructura, Estructuras, normalizar

_SALIDAS = ("start", "end", "tokenextents", "match", "tokens", "names", "split")
_BANDERAS = {
    "ignorecase": (re.IGNORECASE, True), "matchcase": (re.IGNORECASE, False),
    "dotall": (re.DOTALL, True), "dotexceptnewline": (re.DOTALL, False),
    "lineanchors": (re.MULTILINE, True), "stringanchors": (re.MULTILINE, False),
    "freespacing": (re.VERBOSE, True), "literalspacing": (re.VERBOSE, False),
}
_SINTAXIS_PYTHON = re.compile(r"\\(.)|\(\?<(?![=!])", re.DOTALL)
_REEMPLAZO = re.compile(r"\\(.)|\$(\d+)", re.DOTALL)


def _es_celda(x):
    """Indica si el valor es una celda (no una estructura)."""
    return isinstance(x, np.ndarray) and x.dtype == object and not isinstance(x, Estructuras)


def _traducir(patron):
    """Convierte la sintaxis de expresión regular de MATLAB en la de Python.

    Raises:
        ErrorMatlab: `no_admitido` si el patrón usa clases POSIX, que `re` no implementa.
    """
    if "[:" in patron:
        raise ErrorMatlab("no_admitido", "POSIX character classes in regular expressions are not supported.")

    def cambiar(m):
        """Sustituye los límites de palabra y `(?<nombre>`; deja intactas las demás secuencias de escape."""
        if m.group(1) is None:
            return "(?P<"
        return r"\b" if m.group(1) in "<>" else m.group(0)

    return _SINTAXIS_PYTHON.sub(cambiar, patron)


def _opciones(opciones):
    """Separa las opciones de `regexp` en salidas pedidas, banderas de `re` y modificadores.

    Returns:
        Tupla (salidas, banderas, una_vez, vacias).

    Raises:
        ErrorMatlab: `tipo` si una opción no es texto; `dominio` si no se reconoce.
    """
    salidas, banderas, una_vez, vacias = [], re.DOTALL, False, False
    for opcion in opciones:
        nombre = a_texto(opcion).lower()
        if nombre in _SALIDAS:
            salidas.append(nombre)
        elif nombre in _BANDERAS:
            bandera, activa = _BANDERAS[nombre]
            banderas = banderas | bandera if activa else banderas & ~bandera
        elif nombre in ("once", "emptymatch", "noemptymatch", "warnings"):
            una_vez = una_vez or nombre == "once"
            vacias = nombre == "emptymatch" if nombre.endswith("emptymatch") else vacias
        else:
            raise ErrorMatlab("dominio", f"Unknown option '{opcion}'.")
    return salidas, banderas, una_vez, vacias


def _compilar(patron, banderas):
    """Compila un patrón MATLAB; `re.ASCII` restringe las clases de caracteres abreviadas a ASCII, como PCRE.

    Raises:
        ErrorMatlab: `dominio` si el patrón no es una expresión regular válida.
    """
    try:
        return re.compile(_traducir(a_texto(patron)), banderas | re.ASCII)
    except re.error as e:
        raise ErrorMatlab("dominio", f"Invalid regular expression: {e}.") from None


def _coincidencias(r, texto, vacias):
    """Coincidencias de `r` en `texto`, sin las vacías salvo que se pidan."""
    return [m for m in r.finditer(texto) if vacias or m.end() > m.start()]


def _tokens(m):
    """Textos y extensiones de los grupos que participan en la coincidencia; sin grupos, la coincidencia entera."""
    if not m.re.groups:
        return [m.group(0)], [(m.start() + 1, m.end())]
    grupos = [k for k in range(1, m.re.groups + 1) if m.group(k) is not None]
    return [m.group(k) for k in grupos], [(m.start(k) + 1, m.end(k)) for k in grupos]


def _fila(valores):
    """Matriz fila de doubles (1×0 si no hay valores)."""
    return normalizar(np.array(valores, dtype=float).reshape(1, -1))


def _nombres(coincidencias, r):
    """Estructura (1×N) con los tokens con nombre de cada coincidencia; sin coincidencias, 1×1 sin campos."""
    campos = list(r.groupindex)
    if not coincidencias:
        return Estructura()
    if len(coincidencias) == 1:
        return Estructura((c, coincidencias[0].group(c) or "") for c in campos)
    s = np.empty((1, len(coincidencias)), dtype=object).view(Estructuras)
    for k, m in enumerate(coincidencias):
        s[0, k] = Estructura((c, m.group(c) or "") for c in campos)
    return s


def _dividir(texto, coincidencias):
    """Fragmentos de `texto` entre coincidencias consecutivas."""
    limites = [0] + [p for m in coincidencias for p in (m.start(), m.end())] + [len(texto)]
    return [texto[a:b] for a, b in zip(limites[::2], limites[1::2])]


def _resultados(texto, r, una_vez, vacias):
    """Diccionario con todas las salidas de `regexp` para un texto."""
    ms = _coincidencias(r, texto, vacias)
    if una_vez:
        ms = ms[:1]
    tokens = [_tokens(m) for m in ms]
    extensiones = [normalizar(np.array(e, dtype=float).reshape(-1, 2)) for _, e in tokens]
    cuerpo = {
        "start": _fila([m.start() + 1 for m in ms]),
        "end": _fila([m.end() for m in ms]),
        "tokenextents": celda_de(extensiones, (1, len(ms))),
        "match": celda_de([m.group(0) for m in ms], (1, len(ms))),
        "tokens": celda_de([celda_de(t, (1, len(t))) for t, _ in tokens], (1, len(ms))),
        "names": _nombres(ms, r),
        "split": celda_de(_dividir(texto, ms), (1, len(ms) + 1)),
    }
    if not una_vez:
        return cuerpo
    vacio = {"start": np.zeros((0, 0)), "end": np.zeros((0, 0)), "tokenextents": np.zeros((0, 0)),
             "match": "", "tokens": np.empty((0, 0), dtype=object)}
    if not ms:
        return {**cuerpo, **vacio}
    return {**cuerpo, "start": float(ms[0].start() + 1), "end": float(ms[0].end()),
            "tokenextents": extensiones[0], "match": ms[0].group(0), "tokens": cuerpo["tokens"].flat[0]}


def _regexp(texto, patron, opciones, nargout, banderas_base):
    """Núcleo común de `regexp` y `regexpi`."""
    pedidas, banderas, una_vez, vacias = _opciones(opciones)
    banderas |= banderas_base
    orden = pedidas + [s for s in _SALIDAS if s not in pedidas]
    orden = orden[:max(nargout, 1)]
    if _es_celda(texto) and _es_celda(patron):
        raise ErrorMatlab("no_admitido", "regexp with a cell array of texts and a cell array of patterns.")
    if _es_celda(patron):
        elementos, forma = texto_de_celda(patron), patron.shape
        por_elemento = [_resultados(a_texto(texto), _compilar(p, banderas), una_vez, vacias) for p in elementos]
    elif _es_celda(texto):
        r = _compilar(patron, banderas)
        elementos, forma = texto_de_celda(texto), texto.shape
        por_elemento = [_resultados(t, r, una_vez, vacias) for t in elementos]
    else:
        r = _resultados(a_texto(texto), _compilar(patron, banderas), una_vez, vacias)
        salida = tuple(r[s] for s in orden)
        return salida if len(salida) > 1 else salida[0]
    salida = tuple(celda_de([d[s] for d in por_elemento], forma) for s in orden)
    return salida if len(salida) > 1 else salida[0]


@matlab("regexp", nargout=True)
def regexp(texto, patron, *opciones, nargout=1):
    """Busca coincidencias de una expresión regular; las salidas siguen el orden de MATLAB."""
    return _regexp(texto, patron, opciones, nargout, 0)


@matlab("regexpi", nargout=True)
def regexpi(texto, patron, *opciones, nargout=1):
    """Como `regexp`, sin distinguir mayúsculas de minúsculas salvo que se indique `matchcase`."""
    return _regexp(texto, patron, opciones, nargout, re.IGNORECASE)


def _plantilla(reemplazo):
    """Función que expande `$N` y las secuencias de escape del reemplazo de `regexprep` para una coincidencia."""
    def pieza(m):
        """Texto de una pieza de la plantilla, o el índice de grupo si es una referencia."""
        if m.group(2) is not None:
            return int(m.group(2))
        c = m.group(1)
        return c if c in "$\\" else _ESCAPES.get(c, m.group(0))

    piezas, pos = [], 0
    for m in _REEMPLAZO.finditer(reemplazo):
        piezas += [reemplazo[pos:m.start()], pieza(m)]
        pos = m.end()
    piezas.append(reemplazo[pos:])

    def expandir(m):
        """Sustituye las referencias por el texto de su grupo; los grupos inexistentes o sin participar quedan vacíos."""
        return "".join(p if type(p) is str else (m.group(p) or "") if p <= m.re.groups else "" for p in piezas)

    return expandir


def _sustituir(texto, patron, reemplazo, banderas, una_vez, vacias):
    """Aplica una sustitución a una cadena."""
    r = _compilar(patron, banderas)
    expandir = _plantilla(a_texto(reemplazo))

    def sustituir(m):
        """Deja intactas las coincidencias vacías salvo que se pidan."""
        return expandir(m) if vacias or m.end() > m.start() else m.group(0)

    return r.sub(sustituir, texto, count=1 if una_vez else 0)


@matlab("regexprep")
def regexprep(texto, patron, reemplazo, *opciones):
    """Sustituye las coincidencias de una o varias expresiones regulares.

    Raises:
        ErrorMatlab: `dimensiones` si hay más de un reemplazo y no coinciden con los patrones.
    """
    pedidas, banderas, una_vez, vacias = _opciones(opciones)
    if pedidas:
        raise ErrorMatlab("dominio", f"Unknown option '{pedidas[0]}'.")
    patrones = texto_de_celda(patron)
    reemplazos = texto_de_celda(reemplazo) if _es_celda(reemplazo) else [a_texto(reemplazo)] * len(patrones)
    if len(reemplazos) != len(patrones):
        raise ErrorMatlab("dimensiones", "The number of replacements must match the number of patterns.")

    def aplicar(t):
        """Aplica los patrones en orden a una cadena."""
        for p, rep in zip(patrones, reemplazos):
            t = _sustituir(t, p, rep, banderas, una_vez, vacias)
        return t

    return _por_elementos(aplicar)(texto) if type(texto) is str or _es_celda(texto) else a_texto(texto)


def _prueba_de_texto(nombre, comparar):
    """Crea `contains`, `startsWith` o `endsWith`: texto o celda de textos frente a un patrón o celda de patrones."""

    def prueba(texto, patron, *opciones):
        """Indica si cada texto cumple la relación con alguno de los patrones."""
        if type(texto) is not str and not _es_celda(texto):
            raise ErrorMatlab("tipo", f"{nombre}: first argument must be text.")
        if type(patron) is not str and not _es_celda(patron):
            raise ErrorMatlab("tipo", f"{nombre}: pattern must be text.")
        if opciones and (len(opciones) != 2 or type(opciones[0]) is not str or opciones[0].lower() != "ignorecase"):
            raise ErrorMatlab("dominio", f"{nombre}: the only supported option is 'IgnoreCase'.")
        ignorar = bool(opciones) and bool(numerico(opciones[1]).any())
        patrones = [p.lower() if ignorar else p for p in texto_de_celda(patron)]

        def cumple(t):
            """Relación de un texto con algún patrón."""
            t = t.lower() if ignorar else t
            return any(comparar(t, p) for p in patrones)

        if type(texto) is str:
            return cumple(texto)
        return normalizar(np.array([cumple(a_texto(t)) for t in texto.flat], dtype=bool).reshape(texto.shape))

    return prueba


matlab("contains")(_prueba_de_texto("contains", lambda t, p: p in t))
matlab("startsWith")(_prueba_de_texto("startsWith", lambda t, p: t.startswith(p)))
matlab("endsWith")(_prueba_de_texto("endsWith", lambda t, p: t.endswith(p)))


@matlab("blanks")
def blanks(n):
    """Cadena de `n` espacios.

    Raises:
        ErrorMatlab: `tipo` si `n` no es un entero no negativo.
    """
    k = entero(n, "N")
    if k < 0:
        raise ErrorMatlab("tipo", "N must be a non-negative integer.")
    return " " * k


matlab("deblank")(_por_elementos(lambda s: s.rstrip(" \t\n\v\f\r\0")))


def _a_base(d, longitud, formato):
    """Texto en base 2 o 16 de un entero; los negativos usan complemento a dos en 8, 16, 32 o 64 bits."""
    a = numerico(d)
    if a.size != 1:
        raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
    v = a.ravel()[0].real
    if not math.isfinite(v) or v != math.floor(v):
        raise ErrorMatlab("tipo", "Input must be an integer.")
    v = int(v)
    if v < 0:
        bits = next((b for b in (8, 16, 32, 64) if v >= -(1 << (b - 1))), None)
        if bits is None:
            raise ErrorMatlab("tipo", "Input is out of range.")
        v += 1 << bits
    return format(v, formato).rjust(entero(longitud, "length") if longitud is not None else 0, "0")


@matlab("dec2bin")
def dec2bin(d, longitud=None):
    """Texto binario de un entero, con al menos `longitud` dígitos."""
    return _a_base(d, longitud, "b")


@matlab("dec2hex")
def dec2hex(d, longitud=None):
    """Texto hexadecimal en mayúsculas de un entero, con al menos `longitud` dígitos."""
    return _a_base(d, longitud, "X")


def _desde_base(base, digitos):
    """Crea la conversión de texto (o celda de textos) en base 2 o 16 a número; el texto inválido da NaN."""

    def convertir(x):
        """Valor de un texto, ignorando espacios, o de cada texto de una celda (columna)."""
        def valor(s):
            """Número de un texto; NaN si contiene dígitos no válidos."""
            s = s.replace(" ", "")
            return float(int(s, base)) if s and set(s.upper()) <= digitos else math.nan

        if type(x) is str:
            return valor(x) if x.strip() else np.zeros((0, 1))
        return normalizar(np.array([valor(s) for s in texto_de_celda(x)], dtype=float).reshape(-1, 1))

    return convertir


matlab("bin2dec")(_desde_base(2, set("01")))
matlab("hex2dec")(_desde_base(16, set("0123456789ABCDEF")))
