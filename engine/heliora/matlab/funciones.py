"""Funciones de usuario, archivos `.m`, llamadas con `nargout` y ayudantes que usa el código traducido."""
from __future__ import annotations

import functools
import sys
import types

import numpy as np

from heliora.matlab import indexado, operadores
from heliora.matlab.contexto import ceder, ceder_hijos, copiar, ctx, es_propio
from heliora.matlab.formato import eco
from heliora.matlab.valores import (
    ErrorMatlab,
    Estructura,
    Estructuras,
    Excepcion,
    Invocable,
    Manejador,
    desde_python,
    normalizar,
)

SIN_VALOR = object()
_TIPOS_FUNCION = (types.FunctionType, types.BuiltinFunctionType, types.MethodType, np.ufunc, functools.partial)


class _Retorno(BaseException):
    """Señal interna de `return`; deriva de BaseException para que `try/catch` de MATLAB no la capture."""


class Marco:
    """Datos de la llamada activa que consultan `nargin` y `nargout`."""

    __slots__ = ("funcion", "nargin", "nargout")

    def __init__(self, funcion, nargin, nargout):
        """Crea el marco de una llamada."""
        self.funcion, self.nargin, self.nargout = funcion, nargin, nargout


class FuncionUsuario(Invocable):
    """Función definida con `function` en un script o en un archivo `.m`."""

    def __init__(self, definicion, globales):
        """Crea la función.

        Args:
            definicion: `traductor.Funcion` con la firma y el código.
            globales: globales de la unidad donde se definió (incluyen las funciones locales).
        """
        self.definicion = definicion
        self.globales = globales
        self.nombre = definicion.nombre

    def llamar(self, args, nargout):
        """Ejecuta la función en un espacio propio y devuelve la tupla de salidas pedidas.

        Raises:
            ErrorMatlab: `demasiados_argumentos`, `demasiadas_salidas` o el error que ocurra en el cuerpo.
        """
        d = self.definicion
        entradas, salidas = d.entradas, d.salidas
        con_varargin = bool(entradas) and entradas[-1] == "varargin"
        fijas = len(entradas) - con_varargin
        if len(args) > fijas and not con_varargin:
            raise ErrorMatlab("demasiados_argumentos", f"Called '{self.nombre}' with too many inputs.")
        if nargout > len(salidas) and not (salidas and salidas[-1] == "varargout"):
            raise ErrorMatlab("demasiadas_salidas", f"'{self.nombre}' called with too many outputs.")
        espacio = {}
        for nombre, v in zip(entradas[:fijas], args):
            espacio[nombre] = ceder(v)
        if con_varargin:
            resto = args[fijas:]
            espacio["varargin"] = operadores.celda([list(resto)] if resto else [])
        base = len(ctx.pila_fin)
        ctx.pila_espacios.append(espacio)
        ctx.marcos.append(Marco(self, len(args), nargout))
        try:
            ejecutar_codigo(d.codigo, self.globales, espacio, self)
        finally:
            ctx.marcos.pop()
            ctx.pila_espacios.pop()
            del ctx.pila_fin[base:]
        return self._salidas(espacio, nargout)

    def _salidas(self, espacio, nargout):
        """Recoge las salidas del espacio de la función; una salida sin asignar solo es error si se pidió."""
        pedidas = max(nargout, 1)
        resultado = []
        for i, nombre in enumerate(self.definicion.salidas):
            if len(resultado) >= pedidas:
                break
            if nombre == "varargout" and i == len(self.definicion.salidas) - 1:
                extra = espacio.get("varargout")
                if extra is not None:
                    resultado.extend(extra.ravel(order="F")[:pedidas - len(resultado)])
                break
            if nombre in espacio:
                resultado.append(espacio[nombre])
            elif i < nargout:
                raise ErrorMatlab("no_definido", f"Output argument '{nombre}' not assigned during call to "
                                  f"'{self.nombre}'.")
            else:
                break
        if len(resultado) < nargout:
            raise ErrorMatlab("demasiadas_salidas", f"'{self.nombre}' did not return enough outputs.")
        return tuple(resultado)


