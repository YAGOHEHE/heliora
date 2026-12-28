"""Ejecuta el corpus de la fase 0 contra el traductor y evalúa los criterios de viabilidad.

Uso:
    .venv/Scripts/python notebooks/matlab_fase0/ejecutar_corpus.py [--rendimiento]

Criterios:
    G1  Los grupos indexado, asignacion y copia pasan al 100 % y el corpus completo al 90 %.
    G2  Las variables del espacio de trabajo son tipos nativos: escalares de Python o NumPy,
        cadenas, manejadores y matrices ndarray de dos dimensiones.
    G3  El grupo errores pasa al 100 %: cada error lleva su identificador y su línea MATLAB.
    G4  Coste por iteración de los bucles escalares (informativo, con --rendimiento).
"""

import sys
import time
from collections import defaultdict

import numpy as np

import traductor
from corpus import CASOS

GRUPOS_CRITICOS = ("indexado", "asignacion", "copia")
MINIMO_GLOBAL = 0.90
LIMITE_US_POR_ITERACION = 10.0

BUCLES = {
    "acumulador escalar": ("s = 0;\nfor k = 1:{n}\n  s = s + k * 2;\nend", 100_000),
    "asignacion con reserva previa": ("x = zeros(1, {n});\nfor k = 1:{n}\n  x(k) = k^2;\nend", 100_000),
    "crecimiento con end+1": ("x = [];\nfor k = 1:{n}\n  x(end+1) = k;\nend", 20_000),
    "vectorizado": ("t = linspace(0, 1, {n});\ny = sum(sin(2*pi*50*t) .* exp(-t));", 1_000_000),
}


def _es_escalar(valor):
    """Indica si el valor es un escalar numérico o lógico."""
    return isinstance(valor, (bool, float, complex, np.bool_, np.floating, np.complexfloating))


def _tipo_nativo(valor):
    """Indica si el valor es uno de los tipos admitidos en el espacio de trabajo."""
    if _es_escalar(valor) or isinstance(valor, (str, traductor.Manejador)):
        return True
    return isinstance(valor, np.ndarray) and type(valor) is np.ndarray and valor.ndim == 2


def comparar(esperado, real):
    """Compara un valor del espacio de trabajo con el esperado.

    Args:
        esperado: valor del corpus.
        real: valor obtenido tras ejecutar el fragmento.

    Returns:
        Cadena vacía si coinciden; en otro caso, la descripción de la diferencia.
    """
    if isinstance(esperado, np.ndarray):
        if not isinstance(real, np.ndarray):
            return f"se esperaba una matriz {esperado.shape} y hay {type(real).__name__} {real!r}"
        if real.shape != esperado.shape:
            return f"forma {real.shape}, se esperaba {esperado.shape}"
        if (esperado.dtype == bool) != (real.dtype == bool):
            return f"tipo {real.dtype}, se esperaba {esperado.dtype}"
        return "" if np.allclose(real, esperado) else f"valores {real.tolist()}, se esperaba {esperado.tolist()}"
    if isinstance(esperado, str):
        return "" if isinstance(real, str) and real == esperado else f"{real!r}, se esperaba {esperado!r}"
    if not _es_escalar(real):
        return f"se esperaba el escalar {esperado!r} y hay {type(real).__name__} {real!r}"
    if isinstance(esperado, bool) != isinstance(real, (bool, np.bool_)):
        return f"tipo {type(real).__name__}, se esperaba {type(esperado).__name__}"
    return "" if np.isclose(real, esperado) else f"{real!r}, se esperaba {esperado!r}"


