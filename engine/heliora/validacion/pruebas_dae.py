"""Solver DAE: almacenes unidos rígidamente, valores iniciales incompatibles y acuerdo con el motor de siempre."""
from __future__ import annotations

import copy

import numpy as np

from .banco import prueba
from ..sim.dae import _coeficientes
from ..sim.diagrama import Modelo, bloque, diagrama, hilo, simular
from ..sim.solvers import ErrorSolver, integrar_modelo
from .pruebas_correcciones import _cubica


def _falla(d, config=None):
    """Mensaje de error de la simulación, o None si terminó."""
    try:
        simular(copy.deepcopy(d), config=config)
    except (ValueError, ErrorSolver) as e:
        return str(e)
    return None


def _rc_paralelo(v0a=0.0, v0b=0.0, metodo="dae"):
    """Fuente de 10 V con R = 1 kΩ cargando dos condensadores en paralelo (1 µF y 3 µF)."""
    return diagrama("rc paralelo", [
        bloque("v", "fuente_dc", V=10.0), bloque("r", "resistor", R=1000.0),
        bloque("c1", "capacitor", C=1e-6, v0=v0a), bloque("c2", "capacitor", C=3e-6, v0=v0b),
        bloque("g", "tierra"), bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1),
    ], [hilo("v.p", "r.p"), hilo("r.n", "c1.p"), hilo("r.n", "c2.p"), hilo("c1.n", "g.t"), hilo("c2.n", "g.t"),
        hilo("v.n", "g.t"), hilo("r.n", "vm.p"), hilo("vm.n", "g.t"), hilo("vm.v", "o.u1")],
        metodo=metodo, t_fin=0.02, rtol=1e-8, atol=1e-11)


@prueba(1, "DAE: condensadores en paralelo", "v(t) = V·(1 - e^(-t/(R·(C1+C2))))")
def dae_condensadores_paralelo(m):
    """El motor de siempre no admite dos condensadores en paralelo; el DAE los resuelve con su suma.

    El DAE es de orden 2 y controla el error de cada paso: el error global es unas decenas de veces rtol.
    """
    error = _falla(_rc_paralelo(metodo="dopri"))
    m.verdad("Motor ODE: aviso de condensadores en paralelo", error is not None and "condensadores" in error)
    s = simular(_rc_paralelo())["senales"][0]
    t, v = s["t"], s["trazas"][0]
    m.cota("DAE: carga con τ = R·(C1+C2) = 4 ms", np.max(np.abs(v - 10.0 * (1 - np.exp(-t / 4e-3)))), 1e-4, "V")


@prueba(1, "DAE: valores iniciales incompatibles", "Conservación de la carga: v = (C1·v1 + C2·v2)/(C1 + C2)")
def dae_proyeccion_carga(m):
    """Dos condensadores en paralelo con 10 V y 0 V: al unirse comparten la carga y se avisa."""
    d = _rc_paralelo(v0a=10.0, v0b=0.0)
    d["sistema"]["bloques"][0]["params"]["V"] = 2.5
    r = simular(d)
    v = r["senales"][0]["trazas"][0]
    m.error("v(0) conserva la carga", float(v[0]), 2.5, 1e-9, "V")
    m.cota("Con V = 2.5 V queda en reposo", float(np.max(np.abs(v - 2.5))), 1e-6, "V")
    m.verdad("Aviso de valores incompatibles", any("incompatibles" in a for a in r["avisos"]))


def _ejes(n_engranaje=None, w1=0.0, w2=0.0, metodo="dae"):
    """Par de 2 N·m sobre J1 = 0.1; J2 = 0.4 unida directamente o por un engranaje de relación n."""
    bloques = [bloque("T", "constante", c=2.0), bloque("fp", "fuente_par"),
               bloque("J1", "inercia", J=0.1, w0=w1), bloque("J2", "inercia", J=0.4, w0=w2),
               bloque("o", "osciloscopio", n=2)]
    con = [hilo("T.y", "fp.T"), hilo("fp.p", "J1.p"), hilo("J1.w", "o.u1"), hilo("J2.w", "o.u2")]
    if n_engranaje is None:
        con.append(hilo("J1.p", "J2.p"))
    else:
        bloques.append(bloque("g", "engranaje", n=n_engranaje))
        con += [hilo("J1.p", "g.p1"), hilo("g.p2", "J2.p")]
    return diagrama("ejes", bloques, con, metodo=metodo, t_fin=1.0, rtol=1e-8, atol=1e-11)


