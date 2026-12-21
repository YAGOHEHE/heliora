"""Banco [4]: estimador de Tj / ΔTj observable con telemetría de 5 minutos, y cal_model_termico.

A 5 minutos el rizado y el Vce conmutado no son observables; sí lo es la pérdida media. El
estimador es la red Foster unión-cápsula del IGBT (la misma Rth(a) y τ(a) del banco [3], como
`red_termica_rc` en forma Foster) alimentada por la pérdida media retenida 5 minutos (ZOH de 300 s),
con la cápsula fijada, y su Tj muestreada cada 300 s. Como todas las τ son mucho menores que 5 min,
cada muestra es la cota de régimen Tj = T_case + P·ΣRth.

Partes:
  A. Estimador con T_case = 45 °C y la pérdida media de cada envejecimiento del banco [3]
     (`salida/banco_igbt.json`). Criterio: Tj a 5 min = T_case + P·ΣRth(a) con error <= 1 %.
     Se contrasta también con el Tj medio del banco conmutado.
  B. Perfil de pérdidas que cambia cada 5 min: cada muestra sigue a la pérdida de la ventana anterior.
  C. cal_model_termico: el cal_model calibrado (reproducción de OPDENERGY, predictivo/heliora) con la
     rama del estimador. La cápsula sigue a PE_Temp y el IGBT recibe P_igbt = F_PE·P_loss/N_IGBT.
     Criterio: las salidas de cal_model no cambian frente a Simulink (<= 1 %) y Tj a 5 min =
     PE_Temp + P_igbt·ΣRth (<= 1 %).
"""
from __future__ import annotations

import math

import numpy as np

from _comun import (ENVEJECIMIENTO, Veredicto, bloque, diagrama, guardar_proyecto, guardar_resultados, hilo,
                    leer_resultados, monotona_creciente, simular)

T_CASE = 45.0
T_ALARMA = 125.0
TS = 300.0                     # resolución de la telemetría
RTH0 = [0.006, 0.008, 0.007, 0.004]
TAU0 = [1e-3, 5e-3, 15e-3, 40e-3]


def foster(a):
    """(R, τ) de la red Foster del IGBT con envejecimiento a (igual que el banco [3])."""
    k = 1.0 + 0.5 * a
    return [r * k for r in RTH0], [t * k for t in TAU0]


def rama_estimador(tag, p_src, case_bloques, case_puerto, a, x0, y0):
    """Bloques y conexiones del estimador: P media (ZOH 5 min) → red Foster → Tj y ΔTj cada 5 min.

    Args:
        tag: prefijo de los identificadores.
        p_src: señal de pérdida media del IGBT («bloque.puerto»), en W.
        case_bloques: bloques que fijan la temperatura de cápsula (se añaden tal cual).
        case_puerto: puerto térmico de la cápsula («bloque.puerto»).
        a: envejecimiento.
        x0: abscisa en el lienzo.
        y0: ordenada en el lienzo.

    Returns:
        (bloques, conexiones).
    """
    R, tau = foster(a)
    bloques = case_bloques + [
        bloque(f"{tag}_zoh", "retenedor_zoh", x0, y0, "P media (5 min)", Ts=TS),
        bloque(f"{tag}_q", "fuente_calor", x0 + 140, y0, "Pérdida del IGBT"),
        bloque(f"{tag}_zth", "red_termica_rc", x0 + 280, y0, "Foster unión-cápsula", modo="foster", R=R, tau=tau),
        bloque(f"{tag}_tj", "termometro", x0 + 140, y0 + 110, "Tj"),
        bloque(f"{tag}_tc", "termometro", x0 + 420, y0 + 110, "T cápsula"),
        bloque(f"{tag}_dt", "suma", x0 + 280, y0 + 200, "ΔTj", signos="+-"),
        bloque(f"{tag}_m1", "muestreo", x0 + 420, y0 + 200, "Tj a 5 min", Ts=TS),
        bloque(f"{tag}_m2", "muestreo", x0 + 420, y0 + 280, "ΔTj a 5 min", Ts=TS),
        bloque(f"{tag}_e1", "a_espacio", x0 + 560, y0 + 200, "Exportar Tj", variable="Tj_5min"),
        bloque(f"{tag}_e2", "a_espacio", x0 + 560, y0 + 280, "Exportar ΔTj", variable="dTj_5min"),
    ]
    conexiones = [
        hilo(p_src, f"{tag}_zoh.u"), hilo(f"{tag}_zoh.y", f"{tag}_q.Q"), hilo(f"{tag}_q.p", f"{tag}_zth.a"),
        hilo(f"{tag}_zth.b", case_puerto), hilo(f"{tag}_zth.a", f"{tag}_tj.p"), hilo(case_puerto, f"{tag}_tc.p"),
        hilo(f"{tag}_tj.T", f"{tag}_dt.u1"), hilo(f"{tag}_tc.T", f"{tag}_dt.u2"),
        hilo(f"{tag}_tj.T", f"{tag}_m1.u"), hilo(f"{tag}_dt.y", f"{tag}_m2.u"),
        hilo(f"{tag}_m1.y", f"{tag}_e1.u"), hilo(f"{tag}_m2.y", f"{tag}_e2.u"),
    ]
    return bloques, conexiones


