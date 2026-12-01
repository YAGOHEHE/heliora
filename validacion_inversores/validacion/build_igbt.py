"""Banco [3]: módulo IGBT conmutado y envejecido (precursores Vce(sat) y Tj).

Troceador reductor alimentado desde el bus calibrado (1089 V): IGBT nativo con su red Foster
unión-cápsula conectada por el puerto «th» a una cápsula fijada a T_case = 45 °C, diodo de libre
circulación y carga inductiva de unos 1000 A. Barrido de envejecimiento a ∈ [0, 1]:

    Vce0(a) = 0.8·(1 + 0.5·a) V                 levantamiento de bonding (parámetro «Vf» del IGBT
                                                 de Simulink = umbral V_ce0 del IGBT de Heliora)
    Rth(a)  = [0.006, 0.008, 0.007, 0.004]·(1 + 0.5·a) K/W   fatiga de la soldadura
    τ(a)    = τ0·(1 + 0.5·a)                      la capacidad térmica de cada par no cambia

Criterio: Vce(sat), pérdidas y Tj crecen de forma monótona con a y Tj cruza la alarma de 125 °C.
Se contrasta además el Tj medio simulado con Tj = T_case + P·ΣRth (régimen periódico de la red Foster).
"""
from __future__ import annotations

import time

import numpy as np

from _comun import (ENVEJECIMIENTO, Veredicto, bloque, diagrama, guardar_proyecto, guardar_resultados, hilo,
                    monotona_creciente, simular)

VBUS = 1089.0
T_CASE = 45.0
T_ALARMA = 125.0
VCE0 = 0.8
RTH0 = [0.006, 0.008, 0.007, 0.004]
# Constantes de tiempo Foster del banco (supuesto: la tarea no las da). Solo fijan el transitorio:
# el régimen depende de ΣRth. Cortas para que el banco conmutado llegue al régimen en 0.5 s.
TAU0 = [1e-3, 5e-3, 15e-3, 40e-3]
F_SW = 2000.0
CICLO = 0.5
R_CARGA = 0.544        # Ω: ~1000 A con D·Vbus ≈ 545 V
L_CARGA = 5e-3         # H: rizado de corriente ≈ 27 A pico a pico
PASO = 5e-6            # 100 muestras por periodo de conmutación
T_FIN = 0.5
VENTANA = 0.05         # 100 periodos para las medias


def construir(a):
    """Diagrama del banco para un envejecimiento a."""
    k = 1.0 + 0.5 * a
    i0 = CICLO * VBUS / R_CARGA
    return diagrama(f"Banco IGBT envejecido (a = {a:g})", [
        bloque("bus", "fuente_dc", 40, 80, "Bus DC 1089 V", V=VBUS),
        bloque("q", "igbt", 220, 60, "IGBT", Vce0=VCE0 * k, Rth_q=[r * k for r in RTH0], tau_q=[t * k for t in TAU0]),
        bloque("dl", "diodo", 380, 200, "Diodo libre", Ron=1e-3, Vf=0.9),
        bloque("L", "inductor", 420, 60, "L carga", L=L_CARGA, i0=i0),
        bloque("R", "resistor", 600, 60, "R carga", R=R_CARGA),
        bloque("g", "tierra", 380, 320, "Tierra"),
        bloque("d", "constante", 40, 220, "Ciclo de trabajo", c=CICLO),
        bloque("pwm", "pwm", 200, 220, "PWM", fc=F_SW, modo="bajada"),
        bloque("caps", "ambiente", 220, 420, "Cápsula a 45 °C", T_amb=T_CASE),
        bloque("vce", "voltimetro", 380, 420, "V_ce"),
        bloque("o", "osciloscopio", 800, 80, "IGBT: i, V_ce, Tj, E_cond, E_sw", n=5),
    ], [hilo("bus.p", "q.c"), hilo("q.e", "L.p"), hilo("L.n", "R.p"), hilo("R.n", "g.t"), hilo("bus.n", "g.t"),
        hilo("dl.p", "g.t"), hilo("dl.n", "q.e"), hilo("d.y", "pwm.d"), hilo("pwm.g", "q.g"), hilo("q.th", "caps.p"),
        hilo("q.c", "vce.p"), hilo("q.e", "vce.n"),
        hilo("q.i", "o.u1"), hilo("vce.v", "o.u2"), hilo("q.Tj", "o.u3"), hilo("q.E_cond", "o.u4"), hilo("q.E_sw", "o.u5")],
        metodo="rk4", paso=PASO, t_fin=T_FIN)