@prueba(1, "DAE: inercias unidas rígidamente", "ω1' = T/(J1 + J2/n²);  ω2 = ω1/n")
def dae_inercias(m):
    """Dos inercias en el mismo eje o por un engranaje: el DAE no pide sumarlas a mano."""
    error = _falla(_ejes(metodo="dopri"))
    m.verdad("Motor ODE: aviso de inercias en paralelo", error is not None and "inercias" in error)
    s = simular(_ejes())["senales"][0]
    t = s["t"]
    m.cota("Mismo eje: ω = T·t/(J1+J2)", np.max(np.abs(s["trazas"][0] - 2.0 * t / 0.5)), 1e-5, "rad/s")
    s = simular(_ejes(n_engranaje=2.0))["senales"][0]
    t = s["t"]
    j_eq = 0.1 + 0.4 / 4.0
    m.cota("Engranaje 2:1: ω1 = T·t/(J1 + J2/n²)", np.max(np.abs(s["trazas"][0] - 2.0 * t / j_eq)), 1e-5, "rad/s")
    m.cota("Engranaje 2:1: ω2 = ω1/n", np.max(np.abs(s["trazas"][1] - s["trazas"][0] / 2.0)), 1e-9, "rad/s")


@prueba(1, "DAE: momento angular con engranaje", "ω2(0) = (J1·n·ω1 + J2·ω2)/(J1·n² + J2)")
def dae_proyeccion_momento(m):
    """Velocidades iniciales incompatibles con el engranaje: se igualan conservando el momento referido."""
    r = simular(_ejes(n_engranaje=2.0, w1=10.0, w2=0.0))
    s = r["senales"][0]
    w2 = (0.1 * 2.0 * 10.0 + 0.4 * 0.0) / (0.1 * 4.0 + 0.4)
    m.error("ω2(0) conserva el momento", float(s["trazas"][1][0]), w2, 1e-9, "rad/s")
    m.error("ω1(0) = n·ω2(0)", float(s["trazas"][0][0]), 2.0 * w2, 1e-9, "rad/s")
    m.verdad("Aviso de valores incompatibles", any("incompatibles" in a for a in r["avisos"]))


def _acuerdo(d, tf):
    """Máxima diferencia relativa entre el DAE y Dormand-Prince ajustado, fuera de los saltos."""
    d = copy.deepcopy(d)
    d["solver"]["t_fin"] = tf
    a = simular(copy.deepcopy(d), config={"metodo": "dopri", "rtol": 1e-8, "atol": 1e-10})
    b = simular(copy.deepcopy(d), config={"metodo": "dae", "rtol": 1e-6, "atol": 1e-9})
    peor = 0.0
    for sa, sb in zip(a["senales"], b["senales"]):
        for ya, yb in zip(sa["trazas"], sb["trazas"]):
            ya = np.asarray(ya, dtype=float)
            if ya.ndim != 1 or ya.size == 0:
                continue
            ta = np.asarray(sa["t"], dtype=float)
            yi = np.interp(ta, sb["t"], np.asarray(yb, dtype=float))
            rango = max(float(np.ptp(ya)), float(np.max(np.abs(ya))), 1e-12)
            peor = max(peor, float(np.max(np.abs(yi - ya))) / rango)
    return peor


@prueba(1, "DAE: acuerdo con Dormand-Prince", "Mismos ejemplos, dos formulaciones: diferencia relativa < 1e-3")
def dae_acuerdo(m):
    """El RC y el arranque del motor de inducción dan lo mismo con la red reducida a EDO y con el DAE."""
    from . import ejemplos
    m.cota("RC: respuesta al escalón", _acuerdo(ejemplos.rc_serie(), 0.005), 1e-3)
    m.cota("Motor de inducción: primeros 0.3 s del arranque", _acuerdo(ejemplos.arranque_induccion(), 0.3), 1e-3)


@prueba(1, "DAE: errores diagnósticos como el motor de siempre",
        "Invariante: sin solución, sin convergencia o sin tolerancia → error; nunca un resultado falso")
