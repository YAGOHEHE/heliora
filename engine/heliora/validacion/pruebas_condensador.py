"""Resistencia serie equivalente (ESR) del condensador."""
from __future__ import annotations

import numpy as np

from .banco import prueba
from ..sim.diagrama import bloque, diagrama, hilo, simular


def _carga_a_corriente(metodo, ESR, C=1e-3, I=2.0, t_fin=0.01):
    """Condensador cargado con una fuente de corriente I; se miden la tensión en bornes y la de C."""
    return diagrama("esr", [
        bloque("fi", "fuente_idc", I=I), bloque("c", "capacitor", C=C, v0=1.0, ESR=ESR), bloque("g", "tierra"),
        bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1),
    ], [hilo("fi.n", "c.p"), hilo("fi.p", "g.t"), hilo("c.n", "g.t"), hilo("c.p", "vm.p"), hilo("c.n", "vm.n"),
        hilo("vm.v", "o.u1")], metodo=metodo, t_fin=t_fin, rtol=1e-9, atol=1e-12)


@prueba(2, "Condensador: resistencia serie equivalente (ESR)",
        "Carga a corriente constante: v = v0 + I·t/C + I·ESR; con ESR = 0, la capacidad ideal")
def esr(m):
    """La tensión en bornes suma I·ESR a la de la capacidad; el estado sigue siendo v_C, también en DAE."""
    I, C, ESR = 2.0, 1e-3, 0.05
    for metodo in ("dopri", "dae"):
        s = simular(_carga_a_corriente(metodo, ESR))["senales"][0]
        t, v = s["t"], s["trazas"][0]
        sel = t > 1e-4
        m.cota(f"{metodo}: v(t) = 1 + I·t/C + I·ESR", np.max(np.abs(v[sel] - (1.0 + I * t[sel] / C + I * ESR))), 1e-6, "V")
    s = simular(_carga_a_corriente("dopri", 0.0))["senales"][0]
    m.cota("ESR = 0: v(t) = 1 + I·t/C", np.max(np.abs(s["trazas"][0] - (1.0 + I * s["t"] / C))), 1e-6, "V")
    # Descarga sobre una resistencia R: τ = (R + ESR)·C; en t = 0+ la tensión salta a v0·R/(R + ESR)
    R = 1.0
    d = diagrama("rc", [bloque("c", "capacitor", C=C, v0=10.0, ESR=ESR), bloque("r", "resistor", R=R),
                        bloque("g", "tierra"), bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1)],
                 [hilo("c.p", "r.p"), hilo("r.n", "g.t"), hilo("c.n", "g.t"), hilo("c.p", "vm.p"), hilo("c.n", "vm.n"),
                  hilo("vm.v", "o.u1")], metodo="dopri", t_fin=5e-3, rtol=1e-9, atol=1e-12)
    s = simular(d)["senales"][0]
    ref = 10.0 * R / (R + ESR) * np.exp(-s["t"] / ((R + ESR) * C))
    m.cota("Descarga RC con ESR: τ = (R + ESR)·C y divisor R/(R + ESR)", np.max(np.abs(s["trazas"][0] - ref)), 1e-6, "V")
    try:
        simular(_carga_a_corriente("dopri", -1.0))
        m.verdad("ESR negativo: rechazado", False)
    except ValueError as e:
        m.verdad("ESR negativo: rechazado", "ESR" in str(e))