def estimador(a, t_fin):
    """Diagrama del estimador autónomo: pérdida media de la tabla `p_ts`, cápsula a 45 °C."""
    b, c = rama_estimador("est", "pm.y", [bloque("caps", "ambiente", 460, 40, "Cápsula 45 °C", T_amb=T_CASE)], "caps.p",
                          a, 160, 120)
    b.append(bloque("pm", "desde_espacio", 20, 120, "Pérdida media (telemetría)", variable="p_ts"))
    # Las τ Foster (ms) frente a la escala de 5 min hacen el sistema rígido: BDF da pasos largos
    return diagrama(f"Estimador de Tj a 5 min (a = {a:g})", b, c, metodo="bdf", t_fin=t_fin, rtol=1e-8, atol=1e-8)


def muestras(r, nombre):
    """(t, y) de una variable exportada, sin las muestras repetidas de los saltos."""
    e = r["exportados"][nombre]
    t, y = np.asarray(e["t"]), np.asarray(e["y"])
    _, i = np.unique(t[::-1], return_index=True)
    i = t.size - 1 - i
    return t[i], y[i]


# Parámetros calibrados de cal_model.slx, los mismos de la reproducción validada del proyecto OPDENERGY
# (predictivo, carpeta heliora, script build_cal_model), que coincide con Simulink con error de 0.001 %.
VBUS = 1089.0185
DERATING = 0.74815
PAC_GAIN, PLOSS_GAIN = 1.97, 0.03
F_PE, F_CE = 0.7, 0.3
PE_K, PE_INVM, PE_SINK = 1973.3614, 6.8314e-08, 29.4412
CE_K, CE_INVM, CE_SINK = 1853.7468, 5.7016e-08, 32.219
STOP = 3600.0
PV = {"Iph0": 9.94, "Is": 6.65e-11, "Ir0": 1000.0, "Ns": 2016.0, "Np": 134.0}
VT = 1.380649e-23 * 298.15 / 1.602176634e-19
REF_SIMULINK = {"Vdc_N01": 1089.0185, "Pac": 2.11202e6, "PE_Temp": 33.8283, "CE_Temp": 33.8664, "PF1_2_3": 0.99}
# Supuesto (dato pendiente del proyecto): la pérdida de electrónica de potencia (F_PE·P_loss) se reparte
# por igual entre N_IGBT posiciones IGBT+diodo (2 nodos × 6). El estimador solo necesita P_igbt.
N_IGBT = 12


