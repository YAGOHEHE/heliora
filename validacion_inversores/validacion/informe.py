"""Escribe VALIDACION.md con las tablas de contraste a partir de los resultados ejecutados (salida/*.json).

Las cifras salen de los JSON que dejan build_bus_dc.py, build_igbt.py y build_estimador_tj.py; el
contraste del ESR se simula aquí mismo (un caso analítico de pocos milisegundos).
"""
from __future__ import annotations

import os

from _comun import RAIZ, bloque, diagrama, hilo, leer_resultados, simular


def _ok(c):
    """Etiqueta del veredicto."""
    return "[OK]" if c else "[REVISAR]"


def _contraste_esr():
    """Carga a corriente constante de un condensador con ESR: v(t) = v0 + I·t/C + I·ESR."""
    I, C, ESR, v0 = 2.0, 1e-3, 0.05, 1.0
    filas = []
    for metodo in ("dopri", "dae"):
        d = diagrama("esr", [bloque("fi", "fuente_idc", I=I), bloque("c", "capacitor", C=C, v0=v0, ESR=ESR),
                             bloque("g", "tierra"), bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1)],
                     [hilo("fi.n", "c.p"), hilo("fi.p", "g.t"), hilo("c.n", "g.t"), hilo("c.p", "vm.p"), hilo("c.n", "vm.n"),
                      hilo("vm.v", "o.u1")], metodo=metodo, t_fin=0.01, rtol=1e-9, atol=1e-12)
        s = simular(d)["senales"][0]
        t, v = s["t"], s["trazas"][0]
        esperado = v0 + I * t[-1] / C + I * ESR
        filas.append((metodo, float(v[-1]), esperado, abs(v[-1] - esperado) / esperado))
    return filas