class Script(Invocable):
    """Archivo `.m` de script: se ejecuta en el espacio de trabajo de quien lo llama."""

    def __init__(self, unidad, globales):
        """Crea el script con su unidad traducida y sus globales."""
        self.unidad = unidad
        self.globales = globales

    def llamar(self, args, nargout):
        """Ejecuta el script sin salidas."""
        if args:
            raise ErrorMatlab("demasiados_argumentos", "Scripts do not accept arguments.")
        espacio = ctx.pila_espacios[-1]
        normalizar_asignados(espacio, self.unidad.asignados)
        if self.unidad.codigo is not None:
            ejecutar_codigo(self.unidad.codigo, self.globales, espacio)
        return ()


def normalizar_asignados(espacio, nombres):
    """Normaliza en el espacio los valores de fuera de las variables que el código va a asignar."""
    for nombre in nombres:
        if nombre in espacio:
            valor = desde_python(espacio[nombre])
            if valor is not espacio[nombre]:
                espacio[nombre] = valor


def es_funcion(x):
    """Indica si un objeto se invoca al nombrarlo sin argumentos (no un manejador ni un objeto opaco)."""
    if isinstance(x, Manejador):
        return False
    return isinstance(x, (Invocable, *_TIPOS_FUNCION))


def _como_tupla(resultado):
    """Tupla de salidas de lo que devolvió una función incorporada o de Python."""
    if resultado is None:
        return ()
    if type(resultado) is tuple:
        return resultado
    return (resultado,)


def _aislar(r, args):
    """Copia el resultado de una incorporada si es un argumento, un objeto propio o comparte memoria con uno."""
    if not isinstance(r, (np.ndarray, dict)):
        return r
    if es_propio(r) or any(r is a for a in args):
        return copiar(r)
    if isinstance(r, np.ndarray) and r.base is not None:
        return copiar(r) if any(isinstance(a, np.ndarray) and np.may_share_memory(r, a) for a in args) else r
    return r


def resolver(nombre):
    """Busca una función por nombre como lo hace el código traducido (archivo de la ruta o biblioteca).

    Raises:
        ErrorMatlab: `no_definido` si no existe.
    """
    try:
        return ctx.interprete.resolvedor[nombre]
    except KeyError:
        raise ErrorMatlab("no_definido", f"'{nombre}' undefined.") from None


def llamar(f, args, nargout):
    """Invoca una función de usuario, incorporada, manejador o de Python y devuelve la tupla de salidas.

    Todo valor que cruza la llamada se cede: los argumentos al entrar (en `FuncionUsuario.llamar` y
    `evaluar_anonima`) y los resultados al salir, aquí. Una función de Python invalida además toda la propiedad,
    porque puede conservar o escribir cualquier objeto alcanzable desde sus argumentos o desde el espacio.
    """
    if isinstance(f, Invocable):
        r = f.llamar(args, nargout)
    elif getattr(f, "es_incorporada", False):
        resultado = f(*args, nargout=nargout) if f.con_nargout else f(*args)
        r = tuple(_aislar(v, args) for v in _como_tupla(resultado)[:max(nargout, 1)])
        # Una incorporada puede devolver un contenedor nuevo con los elementos de un argumento (`sort`, `reshape`
        # de una celda): se ceden para que escribir en uno no modifique el otro.
        for v in r:
            ceder_hijos(v)
    else:
        ctx.propios.clear()
        try:
            resultado = f(*args)
        finally:
            ctx.propios.clear()
        r = tuple(desde_python(v) for v in _como_tupla(resultado))[:max(nargout, 1)]
    for v in r:
        ceder(v)
    return r


