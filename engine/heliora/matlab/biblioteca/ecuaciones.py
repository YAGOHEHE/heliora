"""Ecuaciones diferenciales ordinarias: `ode45`, `ode23`, `ode15s` y sus opciones."""
from __future__ import annotations

import numpy as np
import scipy.integrate
import scipy.optimize

from heliora.matlab.biblioteca.base import REGISTRO, matlab, numerico
from heliora.matlab.biblioteca.celdas import evaluador, fijar_opciones
from heliora.matlab.biblioteca.polinomios import _real, _vector
from heliora.matlab.biblioteca.sistema import _avisar
from heliora.matlab.valores import ErrorMatlab, Estructura, normalizar

_OPCIONES = {n.lower(): n for n in ("RelTol", "AbsTol", "MaxStep", "InitialStep", "Refine", "Events", "Jacobian")}


@matlab("odeset")
def odeset(*args):
    """Opciones de los solvers: `odeset('RelTol', 1e-6, ...)`, `odeset(anteriores, 'Nombre', valor, ...)`.

    Solo contiene los campos que se han fijado; MATLAB devuelve además los demás, vacíos.

    Raises:
        ErrorMatlab: `faltan_argumentos` si un nombre no tiene valor y `no_admitido` si la opción no existe aquí.
    """
    return fijar_opciones("odeset", args, _OPCIONES)


def _leer_opciones(opciones, n):
    """Valida la estructura de opciones de un sistema de `n` ecuaciones y omite los campos vacíos."""
    if isinstance(opciones, np.ndarray) and opciones.size == 0:
        return {}
    if not isinstance(opciones, dict):
        raise ErrorMatlab("tipo", "The options argument must be a structure created with odeset.")
    leidas = {}
    for campo, valor in opciones.items():
        if campo not in _OPCIONES.values():
            raise ErrorMatlab("no_admitido", f"Option '{campo}' is not supported.")
        if isinstance(valor, np.ndarray) and valor.size == 0:
            continue
        if campo in ("RelTol", "MaxStep", "InitialStep", "Refine"):
            valor = _real(valor, campo)
        elif campo == "AbsTol":
            valor = _vector(valor, campo)
            if valor.size not in (1, n):
                raise ErrorMatlab("dimensiones", f"AbsTol must be a scalar or a vector of length {n}.")
        if campo not in ("Events", "Jacobian") and not np.all(np.asarray(valor) > 0):
            raise ErrorMatlab("dominio", f"{campo} must be positive.")
        leidas[campo] = valor
    return leidas


class _Compleja(Exception):
    """La derivada de un estado real es compleja: hay que integrar de nuevo con un estado complejo."""


def _columna(y):
    """Copia de un estado como columna MATLAB: el solver reutiliza su memoria."""
    return normalizar(np.array(y).reshape(-1, 1))


def _derivada(f, n):
    """Adapta `f(t, y)` de MATLAB a la forma de SciPy y comprueba que devuelve una columna de `n` elementos."""

    def derivada(t, y):
        """Derivada del estado en `t`."""
        m = numerico(f(float(t), _columna(y))[0])
        if m.shape != (n, 1):
            if m.size == n:
                raise ErrorMatlab("dimensiones", "The ODE function must return a column vector.")
            raise ErrorMatlab("dimensiones", f"The ODE function returns a vector of length {m.size}, but the length of the "
                                             f"initial conditions vector is {n}.")
        if np.iscomplexobj(m) and not np.iscomplexobj(y):
            raise _Compleja
        return m[:, 0].copy()

    return derivada