def cal_model_termico(a=0.0):
    """cal_model calibrado más la rama del estimador de Tj, con la cápsula a PE_Temp."""
    pv = (f"Iph = {PV['Iph0']} * (u[1] / {PV['Ir0']})\nvc = u[0] / {PV['Ns']}\n"
          f"I = {PV['Np']} * (Iph - {PV['Is']} * (math.exp(min(vc / {VT!r}, 600.0)) - 1.0))\ny = max(I, 0.0)")
    b = [
        bloque("gnd", "tierra", 760, 420), bloque("vsrc", "fuente_dc", 660, 240, V=VBUS),
        bloque("irr", "desde_espacio", 20, 300, variable="irr_ts"), bloque("derat", "ganancia", 100, 300, k=DERATING),
        bloque("vbus_m", "voltimetro", 150, 120), bloque("pvfun", "funcion_python", 60, 180, codigo=pv, n=2),
        bloque("pvsrc", "fuente_i_ctrl", 250, 240), bloque("pdc", "producto", 360, 150),
        bloque("pac", "ganancia", 440, 150, k=PAC_GAIN), bloque("ploss", "ganancia", 440, 420, k=PLOSS_GAIN),
        bloque("pe_frac", "ganancia", 540, 380, k=F_PE), bloque("ce_frac", "ganancia", 540, 470, k=F_CE),
        bloque("pf", "constante", 440, 300, c=0.99), bloque("pac_log", "a_espacio", 540, 150, variable="Pac"),
        bloque("vdc_log", "a_espacio", 260, 60, variable="Vdc_N01"), bloque("pf_log", "a_espacio", 540, 300, variable="PF1_2_3"),
        bloque("pigbt", "ganancia", 660, 560, "P_igbt = F_PE·P_loss/N_IGBT", k=F_PE / N_IGBT),
    ]
    c = [
        hilo("vsrc.n", "gnd.t"), hilo("pvsrc.p", "gnd.t"), hilo("vbus_m.n", "gnd.t"), hilo("pvsrc.n", "vsrc.p"),
        hilo("vbus_m.p", "vsrc.p"), hilo("irr.y", "derat.u"), hilo("vbus_m.v", "pvfun.u1"), hilo("derat.y", "pvfun.u2"),
        hilo("pvfun.y", "pvsrc.i"), hilo("vbus_m.v", "pdc.u1"), hilo("pvfun.y", "pdc.u2"), hilo("pdc.y", "pac.u"),
        hilo("pac.y", "pac_log.u"), hilo("pdc.y", "ploss.u"), hilo("ploss.y", "pe_frac.u"), hilo("ploss.y", "ce_frac.u"),
        hilo("pf.y", "pf_log.u"), hilo("vbus_m.v", "vdc_log.u"), hilo("ploss.y", "pigbt.u"),
    ]
    for tag, inv_m, k, tsink, src, y0 in (("PE", PE_INVM, PE_K, PE_SINK, "pe_frac.y", 380), ("CE", CE_INVM, CE_K, CE_SINK, "ce_frac.y", 480)):
        b += [bloque(f"{tag}_q", "fuente_calor", 660, y0), bloque(f"{tag}_cap", "capacidad_termica", 740, y0 + 70, C=1.0 / inv_m, T0=tsink),
              bloque(f"{tag}_rth", "resistencia_termica", 820, y0, R=1.0 / k), bloque(f"{tag}_amb", "ambiente", 920, y0, T_amb=tsink),
              bloque(f"{tag}_term", "termometro", 740, y0 - 70), bloque(f"{tag}_log", "a_espacio", 840, y0 - 70, variable=f"{tag}_Temp")]
        c += [hilo(src, f"{tag}_q.Q"), hilo(f"{tag}_q.p", f"{tag}_cap.p"), hilo(f"{tag}_rth.p", f"{tag}_cap.p"),
              hilo(f"{tag}_term.p", f"{tag}_cap.p"), hilo(f"{tag}_rth.n", f"{tag}_amb.p"), hilo(f"{tag}_term.T", f"{tag}_log.u")]
    # La cápsula del IGBT sigue a la temperatura PE del propio cal_model
    caso = [bloque("tcase", "fuente_temperatura", 1000, 600, "Cápsula = PE_Temp")]
    be, ce = rama_estimador("est", "pigbt.y", caso, "tcase.p", a, 760, 620)
    return diagrama("cal_model_termico (Heliora)", b + be, c + ce + [hilo("PE_term.T", "tcase.T")],
                    metodo="bdf", t_fin=STOP, rtol=1e-7, atol=1e-6)