def evaluar(caso):
    """Ejecuta un caso y devuelve la lista de discrepancias encontradas."""
    ns = traductor.espacio_nuevo()
    fallos = []
    salida = ""
    error = None
    try:
        salida = traductor.ejecutar(caso.codigo, ns)
    except traductor.ErrorMatlab as e:
        error = e
    except Exception as e:  # noqa: BLE001 - una excepción sin convertir cuenta como fallo del caso
        return [f"excepción no controlada {type(e).__name__}: {e}"]

    if caso.error is not None:
        if error is None:
            return [f"se esperaba el error {caso.error} y no hubo error"]
        if (error.identificador, error.linea) != caso.error:
            fallos.append(f"error ({error.identificador!r}, {error.linea}): {error}; se esperaba {caso.error}")
        if caso.mensaje and caso.mensaje not in str(error):
            fallos.append(f"el mensaje {str(error)!r} no contiene {caso.mensaje!r}")
        return fallos
    if error is not None:
        return [f"error inesperado ({error.identificador!r}, línea {error.linea}): {error}"]

    variables = traductor.variables(ns)
    for nombre, esperado in caso.espera.items():
        if nombre not in variables:
            fallos.append(f"{nombre}: no existe")
            continue
        diferencia = comparar(esperado, variables[nombre])
        if diferencia:
            fallos.append(f"{nombre}: {diferencia}")
    fallos += [f"{nombre}: debería no existir" for nombre in caso.ausentes if nombre in variables]
    fallos += [f"{nombre}: tipo no nativo {type(v).__name__}" for nombre, v in variables.items() if not _tipo_nativo(v)]
    if caso.salida is not None and " ".join(salida.split()) != caso.salida:
        fallos.append(f"salida {' '.join(salida.split())!r}, se esperaba {caso.salida!r}")
    return fallos


def medir_bucles():
    """Mide el coste de los bucles de referencia y devuelve si los escalares cumplen el límite."""
    print("\nG4 · rendimiento (una ejecución tras un calentamiento; orientativo)")
    cumple = True
    for nombre, (plantilla, n) in BUCLES.items():
        traductor.ejecutar(plantilla.format(n=100), traductor.espacio_nuevo())
        inicio = time.perf_counter()
        traductor.ejecutar(plantilla.format(n=n), traductor.espacio_nuevo())
        total = time.perf_counter() - inicio
        us = total / n * 1e6
        print(f"  {nombre:32s} n={n:>9,d}  {total:7.3f} s  {us:8.3f} µs/elemento")
        if nombre in ("acumulador escalar", "asignacion con reserva previa") and us > LIMITE_US_POR_ITERACION:
            cumple = False
    return cumple


def main():
    """Ejecuta el corpus, imprime el informe y devuelve el código de salida."""
    por_grupo = defaultdict(lambda: [0, 0])
    tipos_ok = True
    for caso in CASOS:
        fallos = evaluar(caso)
        por_grupo[caso.grupo][1] += 1
        if not fallos:
            por_grupo[caso.grupo][0] += 1
            continue
        tipos_ok = tipos_ok and not any("tipo no nativo" in f for f in fallos)
        print(f"FALLA [{caso.grupo}] {caso.nombre}")
        for f in fallos:
            print(f"    {f}")

    print("\nGrupo            pasan/total")
    for grupo, (bien, total) in por_grupo.items():
        print(f"  {grupo:14s} {bien:3d}/{total}")
    bien = sum(b for b, _ in por_grupo.values())
    total = sum(t for _, t in por_grupo.values())
    print(f"  {'TOTAL':14s} {bien:3d}/{total}  ({bien / total:.0%})")

    g1 = all(por_grupo[g][0] == por_grupo[g][1] for g in GRUPOS_CRITICOS) and bien / total >= MINIMO_GLOBAL
    g3 = por_grupo["errores"][0] == por_grupo["errores"][1]
    print(f"\nG1 semántica de índices, asignación y copia: {'CUMPLE' if g1 else 'NO CUMPLE'}")
    print(f"G2 tipos nativos en el espacio de trabajo:   {'CUMPLE' if tipos_ok else 'NO CUMPLE'}")
    print(f"G3 identificador y línea de los errores:     {'CUMPLE' if g3 else 'NO CUMPLE'}")
    if "--rendimiento" in sys.argv:
        g4 = medir_bucles()
        print(f"G4 bucles escalares por debajo de {LIMITE_US_POR_ITERACION:.0f} µs/iteración: {'CUMPLE' if g4 else 'NO CUMPLE'}")
    return 0 if g1 and tipos_ok and g3 else 1


if __name__ == "__main__":
    sys.exit(main())
