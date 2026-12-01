"""Pérdidas de conmutación del bloque `igbt` suelto, contra el cálculo analítico por evento."""
from __future__ import annotations

import numpy as np

from .banco import prueba
from ..sim.diagrama import bloque, diagrama, hilo, simular

V, I, F, D = 1000.0, 500.0, 1000.0, 0.5
P = dict(Ron=0.002, Vce0=0.8, Rd=0.002, Vf=0.9, Eon=0.14, Eoff=0.175, Err=0.042, Vref=600.0, Iref=1200.0)


def _rama(k_i):
    """Rama de medio puente: q1 conmuta y el diodo de q2 (siempre apagado) hace de libre circulación.

    La carga es una bobina de 1 H con R = 1 Ω: la corriente queda en I = D·V/R con rizado de 0.25 A.
    """
    return diagrama("rama", [
        bloque("v", "fuente_dc", V=V), bloque("g", "tierra"),
        bloque("q1", "igbt", k_i=k_i, **P), bloque("q2", "igbt", k_i=k_i, **P),
        bloque("L", "inductor", L=1.0, i0=I), bloque("R", "resistor", R=D * V / I),
        bloque("d", "constante", c=D), bloque("pwm", "pwm", fc=F, modo="bajada"), bloque("cero", "constante", c=0.0),
        bloque("o", "osciloscopio", n=2),
    ], [hilo("v.p", "q1.c"), hilo("q1.e", "q2.c"), hilo("q2.e", "g.t"), hilo("v.n", "g.t"), hilo("q1.e", "L.p"),
        hilo("L.n", "R.p"), hilo("R.n", "g.t"), hilo("d.y", "pwm.d"), hilo("pwm.g", "q1.g"), hilo("cero.y", "q2.g"),
        hilo("q1.E_sw", "o.u1"), hilo("q2.E_sw", "o.u2")], metodo="rk4", paso=1e-6, t_fin=10e-3)


@prueba(2, "IGBT suelto: energías de conmutación con la tensión bloqueada",
        "Por evento: E_ref·(|i|/I_ref)^k_i·(|v_bloqueada|/V_ref); E_on y E_off en q1, E_rr en el diodo de q2")
def conmutacion(m):
    """En 8 periodos, q1 suma 8·(E_on + E_off) y el diodo de q2, 8·E_rr, cada una con su tensión bloqueada."""
    # Tensión que bloquea q1 apagado: V más la caída del diodo de q2 que conduce; la que bloquea q2
    # cuando q1 conduce: V menos la caída de q1.
    v_q1 = V + P["Vf"] + P["Rd"] * I
    v_q2 = V - (P["Vce0"] + P["Ron"] * I)
    t0, t1 = 1.25e-3, 9.25e-3          # 8 encendidos (2 … 9 ms) y 8 apagados (1.5 … 8.5 ms)
    for k_i in (1.0, 2.0):
        s = simular(_rama(k_i))["senales"][0]
        t, (e1, e2) = s["t"], s["trazas"]
        escala = (I / P["Iref"]) ** k_i
        ref1 = 8 * (P["Eon"] + P["Eoff"]) * escala * v_q1 / P["Vref"]
        ref2 = 8 * P["Err"] * escala * v_q2 / P["Vref"]
        m.error(f"k_i={k_i:g}: q1, 8 encendidos + 8 apagados", np.interp(t1, t, e1) - np.interp(t0, t, e1), ref1, 2e-3,
                "por unidad", relativo=True)
        m.error(f"k_i={k_i:g}: diodo de q2, 8 recuperaciones", np.interp(t1, t, e2) - np.interp(t0, t, e2), ref2, 2e-3,
                "por unidad", relativo=True)
        # En t = 0 la red parte con todo abierto y 500 A forzados por la bobina: fijar ese estado no es
        # una conmutación (su tensión «bloqueada» sería de cientos de kV)
        m.cota(f"k_i={k_i:g}: sin energía en el arranque (antes del primer apagado)", np.max(e1[t < 0.4e-3]) + np.max(e2[t < 0.4e-3]),
               1e-12, "J")