def ll(f, *args, nargout=1):
    """Resuelve `f(args)` en ejecución: llamada si `f` es una función o manejador, indexado si es un dato.

    Args:
        f: función, manejador o dato indexable.
        args: argumentos de la llamada o índices.
        nargout: salidas pedidas; con 1 devuelve el valor, con 0 el valor o `SIN_VALOR`, con más una tupla.

    Raises:
        ErrorMatlab: `demasiadas_salidas` si la función no devuelve las salidas pedidas.
    """
    if not callable(f) and not isinstance(f, Invocable):
        if nargout > 1:
            raise ErrorMatlab("demasiadas_salidas", "Indexing produces a single output.")
        if type(f) is not float and not (type(f) is np.ndarray and f.ndim == 2 and f.dtype == np.float64):
            f = desde_python(f)
        return indexado.indexar(f, args)
    r = llamar(f, args, nargout)
    if nargout == 1:
        if not r:
            raise ErrorMatlab("demasiadas_salidas", "Value on the right hand side of the assignment not defined.")
        return r[0]
    if nargout == 0:
        return r[0] if r else SIN_VALOR
    if len(r) < nargout:
        raise ErrorMatlab("demasiadas_salidas", f"Element number {len(r) + 1} undefined in return list.")
    return r[:nargout]


def valor(x, nargout=1):
    """Resuelve un identificador suelto: las funciones se llaman sin argumentos; lo demás se normaliza."""
    t = type(x)
    if t is float or t is bool or t is str:
        return x
    if es_funcion(x):
        return ll(x, nargout=nargout)
    return desde_python(x)


def evaluar_anonima(m, args, nargout):
    """Evalúa una función anónima y devuelve la tupla de salidas.

    Raises:
        ErrorMatlab: `demasiados_argumentos` si se pasan más argumentos que parámetros.
    """
    parametros = m.parametros
    con_varargin = bool(parametros) and parametros[-1] == "varargin"
    fijos = len(parametros) - con_varargin
    if len(args) > fijos and not con_varargin:
        raise ErrorMatlab("demasiados_argumentos", "Anonymous function called with too many inputs.")
    espacio = dict(m.capturas)
    espacio.update(zip(parametros[:fijos], map(ceder, args)))
    if con_varargin:
        espacio["varargin"] = operadores.celda([list(args[fijos:])] if args[fijos:] else [])
    ctx.pila_espacios.append(espacio)
    ctx.marcos.append(Marco(m, len(args), nargout))
    try:
        resultado = ejecutar_expresion(m.codigo, m.globales, espacio, m)
    finally:
        ctx.marcos.pop()
        ctx.pila_espacios.pop()
    if resultado is SIN_VALOR:
        return ()
    return resultado if nargout >= 2 and type(resultado) is tuple else (resultado,)


def ejecutar_expresion(codigo, globales, espacio, funcion):
    """Evalúa el código de una anónima con la misma conversión de errores que las sentencias."""
    try:
        return eval(codigo, globales, espacio)
    except Exception as exc:  # noqa: BLE001 - toda excepción de Python se convierte en ErrorMatlab
        error = convertir(exc, funcion)
        situar(error, exc.__traceback__)
        raise error from None


def ejecutar_codigo(codigo, globales, espacio, funcion=None):
    """Ejecuta el código de una unidad; `return` termina la unidad y los errores se convierten en `ErrorMatlab`."""
    try:
        exec(codigo, globales, espacio)  # noqa: S102 - código generado por el traductor, no entrada externa
    except _Retorno:
        return
    except Exception as exc:  # noqa: BLE001 - toda excepción de Python se convierte en ErrorMatlab
        error = convertir(exc, funcion)
        situar(error, exc.__traceback__)
        raise error from None


def situar(error, traceback):
    """Añade a la pila del error la posición (archivo, línea) del primer marco MATLAB del traceback."""
    marco = primer_marco_matlab(traceback)
    if marco is None:
        return
    if error.relanzado_en is not None:
        if _cuelga_de(marco.tb_frame, error.relanzado_en):
            if marco.tb_frame is error.relanzado_en:
                error.relanzado_en = None
            return
        error.relanzado_en = None
    nombre = marco.tb_frame.f_code.co_filename
    archivo = nombre[len("<matlab:"):-1] if nombre.startswith("<matlab:") else None
    error.pila.insert(0, (archivo, marco.tb_lineno))


def primer_marco_matlab(traceback):
    """Devuelve el primer elemento del traceback cuyo código es de una unidad MATLAB, o None."""
    while traceback is not None and not traceback.tb_frame.f_code.co_filename.startswith("<matlab"):
        traceback = traceback.tb_next
    return traceback


