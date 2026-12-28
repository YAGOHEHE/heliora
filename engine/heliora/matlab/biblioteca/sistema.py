"""Funciones de control, errores y espacio de trabajo."""
from __future__ import annotations

import math
import os
import re
import statistics
import struct
import tempfile
import time
import uuid
import warnings
import zlib

import numpy as np
import scipy.io

from heliora.matlab import funciones
from heliora.matlab.biblioteca.base import a_texto, matlab
from heliora.matlab.contexto import ctx
from heliora.matlab.valores import (
    ErrorMatlab,
    Estructura,
    Estructuras,
    Excepcion,
    Manejador,
    clase_de,
    normalizar,
)

_IDENTIFICADOR = re.compile(r"^[A-Za-z][\w-]*(:[\w-]+)+$")
_MARCA_TIC = [None]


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


def _identificador_y_mensaje(args):
    """Separa el identificador opcional y da formato al mensaje de `error` y `warning`."""
    plantilla = a_texto(args[0])
    identificador = ""
    if len(args) > 1 and _IDENTIFICADOR.match(plantilla):
        identificador, args = plantilla, args[1:]
        plantilla = a_texto(args[0])
    from heliora.matlab.biblioteca.cadenas import _aplanar, _escapes, formatear

    mensaje = formatear(_escapes(plantilla), _aplanar(args[1:])) if len(args) > 1 or "%" in plantilla \
        or "\\" in plantilla else plantilla
    return identificador, mensaje


@matlab("error")
def error(*args):
    """Lanza un error; con un primer argumento de la forma `comp:id` y más argumentos, ese es el identificador."""
    if not args:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    if isinstance(args[0], dict):
        raise ErrorMatlab(str(args[0].get("identifier", "")), str(args[0].get("message", "")))
    raise ErrorMatlab(*_identificador_y_mensaje(args))


@matlab("rethrow")
def rethrow(e):
    """Vuelve a lanzar un error capturado."""
    if isinstance(e, Excepcion):
        error = ErrorMatlab(e.identifier, e.message, pila=list(e.pila))
        error.relanzado_en = e.marco
        raise error
    if isinstance(e, dict) and "message" in e:
        raise ErrorMatlab(str(e.get("identifier", "")), str(e["message"]), pila=_pila_de(e.get("stack")))
    raise ErrorMatlab("tipo", "rethrow: ERR must be a struct or an MException.")


def _pila_de(stack):
    """Pares (archivo, línea) en el orden interno de un campo `stack` (primer elemento: la llamada más interna)."""
    if stack is None:
        return []
    elementos = list(stack.flat) if isinstance(stack, Estructuras) else [stack]
    if not all(isinstance(x, dict) and "file" in x and "line" in x for x in elementos):
        raise ErrorMatlab("tipo", "rethrow: the STACK field must be a struct with fields 'file' and 'line'.")
    return [(x["file"], x["line"]) for x in reversed(elementos)]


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
    """Indica si un nombre existe como variable (1), archivo o archivo .m (2) o función incorporada (5); 0 si no."""
    nombre = a_texto(nombre)
    if nombre in ctx.pila_espacios[-1] and ctx.es_usuario(nombre):
        return 1.0
    if tipo is not None and a_texto(tipo) == "var":
        return 0.0
    from heliora.matlab.biblioteca import REGISTRO

    if os.path.isfile(en_carpeta(nombre)):
        return 2.0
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


@matlab("clc")
def clc(*_):
    """Marca que la consola de la ventana debe vaciarse y descarta la salida anterior de la ejecución."""
    ctx.interprete.limpiar = True
    ctx.salida.clear()


def _carpeta_absoluta(carpeta):
    """Ruta absoluta y normalizada de una carpeta, resuelta contra `pwd` si es relativa."""
    return os.path.normpath(en_carpeta(a_texto(carpeta)))


@matlab("addpath")
def addpath(*carpetas):
    """Añade carpetas al principio de la ruta de búsqueda; como en MATLAB, las relativas se fijan contra `pwd`."""
    ctx.interprete.ruta[:0] = [_carpeta_absoluta(c) for c in carpetas]


@matlab("rmpath")
def rmpath(*carpetas):
    """Quita carpetas de la ruta de búsqueda, comparadas como rutas del sistema de archivos."""
    quitar = {os.path.normcase(_carpeta_absoluta(c)) for c in carpetas}
    ctx.interprete.ruta[:] = [r for r in ctx.interprete.ruta if os.path.normcase(os.path.normpath(r)) not in quitar]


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


