"""Estado de una ejecución: salida de texto, propiedad de memoria, pilas de `end` y de espacios."""
from __future__ import annotations

import weakref

import numpy as np

from heliora.matlab.valores import Estructura


class Contexto:
    """Estado mutable compartido por los módulos del intérprete durante una ejecución de primer nivel."""

    def __init__(self):
        """Crea un contexto vacío."""
        self.interprete = None
        self.formato = "short"
        self.activa = False
        self.reiniciar()

    def guardar(self):
        """Instantánea del estado de la ejecución en curso, sin el formato numérico, que es de la sesión."""
        return {k: v for k, v in vars(self).items() if k != "formato"}

    def restaurar(self, estado):
        """Devuelve el contexto al estado de una instantánea de `guardar`."""
        vars(self).update(estado)

    def reiniciar(self):
        """Vacía el estado de una ejecución; el formato numérico se conserva."""
        self.salida = []
        # id -> objeto de los arrays, celdas y estructuras que referencia un único lugar y se pueden
        # modificar en sitio; débil para que un id reutilizado no confunda a un objeto nuevo.
        self.propios = weakref.WeakValueDictionary()
        self.pila_espacios = []
        self.pila_fin = []
        self.pila_tmp = []
        self.pila_conmutar = []
        self.pila_corte = []
        self.marcos = []
        self.es_usuario = None


ctx = Contexto()


def es_propio(x):
    """Indica si `x` se puede modificar en sitio."""
    return ctx.propios.get(id(x)) is x


def hacer_propio(x):
    """Registra `x` como referenciado por un único lugar y lo devuelve."""
    ctx.propios[id(x)] = x
    return x


def ceder(x):
    """Marca `x` como compartido: su próxima modificación hará una copia. Devuelve `x`."""
    if type(x) is not float:
        ctx.propios.pop(id(x), None)
    return x


def ceder_hijos(x):
    """Cede los elementos de una celda, matriz de estructuras o estructura cuyo contenedor se duplica."""
    if isinstance(x, dict):
        for v in x.values():
            ceder(v)
    elif isinstance(x, np.ndarray) and x.dtype == object:
        for v in x.flat:
            ceder(v)


def copiar(x):
    """Copia superficial de un array o estructura; los elementos de un contenedor quedan cedidos."""
    if isinstance(x, dict):
        copia = Estructura(x)
    elif isinstance(x, np.ndarray):
        copia = x.copy()
    else:
        return x
    ceder_hijos(x)
    return copia