def _cuelga_de(marco, antecesor):
    """Indica si `marco` es `antecesor` o se ejecuta por debajo de él."""
    while marco is not None:
        if marco is antecesor:
            return True
        marco = marco.f_back
    return False


def convertir(exc, funcion):
    """Convierte una excepción de Python o NumPy en `ErrorMatlab`; lo no clasificable va como `interno`."""
    if isinstance(exc, ErrorMatlab):
        return exc
    if isinstance(exc, NameError):
        nombre = getattr(exc, "name", None)
        entradas = getattr(getattr(funcion, "definicion", None), "entradas", ())
        if nombre in entradas:
            return ErrorMatlab("faltan_argumentos", f"'{nombre}' undefined: not enough input arguments.")
        return ErrorMatlab("no_definido", f"'{nombre}' undefined.")
    if isinstance(exc, MemoryError):
        return ErrorMatlab("tamano_maximo", "Out of memory.")
    if isinstance(exc, RecursionError):
        return ErrorMatlab("interno", "Maximum recursion limit exceeded.")
    texto = str(exc)
    if isinstance(exc, TypeError):
        if "required positional argument" in texto:
            return ErrorMatlab("faltan_argumentos", "Not enough input arguments.")
        if "positional argument" in texto and "given" in texto or "multiple values for argument 'nargout'" in texto:
            return ErrorMatlab("demasiados_argumentos", "Too many input arguments.")
        return ErrorMatlab("tipo", texto)
    if isinstance(exc, (ValueError, np.linalg.LinAlgError)):
        return ErrorMatlab("dimensiones", texto)
    if isinstance(exc, IndexError):
        return ErrorMatlab("indice_fuera", "Index exceeds the number of array elements.")
    if isinstance(exc, OverflowError):
        return ErrorMatlab("tamano_maximo", texto)
    return ErrorMatlab("interno", f"{type(exc).__name__}: {texto}")


# -- ayudantes del código traducido ---------------------------------------------------------------------


def mostrar(nombre, v):
    """Escribe el eco `nombre = valor` en la salida."""
    ctx.salida.append(eco(nombre, v))


def ans(v, con_eco):
    """Asigna `ans` al resultado de una expresión suelta y la muestra; las llamadas sin salida no hacen nada."""
    if v is SIN_VALOR:
        return
    ctx.pila_espacios[-1]["ans"] = v
    if con_eco:
        mostrar("ans", v)


def nombre_suelto(nombre, v, con_eco):
    """Sentencia formada por un nombre: llama a la función o muestra la variable."""
    if es_funcion(v):
        ans(ll(v, nargout=0), con_eco)
    elif con_eco:
        mostrar(nombre, desde_python(v))


class _Vertedero:
    """Destino de las salidas ignoradas (`~`) en una asignación múltiple."""

    def __setitem__(self, i, v):
        """Descarta el valor."""


class _Destino:
    """Destino de una asignación múltiple que es una ruta (`s.a`, `c{2}`)."""

    def __init__(self, nombre, ruta):
        """Guarda la variable y la ruta."""
        self.nombre, self.ruta = nombre, ruta

    def __setitem__(self, i, v):
        """Escribe el valor en la ruta."""
        indexado.asignar(self.nombre, self.ruta, v)


def exactas(valores, n):
    """Los `n` primeros valores de una lista separada por comas, cedidos."""
    if len(valores) < n:
        raise ErrorMatlab("demasiadas_salidas", "Some elements undefined in the list.")
    return tuple(ceder(v) for v in valores[:n])


def _con_vacio(nombre, iterable, vacio):
    """Itera y, si no hay ninguna iteración, deja en la variable del bucle el valor vacío (como MATLAB)."""
    hubo = False
    for x in iterable:
        hubo = True
        yield x
    if not hubo:
        ctx.pila_espacios[-1][nombre] = ceder(vacio)


def para_rango(nombre, *extremos):
    """Valores de un rango para `for`; un rango vacío deja la variable como matriz 1×0."""
    return _con_vacio(nombre, operadores.valores_de_rango(*extremos), np.zeros((1, 0)))


