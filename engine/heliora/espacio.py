"""Espacio de trabajo y consola: variables, ejecución de código y gráficas."""
from __future__ import annotations

import ast
import contextlib
import datetime
import io
import math
import os
import re
import sys
import traceback
from types import ModuleType

import numpy as np
import pandas as pd

from . import almacen
from .matlab.depurador import Depurador
from .matlab.valores import PALABRAS_CLAVE, Estructura, Manejador, normalizar
from .matlab.volcado import Estructuras

MAX_PUNTOS = 3000
MAX_SALIDA = 200_000
_AUSENTE = object()
_SOMBREADAS = ("plot", "scatter", "bar", "surf", "plot3", "xlabel", "ylabel")
MAX_CANDIDATOS = 50
LIMITE_EDITABLE = 1000
MAX_COLUMNAS = 50
_INDICE = r"\s*\d+\s*(?:,\s*\d+\s*)?"
_PASO = re.compile(rf"\.(?P<campo>[A-Za-z_]\w*)|\{{(?P<llave>{_INDICE})\}}|\((?P<paren>{_INDICE})\)")
_RAIZ = re.compile(r"[A-Za-z_]\w*")
_RUTA_MATLAB = re.compile(rf"[A-Za-z_]\w*(?:\.\w+|\{{{_INDICE}\}}|\({_INDICE}\))*\.$")
_RUTA_PYTHON = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\.$")
_NUMERO = r"(?:nan|inf|(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)"
_REAL = re.compile(rf"[+-]?{_NUMERO}", re.IGNORECASE)
_COMPLEJO = re.compile(
    rf"(?:(?P<re>[+-]?{_NUMERO})\s*(?P<s>[+-])\s*(?P<im>{_NUMERO})?|(?P<s0>[+-]?)\s*(?P<im0>{_NUMERO})?)[ij]", re.IGNORECASE)
_LOGICOS = {"0": False, "1": True, "false": False, "true": True}


def reducir(x, y, maximo=MAX_PUNTOS):
    """Reduce una serie conservando mínimos y máximos por cubeta, para dibujarla rápido."""
    x = np.asarray(x, dtype=float).ravel()
    y = np.asarray(y, dtype=float).ravel()
    n = min(x.size, y.size)
    x, y = x[:n], y[:n]
    if n <= maximo:
        return x, y
    cubetas = maximo // 2
    borde = np.linspace(0, n, cubetas + 1).astype(int)
    xs, ys = [], []
    for a, b in zip(borde[:-1], borde[1:]):
        if b <= a:
            continue
        seg = y[a:b]
        if np.all(np.isnan(seg)):
            continue
        i, j = int(np.nanargmin(seg)), int(np.nanargmax(seg))
        for k in sorted((i, j)):
            xs.append(x[a + k])
            ys.append(seg[k])
    return np.asarray(xs), np.asarray(ys)


def _lista(a):
    return [None if not np.isfinite(v) else float(v) for v in np.asarray(a, dtype=float).ravel()]


def serie(x, y, nombre="", tipo="linea", color=None):
    """Construye una serie para una gráfica 2D, reducida a un máximo de puntos, con `x` e `y` en listas JSON."""
    x, y = reducir(x, y)
    d = {"x": _lista(x), "y": _lista(y), "nombre": nombre, "tipo": tipo}
    if color:
        d["color"] = color
    return d


def figura(titulo="", xlabel="", ylabel="", series=None, lineas_h=None, log_x=False, log_y=False, nota=""):
    """Construye una figura 2D con su título, etiquetas de ejes, series, líneas horizontales y ejes logarítmicos opcionales.

    `nota` se dibuja sobre el área de la gráfica: explica, por ejemplo, por qué faltan series.
    """
    r = {"clase": "2d", "titulo": titulo, "xlabel": xlabel, "ylabel": ylabel, "series": series or [],
         "lineas_h": lineas_h or [], "log_x": log_x, "log_y": log_y}
    if nota:
        r["nota"] = nota
    return r


