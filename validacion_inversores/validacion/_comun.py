"""Común de los bancos de mantenimiento preventivo de inversores FV.

Reúne la ruta del motor, la construcción de diagramas, su escritura en JSON canónico (el mismo
formato que la aplicación), la simulación headless y el veredicto [OK]/[REVISAR] de cada contraste.
Los resultados de cada banco se guardan en `salida/<banco>.json` para que los demás los lean.
"""
from __future__ import annotations

import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.environ.get("HELIORA_ENGINE", os.path.join(os.path.dirname(RAIZ), "engine"))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
sys.stdout.reconfigure(encoding="utf-8")

from heliora.sim.diagrama import bloque, cargar_librerias, diagrama, hilo, simular  # noqa: E402
from heliora.validacion.ejemplos import json_canonico  # noqa: E402

cargar_librerias()
SALIDA = os.path.join(RAIZ, "salida")

# Barrido de envejecimiento común a los bancos: a = 0 (nuevo) … 1 (fin de vida)
ENVEJECIMIENTO = (0.0, 0.25, 0.5, 0.75, 1.0)

__all__ = ["bloque", "diagrama", "hilo", "simular", "guardar_proyecto", "guardar_resultados", "leer_resultados",
           "Veredicto", "monotona_creciente", "ENVEJECIMIENTO", "SALIDA"]


def guardar_proyecto(nombre, d):
    """Escribe `<nombre>/diagramas/principal.json` (JSON canónico) y su `proyecto.json`.

    Args:
        nombre: carpeta del proyecto dentro de `validacion_inversores/`.
        d: diagrama.

    Returns:
        Ruta del diagrama escrito.
    """
    carpeta = os.path.join(RAIZ, nombre)
    ruta = os.path.join(carpeta, "diagramas", "principal.json")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf8", newline="\n") as f:
        f.write(json_canonico(d))
    doc = {"formato": "heliora-proyecto/1", "diagrama": "diagramas/principal.json", "mantenimiento": "mantenimiento.json",
           "datos": "datos", "scripts": "scripts"}
    with open(os.path.join(carpeta, "proyecto.json"), "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return ruta


def guardar_resultados(banco, datos):
    """Guarda los resultados numéricos de un banco en `salida/<banco>.json`."""
    os.makedirs(SALIDA, exist_ok=True)
    with open(os.path.join(SALIDA, banco + ".json"), "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(datos, ensure_ascii=False, indent=2) + "\n")


def leer_resultados(banco):
    """Lee los resultados de un banco ya ejecutado; None si no existen."""
    ruta = os.path.join(SALIDA, banco + ".json")
    if not os.path.exists(ruta):
        return None
    with open(ruta, encoding="utf8") as f:
        return json.load(f)


class Veredicto:
    """Acumula comprobaciones y las imprime como [OK] o [REVISAR]."""

    def __init__(self, titulo):
        self.titulo = titulo
        self.filas = []

    def comprobar(self, nombre, ok, detalle=""):
        """Anota una comprobación booleana y la imprime."""
        self.filas.append({"nombre": nombre, "ok": bool(ok), "detalle": detalle})
        print(f"  [{'OK' if ok else 'REVISAR'}] {nombre}" + (f" — {detalle}" if detalle else ""), flush=True)
        return bool(ok)

    def error(self, nombre, valor, esperado, tol_rel, unidad=""):
        """Anota un contraste numérico con error relativo y lo imprime."""
        err = abs(valor - esperado) / abs(esperado) if esperado else abs(valor)
        return self.comprobar(nombre, err <= tol_rel,
                              f"Heliora {valor:.6g} {unidad} | esperado {esperado:.6g} {unidad} | "
                              f"error {100 * err:.4f} % (tol {100 * tol_rel:g} %)")

    def resumen(self):
        """Imprime el veredicto global y lo devuelve (True si todo está bien)."""
        ok = all(f["ok"] for f in self.filas)
        print(f"{'[OK]' if ok else '[REVISAR]'} {self.titulo}: {sum(f['ok'] for f in self.filas)}/{len(self.filas)}")
        return ok


def monotona_creciente(valores):
    """True si cada valor es estrictamente mayor que el anterior."""
    return all(b > a for a, b in zip(valores, valores[1:]))