class _Eventos:
    """Sucesos `[valor, terminal, sentido] = eventos(t, y)`: detecta los cruces por cero de cada paso."""

    def __init__(self, funcion, t0, y0):
        """Evalúa los sucesos en el instante inicial, que nunca cuenta como cruce."""
        self.funcion = funcion
        self.valor, *_ = self.evaluar(t0, y0)
        self.hallados = []

    def evaluar(self, t, y):
        """Valores, terminales y sentidos en un instante, como vectores de igual longitud."""
        r = [numerico(v).ravel(order="F").real for v in self.funcion(float(t), _columna(y), nargout=3)]
        if len({v.size for v in r}) != 1:
            raise ErrorMatlab("dimensiones", "The event function must return three vectors of the same length.")
        return r

    def paso(self, t0, t1, y1, densa):
        """Anota los cruces del paso [t0, t1] y devuelve el instante del primer suceso terminal, o None."""
        previo, (valor, terminal, sentido) = self.valor, self.evaluar(t1, y1)
        self.valor = valor
        cruces = []
        for i in np.flatnonzero((previo != 0) & (np.sign(previo) * np.sign(valor) <= 0) & (sentido * (valor - previo) >= 0)):
            def g(t, i=i):
                """Valor del suceso dentro del paso; en los extremos, el ya calculado."""
                return previo[i] if t == t0 else valor[i] if t == t1 else self.evaluar(t, densa(t))[0][i]
            cruces.append((scipy.optimize.brentq(g, t0, t1, xtol=max(4e-16 * max(abs(t0), abs(t1)), 1e-300), rtol=8.9e-16), i))
        for t, i in sorted(cruces, key=lambda c: abs(c[0] - t0)):
            self.hallados.append((t, densa(t), i + 1.0))
            if terminal[i]:
                return t
        return None

    def salidas(self):
        """Matrices `te` (columna), `ye` (una fila por suceso) e `ie` (columna)."""
        if not self.hallados:
            return np.zeros((0, 0)), np.zeros((0, 0)), np.zeros((0, 0))
        t, y, i = zip(*self.hallados)
        return np.array(t).reshape(-1, 1), np.array(y), np.array(i).reshape(-1, 1)


def _resolver(nombre, clase, refinar, f, tspan, y0, opciones, nargout, compleja=False):
    """Integra y' = f(t, y) y devuelve las salidas de los solvers de MATLAB.

    Args:
        nombre: nombre MATLAB del solver.
        clase: `OdeSolver` de SciPy.
        refinar: puntos de salida por paso cuando `tspan` solo tiene los extremos.
        f: función `f(t, y)`.
        tspan: [t0 tf] o la lista de instantes de salida.
        y0: condiciones iniciales.
        opciones: estructura de `odeset`.
        nargout: salidas pedidas; con 0 dibuja la solución y con 1 devuelve la estructura solución.
        compleja: integra con un estado complejo aunque `y0` sea real.
    """
    if nargout > 5:
        raise ErrorMatlab("demasiadas_salidas", "Too many output arguments.")
    instantes = _vector(tspan, nombre)
    if instantes.size < 2 or np.iscomplexobj(instantes) or not np.isfinite(instantes).all():
        raise ErrorMatlab("dominio", f"{nombre}: tspan must have at least two finite real elements.")
    t0, tf = float(instantes[0]), float(instantes[-1])
    signo = 1.0 if tf > t0 else -1.0
    if not (signo * np.diff(instantes) > 0).all():
        raise ErrorMatlab("dominio", f"{nombre}: the entries in tspan must strictly increase or decrease.")
    y0 = numerico(y0).ravel(order="F")
    if y0.size == 0:
        raise ErrorMatlab("dimensiones", f"{nombre}: the initial conditions must not be empty.")
    y0 = y0.astype(complex if compleja or np.iscomplexobj(y0) else float)
    op = _leer_opciones(opciones, y0.size)
    derivada = _derivada(evaluador(f), y0.size)
    # Con una derivada inicial no finita, el tamaño del primer paso es NaN y la integración no terminaría.
    if not np.isfinite(y0).all() or not np.isfinite(derivada(t0, y0)).all():
        raise ErrorMatlab("dominio", f"{nombre}: the initial conditions and the derivative at the initial time must be finite.")
    extra = {}
    if "Jacobian" in op and clase is scipy.integrate.BDF:
        if isinstance(op["Jacobian"], (np.ndarray, float)):
            extra["jac"] = numerico(op["Jacobian"])
        else:
            jacobiano = evaluador(op["Jacobian"])
            extra["jac"] = lambda t, y: numerico(jacobiano(float(t), _columna(y))[0]).copy()
    abstol = op.get("AbsTol", np.array([1e-6]))
    solver = clase(derivada, t0, y0, tf, rtol=max(op.get("RelTol", 1e-3), 2.3e-14),
                   atol=abstol if abstol.size > 1 else float(abstol[0]),
                   max_step=op.get("MaxStep", 0.1 * abs(tf - t0)),
                   first_step=min(op["InitialStep"], abs(tf - t0)) if "InitialStep" in op else None, **extra)
    eventos = _Eventos(evaluador(op["Events"]), t0, y0) if "Events" in op else None
    # La estructura solución guarda los pasos naturales; las matrices, los instantes pedidos o cada paso refinado.
    pedidos = instantes[1:] if instantes.size > 2 and nargout != 1 else None
    partes = 1 if nargout == 1 else int(op.get("Refine", refinar))
    ts, ys = [t0], [y0]
    while solver.status == "running":
        try:
            solver.step()
        except (ValueError, np.linalg.LinAlgError):
            # Un estado no finito hace fallar el álgebra lineal del método implícito.
            solver.status = "failed"
        if solver.status == "failed":
            _avisar(f"MATLAB:{nombre}:IntegrationTolNotMet",
                    f"Failure at t={solver.t:e}. Unable to meet integration tolerances without reducing the step size below "
                    "the smallest value allowed.")
            break
        densa = solver.dense_output()
        corte = eventos.paso(solver.t_old, solver.t, solver.y, densa) if eventos else None
        fin = solver.t if corte is None else corte
        if pedidos is not None:
            dentro = signo * pedidos <= signo * fin
            puntos, pedidos = pedidos[dentro], pedidos[~dentro]
        else:
            puntos = solver.t_old + (fin - solver.t_old) * np.arange(1, partes + 1) / partes
            puntos[-1] = fin
        if corte is not None and (puntos.size == 0 or puntos[-1] != corte):
            puntos = np.append(puntos, corte)
        for t in puntos:
            ts.append(float(t))
            ys.append(np.array(solver.y if t == solver.t else densa(t)))
        if corte is not None:
            break
    t, y = np.array(ts).reshape(-1, 1), np.array(ys)
    sucesos = eventos.salidas() if eventos else (np.zeros((0, 0)),) * 3
    if nargout == 0:
        REGISTRO["plot"](normalizar(t), normalizar(y), "-o")
        return None
    if nargout == 1:
        sol = Estructura(solver=nombre, x=normalizar(t.T), y=normalizar(y.T))
        if eventos:
            sol.update(xe=normalizar(sucesos[0].T), ye=normalizar(sucesos[1].T), ie=normalizar(sucesos[2].T))
        return sol
    return tuple(normalizar(v) for v in (t, y, *sucesos)[:nargout])


