"""Perfilador del lenguaje MATLAB: tiempo y pasadas de cada línea y de cada función.

Usa las marcas que el traductor inserta delante de cada línea con sentencias: cada marca cierra el tiempo de la línea
anterior de la misma llamada. El tiempo de una línea incluye el de las funciones a las que llama.
"""
from __future__ import annotations

import os
import time


class _Llamada:
    """Llamada en curso a una función o script con marcas; `estrenada` es la línea cuya marca aún no tiene pasadas detrás."""

    __slots__ = ("clave", "desde", "estrenada", "funcion", "hijas", "inicio", "linea", "marco")

    def __init__(self, marco, clave, funcion, linea, estrenada, inicio):
        """Abre la llamada en el instante de su primera marca, en la línea cuya cuenta es `linea`."""
        self.marco, self.clave, self.funcion = marco, clave, funcion
        self.linea, self.estrenada = linea, estrenada
        self.inicio = self.desde = inicio
        self.hijas = 0.0


class _Cuenta:
    """Pasadas y tiempo acumulado de una línea o función; `abiertas` evita contar dos veces lo recursivo."""

    __slots__ = ("abiertas", "pasadas", "propio", "tiempo")

    def __init__(self):
        """Empieza a cero."""
        self.pasadas = self.abiertas = 0
        self.tiempo = self.propio = 0.0


class Perfilador:
    """Acumula los tiempos entre `profile on` y `profile off`, a lo largo de una o varias ejecuciones.

    Attributes:
        activo: indica si se está midiendo.
        total: segundos medidos en las ejecuciones terminadas.
    """

    def __init__(self):
        """Crea el perfilador apagado y sin datos."""
        self.activo = False
        self.borrar()

    def borrar(self):
        """Descarta los datos acumulados."""
        self._lineas, self._funciones, self._pila = {}, {}, []
        self._pausa = None
        self.total = 0.0

    def terminar(self):
        """Deja de medir y cierra las llamadas en curso."""
        self.activo = False
        self.cerrar()

    def cerrar(self):
        """Cierra las llamadas en curso y descarta lo que una interrupción haya dejado a medias."""
        while self._pila:
            self._cerrar_llamada()
        self._pausa = None
        for cuentas in (self._lineas, self._funciones):
            for cuenta in cuentas.values():
                cuenta.abiertas = 0

    # Un error por exceso de recursión puede saltar en cualquier llamada de las funciones siguientes, y el código medido
    # puede capturarlo: en cada una, las llamadas van antes que los cambios.

    def marca(self, marco, linea, sigue=False):
        """Empieza una línea: cierra la anterior de la misma llamada o abre una llamada nueva.

        Con `sigue`, no hace nada si esa línea es ya la que está en curso.
        """
        ahora = time.perf_counter()
        pila = self._pila
        llamada = pila[-1] if pila and pila[-1].marco is marco else None
        if llamada is None:
            # El texto distingue las órdenes de la consola y las versiones de un archivo editado.
            fuente = marco.f_globals["_m_fuente"]
            clave = (fuente.ruta, fuente.texto), marco.f_code.co_name
            funcion = self._cuenta(self._funciones, clave)
            cuenta = self._cuenta(self._lineas, (clave, linea))
            nueva = _Llamada(marco, clave, funcion, cuenta, linea, ahora)
            pila.append(nueva)
            funcion.pasadas += 1
            funcion.abiertas += 1
        else:
            cuenta = self._cuenta(self._lineas, (llamada.clave, linea))
            anterior = llamada.linea
            if sigue and cuenta is anterior:
                return
            anterior.abiertas -= 1
            if anterior.abiertas <= 0:
                anterior.tiempo += ahora - llamada.desde
            llamada.linea, llamada.desde, llamada.estrenada = cuenta, ahora, linea
        cuenta.pasadas += 1
        cuenta.abiertas += 1

    def pasada(self, marco, linea):
        """Empieza otra evaluación de la condición de un `while`; la primera ya la abrió su marca."""
        if not (self._pila and self._pila[-1].marco is marco and self._pila[-1].estrenada == linea):
            self.marca(marco, linea)
        self._pila[-1].estrenada = None

    def salida(self, marco):
        """Cierra la llamada cuyo código termina y las que quedaran abiertas por encima."""
        for i in range(len(self._pila) - 1, -1, -1):
            if self._pila[i].marco is marco:
                while len(self._pila) > i:
                    self._cerrar_llamada()
                return

    def pausar(self):
        """Detiene el reloj de lo que está en curso, por ejemplo mientras dura una parada del depurador."""
        self._pausa = time.perf_counter()

    def reanudar(self):
        """Descuenta el tiempo transcurrido desde `pausar`."""
        if self._pausa is None:
            return
        segundos = time.perf_counter() - self._pausa
        self._pausa = None
        for llamada in self._pila:
            llamada.inicio += segundos
            llamada.desde += segundos

    @staticmethod
    def _cuenta(cuentas, clave):
        """Cuenta de una clave, que se crea si no existe."""
        cuenta = cuentas.get(clave)
        if cuenta is None:
            cuenta = cuentas[clave] = _Cuenta()
        return cuenta

    def _cerrar_llamada(self):
        """Cierra la última llamada y reparte su duración entre ella y quien la hizo."""
        ahora = time.perf_counter() if self._pausa is None else self._pausa
        llamada = self._pila.pop()
        linea, funcion = llamada.linea, llamada.funcion
        linea.abiertas -= 1
        if linea.abiertas <= 0:
            linea.tiempo += ahora - llamada.desde
        duracion = ahora - llamada.inicio
        funcion.propio += duracion - llamada.hijas
        funcion.abiertas -= 1
        if funcion.abiertas <= 0:
            funcion.tiempo += duracion
        if self._pila:
            self._pila[-1].hijas += duracion
        else:
            self.total += duracion

    def informe(self):
        """Tiempos en segundos por función, de más a menos, con sus líneas ejecutadas en orden."""
        lineas = {}
        for (clave, n), c in sorted(self._lineas.items(), key=lambda x: x[0][1]):
            texto = clave[0][1].split("\n")
            lineas.setdefault(clave, []).append(
                {"linea": n, "pasadas": c.pasadas, "tiempo": c.tiempo, "texto": texto[n - 1].strip() if n <= len(texto) else ""})
        funciones = []
        for clave, c in self._funciones.items():
            (ruta, texto), nombre = clave
            if nombre.startswith("<"):
                nombre = os.path.basename(ruta) if ruta else texto.strip().split("\n")[0]
            if c.pasadas:
                funciones.append({"nombre": nombre, "ruta": ruta, "llamadas": c.pasadas, "total": c.tiempo, "propio": c.propio, "lineas": lineas.get(clave, [])})
        return {"total": self.total, "funciones": sorted(funciones, key=lambda f: -f["total"])}
