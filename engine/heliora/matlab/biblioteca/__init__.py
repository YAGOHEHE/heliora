"""Funciones incorporadas de MATLAB, una familia por módulo, reunidas en `REGISTRO`."""
from heliora.matlab.biblioteca import (  # noqa: F401 - la importación registra las funciones de cada familia
    cadenas,
    celdas,
    clases,
    construccion,
    estadistica,
    graficas,
    lineal,
    matrices,
    numerica,
    numeros,
    polinomios,
    simulacion,
    sistema,
    texto,
)
from heliora.matlab.biblioteca.base import REGISTRO

__all__ = ["REGISTRO"]