def _registrar(nombre, clase, refinar, descripcion):
    """Registra un solver con su método de SciPy."""

    def solver(f, tspan, y0, opciones=None, nargout=1):
        """Resuelve un problema de valor inicial."""
        opciones = Estructura() if opciones is None else opciones
        try:
            return _resolver(nombre, clase, refinar, f, tspan, y0, opciones, nargout)
        except _Compleja:
            return _resolver(nombre, clase, refinar, f, tspan, y0, opciones, nargout, compleja=True)

    solver.__doc__ = f"""{descripcion}

    `[t, y] = {nombre}(f, [t0 tf], y0)` da una fila de `y` por instante; con más de dos instantes en el segundo
    argumento, solo esos. `[t, y, te, ye, ie]` añade los sucesos de la opción `Events`; `sol = {nombre}(...)`
    devuelve una estructura con `x` e `y` por columnas, y sin salidas se dibuja la solución. Los pasos no
    coinciden con los de MATLAB, que controla el error de otra forma.

    Raises:
        ErrorMatlab: `dimensiones`, `dominio`, `tipo` o `no_admitido` según el argumento no válido.
    """
    matlab(nombre, nargout=True)(solver)


_registrar("ode45", scipy.integrate.RK45, 4, "Ecuaciones no rígidas: Dormand-Prince de orden 5(4).")
_registrar("ode23", scipy.integrate.RK23, 1, "Ecuaciones no rígidas con poca precisión: Bogacki-Shampine de orden 3(2).")
_registrar("ode15s", scipy.integrate.BDF, 1, "Ecuaciones rígidas: fórmulas de diferenciación de orden variable, de 1 a 5.")