def main():
    """Genera validacion_inversores/VALIDACION.md."""
    bus, igbt, est = leer_resultados("banco_bus_dc"), leer_resultados("banco_igbt"), leer_resultados("estimador_tj")
    if not (bus and igbt and est):
        raise SystemExit("Faltan resultados: ejecuta build_bus_dc.py, build_igbt.py y build_estimador_tj.py")
    o = ["# Validación: cobertura física del mantenimiento preventivo de inversores FV", "",
         "Generado por `validacion/informe.py` a partir de los resultados **ejecutados** (`salida/*.json`).",
         "Cada fila es un contraste Heliora frente a su valor esperado; [OK] o [REVISAR] según el criterio del encargo.", "",
         "## Resumen", "",
         "| Banco | Criterio | Resultado |", "|---|---|---|"]
    esr = _contraste_esr()
    o.append(f"| [1] ESR del condensador | v = v0 + I·t/C + I·ESR (EDO y DAE) | {_ok(all(e[3] < 1e-6 for e in esr))} |")
    for nombre, datos in (("[2] Bus DC conmutado", bus), ("[3] Módulo IGBT conmutado", igbt), ("[4] Estimador de Tj a 5 min", est)):
        n_ok = sum(c["ok"] for c in datos["comprobaciones"])
        o.append(f"| {nombre} | {n_ok}/{len(datos['comprobaciones'])} comprobaciones | {_ok(datos['ok'])} |")

    o += ["", "## [1] ESR del condensador de bus", "",
          "Bloque `capacitor` con el parámetro nuevo `ESR` (Ω): `v_p - v_n = v_C + ESR·i`, `C·dv_C/dt = i`. Con ESR = 0 es la",
          "capacidad ideal anterior. Caso: I = 2 A, C = 1 mF, ESR = 50 mΩ, v0 = 1 V, t = 10 ms.", "",
          "| Solver | Heliora v(10 ms) [V] | Esperado [V] | Error relativo |", "|---|---|---|---|"]
    o += [f"| {m} | {v:.9f} | {e:.9f} | {err:.2e} |" for m, v, e, err in esr]
    o += ["", "La prueba de regresión `engine/heliora/validacion/pruebas_condensador.py` añade la descarga RC con ESR",
          "(τ = (R + ESR)·C) y el rechazo de un ESR negativo.", "",
          "## [2] Bus DC excitado por la conmutación del puente", "",
          f"Fuente {bus['parametros']['V_fuente']:g} V con Z serie {1e3 * bus['parametros']['Z_serie']:g} mΩ, inversor conmutado "
          f"SPWM m = {bus['parametros']['m']:g} a {bus['parametros']['f_sw']:g} Hz, carga RL trifásica "
          f"({bus['parametros']['R_carga']:g} Ω, {1e3 * bus['parametros']['L_carga']:g} mH). Rizado en el último periodo de 50 Hz.", "",
          "| a | ESR [mΩ] | C [mF] | V media [V] | Rizado pico a pico [V] | Rizado RMS [V] |", "|---|---|---|---|---|---|"]
    o += [f"| {f['a']:g} | {1e3 * f['ESR']:.2f} | {1e3 * f['C']:.2f} | {f['V_media']:.4f} | {f['rizado_pp']:.4f} | {f['rizado_rms']:.4f} |"
          for f in bus["filas"]]
    o += ["", *[f"- {_ok(c['ok'])} {c['nombre']}" + (f": {c['detalle']}" if c["detalle"] else "") for c in bus["comprobaciones"]],
          "", "Vale la tendencia, no el valor absoluto: la carga es un banco, no la planta.", "",
          "## [3] Módulo IGBT conmutado y envejecido", "",
          f"Troceador desde {igbt['parametros']['VBUS']:g} V, ~1000 A, f_sw = {igbt['parametros']['f_sw']:g} Hz, D = "
          f"{igbt['parametros']['D']:g}; cápsula fijada a {igbt['parametros']['T_case']:g} °C; red Foster nativa del IGBT por «th».",
          "`Vf` del encargo (IGBT de Simulink) = `Vce0` del IGBT de Heliora.", "",
          "| a | Vce0 [V] | ΣRth [K/W] | Vce(sat) [V] | P total [W] | P conducción [W] | Tj medio [°C] | T_case + P·ΣRth [°C] | Error |",
          "|---|---|---|---|---|---|---|---|---|"]
    o += [f"| {f['a']:g} | {f['Vce0']:.3f} | {f['Rth_suma']:.4f} | {f['Vce_sat']:.4f} | {f['P_igbt']:.1f} | {f['P_cond']:.1f} | "
          f"{f['Tj_medio']:.3f} | {f['Tj_formula']:.3f} | {100 * abs(f['Tj_medio'] - f['Tj_formula']) / f['Tj_formula']:.4f} % |"
          for f in igbt["filas"]]
    o += ["", *[f"- {_ok(c['ok'])} {c['nombre']}" + (f": {c['detalle']}" if c["detalle"] else "") for c in igbt["comprobaciones"]],
          "", "### Pérdidas de conmutación del bloque `igbt`", "",
          "El bloque suma cada energía de conmutación con la tensión **bloqueada** del lado apagado del evento, la misma",
          "regla que el inversor conmutado aplica con la tensión de bus:", "",
          "- encendido del IGBT: `Eon·(|i_después|/I_ref)^k_i·(|v_antes|/V_ref)`, en la unión del IGBT;",
          "- apagado del IGBT: `Eoff·(|i_antes|/I_ref)^k_i·(|v_después|/V_ref)`, en la unión del IGBT;",
          "- recuperación del diodo: `Err·(|i_antes|/I_ref)^k_i·(|v_después|/V_ref)`, en la unión del diodo;", "",
          "cada una con el factor térmico `1 + a_E·(Tj − T_ref)` si el puerto «th» está conectado. La prueba",
          "`engine/heliora/validacion/pruebas_igbt.py` lo fija contra el cálculo analítico por evento (rama de medio puente",
          "desde 1000 V, 500 A, `k_i` = 1 y 2; criterio de la prueba: error ≤ 0.2 %; mayor error medido: 0.052 %).",
          "La columna «P total − P conducción» de la tabla es la",
          "pérdida de conmutación medida en este banco.", "",
          "## [4] Estimador de Tj / ΔTj observable a 5 minutos", "",
          "Red Foster del IGBT (`red_termica_rc`, misma Rth(a) y τ(a) que el banco [3]) alimentada por la pérdida media",
          "retenida 5 min (`retenedor_zoh`, Ts = 300 s) y muestreada cada 300 s (`muestreo`); exporta `Tj_5min` y `dTj_5min`.", "",
          "### A. Pérdida media del banco [3], T_case = 45 °C", "",
          "| a | P [W] | Tj a 5 min [°C] | T_case + P·ΣRth [°C] | Error | Tj medio conmutado [3] [°C] | Error | ΔTj [K] |",
          "|---|---|---|---|---|---|---|---|"]
    o += [f"| {f['a']:g} | {f['P_igbt']:.1f} | {f['Tj_5min']:.4f} | {f['Tj_formula']:.4f} | "
          f"{100 * abs(f['Tj_5min'] - f['Tj_formula']) / f['Tj_formula']:.4f} % | {f['Tj_conmutado']:.4f} | "
          f"{100 * abs(f['Tj_5min'] - f['Tj_conmutado']) / f['Tj_conmutado']:.4f} % | {f['dTj_5min']:.3f} |" for f in est["parte_A"]]
    c = est["parte_C"]
    o += ["", f"### B. Perfil de pérdidas que cambia cada 5 min: peor error relativo {est['parte_B']['peor_error_rel']:.2e}", "",
          "### C. cal_model_termico", "",
          "cal_model calibrado (los parámetros de la reproducción validada de OPDENERGY) con la rama del estimador; la cápsula",
          "sigue a `PE_Temp` y P_igbt = F_PE·P_loss/N_IGBT. Peor error relativo de Tj a 5 min frente a",
          f"PE_Temp + P_igbt·ΣRth: {c['peor_error_rel']:.2e}.", "",
          "| Señal | Heliora (1 h) | Simulink | Error |", "|---|---|---|---|"]
    ref = {"Vdc_N01": 1089.0185, "Pac": 2.11202e6, "PE_Temp": 33.8283, "CE_Temp": 33.8664, "PF1_2_3": 0.99}
    o += [f"| {k} | {c['salidas'][k]:.6g} | {r:.6g} | {100 * abs(c['salidas'][k] - r) / r:.4f} % |" for k, r in ref.items()]
    o += ["", f"P_loss = {c['P_loss']:.0f} W, P_igbt = {c['P_igbt']:.1f} W, Tj a 1 h = {c['Tj_1h']:.3f} °C.", "",
          *[f"- {_ok(x['ok'])} {x['nombre']}" + (f": {x['detalle']}" if x["detalle"] else "") for x in est["comprobaciones"]], "",
          "## Supuestos y pendientes", "",
          "- **τ Foster del banco** (1/5/15/40 ms, escaladas con 1 + 0.5·a): la tarea solo da Rth0. Solo afectan al",
          "  transitorio; el régimen y la cota a 5 min dependen de ΣRth.",
          f"- **N_IGBT = {est['parametros']['N_IGBT']}** en cal_model_termico: reparto de la pérdida PE entre posiciones IGBT+diodo",
          "  (2 nodos × 6). Hace falta la topología real (puentes en paralelo, reparto IGBT/diodo) para fijar P_igbt.",
          "- Energías de conmutación de referencia del banco: las del bloque por defecto (módulo de 1200 V / 600 A,",
          "  Eon/Eoff de hoja a 600 V, Err estimada; ver MECHANICS.md). Sustituirlas por las del módulo real cambia los valores",
          "  absolutos, no las tendencias.",
          "- El banco del bus DC usa una carga RL de banco (~260 kW), no la planta de 2.1 MW: vale la tendencia.", "",
          "## Cómo reproducir", "",
          "Desde la raíz del repositorio, con el entorno del motor:", "",
          "    .venv\\Scripts\\python validacion_inversores\\validacion\\build_bus_dc.py",
          "    .venv\\Scripts\\python validacion_inversores\\validacion\\build_igbt.py",
          "    .venv\\Scripts\\python validacion_inversores\\validacion\\build_estimador_tj.py",
          "    .venv\\Scripts\\python validacion_inversores\\validacion\\informe.py", "",
          "Cada `build_*` reescribe el diagrama de su carpeta (proyecto abrible en la aplicación), simula headless e imprime",
          "[OK]/[REVISAR]. `build_estimador_tj.py` necesita antes `salida/banco_igbt.json`.", ""]
    ruta = os.path.join(RAIZ, "VALIDACION.md")
    with open(ruta, "w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(o))
    print(f"Escrito {ruta}")


if __name__ == "__main__":
    main()
