"""Mantenimiento predictivo: vida remanente por tendencia y métricas de indicadores de salud."""
from __future__ import annotations

import math

import numpy as np

from .banco import prueba
from ..lib import mantenimiento as mt


@prueba(4, "RUL por tendencia: cruce futuro, umbral alcanzado y tendencia que se aleja",
        "y = 100 - 2t con umbral 80 → RUL 1; umbral 85 → 0; y = [3, 2, 1] con umbral 5 → no aplica")
def rul_casos(m):
    """El cruce pasado solo es RUL 0 si la tendencia ya está en el lado de fallo; si se aleja, no hay fin de vida."""
    t = np.arange(10.0)
    r = mt.rul_degradacion(t, 100 - 2 * t, 80.0)
    m.error("Cruce futuro: RUL = (80 - 82)/(-2) = 1", r["rul"], 1.0, 1e-9)
    m.verdad("Cruce futuro: estado «futuro»", r["estado"] == "futuro")
    r = mt.rul_degradacion(t, 100 - 2 * t, 85.0)
    m.error("Umbral inferior ya alcanzado (82 < 85): RUL 0", r["rul"], 0.0, 0.0)
    m.verdad("Umbral alcanzado: estado «alcanzado»", r["estado"] == "alcanzado")
    r = mt.rul_degradacion([0.0, 1.0, 2.0], [3.0, 2.0, 1.0], 5.0)
    m.verdad(f"Se aleja del umbral superior 5: no aplica (RUL = {r['rul']})", math.isinf(r["rul"]) and r["estado"] == "no_aplica")
    r = mt.rul_degradacion(t, 2.0 * np.exp(0.1 * t), 1.0, modelo="exponencial")
    m.verdad("Exponencial que crece frente a un umbral inferior: no aplica", math.isinf(r["rul"]) and r["estado"] == "no_aplica")
    r = mt.rul_degradacion(t, 2.0 * np.exp(0.1 * t), 10.0, modelo="exponencial")
    m.error("Exponencial hacia el umbral: RUL = ln(10/2)/0.1 - 9", r["rul"], math.log(5.0) / 0.1 - 9.0, 1e-9)
    r = mt.rul_degradacion(t, np.full(10, 3.0), 5.0)
    m.verdad("Tendencia plana: no aplica", math.isinf(r["rul"]) and r["estado"] == "no_aplica")


@prueba(4, "RUL por tendencia: umbral en el redondeo, origen temporal, entradas y datos pequeños",
        "Casos A-E de la revisión: y = 3 con umbral 3 → alcanzado; t + 1.7e9 → mismo resultado; NaN y modelo → error")
def rul_contrato(m):
    """El resultado depende de la señal y no del origen de tiempos; las entradas inválidas fallan con un error claro."""
    t = np.arange(10.0)
    r = mt.rul_degradacion(t, np.full(10, 3.0), 3.0)
    m.verdad(f"A: señal constante en el umbral: alcanzado, RUL 0 ({r['estado']}, {r['rul']})",
             r["estado"] == "alcanzado" and r["rul"] == 0.0)
    tb = np.array([0.0, 1e-4, 2e-4])
    r1 = mt.rul_degradacion(tb, [1.0, 2.0, 3.0], 4.0)
    r2 = mt.rul_degradacion(tb + 1.7e9, [1.0, 2.0, 3.0], 4.0)
    m.error("B: rampa de 1e4 por s hasta 4: RUL = 1e-4 s", r1["rul"], 1e-4, 1e-9, "s", relativo=True)
    m.verdad(f"B: con t + 1.7e9 sigue «futuro» con pendiente ≠ 0 ({r2['estado']}, {r2['pendiente']:.6g})",
             r2["estado"] == "futuro" and r2["pendiente"] != 0.0)
    # 1.7e9 + 2e-4 se representa con un ulp de 2.4e-7: la pendiente refleja ese redondeo de t
    m.error("B: misma RUL con t + 1.7e9 (error del redondeo de t, ~1e-3)", r2["rul"], r1["rul"], 5e-3, "s", relativo=True)
    m.error("B: cruce desplazado exactamente 1.7e9", r2["cruce"] - 1.7e9, r1["cruce"], 1e-6, "s")
    for nombre, args in (("C: y con NaN", ([0.0, 1.0, 2.0], [1.0, 2.0, np.nan], 5.0)),
                         ("C: umbral NaN", ([0.0, 1.0, 2.0], [1.0, 2.0, 3.0], np.nan)),
                         ("C: t con infinito", ([0.0, 1.0, np.inf], [1.0, 2.0, 3.0], 5.0)),
                         ("C: longitudes distintas", ([0.0, 1.0], [1.0, 2.0, 3.0], 5.0)),
                         ("C: un solo dato", ([0.0], [1.0], 5.0))):
        try:
            mt.rul_degradacion(*args)
            m.verdad(f"{nombre}: ValueError", False)
        except ValueError as e:
            m.verdad(f"{nombre}: ValueError ({e})", True)
    for nombre, kw in (("D: modelo «cuadratico»", {"modelo": "cuadratico"}),
                       ("Exponencial con y ≤ 0", {"modelo": "exponencial"})):
        try:
            mt.rul_degradacion(t, t - 1.0, 5.0, **kw)
            m.verdad(f"{nombre}: ValueError", False)
        except ValueError as e:
            m.verdad(f"{nombre}: ValueError ({e})", True)
    r = mt.rul_degradacion(t, 1e-15 * np.exp(0.1 * t), 1e-14, modelo="exponencial")
    m.verdad(f"E: datos positivos de 1e-15 no se recortan: «futuro» ({r['estado']})", r["estado"] == "futuro")
    m.error("E: RUL = ln(10)/0.1 - 9", r["rul"], math.log(10.0) / 0.1 - 9.0, 1e-9, relativo=True)
    r = mt.rul_degradacion(t, 2.0 * np.exp(0.1 * t), 2.0 * math.exp(0.9), modelo="exponencial")
    m.verdad(f"Exponencial cuyo último valor es el umbral: alcanzado, RUL 0 ({r['estado']}, {r['rul']})",
             r["estado"] == "alcanzado" and r["rul"] == 0.0)
    # Coherencia de un «futuro»: el cruce está a RUL del último dato y la tendencia llega en él al umbral
    for y, umbral, modelo in ((100 - 2 * t + 0.3 * np.sin(t), 80.0, "lineal"), (2.0 * np.exp(0.1 * t), 10.0, "exponencial")):
        r = mt.rul_degradacion(t, y, umbral, modelo=modelo)
        m.error(f"{modelo}: cruce - t[-1] = RUL", r["cruce"] - t[-1], r["rul"], 1e-12, "s")
        final = r["pred"][-1] + r["pendiente"] * r["rul"] if modelo == "lineal" else math.log(r["pred"][-1]) + r["pendiente"] * r["rul"]
        m.error(f"{modelo}: pred[-1] seguido RUL con la pendiente llega al umbral", final,
                umbral if modelo == "lineal" else math.log(umbral), 1e-9)