@matlab("tic", nargout=True)
def tic(nargout=0):
    """Inicia el cronómetro o, con salida, devuelve una marca de tiempo en microsegundos para `toc`."""
    if nargout:
        return math.floor(time.perf_counter() * 1e6) * 1.0
    _MARCA_TIC[0] = time.perf_counter()
    return None


@matlab("toc", nargout=True)
def toc(marca=None, nargout=0):
    """Segundos desde el último `tic` o desde la marca que devolvió; sin salida, los muestra."""
    ahora = time.perf_counter()
    if marca is None and _MARCA_TIC[0] is None:
        raise ErrorMatlab("no_definido", "You must call 'tic' without an output argument before calling 'toc' without an input argument.")
    segundos = ahora - (_MARCA_TIC[0] if marca is None else float(marca) / 1e6)
    if nargout:
        return segundos
    ctx.salida.append(f"Elapsed time is {segundos:.6f} seconds.\n")
    return None


@matlab("timeit")
def timeit(f, salidas=None):
    """Segundos que tarda una llamada a `f` sin argumentos: la mediana de varias medidas de al menos un milisegundo.

    Args:
        f: manejador de función.
        salidas: salidas que se piden en cada llamada; por defecto una, o ninguna si `f` no devuelve nada.
    """
    if not isinstance(f, Manejador):
        raise ErrorMatlab("tipo", "timeit: the first argument must be a function handle that takes no input.")
    if salidas is None:
        try:
            funciones.llamar(f, (), 1)
            salidas = 1
        except ErrorMatlab as error:
            if error.identificador != "demasiadas_salidas":
                raise
            salidas = 0
    salidas = int(salidas)

    def medir(veces):
        """Duración media de una llamada en una tanda."""
        inicio = time.perf_counter()
        for _ in range(veces):
            funciones.llamar(f, (), salidas)
        return (time.perf_counter() - inicio) / veces

    # La primera llamada carga archivos y cachés y no cuenta.
    medir(1)
    veces = math.ceil(1e-3 / max(medir(1), 1e-7))
    tandas = 11 if medir(veces) * veces < 0.1 else 3
    return statistics.median(medir(veces) for _ in range(tandas))


@matlab("profile")
def profile(orden):
    """Mide el tiempo y las pasadas de cada línea: `on`, `off`, `resume`, `clear` y `viewer`, que muestra el resultado."""
    interprete = ctx.interprete
    orden = a_texto(orden).lower()
    if orden not in ("on", "off", "resume", "clear", "viewer"):
        raise ErrorMatlab("no_admitido", f"profile: option '{orden}' is not supported. Use on, off, resume, clear or viewer.")
    if orden in ("on", "clear"):
        interprete.perfilador.terminar()
        interprete.perfilador.borrar()
    if orden in ("on", "resume"):
        interprete.perfilar()
    if orden in ("off", "viewer"):
        interprete.perfilador.terminar()
    if orden == "viewer":
        interprete.perfil = interprete.perfilador.informe()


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


def _estado_avisos():
    """Estado de los avisos de la sesión: último aviso, estado por identificador y estado por defecto."""
    interprete = ctx.interprete
    if not hasattr(interprete, "avisos"):
        interprete.avisos = {"ultimo": ("", ""), "activos": {}, "por_defecto": True}
    return interprete.avisos


def _avisar(identificador, mensaje):
    """Registra el aviso como el último y lo escribe en la salida salvo que esté desactivado."""
    estado = _estado_avisos()
    estado["ultimo"] = (mensaje, identificador)
    if estado["activos"].get(identificador, estado["por_defecto"]):
        ctx.salida.append(f"Warning: {mensaje}\n")


def _cambiar_estado_avisos(activar, identificador):
    """Activa o desactiva los avisos de un identificador, o todos con `all`."""
    estado = _estado_avisos()
    if identificador == "all":
        estado["por_defecto"] = activar
        estado["activos"].clear()
    else:
        estado["activos"][identificador] = activar


