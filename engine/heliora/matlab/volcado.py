"""Forma neutra de un valor MATLAB: clase, tamaño y datos en orden por columnas.

Es el formato en el que el oráculo de Octave (`engine/oraculo/`) escribe sus resultados, de modo que un
valor del espacio de trabajo y su referencia se comparan campo a campo.

Modelo de datos del espacio de trabajo:
    double 1×1 -> float o complex        logical 1×1 -> bool
    matriz     -> ndarray 2-D (float64, complex128 o bool)
    char 1×N   -> str                    celda -> ndarray 2-D de dtype object
    struct 1×1 -> dict                   struct M×N -> `Estructuras`
    manejador  -> objeto con atributo `es_manejador`
"""
from __future__ import annotations

import math

import numpy as np


class Estructuras(np.ndarray):
    """Matriz de estructuras: ndarray 2-D de dtype object cuyos elementos son dict con los mismos campos."""


def volcar(valor):
    """Devuelve la forma neutra de un valor del espacio de trabajo.

    Args:
        valor: valor del modelo de datos descrito en el módulo.

    Returns:
        dict con `clase`, `tam` y los datos (`real`, `imag`, `texto`, `elementos`, `campos`).

    Raises:
        TypeError: si el valor no pertenece al modelo de datos.
    """
    if isinstance(valor, str):
        return {"clase": "char", "tam": [min(1, len(valor)), len(valor)], "texto": valor}
    if isinstance(valor, dict):
        return _estructuras([valor], [1, 1])
    if getattr(valor, "es_manejador", False):
        return {"clase": "function_handle", "tam": [1, 1]}
    if isinstance(valor, (bool, float, complex)):
        valor = np.array([[valor]])
    if not isinstance(valor, np.ndarray) or valor.ndim != 2:
        raise TypeError(f"valor fuera del modelo de datos: {type(valor).__name__}")
    tam = list(valor.shape)
    plano = valor.ravel(order="F")
    if isinstance(valor, Estructuras):
        return _estructuras(list(plano), tam)
    if valor.dtype == object:
        return {"clase": "cell", "tam": tam, "elementos": [volcar(e) for e in plano]}
    if valor.dtype == bool:
        return {"clase": "logical", "tam": tam, "real": [float(x) for x in plano]}
    if valor.dtype == np.complex128:
        return {"clase": "double", "tam": tam, "real": plano.real.tolist(), "imag": plano.imag.tolist()}
    if valor.dtype == np.float64:
        return {"clase": "double", "tam": tam, "real": plano.tolist()}
    raise TypeError(f"dtype fuera del modelo de datos: {valor.dtype}")


def _estructuras(elementos, tam):
    """Forma neutra de una lista de dict con los mismos campos."""
    campos = list(elementos[0]) if elementos else []
    return {"clase": "struct", "tam": tam, "campos": campos,
            "elementos": [{c: volcar(e[c]) for c in campos} for e in elementos]}


def _numeros_iguales(a, b, rtol, atol):
    """Compara dos listas de números; NaN es igual a NaN y los infinitos deben coincidir en signo."""
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        x, y = float(x), float(y)
        if math.isnan(x) or math.isnan(y):
            if not (math.isnan(x) and math.isnan(y)):
                return False
        elif x != y and not math.isclose(x, y, rel_tol=rtol, abs_tol=atol):
            return False
    return True


def diferencia(real, esperado, rtol=1e-10, atol=1e-12, ruta=""):
    """Describe la primera diferencia entre dos formas neutras, o devuelve None si coinciden.

    Args:
        real: forma neutra del valor obtenido.
        esperado: forma neutra de la referencia.
        rtol: tolerancia relativa de los números.
        atol: tolerancia absoluta de los números.
        ruta: prefijo con el que se nombra el valor en el mensaje.

    Returns:
        Texto con la diferencia, o None.
    """
    if real["clase"] != esperado["clase"]:
        return f"{ruta}: clase {real['clase']}, se esperaba {esperado['clase']}"
    vacio = 0 in real["tam"] and 0 in esperado["tam"]
    if real["tam"] != esperado["tam"] and not (vacio and real["clase"] == "char"):
        return f"{ruta}: tamaño {real['tam']}, se esperaba {esperado['tam']}"
    clase = real["clase"]
    if clase == "char":
        return None if real["texto"] == esperado["texto"] else f"{ruta}: {real['texto']!r}, se esperaba {esperado['texto']!r}"
    if clase in ("double", "logical"):
        ceros = [0.0] * len(real["real"])
        if not _numeros_iguales(real["real"], esperado["real"], rtol, atol) or not _numeros_iguales(
            real.get("imag", ceros), esperado.get("imag", ceros), rtol, atol
        ):
            return f"{ruta}: {real['real']}, se esperaba {esperado['real']}"
        return None
    if clase == "cell":
        for k, (a, b) in enumerate(zip(real["elementos"], esperado["elementos"]), 1):
            if d := diferencia(a, b, rtol, atol, f"{ruta}{{{k}}}"):
                return d
        return None
    if clase == "struct":
        if real["campos"] != esperado["campos"]:
            return f"{ruta}: campos {real['campos']}, se esperaba {esperado['campos']}"
        for k, (a, b) in enumerate(zip(real["elementos"], esperado["elementos"]), 1):
            for campo in real["campos"]:
                if d := diferencia(a[campo], b[campo], rtol, atol, f"{ruta}({k}).{campo}"):
                    return d
    return None
