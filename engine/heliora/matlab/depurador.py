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


def _comunes(a, b):
    """Empareja las líneas de una subsecuencia común más larga de dos listas; devuelve índices de `a` a índices de `b`."""
    ini, fin_a, fin_b = 0, len(a), len(b)
    while ini < min(fin_a, fin_b) and a[ini] == b[ini]:
        ini += 1
    while min(fin_a, fin_b) > ini and a[fin_a - 1] == b[fin_b - 1]:
        fin_a, fin_b = fin_a - 1, fin_b - 1
    pares = {k: k for k in range(ini)}
    pares.update((fin_a + k, fin_b + k) for k in range(len(a) - fin_a))
    # El resto se compara por vectores de bits: `difflib` crece de forma cúbica cuando abundan las líneas repetidas.
    # El bit j de `filas[i]` es cero si la línea j de `b` alarga la subsecuencia común con las i primeras de `a`.
    donde = {}
    for j, linea in enumerate(b[ini:fin_b]):
        donde[linea] = donde.get(linea, 0) | 1 << j
    lleno = (1 << (fin_b - ini)) - 1
    filas = [lleno]
    for linea in a[ini:fin_a]:
        v = filas[-1]
        u = v & donde.get(linea, 0)
        filas.append((v + u | v - u) & lleno)
    i, j = fin_a - ini, fin_b - ini
    while i and j:
        if a[ini + i - 1] == b[ini + j - 1]:
            i, j = i - 1, j - 1
            pares[ini + i] = ini + j
        elif filas[i] >> (j - 1) & 1:
            j -= 1
        else:
            i -= 1
    return pares


def _emparejar(a, b):
    """Empareja las líneas sin cambios de dos textos; devuelve índices de `a` a índices de `b`.

    Las líneas que aparecen una sola vez en los dos textos sirven de ancla: así un bloque repetido no se empareja con su copia.
    """
    unicas = set.intersection(*({linea for linea, veces in collections.Counter(x).items() if veces == 1} for x in (a, b)))
    en_a, en_b = ([i for i, linea in enumerate(x) if linea in unicas] for x in (a, b))
    pares = {en_a[i]: en_b[j] for i, j in _comunes([a[i] for i in en_a], [b[j] for j in en_b]).items()}
    i0 = j0 = 0
    for i, j in [*sorted(pares.items()), (len(a), len(b))]:
        pares.update((i0 + x, j0 + y) for x, y in _comunes(a[i0:i], b[j0:j]).items())
        i0, j0 = i + 1, j + 1
    return pares


def _traslado(fuente):
    """Líneas sin cambios del archivo: número que tienen ahora y número en el texto cargado. None si no se puede leer."""
    try:
        with open(fuente.ruta, encoding="utf-8") as f:
            ahora = f.read()
    except (OSError, UnicodeDecodeError):
        return None
    return {i + 1: j + 1 for i, j in _emparejar(ahora.split("\n"), fuente.texto.split("\n")).items()}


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
        # Líneas con punto de cada `Fuente`.
        self._puntos = {}
        # Fecha y correspondencia de líneas de cada `Fuente` cuyo archivo ha cambiado desde que se cargó.
        self._traslados = {}
        # Marcos en los que el avance se detiene; None, en cualquiera.
        self._avance = ()
        # Línea en curso de cada marco.
        self._lineas = {}
        self._peticiones = collections.deque()
        # Despierta al hilo detenido, que después mira `_peticiones`; puede haber avisos de más.
        self._avisos = queue.SimpleQueue()
        self._candado = threading.Lock()

    def fijar_puntos(self, puntos):
        """Sustituye los puntos de interrupción por una lista de pares `[ruta, líneas]`."""
        self._pedidos = {_clave(ruta): lineas for ruta, lineas in puntos}
        # La consola de la parada puede cargar archivos, en otro hilo, durante el recorrido.
        for fuente in list(self._puntos):
            self.situar(fuente)

    def situar(self, fuente):
        """Lleva cada punto de un código con marcas a la primera línea con sentencia desde la suya."""
        pedidos = self._pedidos.get(_clave(fuente.ruta), ())
        if pedidos and fuente.fecha is not None and fuente.fecha != (fecha := _fecha(fuente.ruta)):
            hecha, traslado = self._traslados.get(fuente, (None, None))
            if hecha != fecha:
                traslado = _traslado(fuente)
                if traslado is not None:
                    self._traslados[fuente] = fecha, traslado
            pedidos = [traslado[p] for p in pedidos if p in traslado] if traslado else ()
        siguientes = (min((x for x in fuente.lineas if x >= p), default=None) for p in pedidos)
        self._puntos[fuente] = frozenset(siguientes) - {None}
        return self._puntos[fuente]

    def iniciar(self, puntos):
        """Prepara una ejecución con marcas."""
        self.fijar_puntos(puntos)
        self.activo, self._avance = True, ()

    def terminar(self):
        """Cierra la ejecución con marcas y suelta los marcos retenidos."""
        self.activo, self._avance, self._puntos, self._lineas = False, (), {}, {}
        self._traslados = {}

    def marca(self, marco, linea, sigue=False):
        """Detiene la ejecución si la sentencia de `marco` en `linea` tiene un punto o es la siguiente del avance.

        Con `sigue`, no se detiene otra vez si esa línea es ya la que está en curso en el marco.

        Raises:
            KeyboardInterrupt: si durante la parada se pide detener la ejecución.
        """
        anterior, self._lineas[marco] = self._lineas.get(marco), linea
        if sigue and anterior == linea:
            return
        fuente = marco.f_globals["_m_fuente"]
        puntos = self._puntos.get(fuente)
        if puntos is None:
            # Un manejador guarda código cargado en otra ejecución.
            puntos = self.situar(fuente)
        if self._avance is not None and marco not in self._avance and linea not in puntos:
            return
        marcos = []
        m = marco
        while m is not None:
            if m.f_globals.get("_m_fuente") is not None:
                marcos.append(m)
            m = m.f_back
        pila = [{"funcion": m.f_code.co_name, "ruta": m.f_globals["_m_fuente"].ruta, "linea": m.f_lineno} for m in marcos]
        orden = self.parar(pila, marco.f_locals, marco.f_globals)
        if orden == "detener":
            raise KeyboardInterrupt
        self._avance = {"continuar": (), "paso": marcos, "entrar": None, "salir": marcos[1:]}[orden]

    def pasada(self, marco, linea):
        """Anota que se vuelve a evaluar la condición de un `while`, sin detenerse."""
        self._lineas[marco] = linea

    def salida(self, marco):
        """Olvida un marco cuyo código termina."""
        self._lineas.pop(marco, None)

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