def figura3d(titulo="", X=None, Y=None, Z=None, xlabel="x", ylabel="y", zlabel="z", tipo="superficie"):
    """Construye una figura 3D, de tipo `superficie` (malla submuestreada) o línea, con coordenadas en listas JSON."""
    X, Y, Z = np.asarray(X, dtype=float), np.asarray(Y, dtype=float), np.asarray(Z, dtype=float)
    if tipo == "superficie":
        if X.ndim == 1 and Y.ndim == 1:
            X, Y = np.meshgrid(X, Y)
        if not X.shape == Y.shape == Z.shape or Z.ndim != 2:
            raise ValueError(
                f"surf: X, Y y Z deben tener la misma forma 2D (X {X.shape}, Y {Y.shape}, Z {Z.shape}); "
                "con X e Y como vectores, Z debe ser de len(Y) × len(X)")
        paso = max(1, max(Z.shape) // 80)
        X, Y, Z = X[::paso, ::paso], Y[::paso, ::paso], Z[::paso, ::paso]
        return {"clase": "3d", "tipo": tipo, "titulo": titulo, "xlabel": xlabel, "ylabel": ylabel, "zlabel": zlabel,
                "x": [_lista(f) for f in X], "y": [_lista(f) for f in Y], "z": [_lista(f) for f in Z]}
    X, Y, Z = X.ravel(), Y.ravel(), Z.ravel()
    if not X.size == Y.size == Z.size:
        raise ValueError(f"plot3: x, y y z deben tener la misma longitud (x {X.size}, y {Y.size}, z {Z.size})")
    if X.size > MAX_PUNTOS:
        # Paso uniforme: los tres ejes comparten los mismos índices y la última muestra se conserva
        i = np.unique(np.append(np.arange(0, X.size, -(-X.size // MAX_PUNTOS)), X.size - 1))
        X, Y, Z = X[i], Y[i], Z[i]
    return {"clase": "3d", "tipo": tipo, "titulo": titulo, "xlabel": xlabel, "ylabel": ylabel, "zlabel": zlabel,
            "x": _lista(X), "y": _lista(Y), "z": _lista(Z)}


class Graficas:
    """Funciones de gráfica de la consola. Cada llamada añade o crea una figura."""

    def __init__(self):
        self.figuras = []
        self.actual = None

    def _fig(self, nueva=True):
        if nueva or self.actual is None or self.actual["clase"] != "2d":
            self.actual = figura()
            self.figuras.append(self.actual)
        return self.actual

    def plot(self, x, y=None, nombre="", titulo=None, xlabel=None, ylabel=None, nueva=None, tipo="linea"):
        """Dibuja `y` (o `y` frente a `x`); con `nueva=False` lo hace sobre la figura anterior."""
        if y is None:
            y = np.asarray(x, dtype=float)
            if y.ndim == 2:
                f = self._fig(nueva is not False)
                for i in range(y.shape[1]):
                    f["series"].append(serie(np.arange(y.shape[0]), y[:, i], f"col {i + 1}", tipo))
                return f
            x = np.arange(y.size)
        f = self._fig(nueva is not False if nueva is not None else True)
        f["series"].append(serie(x, y, nombre, tipo))
        if titulo:
            f["titulo"] = titulo
        if xlabel:
            f["xlabel"] = xlabel
        if ylabel:
            f["ylabel"] = ylabel
        return f

    def scatter(self, x, y, nombre="", **kw):
        """Dibuja `x` frente a `y` como puntos."""
        return self.plot(x, y, nombre, tipo="puntos", **kw)

    def bar(self, x, y, nombre="", **kw):
        """Dibuja `x` frente a `y` como barras."""
        return self.plot(x, y, nombre, tipo="barras", **kw)

    def hist(self, x, cubetas=30, nombre="", **kw):
        """Dibuja el histograma de los valores finitos de `x` con `cubetas` cubetas."""
        x = np.asarray(x, dtype=float)
        h, e = np.histogram(x[np.isfinite(x)], bins=int(cubetas))
        return self.plot(0.5 * (e[:-1] + e[1:]), h, nombre, tipo="barras", **kw)

    def surf(self, X, Y, Z, titulo=""):
        """Añade una figura de superficie 3D con la malla `X`, `Y`, `Z` y la devuelve."""
        f = figura3d(titulo, X, Y, Z)
        self.figuras.append(f)
        self.actual = f
        return f

    def plot3(self, x, y, z, titulo=""):
        """Añade una figura de línea 3D con las coordenadas `x`, `y`, `z` y la devuelve."""
        f = figura3d(titulo, x, y, z, tipo="linea3d")
        self.figuras.append(f)
        self.actual = f
        return f

    def titulo(self, t):
        """Fija el título de la figura actual, si existe."""
        if self.actual:
            self.actual["titulo"] = t

    def xlabel(self, t):
        """Fija la etiqueta del eje x de la figura actual, si existe."""
        if self.actual:
            self.actual["xlabel"] = t

    def ylabel(self, t):
        """Fija la etiqueta del eje y de la figura actual, si existe."""
        if self.actual:
            self.actual["ylabel"] = t


class _Silencio:
    """El resultado de plot() no debe escribirse en la consola."""


class _Salida(io.TextIOBase):
    """Búfer de la salida de la consola que descarta lo que exceda de `MAX_SALIDA` caracteres."""

    def __init__(self):
        self.partes = []
        self.n = 0
        self.truncada = False

    def writable(self):
        """Indica que el búfer admite escritura."""
        return True

    def write(self, s):
        """Añade `s` al búfer hasta el límite y devuelve su longitud, como un flujo normal."""
        escrito = len(s)
        resto = MAX_SALIDA - self.n
        if escrito > resto:
            self.truncada = True
            s = s[:max(resto, 0)]
        self.partes.append(s)
        self.n += len(s)
        return escrito

    def getvalue(self):
        """Devuelve el texto escrito, con un aviso si se truncó."""
        texto = "".join(self.partes)
        return texto + f"\n[salida truncada: se muestran los primeros {MAX_SALIDA // 1000} KB]" if self.truncada else texto


class Espacio:
    """El espacio de trabajo de la sesión."""

    def __init__(self):
        self.g = Graficas()
        self.matlab = None
        self.figuras_matlab = None
        self.depurador = Depurador(self._parar)
        # Funciones locales del archivo detenido, que la consola puede llamar durante la parada.
        self.visibles = {}
        # Indica si `ns` es el espacio de una función detenida y no el de la sesión.
        self.en_funcion = False
        # Los asigna el servidor: comunican una parada y atienden una petición durante ella.
        self.avisar_parada = self.atender_en_parada = None
        # Carpeta de trabajo de MATLAB (`pwd`): la del último script ejecutado o la carpeta personal.
        self.carpeta_matlab = os.path.expanduser("~")
        self.reiniciar()

    def reiniciar(self):
        """Recrea el espacio de nombres de la consola con solo las funciones y librerías base."""
        self.borradas = set()
        import scipy
        from scipy import integrate, interpolate, linalg, optimize, signal, stats

        from .sim import solvers
        ns = {"__name__": "__consola__", "np": np, "pd": pd, "scipy": scipy, "linalg": linalg, "integrate": integrate,
              "interpolate": interpolate, "optimize": optimize, "signal": signal, "stats": stats,
              "plot": self.g.plot, "scatter": self.g.scatter, "bar": self.g.bar, "hist": self.g.hist, "surf": self.g.surf,
              "plot3": self.g.plot3, "titulo": self.g.titulo, "xlabel": self.g.xlabel, "ylabel": self.g.ylabel,
              "integrar": solvers.integrar, "cargar": self.cargar, "guardar": self.guardar, "simular": self._simular}
        self.ns = ns
        self.base = set(ns.keys())
        self.base_obj = dict(ns)

    def _simular(self, diagrama):
        from .sim.diagrama import simular
        return simular(diagrama, self.ns)

    def es_usuario(self, nombre, valor):
        """Indica si `nombre` es una variable del usuario: no es privada y no es el símbolo base original."""
        return not nombre.startswith("_") and self.base_obj.get(nombre, _AUSENTE) is not valor

    def nombre_variable(self, texto):
        """Convierte `texto` en un nombre de variable válido que no pise un símbolo base como `plot`."""
        return almacen.nombre_variable(texto, self.base)

    def cargar(self, ruta, nombre=None):
        """Carga una tabla (CSV, TSV, TXT o Parquet) como DataFrame; con `nombre` la deja también como variable.

        El nombre se sanea hasta ser un identificador válido que no coincida con un símbolo base.

        Raises:
            ErrorLectura: si el archivo no se puede leer como tabla.
        """
        from .lectura import leer_tabla
        d = leer_tabla(ruta)
        if nombre:
            self.ns[self.nombre_variable(nombre)] = d
        return d

    def borrar(self, nombre):
        """Elimina una variable y, si es de la sesión, la anota para que el próximo guardado borre también su archivo."""
        self.ns.pop(nombre, None)
        if not self.en_funcion:
            self.borradas.add(nombre)

    def borrar_todo(self):
        """Elimina todas las variables del usuario y las anota como borradas."""
        self.borradas |= {k for k, v in self.ns.items() if self.es_usuario(k, v)}
        borradas = self.borradas
        self.reiniciar()
        self.borradas = borradas

    def guardar_en(self, carpeta):
        """Guarda las variables del usuario en una carpeta (ver `almacen.guardar`) y devuelve guardados, conservados y omitidos."""
        meta = {"salidas_herr": sorted(self.ns.get("_salidas_herr", ()))}
        r = almacen.guardar({k: v for k, v in self.ns.items() if self.es_usuario(k, v)}, carpeta, self.borradas, meta)
        self.borradas = set()
        return r

    def cargar_de(self, carpeta, confiar=False, solo=None):
        """Carga en el espacio las variables guardadas en una carpeta.

        Returns:
            Tupla (errores, pendientes): mensajes de lectura y objetos `.pkl` que esperan confirmación.
        """
        variables, errores, pendientes = almacen.cargar(carpeta, self.base, confiar, solo)
        self.ns.update(variables)
        salidas = almacen.leer_meta(carpeta).get("salidas_herr", [])
        self.ns.setdefault("_salidas_herr", set()).update(n for n in salidas if isinstance(n, str))
        if solo is None:
            self.borradas = set()
        return errores, pendientes

    def guardar(self, dato, ruta):
        """Guarda un DataFrame o un arreglo en CSV o Parquet, según la extensión."""
        d = dato if isinstance(dato, pd.DataFrame) else pd.DataFrame(np.atleast_1d(dato))
        d.columns = [str(c) for c in d.columns]
        if str(ruta).lower().endswith(".parquet"):
            d.to_parquet(ruta)
        else:
            # LF en todos los sistemas, como pide el .gitattributes del proyecto
            d.to_csv(ruta, index=False, lineterminator="\n")
        return ruta

    def _ejecutar(self, codigo, interactivo=True, ruta=None):
        salida = _Salida()
        error = None
        resultado = None
        self.g.figuras = []
        # input() leería la entrada estándar, que es el canal del protocolo con la interfaz
        entrada, sys.stdin = sys.stdin, io.StringIO("")
        previos = {} if interactivo else {k: self.ns.get(k, _AUSENTE) for k in ("__name__", "__file__")}
        if not interactivo:
            self.ns["__name__"] = "__main__"
            if ruta:
                self.ns["__file__"] = str(ruta)
        try:
            with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(salida):
                try:
                    arbol = ast.parse(codigo.lstrip("﻿"), "<consola>", "exec")
                except SyntaxError as e:
                    error = "".join(traceback.format_exception_only(type(e), e)).strip()
                else:
                    try:
                        cuerpo = arbol.body
                        ultimo = None
                        if interactivo and cuerpo and isinstance(cuerpo[-1], ast.Expr):
                            ultimo = ast.Expression(cuerpo.pop().value)
                        if cuerpo:
                            exec(compile(arbol, "<consola>", "exec"), self.ns)
                        if ultimo is not None:
                            resultado = eval(compile(ultimo, "<consola>", "eval"), self.ns)
                    except SystemExit:
                        error = "El código llamó a exit(), quit() o sys.exit(): la consola sigue abierta."
                    except Exception as e:
                        # Solo interesa la parte del código del usuario
                        tb = e.__traceback__.tb_next if e.__traceback__ else None
                        error = "".join(traceback.format_exception(type(e), e, tb)).replace("Traceback (most recent call last):\n", "").strip()
                        if isinstance(e, EOFError):
                            error += "\n(La consola no admite entrada interactiva: input() no está disponible.)"
                    except KeyboardInterrupt:
                        # Cancelado desde la interfaz: las variables ya asignadas se conservan
                        error = "Detenido por el usuario."
        finally:
            sys.stdin = entrada
            for k, v in previos.items():
                if v is _AUSENTE:
                    self.ns.pop(k, None)
                else:
                    self.ns[k] = v
        texto = salida.getvalue()
        repr_res = None
        if resultado is not None and not (isinstance(resultado, dict) and "clase" in resultado):
            try:
                repr_res = _formatear(resultado)[:MAX_SALIDA]
            except Exception as e:
                repr_res = f"<no se pudo mostrar el resultado: {type(e).__name__}: {e}>"
            self.ns["ans"] = resultado
        return {"salida": texto, "resultado": repr_res, "error": error, "figuras": self.g.figuras, "variables": self.variables(),
                "carpeta": self.carpeta_matlab}

    def evaluar(self, codigo, lenguaje="python", puntos=()):
        """Ejecuta el código en modo interactivo; en Python devuelve además el valor de la última expresión."""
        if lenguaje == "matlab":
            return self._ejecutar_matlab(codigo, puntos=puntos)
        if self.depurador.detenido:
            raise ValueError("Durante una parada la consola solo admite MATLAB.")
        return self._ejecutar(codigo, True)

    def ejecutar_script(self, codigo, ruta=None, lenguaje=None, puntos=(), perfilar=False):
        """Ejecuta un script completo; sin `lenguaje`, un archivo `.m` se ejecuta como MATLAB.

        En Python el script corre como `__main__`, con `__file__` igual a `ruta` y sin evaluar la última
        expresión. Con `perfilar`, el resultado de un script MATLAB incluye el tiempo de sus líneas en `perfil`.
        """
        if lenguaje is None:
            lenguaje = "matlab" if ruta and str(ruta).lower().endswith(".m") else "python"
        if lenguaje == "matlab":
            return self._ejecutar_matlab(codigo, ruta, puntos, perfilar)
        return self._ejecutar(codigo, False, ruta)

    def _parar(self, pila, espacio, globales):
        """Expone el espacio del marco detenido como espacio de trabajo hasta que llega una orden, que devuelve."""
        from .matlab.contexto import ctx

        base = self.ns
        try:
            self.ns, self.en_funcion = espacio, espacio is not base
            self.visibles = {k: v for k, v in globales.items() if not k.startswith("_")}
            self.carpeta_matlab = self.matlab.carpeta
            texto = "".join(ctx.salida)
            ctx.salida.clear()
            parada = {"pila": pila, **self._volcado_matlab(texto)}
            self.g.actual = None
            return self.depurador.esperar(lambda: self.avisar_parada(parada), self.atender_en_parada)
        finally:
            self.ns, self.visibles, self.en_funcion = base, {}, False

    def _volcado_matlab(self, texto):
        """Respuesta para la ventana con el texto producido, las figuras que han cambiado y las variables."""
        if len(texto) > MAX_SALIDA:
            texto = texto[:MAX_SALIDA] + f"\n[salida truncada: se muestran los primeros {MAX_SALIDA // 1000} KB]"
        figuras, cerrar = self.figuras_matlab.volcar()
        propias, self.g.figuras = self.g.figuras, []
        limpiar, self.matlab.limpiar = self.matlab.limpiar, False
        perfil, self.matlab.perfil = self.matlab.perfil, None
        return {"salida": texto, "resultado": None, "error": None, "figuras": propias + figuras, "cerrar": cerrar,
                "variables": self.variables(), "carpeta": self.carpeta_matlab, **({"limpiar": True} if limpiar else {}),
                **({"perfil": perfil} if perfil is not None else {})}

    def _ejecutar_matlab(self, codigo, ruta=None, puntos=(), perfilar=False):
        """Ejecuta código MATLAB sobre el mismo espacio de nombres que la consola de Python.

        Ejecutar un script fija la carpeta de trabajo en la suya; los archivos `.m` se buscan en la carpeta de
        trabajo y en las de `addpath`, que se conservan entre órdenes. Las variables asignadas antes de un
        error se conservan, igual que en Python. Con `puntos` (pares `[ruta, líneas]`) se detiene en ellos.
        """
        from .matlab.biblioteca.graficas import Figuras
        from .matlab.interprete import ErrorMatlab, Interprete

        carpetas = [os.path.dirname(os.path.abspath(ruta))] if ruta else []
        if self.figuras_matlab is None:
            self.figuras_matlab = Figuras()
        if self.matlab is None:
            self.matlab = Interprete([], lambda nombre: self.es_usuario(nombre, self.ns.get(nombre)),
                                     self.figuras_matlab)
            self.matlab.depurador = self.depurador
        if ruta:
            self.carpeta_matlab = carpetas[0]
        self.matlab.carpeta = self.carpeta_matlab
        self.matlab.limpiar = False
        self.g.figuras = []
        error = None
        ubicacion = {}
        # Las funciones de gráfica de la consola de Python se ocultan: en MATLAB `plot` o `xlabel` son las propias.
        ocultas = {k: self.ns.pop(k) for k in _SOMBREADAS if k in self.ns and self.ns[k] is self.base_obj.get(k)}
        depurar = bool(puntos) and not self.depurador.detenido
        if depurar:
            self.depurador.iniciar(puntos)
        if perfilar:
            self.matlab.perfilador.borrar()
            self.matlab.perfilar()
        try:
            self.matlab.ejecutar(codigo.lstrip("\ufeff"), self.ns, ruta, self.visibles)
        except ErrorMatlab as e:
            donde = f" en {os.path.basename(e.archivo)}" if e.archivo else ""
            error = f"Error{donde} (línea {e.linea}): {e.mensaje}" if e.linea else f"Error{donde}: {e.mensaje}"
            if e.archivo and e.linea:
                ubicacion = {"error_ruta": e.archivo, "error_linea": e.linea}
        except KeyboardInterrupt:
            error = "Detenido por el usuario."
        finally:
            if depurar:
                self.depurador.terminar()
            if perfilar:
                self.matlab.perfilador.terminar()
                informe = self.matlab.perfilador.informe()
                # Tras `profile viewer` y `profile clear` el informe final está vacío: vale el que se pidió.
                if informe["funciones"] or self.matlab.perfil is None:
                    self.matlab.perfil = informe
            for k, v in ocultas.items():
                self.ns.setdefault(k, v)
            self.carpeta_matlab = self.matlab.carpeta
        return {**self._volcado_matlab(self.matlab.salida), "error": error, **ubicacion}

    def cerrar_figuras(self, ids):
        """Cierra en el estado de MATLAB las figuras que la ventana ha cerrado, sin enviarlas de vuelta."""
        if self.figuras_matlab is not None:
            self.figuras_matlab.cerrar([int(n) for n in ids])
            self.figuras_matlab.cerradas.clear()
        return {}

    def variables(self):
        """Devuelve la descripción de las variables del usuario, ordenadas por nombre."""
        filas = []
        for k, v in list(self.ns.items()):
            if not self.es_usuario(k, v) or callable(v) or isinstance(v, type) or type(v).__name__ == "module":
                continue
            filas.append(describir_var(k, v))
        return sorted(filas, key=lambda f: f["nombre"].lower())

    def ver(self, nombre, limite=500):
        """Devuelve la variable `nombre` (o una ruta MATLAB dentro de ella) como tabla para mostrarla.

        Args:
            nombre: variable o ruta MATLAB con índices literales (`s.a`, `c{2,1}.b`, `t(3).x`).
            limite: filas máximas de las tablas que no son matrices editables.

        Returns:
            dict con `columnas`, `filas`, `total` (filas del valor), `editable`, `clase` y, en celdas y
            estructuras, `rutas` con la misma forma que `filas`.

        Raises:
            ValueError: si la ruta no es válida o no existe.
        """
        v = self._valor(nombre)[0]
        base = {"clase": _clase(v), "editable": _es_editable(v)}
        t = type(v)
        if issubclass(t, Estructura):
            campos = list(v.items())[:limite]
            filas = [[str(k), _resumen(x)] for k, x in campos]
            rutas = [["", f"{nombre}.{k}"] for k, _ in campos]
            return {**base, "columnas": ["campo", "valor"], "filas": filas, "rutas": rutas, "total": len(v)}
        if issubclass(t, Estructuras):
            return {**base, **_rejilla(v, limite, lambda i, j: f"{nombre}({i + j * v.shape[0] + 1})")}
        if issubclass(t, np.ndarray) and v.dtype == object and v.ndim == 2:
            return {**base, **_rejilla(v, limite, lambda i, j: f"{nombre}{{{i + 1},{j + 1}}}")}
        if base["editable"]:
            a = _matriz(v)
            return {**base, "columnas": [str(j + 1) for j in range(a.shape[1])],
                    "filas": [[_texto_elemento(x) for x in f] for f in a.tolist()], "total": a.shape[0]}
        if isinstance(v, pd.Series):
            v = v.to_frame(v.name or "valor")
        if isinstance(v, pd.DataFrame):
            d = v.head(limite)
            return {**base, "columnas": [str(c) for c in d.columns], "filas": [[_celda(x) for x in f] for f in d.itertuples(index=False)],
                    "total": len(v)}
        if isinstance(v, np.ndarray):
            a = np.atleast_2d(v) if v.ndim <= 2 else v.reshape(v.shape[0], -1)
            if v.ndim == 1:
                a = v[:, None]
            a = a[:limite, :MAX_COLUMNAS]
            return {**base, "columnas": [str(i + 1) for i in range(a.shape[1])], "filas": [[_celda(x) for x in f] for f in a],
                    "total": int(v.shape[0])}
        try:
            texto = str(v)[:5000]
        except Exception as e:
            texto = f"<no representable: {type(e).__name__}: {e}>"
        return {**base, "columnas": ["valor"], "filas": [[texto]], "total": 1}

    def asignar_elemento(self, nombre, fila, columna, valor):
        """Escribe un elemento de una matriz numérica o lógica editable y la deja como valor nuevo.

        La matriz crece con ceros (o `false`) si el elemento cae fuera. Se crea un array nuevo, y copias
        de los contenedores de la ruta, porque otro código puede conservar referencias al anterior.

        Args:
            nombre: variable o ruta MATLAB de la matriz.
            fila: fila desde 1.
            columna: columna desde 1.
            valor: texto escrito por el usuario (real, complejo `a+bi` o, en lógicas, `0`/`1`/`true`/`false`).

        Returns:
            dict con `variables` y `tabla` (lo que devuelve `ver` para `nombre`).

        Raises:
            ValueError: si el valor no es editable, el índice no es válido o el texto no es un número.
        """
        v, raiz, pasos = self._valor(nombre)
        if not _es_editable(v):
            raise ValueError(f"«{nombre}» no es una matriz numérica o lógica editable.")
        for x in (fila, columna):
            if type(x) is not int or not 1 <= x <= LIMITE_EDITABLE:
                raise ValueError(f"Índice {x!r} no válido: debe ser un entero entre 1 y {LIMITE_EDITABLE}.")
        a = _matriz(v)
        x = _leer_valor(valor, a.dtype == bool)
        dtype = np.complex128 if isinstance(x, complex) else a.dtype
        nueva = np.zeros((max(a.shape[0], fila), max(a.shape[1], columna)), dtype)
        nueva[:a.shape[0], :a.shape[1]] = a
        nueva[fila - 1, columna - 1] = x
        self.ns[raiz] = _reemplazar(self.ns[raiz], pasos, normalizar(nueva))
        return {"variables": self.variables(), "tabla": self.ver(nombre)}

    def _valor(self, texto):
        """Resuelve un nombre de variable o ruta MATLAB. Devuelve (valor, variable raíz, pasos)."""
        if texto in self.ns:
            return self.ns[texto], texto, []
        raiz, pasos = _leer_ruta(texto)
        if raiz not in self.ns:
            raise ValueError(f"La variable «{raiz}» no existe.")
        v = self.ns[raiz]
        for paso in pasos:
            v = _bajar(v, paso)
        return v, raiz, pasos

    def completar(self, texto, lenguaje="python"):
        """Propone completaciones para la palabra que termina `texto`, sin ejecutar código del usuario.

        En Python, tras `objeto.` solo se inspeccionan módulos (por sus nombres) y diccionarios o
        estructuras (por sus claves): ningún `__getattr__` ni propiedad de un objeto arbitrario se evalúa.

        Args:
            texto: lo escrito hasta el cursor.
            lenguaje: `python` o `matlab`.

        Returns:
            dict con `inicio` (índice, en caracteres, donde empieza la palabra) y `candidatos` (hasta
            `MAX_CANDIDATOS`, sin repetir y ordenados).
        """
        from .matlab.biblioteca import REGISTRO

        matlab = lenguaje == "matlab"
        inicio = len(texto)
        while inicio and (texto[inicio - 1].isalnum() or texto[inicio - 1] == "_"):
            inicio -= 1
        prefijo = texto[inicio:]
        if texto[inicio - 1:inicio] == ".":
            ruta = (_RUTA_MATLAB if matlab else _RUTA_PYTHON).search(texto[:inicio])
            nombres = (self._miembros_matlab if matlab else self._miembros_python)(ruta.group()[:-1]) if ruta else []
        elif matlab:
            nombres = [*(k for k, v in self._items() if self.es_usuario(k, v)), *REGISTRO, *PALABRAS_CLAVE,
                       *self._archivos_m()]
        else:
            nombres = [k for k, _ in self._items()]
        candidatos = sorted({n for n in nombres if isinstance(n, str) and not n.startswith("_") and n.startswith(prefijo)},
                            key=lambda n: (n.lower(), n))
        return {"inicio": inicio, "candidatos": candidatos[:MAX_CANDIDATOS]}

    def _items(self):
        """Copia de los pares del espacio; vacía si otro hilo lo modifica durante la copia."""
        try:
            return list(self.ns.items())
        except RuntimeError:
            return []

    def _archivos_m(self):
        """Nombres de los archivos `.m` de la carpeta de trabajo y de la ruta del intérprete."""
        carpetas = [self.carpeta_matlab, *(self.matlab.ruta if self.matlab else [])]
        nombres = []
        for carpeta in carpetas:
            try:
                nombres += [f[:-2] for f in os.listdir(carpeta) if f.lower().endswith(".m")]
            except OSError:
                continue
        return [n for n in nombres if n.isidentifier()]

    def _miembros_python(self, cadena):
        """Claves de un diccionario o nombres de un módulo alcanzados por `a.b.c`, sin evaluar nada."""
        v = dict.get(self.ns, cadena.split(".")[0], _AUSENTE)
        for parte in cadena.split(".")[1:]:
            if issubclass(type(v), ModuleType):
                v = dict.get(object.__getattribute__(v, "__dict__"), parte, _AUSENTE)
            elif issubclass(type(v), dict):
                v = dict.get(v, parte, _AUSENTE)
            else:
                return []
        if issubclass(type(v), ModuleType):
            return list(object.__getattribute__(v, "__dict__"))
        if issubclass(type(v), dict):
            return list(dict.keys(v))
        return []

    def _miembros_matlab(self, cadena):
        """Campos de la estructura (o de la primera de una matriz de estructuras) que nombra una ruta."""
        try:
            v = self._valor(cadena)[0]
        except ValueError:
            return []
        if issubclass(type(v), Estructuras) and v.size:
            v = v.flat[0]
        return list(dict.keys(v)) if issubclass(type(v), dict) else []


def _celda(x):
    if x is None:
        return ""
    if isinstance(x, (float, np.floating)):
        return "" if not np.isfinite(x) else f"{float(x):.6g}"
    if isinstance(x, (int, np.integer, bool, np.bool_)):
        return str(x)
    return str(x)


def _clase(v):
    """Clase MATLAB de un valor del espacio; el nombre del tipo de Python si no pertenece al modelo."""
    t = type(v)
    if issubclass(t, bool):
        return "logical"
    if issubclass(t, (float, complex)):
        return "double"
    if issubclass(t, str):
        return "char"
    if issubclass(t, Estructura):
        return "struct"
    if issubclass(t, Manejador):
        return "function_handle"
    if issubclass(t, np.ndarray) and v.ndim == 2:
        if issubclass(t, Estructuras):
            return "struct"
        return {"O": "cell", "b": "logical"}.get(v.dtype.kind) or ("double" if v.dtype in (np.float64, np.complex128) else "ndarray")
    return "ndarray" if issubclass(t, np.ndarray) else t.__name__


def _es_editable(v):
    """Indica si `v` es un escalar o una matriz 2-D float64, complex128 o bool de hasta 1000×1000."""
    t = type(v)
    if issubclass(t, (float, complex, bool)):
        return True
    return (issubclass(t, np.ndarray) and not issubclass(t, Estructuras) and v.ndim == 2
            and v.dtype in (np.float64, np.complex128, np.bool_) and max(v.shape) <= LIMITE_EDITABLE)


def _matriz(v):
    """Escalar o matriz editable como array 2-D."""
    return np.array([[v]]) if not isinstance(v, np.ndarray) else v


def _texto_real(x):
    """Texto de un real que `float()` reproduce exactamente; NaN e Inf como en MATLAB."""
    x = float(x)
    if math.isnan(x):
        return "NaN"
    return ("-" if x < 0 else "") + "Inf" if math.isinf(x) else repr(x)


def _texto_elemento(x):
    """Texto de ida y vuelta exacta de un elemento: `repr` de float, `a+bi` de complejo, `true`/`false`."""
    if isinstance(x, (bool, np.bool_)):
        return "true" if x else "false"
    if isinstance(x, complex):
        return f"{_texto_real(x.real)}{'-' if math.copysign(1, x.imag) < 0 else '+'}{_texto_real(abs(x.imag))}i"
    return _texto_real(x)


def _leer_valor(texto, logico):
    """Interpreta el texto de una celda como float, complex o, en lógicas, bool; sin evaluar nada.

    Raises:
        ValueError: si el texto no es un número (o un valor lógico).
    """
    t = str(texto).strip()
    if logico:
        if t.lower() not in _LOGICOS:
            raise ValueError(f"«{texto}» no es un valor lógico: se admite 0, 1, true o false.")
        return _LOGICOS[t.lower()]
    if _REAL.fullmatch(t):
        return float(t)
    m = _COMPLEJO.fullmatch(t)
    if not m:
        raise ValueError(f"«{texto}» no es un número: se admite 3.5, -1e3, NaN, Inf o 1+2i.")
    parte_re, signo, imag = (float(m["re"]), m["s"], m["im"]) if m["re"] else (0.0, m["s0"], m["im0"])
    parte_im = float(imag) if imag else 1.0
    return complex(parte_re, -parte_im if signo == "-" else parte_im)


def _corto(x):
    """Texto de un real con seis cifras significativas, para los resúmenes."""
    return f"{x:.6g}" if math.isfinite(x) else _texto_real(x)


def _resumen(v):
    """Resumen de un elemento de una celda o estructura al estilo de MATLAB (`[3×3 double]`, `'texto'`)."""
    t = type(v)
    if issubclass(t, str):
        return "'" + (v if len(v) <= 60 else v[:60] + "…") + "'"
    if issubclass(t, bool):
        return "true" if v else "false"
    if issubclass(t, float):
        return _corto(v)
    if issubclass(t, complex):
        return f"{_corto(v.real)}{'-' if math.copysign(1, v.imag) < 0 else '+'}{_corto(abs(v.imag))}i"
    if issubclass(t, Estructura):
        return "1×1 struct"
    if issubclass(t, Manejador):
        return v.texto
    if issubclass(t, np.ndarray):
        forma = "×".join(str(n) for n in v.shape)
        if issubclass(t, Estructuras):
            return f"{forma} struct"
        return f"{{{forma} cell}}" if v.dtype == object else f"[{forma} {_clase(v)}]"
    # Los arrays `object` de Python (p. ej. `df.to_numpy()`) muestran el valor de sus escalares.
    if issubclass(t, (np.datetime64, np.timedelta64)):
        return str(v)
    if issubclass(t, np.generic):
        # `longdouble` y `clongdouble` devuelven otro escalar NumPy con `.item()`: no se recurre con ellos.
        x = v.item()
        return str(v) if isinstance(x, np.generic) else _resumen(x)
    if v is None or issubclass(t, (int, datetime.date, datetime.timedelta)):
        return _celda(v)
    return t.__name__


def _rejilla(a, limite, ruta):
    """Tabla de resúmenes de una celda o matriz de estructuras, con la ruta de cada elemento."""
    filas, columnas = min(a.shape[0], limite), min(a.shape[1], MAX_COLUMNAS)
    return {"columnas": [str(j + 1) for j in range(columnas)],
            "filas": [[_resumen(a[i, j]) for j in range(columnas)] for i in range(filas)],
            "rutas": [[ruta(i, j) for j in range(columnas)] for i in range(filas)], "total": a.shape[0]}


def _leer_ruta(texto):
    """Separa una ruta MATLAB en variable y pasos `("campo", nombre)`, `("llave", índices)` o `("paren", índices)`.

    Raises:
        ValueError: si la ruta no es un identificador seguido de `.campo`, `{i}`, `{i,j}`, `(i)` o `(i,j)`.
    """
    texto = texto.strip()
    m = _RAIZ.match(texto)
    if not m:
        raise ValueError(f"Ruta «{texto}» no válida: debe empezar por el nombre de una variable.")
    pasos, pos = [], m.end()
    while pos < len(texto):
        p = _PASO.match(texto, pos)
        if not p:
            raise ValueError(f"Ruta «{texto}» no válida en la posición {pos + 1}: se admite .campo, {{i,j}} o (i,j).")
        if p["campo"]:
            pasos.append(("campo", p["campo"]))
        else:
            tipo = "llave" if p["llave"] else "paren"
            indices = tuple(int(n) for n in (p[tipo]).split(","))
            if min(indices) < 1:
                raise ValueError(f"Ruta «{texto}» no válida: los índices empiezan en 1.")
            pasos.append((tipo, indices))
        pos = p.end()
    return m.group(), pasos


def _posicion(a, indices):
    """Posición (fila, columna) desde 0 de un índice 1-based, lineal por columnas o doble."""
    if len(indices) == 2:
        i, j = indices[0] - 1, indices[1] - 1
    else:
        i, j = (indices[0] - 1) % max(a.shape[0], 1), (indices[0] - 1) // max(a.shape[0], 1)
    if i >= a.shape[0] or j >= a.shape[1]:
        raise ValueError(f"Índice {','.join(map(str, indices))} fuera de los límites ({a.shape[0]}×{a.shape[1]}).")
    return i, j


def _bajar(v, paso):
    """Elemento de `v` que designa un paso de una ruta.

    Raises:
        ValueError: si el paso no se aplica al tipo de `v` o cae fuera.
    """
    tipo, arg = paso
    t = type(v)
    if tipo == "campo" and issubclass(t, dict):
        # `dict.__contains__` evita el `__contains__` de una subclase del usuario: completar no ejecuta su código.
        if not dict.__contains__(v, arg):
            raise ValueError(f"La estructura no tiene el campo «{arg}».")
        return dict.__getitem__(v, arg)
    if tipo == "llave" and issubclass(t, np.ndarray) and not issubclass(t, Estructuras) and v.dtype == object:
        return v[_posicion(v, arg)]
    if tipo == "paren" and issubclass(t, Estructuras):
        return v[_posicion(v, arg)]
    # Como en MATLAB, una estructura 1×1 admite `s(1)` y `s(1,1)`.
    if tipo == "paren" and issubclass(t, Estructura) and all(i == 1 for i in arg):
        return v
    raise ValueError(f"No se puede aplicar {_texto_paso(paso)} a un valor de clase {_clase(v)}.")


def _texto_paso(paso):
    """Texto de un paso de ruta, para los mensajes de error."""
    tipo, arg = paso
    indices = ",".join(map(str, arg)) if tipo != "campo" else ""
    return {"campo": f".{arg}", "llave": f"{{{indices}}}", "paren": f"({indices})"}[tipo]


def _reemplazar(contenedor, pasos, nuevo):
    """Copia de `contenedor` con `nuevo` en la posición de `pasos`; copia cada contenedor de la ruta."""
    if not pasos:
        return nuevo
    paso, *resto = pasos
    hijo = _reemplazar(_bajar(contenedor, paso), resto, nuevo)
    if paso[0] == "paren" and issubclass(type(contenedor), Estructura):
        return hijo
    if paso[0] == "campo":
        copia = type(contenedor)(contenedor)
        copia[paso[1]] = hijo
        return copia
    copia = contenedor.copy()
    copia[_posicion(copia, paso[1])] = hijo
    return copia


def describir_var(k, v):
    """Devuelve el nombre, tipo, forma y resumen de la variable `k` de valor `v`.

    Un objeto cuyo `__repr__` o `__len__` lanza una excepción se describe sin ellos, para que una
    sola variable no impida listar las demás.
    """
    try:
        return _describir(k, v)
    except Exception as e:
        return {"nombre": k, "tipo": type(v).__name__, "forma": "?", "resumen": f"<no representable: {type(e).__name__}>",
                "columnas": [], "numericas": []}


def _describir(k, v):
    if isinstance(v, pd.DataFrame):
        return {"nombre": k, "tipo": "tabla", "forma": f"{v.shape[0]} × {v.shape[1]}", "resumen": ", ".join(str(c) for c in v.columns[:6]),
                "columnas": [str(c) for c in v.columns], "numericas": [str(c) for c in v.select_dtypes("number").columns]}
    if isinstance(v, pd.Series):
        return {"nombre": k, "tipo": "serie", "forma": f"{v.shape[0]}", "resumen": f"{v.dtype}", "columnas": [str(v.name or k)], "numericas": []}
    if isinstance(v, np.ndarray):
        res = ""
        if v.size and np.issubdtype(v.dtype, np.number):
            res = f"[{np.nanmin(v.real):.4g}, {np.nanmax(v.real):.4g}]"
        return {"nombre": k, "tipo": f"matriz {v.dtype}", "forma": " × ".join(str(s) for s in v.shape) or "1", "resumen": res, "columnas": [], "numericas": []}
    if isinstance(v, (int, float, complex, np.number)) and not isinstance(v, bool):
        return {"nombre": k, "tipo": type(v).__name__, "forma": "1", "resumen": f"{v:.6g}" if not isinstance(v, complex) else str(v), "columnas": [], "numericas": []}
    return {"nombre": k, "tipo": type(v).__name__, "forma": str(len(v)) if hasattr(v, "__len__") else "1", "resumen": str(v)[:60], "columnas": [], "numericas": []}


def _formatear(v):
    if isinstance(v, np.ndarray):
        with np.printoptions(precision=5, suppress=False, linewidth=110, threshold=200):
            return repr(v)
    if isinstance(v, (pd.DataFrame, pd.Series)):
        with pd.option_context("display.max_rows", 20, "display.max_columns", 12, "display.width", 110):
            return str(v)
    return repr(v)