def para_columnas(nombre, v):
    """Columnas de un valor para `for`; un valor vacío se asigna tal cual a la variable."""
    # El generador recorre `v` mientras corre el cuerpo: se cede para que una escritura del cuerpo en la
    # variable recorrida copie en lugar de modificar lo que el bucle aún no ha leído.
    ceder(v)
    return _con_vacio(nombre, columnas(v), v if isinstance(v, np.ndarray) else np.zeros((0, 0)))


def columnas(v):
    """Itera sobre las columnas de un valor, como hace `for`."""
    if type(v) is str:
        return iter(v)
    if not isinstance(v, np.ndarray):
        return iter((copiar(v),))
    if v.dtype == object:
        return (_celda_o_estructura(v, j) for j in range(v.shape[1]))
    if v.shape[0] == 1:
        return (normalizar(v[0, j]) for j in range(v.shape[1]))
    return (normalizar(v[:, j:j + 1].copy()) for j in range(v.shape[1]))


def _celda_o_estructura(v, j):
    """Columna `j` de una celda o de una matriz de estructuras como valor independiente."""
    if isinstance(v, Estructuras) and v.shape[0] == 1:
        return copiar(v[0, j])
    columna = v[:, j:j + 1].copy()
    ceder_hijos(columna)
    return normalizar(columna)


def _coincide(v, etiqueta):
    """Indica si el valor de un `switch` coincide con la etiqueta de un `case`."""
    if isinstance(etiqueta, np.ndarray) and etiqueta.dtype == object:
        return any(_coincide(v, e) for e in etiqueta.flat)
    if type(v) is str or type(etiqueta) is str:
        return type(v) is str and type(etiqueta) is str and v == etiqueta
    try:
        return bool(operadores.es_verdadero(operadores.igual(v, etiqueta)))
    except ErrorMatlab:
        return False


def conmutar(v, etiquetas):
    """Apila el índice del primer `case` cuya etiqueta coincide (-1 si ninguno)."""
    ctx.pila_conmutar.append(next((i for i, e in enumerate(etiquetas) if _coincide(v, e)), -1))


def es_caso(i):
    """Indica si el `case` de índice `i` es el que coincidió."""
    return ctx.pila_conmutar[-1] == i


def fin_conmutar():
    """Desapila el resultado de un `switch`."""
    ctx.pila_conmutar.pop()


def marcar():
    """Registra el estado de las pilas al entrar en un `try`."""
    ctx.pila_corte.append((len(ctx.pila_fin), len(ctx.pila_tmp), len(ctx.pila_espacios), len(ctx.marcos)))


def desmarcar():
    """Descarta la marca de un `try`."""
    ctx.pila_corte.pop()


def capturar():
    """Devuelve la `Excepcion` del error activo y restablece las pilas al estado del `try`."""
    exc = sys.exception()
    error = convertir(exc, ctx.marcos[-1].funcion if ctx.marcos else None)
    situar(error, exc.__traceback__)
    propio = primer_marco_matlab(exc.__traceback__)
    fin, tmp, espacios, marcos = ctx.pila_corte[-1]
    del ctx.pila_fin[fin:], ctx.pila_tmp[tmp:], ctx.pila_espacios[espacios:], ctx.marcos[marcos:]
    return Excepcion(error.identificador, error.mensaje, error.pila, propio and propio.tb_frame)


def retorno():
    """Implementa `return`."""
    raise _Retorno


def manejador(nombre, f):
    """Crea el manejador `@nombre`."""
    return Manejador(nombre, funcion=f)


def anonima(texto, parametros, codigo, libres, globales):
    """Crea una función anónima capturando por valor sus variables libres presentes en el espacio activo."""
    espacio = ctx.pila_espacios[-1]
    capturas = {n: ceder(desde_python(espacio[n])) for n in libres if n in espacio}
    return Manejador(texto, parametros=parametros, codigo=codigo, capturas=capturas, globales=globales)


def nsal():
    """Número de salidas que se piden a la anónima en curso."""
    return ctx.marcos[-1].nargout


def corto_y(a):
    """Primer operando de `&` en una condición: falso si es un escalar falso (no se evalúa el resto)."""
    if _es_escalar(a) and not operadores.es_verdadero(a):
        return False
    ctx.pila_tmp.append(a)
    return True


