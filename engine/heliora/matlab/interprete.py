"""API pública del intérprete MATLAB."""
from __future__ import annotations

import os

import numpy as np

from heliora.matlab import funciones
from heliora.matlab.biblioteca import REGISTRO
from heliora.matlab.biblioteca.graficas import Figuras
from heliora.matlab.contexto import ctx
from heliora.matlab.traductor import traducir
from heliora.matlab.valores import ErrorMatlab

__all__ = ["ErrorMatlab", "Interprete"]


class Resolvedor(dict):
    """`__builtins__` privado del código traducido: ayudantes `_m_*` y funciones resueltas por nombre."""

    def __init__(self, interprete):
        """Crea el resolvedor con los ayudantes y el intérprete que busca archivos."""
        super().__init__(funciones.AYUDANTES)
        self.interprete = interprete

    def __missing__(self, nombre):
        """Resuelve un nombre que no es variable ni función local: archivo de la ruta y, si no, biblioteca."""
        encontrado = self.interprete.buscar(nombre) or REGISTRO.get(nombre)
        if encontrado is None:
            raise KeyError(nombre)
        return encontrado


class Interprete:
    """Ejecuta código MATLAB sobre un diccionario de variables que comparte con quien lo llama."""

    def __init__(self, ruta=(), es_usuario=None, figuras=None):
        """Crea el intérprete.

        Args:
            ruta: carpetas donde se buscan archivos `.m`.
            es_usuario: predicado que dice qué entradas de `ns` son variables del usuario; `clear`, `who`
                y `whos` solo tocan esas. Por defecto lo son todas.
            figuras: estado de las figuras que las funciones de dibujo alcanzan por `ctx.interprete.figuras`;
                por defecto, uno propio.
        """
        self.ruta = list(ruta)
        self.es_usuario = es_usuario or (lambda nombre: True)
        self.figuras = figuras if figuras is not None else Figuras()
        # Carpeta de trabajo (`pwd`): las rutas relativas de `save`, `load`, `delete` y `exist` se resuelven
        # contra ella y no contra el directorio del proceso del motor.
        self.carpeta = os.getcwd()
        # Lo activa `clc`; quien ejecuta lo lee y lo desactiva.
        self.limpiar = False
        # Texto que produjo la última ejecución, también si terminó con un error o interrumpida.
        self.salida = ""
        # Lo asigna quien ofrece el depurador; solo interviene mientras está activo.
        self.depurador = None
        self.resolvedor = Resolvedor(self)
        self._archivos = {}
        self._en_ejecucion = {}

    def compilar(self, codigo, archivo=None):
        """Traduce código MATLAB una sola vez para pasarlo a `ejecutar` en lugar del texto, tantas veces como haga falta.

        Raises:
            ErrorMatlab: `sintaxis` o `no_admitido`, con su línea.
        """
        unidad = self._traducir(codigo, "<matlab>", archivo, self._depurando and not self.depurador.detenido)
        return unidad, self.crear_globales(unidad)

    @property
    def _depurando(self):
        """Indica si el código que se carga debe llevar marcas."""
        return self.depurador is not None and self.depurador.activo

    def _traducir(self, texto, nombre, ruta, marcar):
        """Traduce un texto y, si lleva marcas, lo registra en el depurador."""
        unidad = traducir(texto, nombre, marcar)
        if marcar:
            self.resolvedor["_m_marca"] = self.depurador.marca
            self.depurador.registrar(nombre, ruta, unidad.marcas)
        return unidad

    def ejecutar(self, codigo, ns, archivo=None, visibles=None):
        """Traduce y ejecuta código MATLAB sobre `ns`.

        Args:
            codigo: texto MATLAB (puede definir funciones locales al final) o el resultado de `compilar`.
            ns: diccionario de variables; conserva lo asignado antes de un error.
            archivo: ruta del archivo de donde viene el código, para informar de los errores y las paradas.
            visibles: funciones que el código puede llamar además de las suyas, por nombre.

        Returns:
            Texto de salida (eco y `disp`) de la ejecución.

        Raises:
            ErrorMatlab: con identificador, mensaje, línea y archivo del error.
        """
        # Una función de Python llamada desde MATLAB puede ejecutar más código MATLAB: el estado de la
        # ejecución exterior se guarda y se restituye al salir, también con excepción.
        exterior = (ctx.guardar(), self._en_ejecucion) if ctx.activa else None
        ctx.reiniciar()
        ctx.activa = True
        ctx.interprete = self
        ctx.es_usuario = self.es_usuario
        ctx.pila_espacios.append(ns)
        self._en_ejecucion = {}
        try:
            unidad, globales = self.compilar(codigo, archivo) if type(codigo) is str else codigo
            for nombre, funcion in (visibles or {}).items():
                globales.setdefault(nombre, funcion)
            funciones.normalizar_asignados(ns, unidad.asignados)
            if unidad.codigo is not None:
                # MATLAB devuelve Inf y NaN en la división por cero y en los logaritmos de cero sin avisar.
                with np.errstate(all="ignore"):
                    funciones.ejecutar_codigo(unidad.codigo, globales, ns)
            return "".join(ctx.salida)
        except Exception as exc:  # noqa: BLE001 - frontera pública: toda excepción sale como ErrorMatlab
            error = funciones.convertir(exc, None)
            self._situar(error, archivo)
            raise error from None
        finally:
            self.salida = "".join(ctx.salida)
            if exterior is None:
                ctx.activa = False
            else:
                ctx.restaurar(exterior[0])
                ctx.propios.clear()
                self._en_ejecucion = exterior[1]

    @staticmethod
    def _situar(error, archivo):
        """Fija `linea` y `archivo` del error en el sitio donde ocurrió, el último de su pila de llamadas."""
        if error.pila:
            ruta, error.linea = error.pila[-1]
            error.archivo = ruta or archivo
        elif error.linea is not None:
            error.archivo = archivo

    def ejecutar_aqui(self, codigo):
        """Ejecuta código en el espacio de trabajo activo (el de la función que llama a `eval`)."""
        # El código de una cadena no tiene posición propia: sus errores se sitúan en la llamada a `eval`.
        unidad = traducir(codigo, "<eval>")
        espacio = ctx.pila_espacios[-1]
        funciones.normalizar_asignados(espacio, unidad.asignados)
        if unidad.codigo is not None:
            funciones.ejecutar_codigo(unidad.codigo, self.crear_globales(unidad), espacio)

    def evaluar_expresion(self, texto):
        """Valor de una expresión evaluada en un espacio vacío (para `str2func` y `str2num`)."""
        espacio = {}
        ctx.pila_espacios.append(espacio)
        try:
            self.ejecutar_aqui(f"resultado__ = {texto};")
        finally:
            ctx.pila_espacios.pop()
        return espacio["resultado__"]

    def crear_globales(self, unidad):
        """Globales de una unidad: resolvedor, anónimas compiladas y funciones definidas en ella."""
        g = {"__builtins__": self.resolvedor, "_m_anon": tuple(unidad.anonimas)}
        g["_m_g"] = g
        for definicion in unidad.funciones:
            g[definicion.nombre] = funciones.FuncionUsuario(definicion, g)
        return g

    def buscar(self, nombre):
        """Función o script `nombre.m` de la carpeta de trabajo o de la ruta, o None; se recompila si cambió.

        Como en MATLAB, la carpeta de trabajo (`pwd`) va antes que las carpetas de `addpath`.
        """
        # La clave incluye la ruta: tras `addpath`, `rmpath` o `cd`, un nombre no encontrado se vuelve a buscar.
        clave = (self.carpeta, tuple(self.ruta), nombre)
        if clave in self._en_ejecucion:
            return self._en_ejecucion[clave]
        encontrado = None
        for carpeta in [self.carpeta, *self.ruta]:
            ruta = os.path.join(carpeta, nombre + ".m")
            if os.path.isfile(ruta):
                encontrado = self._cargar(ruta)
                break
        self._en_ejecucion[clave] = encontrado
        return encontrado

    def _cargar(self, ruta):
        """Carga un archivo `.m` (con caché por fecha de modificación)."""
        # El código con marcas y sin ellas se guarda por separado: sin depurar no hay coste añadido.
        fecha = os.stat(ruta).st_mtime_ns, self._depurando
        guardado = self._archivos.get(ruta)
        if guardado and guardado[0] == fecha:
            return guardado[1]
        with open(ruta, encoding="utf-8") as f:
            texto = f.read()
        try:
            unidad = self._traducir(texto, f"<matlab:{ruta}>", ruta, self._depurando)
        except ErrorMatlab as error:
            error.archivo = ruta
            error.pila.append((ruta, error.linea))
            raise
        globales = self.crear_globales(unidad)
        objeto = globales[unidad.funciones[0].nombre] if unidad.es_funcion else funciones.Script(unidad, globales)
        self._archivos[ruta] = (fecha, objeto)
        return objeto
