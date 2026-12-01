"""Banco [2]: bus DC excitado por la conmutación del puente (precursor del ESR del condensador).

Fuente de 1100 V con la impedancia serie del proyecto (10 mΩ, `Z_series` de init_params) → bus con
el condensador C(a) y su ESR(a) → inversor conmutado de dos niveles (SPWM, m = 0.8, 5 kHz) → carga
RL trifásica de unos 260 kW. Barrido de envejecimiento a ∈ [0, 1]:

    ESR(a) = 1e-3·(1 + a) Ω         fin de vida: +100 % ESR
    C(a)   = 25e-3·(1 - 0.2·a) F    fin de vida: -20 % C

Se mide el rizado de la tensión en bornes del bus (pico a pico y RMS) en el último periodo de 50 Hz.
Criterio: el rizado pico a pico crece de forma monótona con a y la tensión media no cambia. Lo que
vale es la tendencia, no el valor absoluto (la carga es un banco, no la planta).
"""
from __future__ import annotations

import time

import numpy as np

from _comun import (ENVEJECIMIENTO, Veredicto, bloque, diagrama, guardar_proyecto, guardar_resultados, hilo,
                    monotona_creciente, simular)

V_FUENTE = 1100.0
Z_SERIE = 0.01
ESR0, C0 = 1e-3, 25e-3
M_MOD, F_RED, F_SW = 0.8, 50.0, 5000.0
R_CARGA, L_CARGA = 1.0, 1e-3
PASO = 1e-6
T_FIN = 0.04
VENTANA = 1.0 / F_RED
V0_BUS = 1097.6        # estimación del régimen: arranca cerca para acortar el transitorio


def construir(a):
    """Diagrama del banco para un envejecimiento a."""
    return diagrama(f"Bus DC con condensador envejecido (a = {a:g})", [
        bloque("fte", "fuente_dc", 40, 80, "Fuente 1100 V", V=V_FUENTE),
        bloque("zs", "resistor", 200, 60, "Z serie 10 mΩ", R=Z_SERIE),
        bloque("cbus", "capacitor", 360, 160, "Condensador de bus", C=C0 * (1 - 0.2 * a), ESR=ESR0 * (1 + a), v0=V0_BUS),
        bloque("g", "tierra", 360, 320, "Tierra"),
        bloque("inv", "inversor_conm", 540, 60, "Inversor conmutado"),
        bloque("mod", "moduladora3", 540, 260, "Moduladora", M=M_MOD, f=F_RED),
        bloque("pwm", "spwm", 700, 260, "SPWM", fc=F_SW),
        bloque("lf", "filtro_l", 720, 60, "L carga", L=L_CARGA, R=1e-4),
        bloque("rc", "resistor3", 880, 60, "R carga", R=R_CARGA),
        bloque("n", "fuente_ac3", 1040, 60, "Neutro de la carga", VLL=0.0, f=F_RED),
        bloque("vb", "voltimetro", 360, 420, "V bus"),
        bloque("o", "osciloscopio", 1040, 260, "Tensión de bus", n=1),
    ], [hilo("fte.p", "zs.p"), hilo("zs.n", "cbus.p"), hilo("cbus.n", "g.t"), hilo("fte.n", "g.t"),
        hilo("cbus.p", "inv.dc_p"), hilo("cbus.n", "inv.dc_n"), hilo("mod.m", "pwm.m"), hilo("pwm.s", "inv.s"),
        hilo("inv.ac", "lf.a"), hilo("lf.b", "rc.a"), hilo("rc.b", "n.a"),
        hilo("cbus.p", "vb.p"), hilo("cbus.n", "vb.n"), hilo("vb.v", "o.u1")],
        metodo="rk4", paso=PASO, t_fin=T_FIN)


def medir(a):
    """Simula un envejecimiento y devuelve el rizado y la media de la tensión de bus en el último periodo."""
    t0 = time.perf_counter()
    r = simular(construir(a))
    s = r["senales"][0]
    t, v = s["t"], s["trazas"][0]
    sel = t >= T_FIN - VENTANA - 1e-12
    vs, ts = v[sel], t[sel]
    media = float(np.trapezoid(vs, ts) / (ts[-1] - ts[0]))
    rms = float(np.sqrt(np.trapezoid((vs - media) ** 2, ts) / (ts[-1] - ts[0])))
    return {"a": a, "ESR": ESR0 * (1 + a), "C": C0 * (1 - 0.2 * a), "V_media": media, "rizado_pp": float(vs.max() - vs.min()),
            "rizado_rms": rms, "avisos": r["avisos"], "segundos": time.perf_counter() - t0}


def main():
    """Escribe el diagrama (a = 0), ejecuta el barrido y contrasta los criterios."""
    ruta = guardar_proyecto("banco_bus_dc", construir(0.0))
    print(f"Diagrama: {ruta}")
    filas = []
    for a in ENVEJECIMIENTO:
        f = medir(a)
        filas.append(f)
        print(f"a={a:4.2f}  ESR={1e3 * f['ESR']:.2f} mΩ  C={1e3 * f['C']:.1f} mF  V media={f['V_media']:.4f} V  "
              f"rizado pp={f['rizado_pp']:.4f} V  rms={f['rizado_rms']:.4f} V  ({f['segundos']:.0f} s)", flush=True)
    v = Veredicto("Banco del bus DC")
    v.comprobar("El rizado pico a pico crece de forma monótona con a", monotona_creciente([f["rizado_pp"] for f in filas]),
                f"{filas[0]['rizado_pp']:.4f} → {filas[-1]['rizado_pp']:.4f} V")
    v.comprobar("El rizado RMS crece de forma monótona con a", monotona_creciente([f["rizado_rms"] for f in filas]))
    for f in filas[1:]:
        v.error(f"a={f['a']:g}: tensión media igual a la del condensador nuevo", f["V_media"], filas[0]["V_media"], 1e-4, "V")
    ok = v.resumen()
    guardar_resultados("banco_bus_dc", {"parametros": {"V_fuente": V_FUENTE, "Z_serie": Z_SERIE, "ESR0": ESR0, "C0": C0,
                                                       "m": M_MOD, "f_red": F_RED, "f_sw": F_SW, "R_carga": R_CARGA,
                                                       "L_carga": L_CARGA, "paso": PASO, "t_fin": T_FIN},
                                        "filas": filas, "comprobaciones": v.filas, "ok": ok})


if __name__ == "__main__":
    main()