@matlab("warning")
def warning(*args):
    """Escribe un aviso `Warning: <mensaje>`, o activa o desactiva avisos con `'on'` y `'off'`.

    Raises:
        ErrorMatlab: `faltan_argumentos` sin argumentos; `no_admitido` con los modos `'error'` y `'query'`.
    """
    if not args:
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    modo = args[0] if type(args[0]) is str else None
    if modo in ("on", "off") and len(args) <= 3:
        _cambiar_estado_avisos(modo == "on", a_texto(args[1]) if len(args) > 1 else "all")
    elif modo in ("error", "query") and len(args) <= 3:
        raise ErrorMatlab("no_admitido", f"Warning mode '{modo}' is not supported.")
    elif a_texto(args[0]) != "":
        _avisar(*_identificador_y_mensaje(args))


@matlab("lastwarn", nargout=True)
def lastwarn(mensaje=None, identificador=None, nargout=1):
    """Último aviso emitido; con argumentos lo sustituye.

    Returns:
        El mensaje, o la tupla (mensaje, identificador) si se piden dos salidas; None si se asigna.
    """
    estado = _estado_avisos()
    if mensaje is None:
        return estado["ultimo"] if nargout >= 2 else estado["ultimo"][0]
    estado["ultimo"] = (a_texto(mensaje), a_texto(identificador) if identificador is not None else "")


def _limite(valor, nombre):
    """Convierte un límite de `narginchk` o `nargoutchk` en número, o falla si no es un escalar real."""
    if type(valor) is not float:
        raise ErrorMatlab("tipo", f"{nombre} must be a real numeric scalar.")
    return valor


@matlab("narginchk")
def narginchk(minimo, maximo):
    """Comprueba que el número de argumentos de la función activa esté entre `minimo` y `maximo`."""
    n = _marco().nargin
    if n < _limite(minimo, "MINARGS"):
        raise ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
    if n > _limite(maximo, "MAXARGS"):
        raise ErrorMatlab("demasiados_argumentos", "Too many input arguments.")


@matlab("nargoutchk")
def nargoutchk(minimo, maximo):
    """Comprueba que el número de salidas pedidas a la función activa esté entre `minimo` y `maximo`."""
    n = _marco().nargout
    if n < _limite(minimo, "MINARGS"):
        raise ErrorMatlab("faltan_argumentos", "Not enough output arguments.")
    if n > _limite(maximo, "MAXARGS"):
        raise ErrorMatlab("demasiadas_salidas", "Too many output arguments.")


@matlab("pause")
def pause(segundos=None):
    """Espera el número de segundos indicado.

    Raises:
        ErrorMatlab: `no_admitido` sin argumentos o con `Inf` (esperarían una tecla o sin límite), `tipo` si
            no es un escalar real y `dominio` si es negativo o NaN.
    """
    if segundos is None:
        raise ErrorMatlab("no_admitido", "'pause' without arguments waits for a key press and is not supported.")
    if type(segundos) is not float:
        raise ErrorMatlab("tipo", "pause: the argument must be a real numeric scalar.")
    if segundos < 0 or math.isnan(segundos):
        raise ErrorMatlab("dominio", "pause: the argument must be a non-negative number.")
    if segundos == float("inf"):
        raise ErrorMatlab("no_admitido", "'pause(Inf)' would wait without limit and is not supported.")
    # Espera en tramos cortos: `time.sleep` no recibe la interrupción de «Detener» hasta que termina.
    fin = time.perf_counter() + segundos
    while (resto := fin - time.perf_counter()) > 0:
        time.sleep(min(resto, 0.05))


def en_carpeta(ruta):
    """Resuelve una ruta relativa contra la carpeta de trabajo del intérprete (`pwd`)."""
    return os.path.join(ctx.interprete.carpeta, os.path.expanduser(ruta))


@matlab("pwd")
def pwd():
    """Carpeta de trabajo actual."""
    return ctx.interprete.carpeta


@matlab("cd", nargout=True)
def cd(carpeta=None, nargout=0):
    """Cambia la carpeta de trabajo; como en MATLAB, solo devuelve algo si se pide una salida.

    Con salida devuelve la carpeta anterior (la actual si no hay argumento). Sin salida ni argumento,
    muestra la carpeta actual.

    Raises:
        ErrorMatlab: `no_definido` si la carpeta no existe.
    """
    anterior = ctx.interprete.carpeta
    if carpeta is None:
        if not nargout:
            ctx.salida.append(anterior + "\n")
            return None
        return anterior
    nueva = os.path.normpath(en_carpeta(a_texto(carpeta)))
    if not os.path.isdir(nueva):
        raise ErrorMatlab("no_definido", f"Cannot CD to {a_texto(carpeta)} (Name is nonexistent or not a folder).")
    ctx.interprete.carpeta = nueva
    return anterior if nargout else None


