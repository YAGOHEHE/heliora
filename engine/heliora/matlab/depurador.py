"""Depurador del lenguaje MATLAB: puntos de interrupción, avance por sentencias y atención de peticiones en la parada.

Con puntos puestos, el traductor inserta una llamada a `_m_marca(línea)` al inicio de cada sentencia. La ejecución se
detiene dentro de esa llamada, en el hilo de cálculo, que atiende peticiones hasta que recibe una orden.
"""
from __future__ import annotations

import collections
import os
import queue
import threading

ORDENES = ("continuar", "paso", "entrar", "salir", "detener")


def _clave(ruta):
    """Forma única de una ruta para comparar archivos; None es el script sin guardar."""
    return ruta and os.path.normcase(os.path.abspath(ruta))


def _fecha(ruta):
    """Fecha de modificación de un archivo en nanosegundos; -1 si ya no existe."""
    try:
        return os.stat(ruta).st_mtime_ns
    except OSError:
        return -1


class Depurador:
    """Decide en qué sentencias se detiene la ejecución y espera las órdenes de la persona.

    Attributes:
        activo: indica si la ejecución en curso lleva marcas.
        detenido: indica si hay una parada en curso.
    """

    def __init__(self, parar):
        """Crea el depurador.

        Args:
            parar: función que recibe la pila de llamadas, el espacio y los globales del marco detenido, y devuelve
                una de `ORDENES`.
        """
        self.parar = parar
        self.activo = self.detenido = False
        self._pedidos = {}
        # Nombre con que se compiló cada archivo -> (ruta, líneas donde empieza una sentencia).
        self._archivos = {}
        self._puntos = {}
        # Marcos en los que el avance se detiene; None, en cualquiera.
        self._avance = ()
        # Marco y línea de la última marca atendida.
        self._ultima = None
        self._peticiones = collections.deque()
        # Despierta al hilo detenido, que después mira `_peticiones`; puede haber avisos de más.
        self._avisos = queue.SimpleQueue()
        self._candado = threading.Lock()

    def fijar_puntos(self, puntos):
        """Sustituye los puntos de interrupción por una lista de pares `[ruta, líneas]`.

        Un archivo guardado de nuevo desde que se cargó conserva los que tenía hasta que se vuelva a cargar: los
        nuevos están numerados como en un texto que no es el que se ejecuta.
        """
        self._pedidos = {_clave(ruta): lineas for ruta, lineas in puntos}
        for nombre, (ruta, _, fecha) in self._archivos.items():
            if fecha is None or fecha == _fecha(ruta):
                self._situar(nombre)

    def registrar(self, nombre, ruta, lineas, fecha=None):
        """Anota las líneas con sentencia de un archivo recién cargado, compilado con `nombre`.

        `fecha` es la de modificación del archivo leído; None si el texto no viene del disco.
        """
        self._archivos[nombre] = (ruta, lineas, fecha)
        self._situar(nombre)

    def _situar(self, nombre):
        """Lleva cada punto de un archivo a la primera línea con sentencia desde la suya."""
        ruta, lineas, _ = self._archivos[nombre]
        siguientes = (min((x for x in lineas if x >= p), default=None) for p in self._pedidos.get(_clave(ruta), ()))
        self._puntos[nombre] = frozenset(siguientes) - {None}

    def iniciar(self, puntos):
        """Prepara una ejecución con marcas."""
        self.fijar_puntos(puntos)
        self.activo, self._avance = True, ()

    def terminar(self):
        """Cierra la ejecución con marcas y suelta los marcos retenidos."""
        self.activo, self._avance, self._ultima = False, (), None

    def marca(self, marco, linea, sigue=False):
        """Detiene la ejecución si la sentencia de `marco` en `linea` tiene un punto o es la siguiente del avance.

        Con `sigue`, no se detiene otra vez si la marca anterior es de esa misma línea.

        Raises:
            KeyboardInterrupt: si durante la parada se pide detener la ejecución.
        """
        repetida = sigue and self._ultima == (marco, linea)
        self._ultima = marco, linea
        if repetida:
            return
        if self._avance is not None and marco not in self._avance and linea not in self._puntos[marco.f_code.co_filename]:
            return
        marcos = []
        m = marco
        while m is not None:
            if m.f_code.co_filename in self._archivos:
                marcos.append(m)
            m = m.f_back
        pila = [{"funcion": m.f_code.co_name, "ruta": self._archivos[m.f_code.co_filename][0], "linea": m.f_lineno} for m in marcos]
        orden = self.parar(pila, marco.f_locals, marco.f_globals)
        if orden == "detener":
            raise KeyboardInterrupt
        self._avance = {"continuar": (), "paso": marcos, "entrar": None, "salir": marcos[1:]}[orden]

    def encargar(self, peticion):
        """Entrega una petición al hilo detenido. Devuelve False si no hay ninguna parada."""
        with self._candado:
            if self.detenido:
                self._peticiones.append(peticion)
                self._avisos.put(None)
            return self.detenido

    def esperar(self, avisar, atender):
        """Avisa de la parada y atiende peticiones hasta que llega una orden, que devuelve.

        Args:
            avisar: función sin argumentos que comunica la parada.
            atender: función que ejecuta y contesta una petición; las órdenes son textos y no pasan por ella.
        """
        orden = None
        try:
            with self._candado:
                self.detenido = True
            avisar()
            while orden is None:
                # La petición sigue en la cola mientras se espera: una interrupción al despertar no la pierde.
                while not self._peticiones:
                    self._avisos.get()
                peticion = self._peticiones.popleft()
                if isinstance(peticion, str):
                    orden = peticion
                else:
                    atender(peticion)
        finally:
            # Lo que llegó detrás de la orden también espera respuesta, y se atiende todavía dentro de la parada.
            while self._quedan():
                peticion = self._peticiones.popleft()
                if peticion == "detener":
                    orden = peticion
                elif not isinstance(peticion, str):
                    atender(peticion)
        return orden

    def _quedan(self):
        """Indica si quedan peticiones; si no, cierra la parada sin dejar hueco para que entre otra."""
        with self._candado:
            self.detenido = bool(self._peticiones)
            return self.detenido