def main():
    """Ejecuta las partes A, B y C y contrasta sus criterios."""
    igbt = leer_resultados("banco_igbt")
    if igbt is None:
        raise SystemExit("Falta salida/banco_igbt.json: ejecuta antes build_igbt.py")
    v = Veredicto("Estimador de Tj a 5 min y cal_model_termico")
    guardar_proyecto("estimador_tj", estimador(0.0, 3600.0))

    print("A. Estimador a 5 min con la pérdida media del banco [3]")
    filas = []
    for f in igbt["filas"]:
        a, P = f["a"], f["P_igbt"]
        r = simular(estimador(a, 3600.0), espacio={"p_ts": np.array([[0.0, P], [3600.0, P]])})
        t, tj = muestras(r, "Tj_5min")
        _, dtj = muestras(r, "dTj_5min")
        esperado = T_CASE + P * sum(foster(a)[0])
        filas.append({"a": a, "P_igbt": P, "Tj_5min": float(tj[-1]), "dTj_5min": float(dtj[-1]), "Tj_formula": esperado,
                      "Tj_conmutado": f["Tj_medio"], "n_muestras": int(t.size)})
        print(f"  a={a:4.2f}  P={P:8.1f} W  Tj(5 min)={tj[-1]:8.3f} °C  fórmula={esperado:8.3f}  conmutado={f['Tj_medio']:8.3f}  "
              f"ΔTj={dtj[-1]:7.3f} K  ({t.size} muestras)")
        v.error(f"A a={a:g}: Tj a 5 min frente a T_case + P·ΣRth", tj[-1], esperado, 0.01, "°C")
        v.error(f"A a={a:g}: Tj a 5 min frente al Tj medio del banco conmutado", tj[-1], f["Tj_medio"], 0.01, "°C")
    v.comprobar("A: Tj a 5 min crece de forma monótona con a", monotona_creciente([x["Tj_5min"] for x in filas]))
    v.comprobar(f"A: Tj a 5 min cruza la alarma de {T_ALARMA:g} °C", filas[0]["Tj_5min"] < T_ALARMA < filas[-1]["Tj_5min"],
                f"{filas[0]['Tj_5min']:.1f} → {filas[-1]['Tj_5min']:.1f} °C")

    print("B. Perfil de pérdidas que cambia cada 5 min (a = 0)")
    perfil = [800.0, 1200.0, 1600.0, 2000.0, 1500.0, 900.0, 400.0, 1100.0]
    tabla = np.array([[k * TS, p] for k, p in enumerate(perfil)] + [[len(perfil) * TS, perfil[-1]]])
    # desde_espacio interpola: se repite cada valor al final de su ventana para que sea escalonado
    tabla = np.array(sorted([[t, p] for t, p in tabla] + [[(k + 1) * TS - 1e-6, p] for k, p in enumerate(perfil)]))
    r = simular(estimador(0.0, len(perfil) * TS), espacio={"p_ts": tabla})
    t, tj = muestras(r, "Tj_5min")
    suma = sum(foster(0.0)[0])
    peor_b = 0.0
    for k in range(1, len(perfil) + 1):
        i = np.searchsorted(t, k * TS, side="right") - 1
        esperado = T_CASE + perfil[k - 1] * suma
        peor_b = max(peor_b, abs(tj[i] - esperado) / esperado)
    v.comprobar("B: cada muestra de 5 min = T_case + P(ventana anterior)·ΣRth (error <= 1 %)", peor_b <= 0.01,
                f"peor error {100 * peor_b:.2e} %")

    print("C. cal_model_termico")
    d = cal_model_termico(0.0)
    guardar_proyecto("cal_model_termico", d)
    r = simular(d, espacio={"irr_ts": np.array([[0.0, 1000.0], [STOP, 1000.0]])})
    ult = {k: float(r["exportados"][k]["y"][-1]) for k in REF_SIMULINK}
    for k, ref in REF_SIMULINK.items():
        v.error(f"C: {k} igual al cal_model de Simulink", ult[k], ref, 0.01)
    t, tj = muestras(r, "Tj_5min")
    tpe_t, tpe = np.asarray(r["exportados"]["PE_Temp"]["t"]), np.asarray(r["exportados"]["PE_Temp"]["y"])
    ploss = PLOSS_GAIN * ult["Pac"] / PAC_GAIN
    p_igbt = F_PE * ploss / N_IGBT
    peor_c = 0.0
    for k in range(1, int(STOP / TS) + 1):
        # Valor de la muestra tomada en el instante k·Ts (el registro guarda todos los pasos)
        y = tj[np.searchsorted(t, k * TS, side="right") - 1]
        esperado = float(np.interp(k * TS, tpe_t, tpe)) + p_igbt * suma
        peor_c = max(peor_c, abs(y - esperado) / esperado)
    print(f"  P_loss={ploss:.0f} W  P_igbt={p_igbt:.1f} W (supuesto N_IGBT={N_IGBT})  Tj(1 h)={tj[-1]:.3f} °C  "
          f"PE_Temp(1 h)={ult['PE_Temp']:.3f} °C  ΔTj={p_igbt * suma:.3f} K")
    v.comprobar("C: Tj a 5 min = PE_Temp + P_igbt·ΣRth en cada muestra (error <= 1 %)", peor_c <= 0.01,
                f"peor error {100 * peor_c:.2e} %")
    ok = v.resumen()
    guardar_resultados("estimador_tj", {"parametros": {"T_case": T_CASE, "Ts": TS, "Rth0": RTH0, "tau0": TAU0, "N_IGBT": N_IGBT},
                                        "parte_A": filas, "parte_B": {"perfil_W": perfil, "peor_error_rel": peor_b},
                                        "parte_C": {"salidas": ult, "P_loss": ploss, "P_igbt": p_igbt, "Tj_1h": float(tj[-1]),
                                                    "peor_error_rel": peor_c},
                                        "comprobaciones": v.filas, "ok": ok})


if __name__ == "__main__":
    main()