@matlab("tempdir")
def tempdir():
    """Carpeta temporal del sistema, terminada en el separador de rutas."""
    return os.path.join(tempfile.gettempdir(), "")


@matlab("tempname")
def tempname(carpeta=None):
    """Ruta única de un archivo temporal que no existe todavía."""
    base = en_carpeta(a_texto(carpeta)) if carpeta is not None else tempfile.gettempdir()
    return os.path.join(base, "tp" + uuid.uuid4().hex[:12])


@matlab("fullfile")
def fullfile(*partes):
    """Une partes de una ruta con el separador del sistema."""
    textos = [a_texto(p) for p in partes if a_texto(p)]
    if not textos:
        return ""
    # A diferencia de `os.path.join`, una parte que empieza por separador no descarta las anteriores.
    cabeza = textos[0].rstrip("/\\") or textos[0][:1]
    resto = [t.strip("/\\") for t in textos[1:]]
    return os.path.normpath(os.path.join(cabeza, *[r for r in resto if r]))


@matlab("delete")
def delete(ruta):
    """Borra un archivo; si no existe emite un aviso."""
    ruta_ = a_texto(ruta)
    if os.path.isfile(en_carpeta(ruta_)):
        os.remove(en_carpeta(ruta_))
    else:
        _avisar("MATLAB:DELETE:FileNotFound", f"File '{ruta_}' not found.")


def _coinciden(patrones, nombres):
    """Nombres que cumplen algún patrón con `*`, en el orden de los patrones; cada patrón sin coincidencias se devuelve aparte."""
    elegidos, sin_coincidencia = [], []
    for patron in patrones:
        regex = re.compile("^" + re.escape(patron).replace(r"\*", ".*") + "$")
        halladas = [n for n in nombres if regex.match(n) and n not in elegidos]
        elegidos.extend(halladas)
        if not any(regex.match(n) for n in nombres):
            sin_coincidencia.append(patron)
    return elegidos, sin_coincidencia


def _a_mat(x):
    """Convierte un valor del modelo de datos en el que `scipy.io.savemat` escribe."""
    if isinstance(x, str):
        return x
    if isinstance(x, (float, bool, complex)):
        return np.array([[x]])
    if isinstance(x, (Estructuras, dict)):
        elementos = x if isinstance(x, Estructuras) else np.array([[x]], dtype=object)
        campos = list(elementos.flat[0]) if elementos.size else []
        if not campos:
            raise ErrorMatlab("no_admitido", "Structs without fields cannot be saved to a MAT-file.")
        salida = np.empty(elementos.shape, dtype=[(c, object) for c in campos])
        for indice in np.ndindex(elementos.shape):
            salida[indice] = tuple(_a_mat(elementos[indice][c]) for c in campos)
        return salida
    if isinstance(x, np.ndarray) and x.dtype == object:
        salida = np.empty(x.shape, dtype=object)
        for indice in np.ndindex(x.shape):
            salida[indice] = _a_mat(x[indice])
        return salida
    if isinstance(x, np.ndarray):
        return x
    raise ErrorMatlab("no_admitido", f"Variables of class '{clase_de(x)}' cannot be saved to a MAT-file.")


def _de_mat(crudo, tipado):
    """Convierte un valor leído por `scipy.io.loadmat` al modelo de datos.

    Args:
        crudo: lectura con `mat_dtype=False`, que conserva la parte imaginaria.
        tipado: lectura con `mat_dtype=True`, que distingue los lógicos pero descarta la parte imaginaria.
    """
    if crudo.dtype.names:
        elementos = np.empty(crudo.shape, dtype=object).view(Estructuras)
        for indice in np.ndindex(crudo.shape):
            elementos[indice] = Estructura(
                {c: _de_mat(crudo[indice][c], tipado[indice][c]) for c in crudo.dtype.names})
        return normalizar(elementos)
    if crudo.dtype == object:
        celda = np.empty(crudo.shape, dtype=object)
        for indice in np.ndindex(crudo.shape):
            celda[indice] = _de_mat(crudo[indice], tipado[indice])
        return celda
    if crudo.dtype.kind == "U":
        if crudo.size > 1:
            raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
        return str(crudo.flat[0]) if crudo.size else ""
    return normalizar(tipado if tipado.dtype == bool else crudo)