def dae_errores(m):
    """Los fallos del DAE dan el mismo diagnóstico que Dormand-Prince y un diagrama de señal avanza."""
    d = diagrama("señal", [bloque("s", "senoidal", A=1.0, f=1.0), bloque("k", "ganancia", k=2.0),
                           bloque("o", "osciloscopio", n=1)], [hilo("s.y", "k.u"), hilo("k.y", "o.u1")], t_fin=1.0)
    a = simular(copy.deepcopy(d), config={"metodo": "dopri"})["senales"][0]
    b = simular(copy.deepcopy(d), config={"metodo": "dae"})["senales"][0]
    m.error("Diagrama sin estados: llega a t_fin", float(b["t"][-1]), 1.0, 0.0, "s")
    m.cota("Diagrama sin estados: igual que Dormand-Prince",
           float(np.max(np.abs(np.asarray(b["trazas"][0]) - np.asarray(a["trazas"][0])))), 0.0)

    fuentes = diagrama("fuentes", [
        bloque("v1", "fuente_dc", V=5.0), bloque("v2", "fuente_dc", V=10.0), bloque("r", "resistor", R=10.0),
        bloque("g", "tierra"), bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1),
    ], [hilo("v1.p", "r.p"), hilo("v2.p", "r.p"), hilo("r.n", "g.t"), hilo("v1.n", "g.t"), hilo("v2.n", "g.t"),
        hilo("r.p", "vm.p"), hilo("vm.n", "g.t"), hilo("vm.v", "o.u1")], metodo="dae", t_fin=0.01)
    error = _falla(fuentes) or ""
    m.verdad("Fuentes de tensión en paralelo: red sin solución única", "solución única" in error)

    error = _falla(_cubica(-2.0, 2.0), config={"metodo": "dae"}) or ""
    m.verdad("Red no lineal sin convergencia: error con el residuo", "no convergió" in error and "residuo" in error)

    # Un paso mínimo de 1 ms frente a τ = 4 ms no puede cumplir rtol = 1e-10: debe fallar, no aceptar el paso
    modelo = Modelo(_rc_paralelo(), None, dae=True)
    try:
        integrar_modelo(modelo, metodo="dae", tf=0.02, rtol=1e-10, atol=1e-14, paso_min=1e-3)
        error = ""
    except ErrorSolver as e:
        error = str(e)
    m.verdad("Paso mínimo sin alcanzar la tolerancia: error", "tolerancia" in error)


@prueba(1, "DAE: error del BDF2 de paso variable", "e = y'''·hp²·(hp + ha)·(1 + w)/(6·(1 + 2w)), w = hp/ha")
def dae_constante_bdf2(m):
    """Con y = t³ y la historia exacta, k_err·(y1 - pred) es el error verdadero del corrector."""
    t = 1.0
    for ha, hp in ((0.1, 0.1), (0.1, 0.25), (0.3, 0.05)):
        hist = [(s, s ** 3) for s in (t - ha - 0.2, t - ha, t)]
        alfa, beta, pred, k_err = _coeficientes(t, t ** 3, 3.0 * t ** 2, hist, hp)
        t1 = t + hp
        y1 = (3.0 * t1 ** 2 - beta) / alfa
        m.error(f"w = {hp / ha:.3g}", k_err * (y1 - pred), y1 - t1 ** 3, 1e-12)


@prueba(1, "DAE: instante de un cruce por cero", "x = t²/2 alcanza 0.25 en t = √0.5")
def dae_cruce_parabola(m):
    """BDF2 reproduce una solución cuadrática, así que el error del instante es el de la interpolación.

    Con la recta entre los extremos del paso el error sería del orden de h²/8 · x''/x'.
    """
    d = diagrama("cruce", [
        bloque("a", "constante", c=1.0), bloque("i1", "integrador"), bloque("i2", "integrador"),
        bloque("b", "constante", c=0.0), bloque("s", "switch", umbral=0.25), bloque("o", "osciloscopio", n=1),
    ], [hilo("a.y", "i1.u"), hilo("i1.y", "i2.u"), hilo("a.y", "s.u1"), hilo("i2.y", "s.control"),
        hilo("b.y", "s.u3"), hilo("s.y", "o.u1")], metodo="dae", t_fin=2.0, rtol=1e-6, atol=1e-9)
    s = simular(d)["senales"][0]
    t = np.asarray(s["t"])
    m.error("Instante del cruce", float(t[np.argmax(np.asarray(s["trazas"][0]) > 0.5)]), np.sqrt(0.5), 1e-6, "s")