@prueba(4, "Métricas de indicadores de salud: monotonicity, trendability y prognosability",
        "Definiciones de MathWorks; casos analíticos")
def metricas_salud(m):
    """Rampas perfectas puntúan 1; el ruido, cerca de 0; los casos mixtos, su valor exacto."""
    rng = np.random.default_rng(0)
    rampas = [np.linspace(0, 1, 50), np.linspace(0, 3, 80), np.linspace(5, 0, 30)]
    m.error("monotonicity de rampas (crecientes y decreciente)", mt.monotonicity(rampas), 1.0, 0.0)
    m.cota("monotonicity de ruido blanco (1000 muestras × 5)", mt.monotonicity([rng.normal(size=1000) for _ in range(5)]), 0.1)
    # [0, 1, 0, 1, 0]: 2 subidas y 2 bajadas → 0; con una rampa de 5 puntos → media 0.5
    m.error("monotonicity de una alterna y una rampa", mt.monotonicity([[0, 1, 0, 1, 0], [0, 1, 2, 3, 4]]), 0.5, 1e-15)
    m.error("monotonicity con un tramo plano: |3 - 0|/4", mt.monotonicity([[0, 1, 1, 2, 3]]), 0.75, 1e-15)
    m.error("trendability de rampas de distinta longitud y sentido", mt.trendability(rampas), 1.0, 1e-12)
    m.cota("trendability de rampa frente a ruido", mt.trendability([np.linspace(0, 1, 500), rng.normal(size=500)]), 0.15)
    # Parábola y rampa en 3 puntos: x = [0, 0.25, 1], y = [0, 0.5, 1]; cov = 1/6, var x = 13/48,
    # var y = 1/6 (poblacionales): r = (1/6)/√(13/48 · 1/6) = √(12/13)
    m.error("trendability parábola-rampa: √(12/13)", mt.trendability([[0, 0.25, 1], [0, 0.5, 1]]),
            math.sqrt(12 / 13), 1e-12)
    # Tres trayectorias con desviaciones centradas ±1.5, ±0.5 en distinto orden: r(A,B) = r(A,C) = 4/5,
    # r(B,C) = 2/5; el mínimo es el del par B-C
    m.error("trendability de tres trayectorias: mínimo 2/5 (no 4/5)",
            mt.trendability([[0, 1, 2, 3], [0, 1, 3, 2], [0, 2, 1, 3]]), 0.4, 1e-12)
    m.error("prognosability con el mismo valor final", mt.prognosability([[0, 5, 10], [2, 10], [1, 4, 7, 10]]), 1.0, 0.0)
    m.error("prognosability: exp(-σ([10, 12]) / 11)", mt.prognosability([[0, 10], [0, 6, 12]]), math.exp(-math.sqrt(2) / 11), 1e-15)
    try:
        mt.trendability([[0, 1, 2]])
        m.verdad("trendability con una sola trayectoria: rechazada", False)
    except ValueError:
        m.verdad("trendability con una sola trayectoria: rechazada", True)
