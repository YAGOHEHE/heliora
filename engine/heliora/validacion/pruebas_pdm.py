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
    # Parábola y rampa en 3 puntos (0, 0.5, 1): x² = [0, 0.25, 1]; r = 0.9607689228305227
    m.error("trendability parábola-rampa (Pearson exacto)", mt.trendability([[0, 0.25, 1], [0, 0.5, 1]]),
            float(np.corrcoef([0, 0.25, 1], [0, 0.5, 1])[0, 1]), 1e-12)
    m.error("prognosability con el mismo valor final", mt.prognosability([[0, 5, 10], [2, 10], [1, 4, 7, 10]]), 1.0, 0.0)
    m.error("prognosability: exp(-σ([10, 12]) / 11)", mt.prognosability([[0, 10], [0, 6, 12]]), math.exp(-math.sqrt(2) / 11), 1e-15)
    try:
        mt.trendability([[0, 1, 2]])
        m.verdad("trendability con una sola trayectoria: rechazada", False)
    except ValueError:
        m.verdad("trendability con una sola trayectoria: rechazada", True)