def _bobinas_serie(i1, i2, amperimetro, **config):
    """Fuente de 10 V, R = 10 Ω y dos bobinas en serie, con o sin amperímetro en su unión."""
    bloques = [bloque("v", "fuente_dc", V=10.0), bloque("r", "resistor", R=10.0),
               bloque("L1", "inductor", nombre="L1", L=0.1, i0=i1), bloque("L2", "inductor", nombre="L2", L=0.3, i0=i2),
               bloque("g", "tierra"), bloque("o", "osciloscopio", n=1), bloque("a2", "amperimetro")]
    con = [hilo("v.p", "r.p"), hilo("r.n", "L1.p"), hilo("L2.n", "a2.p"), hilo("a2.n", "g.t"), hilo("v.n", "g.t"),
           hilo("a2.i", "o.u1")]
    if amperimetro:
        bloques.append(bloque("am", "amperimetro"))
        con += [hilo("L1.n", "am.p"), hilo("am.n", "L2.p")]
    else:
        con.append(hilo("L1.n", "L2.p"))
    config = {"metodo": "dae", "t_fin": 0.1, "rtol": 1e-4, "atol": 1e-7, **config}
    return diagrama("bobinas", bloques, con, **config)


@prueba(1, "DAE: bobinas en serie", "i0 = (L1·i1 + L2·i2)/(L1 + L2);  i = V/R + (i0 - V/R)·exp(-t·R/(L1 + L2))")
def dae_bobinas_serie(m):
    """A través de un amperímetro se conserva el flujo; en la unión directa se avisa de los 10 Ω con los nombres."""
    s = simular(_bobinas_serie(2.0, 0.0, True))["senales"][0]
    t, i = np.asarray(s["t"]), np.asarray(s["trazas"][0])
    # La muestra de t = 0 es anterior a la igualación
    m.cota("Corriente con amperímetro", float(np.max(np.abs(i - 1.0 + 0.5 * np.exp(-t / 0.04))[t > 1e-7])), 5e-3, "A")
    avisos = " ".join(simular(_bobinas_serie(2.0, 0.0, False))["avisos"])
    m.verdad("El aviso nombra las bobinas y los 10 Ω", all(x in avisos for x in ("«L1»", "«L2»", "10 Ω")))


@prueba(1, "DAE: tres bobinas en serie con una precargada", "La simulación termina y la tensión de la unión queda acotada")
def dae_tres_bobinas(m):
    """Sin los 10 Ω, el arranque no converge o la tensión de la unión llega a ΔI/GMIN."""
    d = diagrama("tres", [bloque("L1", "inductor", L=0.1, i0=2.0), bloque("L2", "inductor", L=0.2),
                          bloque("L3", "inductor", L=0.3), bloque("r", "resistor", R=10.0), bloque("g", "tierra"),
                          bloque("vm", "voltimetro"), bloque("o", "osciloscopio", n=1)],
                 [hilo("g.t", "L1.p"), hilo("L1.n", "L2.p"), hilo("L2.n", "L3.p"), hilo("L3.n", "r.p"),
                  hilo("r.n", "g.t"), hilo("vm.p", "L1.n"), hilo("vm.n", "g.t"), hilo("vm.v", "o.u1")],
                 metodo="dae", t_fin=0.02)
    m.cota("Tensión de la unión", float(np.max(np.abs(simular(d)["senales"][0]["trazas"][0]))), 20.1, "V")


@prueba(1, "DAE: red infinita con máquina", "Mismo resultado que con los 10 Ω en la terna sin definir")
def dae_red_maquina(m):
    """Una unión trifásica de tres hilos conserva los 10 Ω y termina con las tolerancias por defecto."""
    d = diagrama("red_motor", [bloque("v", "red_infinita", VLL=50.0), bloque("m", "pmsm"),
                               bloque("o", "osciloscopio", n=2)],
                 [hilo("v.a", "m.abc"), hilo("m.w", "o.u1"), hilo("m.i_abc", "o.u2")], metodo="dae", t_fin=0.05)
    s = simular(d)["senales"][0]
    # Referencia calculada con la versión publicada del motor
    m.error("Velocidad final", float(np.asarray(s["trazas"][0])[-1]), 134.435, 1e-2, "rad/s", relativo=True)
    m.error("Corriente final de la fase a", float(np.asarray(s["trazas"][1])[-1].ravel()[0]), 1.82549, 1e-2, "A",
            relativo=True)