def resto_y(b):
    """Segundo operando de `&` en una condición."""
    return operadores.es_verdadero(operadores.y_(ctx.pila_tmp.pop(), b))


def corto_o(a):
    """Primer operando de `|` en una condición: verdadero si es un escalar verdadero."""
    if _es_escalar(a) and operadores.es_verdadero(a):
        return True
    ctx.pila_tmp.append(a)
    return False


def resto_o(b):
    """Segundo operando de `|` en una condición."""
    return operadores.es_verdadero(operadores.o_(ctx.pila_tmp.pop(), b))


def _es_escalar(x):
    """Indica si un valor es un escalar numérico o lógico."""
    return type(x) in (float, bool, complex) or (isinstance(x, np.ndarray) and x.size == 1 and x.dtype != object)


def vacio():
    """Matriz vacía de 0×0."""
    return np.zeros((0, 0))


def _hcat(*items):
    """Concatenación horizontal; sin elementos da `[]`."""
    return operadores.hcat(*items) if items else vacio()


def _llaves(x, *args):
    """Lista separada por comas `x{args}`."""
    return indexado.llaves(x, args)


def _llave(x, *args):
    """Valor de `x{args}`."""
    return indexado.llave(x, args)


_DATOS = frozenset({float, bool, str, complex, np.ndarray, Estructura, Estructuras})

AYUDANTES = {
    "_m_datos": _DATOS,
    "_m_ll": ll, "_m_valor": valor, "_m_ceder": ceder, "_m_ans": ans, "_m_nombre": nombre_suelto,
    "_m_mostrar": mostrar, "_m_asignar": indexado.asignar, "_m_BORRAR": indexado.BORRAR,
    "_m_vertedero": _Vertedero(), "_m_destino": _Destino, "_m_prefijo": indexado.prefijo,
    "_m_abre": indexado.abre, "_m_cierra": indexado.cierra, "_m_fin": indexado.fin,
    "_m_llave": _llave, "_m_llaves": _llaves, "_m_campo": indexado.campo, "_m_campos": indexado.campos,
    "_m_hcat": _hcat, "_m_vcat": operadores.vcat, "_m_vacio": vacio, "_m_celda": operadores.celda,
    "_m_rango": operadores.rango, "_m_valores_de_rango": operadores.valores_de_rango,
    "_m_columnas": columnas, "_m_para_rango": para_rango, "_m_para_columnas": para_columnas,
    "_m_cond": operadores.es_verdadero, "_m_corto_y": corto_y,
    "_m_resto_y": resto_y, "_m_corto_o": corto_o, "_m_resto_o": resto_o,
    "_m_valor_logico": operadores.es_verdadero, "_m_conmutar": conmutar, "_m_es_caso": es_caso,
    "_m_fin_conmutar": fin_conmutar, "_m_marcar": marcar, "_m_desmarcar": desmarcar, "_m_capturar": capturar,
    "_m_retorno": retorno, "_m_manejador": manejador, "_m_anonima": anonima, "_m_nsal": nsal,
    "_m_exactas": exactas, "_m_Exception": Exception,
    "_m_suma": operadores.suma, "_m_resta": operadores.resta, "_m_por": operadores.por,
    "_m_mtimes": operadores.mtimes, "_m_rdiv": operadores.rdiv, "_m_mrdivide": operadores.mrdivide,
    "_m_ldiv": operadores.ldiv, "_m_mldivide": operadores.mldivide, "_m_pot": operadores.pot,
    "_m_mpower": operadores.mpower, "_m_y_": operadores.y_, "_m_o_": operadores.o_,
    "_m_igual": operadores.igual, "_m_distinto": operadores.distinto, "_m_menor": operadores.menor,
    "_m_mayor": operadores.mayor, "_m_menor_igual": operadores.menor_igual,
    "_m_mayor_igual": operadores.mayor_igual, "_m_menos": operadores.menos, "_m_mas": operadores.mas,
    "_m_no_": operadores.no_, "_m_ctranspuesta": operadores.ctranspuesta,
    "_m_transpuesta": operadores.transpuesta,
}