def _leer_mat(ruta):
    """Lee las variables de un archivo MAT v5 como diccionario nombre -> valor del modelo de datos."""
    ruta = en_carpeta(ruta)
    # Sin extensión, MATLAB lee `nombre.mat`, que es lo que escribe `save nombre`.
    if not os.path.splitext(ruta)[1]:
        ruta += ".mat"
    if not os.path.isfile(ruta):
        raise ErrorMatlab("no_definido", f"Unable to read file '{ruta}'. No such file or directory.")
    opciones = {"squeeze_me": False, "chars_as_strings": True}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # `mat_dtype=True` avisa al descartar la parte imaginaria
            crudo = scipy.io.loadmat(ruta, mat_dtype=False, **opciones)
            tipado = scipy.io.loadmat(ruta, mat_dtype=True, **opciones)
    except NotImplementedError as e:
        raise ErrorMatlab("no_admitido", "MAT-files of version 7.3 are not supported.") from e
    except (ValueError, EOFError, OSError, IndexError, struct.error, zlib.error) as e:
        raise ErrorMatlab("tipo", f"Unable to read file '{ruta}': it is not a valid MAT-file.") from e
    variables = {}
    for n, v in crudo.items():
        if n.startswith("__"):
            continue
        # Un nombre que no es identificador de MATLAB (p. ej. `_m_ll`) taparía los ayudantes del intérprete.
        if not re.fullmatch(r"[A-Za-z]\w{0,62}", n):
            _avisar("MATLAB:load:invalidName", f"Variable '{n}' has an invalid name and was not loaded.")
            continue
        # Las matrices dispersas, los objetos (string, classdef) y los manejadores no tienen equivalente; los
        # enteros y `single` se cargan como double, el único tipo numérico del intérprete.
        opaco = type(v).__name__ in ("MatlabOpaque", "MatlabFunction", "MatlabObject")
        if opaco or not isinstance(v, np.ndarray) or v.dtype.kind not in "biufcUOV":
            raise ErrorMatlab("no_admitido", f"Variable '{n}' has a class that is not supported.")
        variables[n] = _de_mat(v, tipado[n])
    return variables


@matlab("save")
def save(archivo, *args):
    """Guarda variables del espacio de trabajo en un archivo MAT v5; sin lista, todas las del usuario.

    Raises:
        ErrorMatlab: `no_admitido` con opciones distintas de `-mat`, `-v6` y `-v7` o con variables que no son
            datos; `tipo` si un argumento no es texto.
    """
    ruta = a_texto(archivo)
    if not os.path.splitext(ruta)[1]:
        ruta += ".mat"
    textos = [a_texto(a) for a in args]
    opciones = [t for t in textos if t.startswith("-")]
    if any(o not in ("-mat", "-v6", "-v7") for o in opciones):
        raise ErrorMatlab("no_admitido", f"Option '{next(o for o in opciones if o not in ('-mat', '-v6', '-v7'))}' "
                          "is not supported; only MAT-files up to version 7 are written.")
    espacio = ctx.pila_espacios[-1]
    disponibles = sorted(n for n in espacio if ctx.es_usuario(n))
    patrones = [t for t in textos if not t.startswith("-")]
    nombres, ausentes = _coinciden(patrones, disponibles) if patrones else (disponibles, [])
    for patron in ausentes:
        _avisar("MATLAB:save:varNotFound", f"Variable '{patron}' not found.")
    datos = {n: _a_mat(espacio[n]) for n in nombres}
    with open(en_carpeta(ruta), "wb") as f:
        scipy.io.savemat(f, datos, do_compression="-v6" not in opciones)


@matlab("load", nargout=True)
def load(archivo, *nombres, nargout=1):
    """Carga un archivo MAT v5 en el espacio de trabajo o, con una salida, en una estructura.

    Raises:
        ErrorMatlab: `no_definido` si el archivo o una variable pedida no existe; `no_admitido` con archivos
            v7.3 o valores sin equivalente; `tipo` si el archivo no es un MAT-file.
    """
    variables = _leer_mat(a_texto(archivo))
    if nombres:
        elegidas, ausentes = _coinciden([a_texto(n) for n in nombres], list(variables))
        if ausentes:
            raise ErrorMatlab("no_definido", f"Variable '{ausentes[0]}' not found in the file.")
        variables = {n: variables[n] for n in elegidas}
    if nargout >= 1:
        return Estructura(variables)
    ctx.pila_espacios[-1].update(variables)