@prueba(1, "DAE: fuentes de corriente en serie", "v = (i1 - i2)·10 Ω")
def dae_fuentes_serie(m):
    """Dos fuentes de corriente distintas conservan los 10 Ω, que absorben la diferencia."""
    d = diagrama("fuentes", [bloque("i1", "fuente_idc", I=2.0), bloque("i2", "fuente_idc", I=3.0),
                             bloque("vm", "voltimetro"), bloque("g", "tierra"), bloque("o", "osciloscopio", n=1)],
                 [hilo("i1.n", "i2.p"), hilo("i1.p", "g.t"), hilo("i2.n", "g.t"), hilo("vm.p", "i1.n"),
                  hilo("vm.n", "g.t"), hilo("vm.v", "o.u1")], metodo="dae", t_fin=1e-3)
    r = simular(d)
    m.error("Tensión de la unión", float(np.asarray(r["senales"][0]["trazas"][0])[-1]), -10.0, 1e-6, "V")
    m.verdad("Se avisa de los 10 Ω", "10 Ω" in " ".join(r["avisos"]))


@prueba(1, "DAE: índice 2 con par senoidal",
        "Jeq·ω1' + b·ω1 = A·sin(2πf·t);  Jeq = J1 + J2/n²;  b = B/n²;  T2 = J2·ω1'/n + B·ω1/n")
def dae_engranaje_senoidal(m):
    """Con una solución no polinómica BDF sí comete error, que debe bajar al apretar rtol.

    El rozamiento del segundo eje hace que el par del engranaje, incógnita de índice 2, dependa de la velocidad.
    """
    j1, j2, n, a, f, visc = 0.1, 0.4, 2.0, 2.0, 5.0, 0.8
    j_eq, b, pulsacion = j1 + j2 / n ** 2, visc / n ** 2, 2.0 * np.pi * f
    errores = []
    for rtol in (1e-4, 1e-6, 1e-8):
        d = diagrama("engranaje senoidal", [
            bloque("T", "senoidal", A=a, f=f), bloque("fp", "fuente_par"), bloque("J1", "inercia", J=j1),
            bloque("J2", "inercia", J=j2), bloque("g", "engranaje", n=n), bloque("o", "osciloscopio", n=3),
            bloque("B", "friccion", B=visc),
        ], [hilo("T.y", "fp.T"), hilo("fp.p", "J1.p"), hilo("J1.p", "g.p1"), hilo("g.p2", "J2.p"),
            hilo("J2.p", "B.p"), hilo("J1.w", "o.u1"), hilo("J2.w", "o.u2"), hilo("g.T2", "o.u3")],
            metodo="dae", t_fin=1.0, rtol=rtol, atol=rtol * 1e-3)
        s = simular(d)["senales"][0]
        t = np.asarray(s["t"])
        w1, w2, par = (np.asarray(v) for v in s["trazas"])
        seno, coseno, caida = np.sin(pulsacion * t), np.cos(pulsacion * t), np.exp(-b * t / j_eq)
        k = a / (b ** 2 + (j_eq * pulsacion) ** 2)
        exacta = k * (b * seno - j_eq * pulsacion * (coseno - caida))
        derivada = k * pulsacion * (b * coseno + j_eq * pulsacion * seno - b * caida)
        errores.append(float(np.max(np.abs(w1 - exacta))))
    m.cota("ω1 con rtol = 1e-8", errores[-1], 1e-5, "rad/s")
    m.cota("ω2 = ω1/n", float(np.max(np.abs(w2 - w1 / n))), 1e-9, "rad/s")
    m.cota("Par interno T2 con rtol = 1e-8", float(np.max(np.abs(par - (j2 * derivada + visc * exacta) / n))),
           1e-6, "N·m")
    # El orden 1 lo reduce 10 veces por cada 100 de rtol; el 2, más de 20
    m.verdad("El error de velocidad baja al menos 15 veces por cada 100 de rtol",
             errores[1] < errores[0] / 15 and errores[2] < errores[1] / 15)