def medir(a):
    """Simula un envejecimiento y devuelve sus precursores en la ventana final."""
    t0 = time.perf_counter()
    r = simular(construir(a))
    s = r["senales"][0]
    t, (i, vce, tj, ec, es) = s["t"], s["trazas"]
    sel = t >= T_FIN - VENTANA - 1e-12
    e = ec + es
    p = (e[-1] - np.interp(T_FIN - VENTANA, t, e)) / VENTANA
    conduce = sel & (i > 0.5 * np.max(i[sel]))
    k = 1.0 + 0.5 * a
    tj_med = float(np.trapezoid(tj[sel], t[sel]) / (t[sel][-1] - t[sel][0]))
    # Tj tiene un rizado de ~K dentro de cada periodo (cada evento deposita su energía): el régimen
    # se juzga con la media de la ventana final frente a la de la ventana anterior
    previa = (t >= T_FIN - 2 * VENTANA - 1e-12) & (t <= T_FIN - VENTANA + 1e-12)
    deriva = tj_med - float(np.trapezoid(tj[previa], t[previa]) / (t[previa][-1] - t[previa][0]))
    return {"a": a, "Vce0": VCE0 * k, "Rth_suma": sum(RTH0) * k, "P_igbt": float(p),
            "P_cond": float((ec[-1] - np.interp(T_FIN - VENTANA, t, ec)) / VENTANA),
            "Vce_sat": float(np.mean(vce[conduce])), "I_on": float(np.mean(i[conduce])),
            "Tj_medio": tj_med, "Tj_max": float(np.max(tj[sel])), "Tj_formula": T_CASE + float(p) * sum(RTH0) * k,
            "deriva_Tj_media_50ms": deriva, "avisos": r["avisos"], "segundos": time.perf_counter() - t0}


def main():
    """Escribe el diagrama (a = 0), ejecuta el barrido y contrasta los criterios."""
    ruta = guardar_proyecto("banco_igbt", construir(0.0))
    print(f"Diagrama: {ruta}")
    filas = []
    for a in ENVEJECIMIENTO:
        f = medir(a)
        filas.append(f)
        print(f"a={a:4.2f}  Vce0={f['Vce0']:.3f} V  ΣRth={f['Rth_suma']:.4f} K/W  Vce(sat)={f['Vce_sat']:.4f} V  "
              f"P={f['P_igbt']:8.1f} W  Tj={f['Tj_medio']:7.2f} °C (fórmula {f['Tj_formula']:7.2f})  "
              f"deriva {f['deriva_Tj_media_50ms']:+.3f} K  ({f['segundos']:.0f} s)", flush=True)
    v = Veredicto("Banco IGBT envejecido")
    v.comprobar("Vce(sat) crece de forma monótona con a", monotona_creciente([f["Vce_sat"] for f in filas]))
    v.comprobar("Las pérdidas crecen de forma monótona con a", monotona_creciente([f["P_igbt"] for f in filas]))
    v.comprobar("Tj crece de forma monótona con a", monotona_creciente([f["Tj_medio"] for f in filas]))
    v.comprobar(f"Tj cruza la alarma de {T_ALARMA:g} °C dentro del barrido",
                filas[0]["Tj_medio"] < T_ALARMA < filas[-1]["Tj_medio"],
                f"Tj(a=0) = {filas[0]['Tj_medio']:.1f} °C, Tj(a=1) = {filas[-1]['Tj_medio']:.1f} °C")
    for f in filas:
        v.error(f"a={f['a']:g}: Tj medio frente a T_case + P·ΣRth", f["Tj_medio"], f["Tj_formula"], 0.01, "°C")
        v.comprobar(f"a={f['a']:g}: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms)",
                    abs(f["deriva_Tj_media_50ms"]) < 0.1, f"{f['deriva_Tj_media_50ms']:+.4f} K")
    ok = v.resumen()
    guardar_resultados("banco_igbt", {"parametros": {"VBUS": VBUS, "T_case": T_CASE, "Vce0": VCE0, "Rth0": RTH0,
                                                     "tau0": TAU0, "f_sw": F_SW, "D": CICLO, "R_carga": R_CARGA,
                                                     "L_carga": L_CARGA, "paso": PASO, "t_fin": T_FIN},
                                      "filas": filas, "comprobaciones": v.filas, "ok": ok})


if __name__ == "__main__":
    main()
