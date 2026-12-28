"""Raíces, mínimos y ajuste: `fzero`, `fminsearch`, `fmincon`, `fsolve`, `lsqcurvefit`, `linprog` y familia."""
from __future__ import annotations

import math
import warnings

import numpy as np
import scipy.linalg
import scipy.optimize

from heliora.matlab.biblioteca.base import matlab, numerico
from heliora.matlab.biblioteca.celdas import evaluador, fijar_opciones
from heliora.matlab.biblioteca.lineal import _salidas
from heliora.matlab.biblioteca.polinomios import _real
from heliora.matlab.contexto import ceder
from heliora.matlab.valores import ErrorMatlab, Estructura, normalizar

# Nombres de `optimset` y `optimoptions` y el ajuste que representan.
_AJUSTES = {"TolX": "xtol", "StepTolerance": "xtol", "TolFun": "ftol", "FunctionTolerance": "ftol", "OptimalityTolerance": "ftol",
            "MaxIter": "iteraciones", "MaxIterations": "iteraciones", "MaxFunEvals": "evaluaciones",
            "MaxFunctionEvaluations": "evaluaciones"}
# Opciones que no cambian el problema: se aceptan y no tienen efecto. Las derivadas se calculan siempre por diferencias.
_SIN_EFECTO = ("Display", "Algorithm", "GradObj", "GradConstr", "Jacobian", "SpecifyObjectiveGradient",
               "SpecifyConstraintGradient", "UseParallel", "FunValCheck", "Diagnostics", "LargeScale")
_NOMBRES = {n.lower(): n for n in (*_AJUSTES, *_SIN_EFECTO)}
_SOLVERS = ("fzero", "fminsearch", "fminbnd", "fminunc", "fmincon", "fsolve", "lsqnonlin", "lsqcurvefit", "linprog", "quadprog")


@matlab("optimset")
def optimset(*args):
    """Opciones de optimización: `optimset('TolX', 1e-8, ...)` o `optimset(anteriores, 'Nombre', valor, ...)`.

    Solo contiene los campos que se han fijado. `optimset('fzero')` devuelve una estructura vacía, que equivale
    a los valores por omisión.

    Raises:
        ErrorMatlab: `faltan_argumentos` si un nombre no tiene valor y `no_admitido` si la opción no existe aquí.
    """
    if len(args) == 1 and type(args[0]) is str and args[0] in _SOLVERS:
        return Estructura()
    return fijar_opciones("optimset", args, _NOMBRES)


@matlab("optimoptions")
def optimoptions(solver, *args):
    """Opciones de un solver: `optimoptions('fmincon', 'StepTolerance', 1e-8, ...)`; devuelve la misma estructura que `optimset`.

    Raises:
        ErrorMatlab: `no_definido` si el solver no existe y los de `optimset`.
    """
    if isinstance(solver, dict):
        return fijar_opciones("optimoptions", (solver, *args), _NOMBRES)
    nombre = solver if type(solver) is str else getattr(solver, "texto", "").lstrip("@")
    if nombre not in _SOLVERS:
        raise ErrorMatlab("no_definido", f"optimoptions: '{nombre}' is not a supported solver.")
    return fijar_opciones("optimoptions", args, _NOMBRES)


def _vacio(x):
    """Indica si un argumento se omitió o es la matriz vacía."""
    return x is None or isinstance(x, np.ndarray) and x.size == 0


def _leer_opciones(opciones):
    """Ajustes numéricos de una estructura de opciones, por nombre interno.

    Raises:
        ErrorMatlab: `tipo` si no es una estructura; `no_admitido` si contiene un campo desconocido; `dominio` si
            un valor no es positivo.
    """
    if _vacio(opciones):
        return {}
    if not isinstance(opciones, dict):
        raise ErrorMatlab("tipo", "The options argument must be a structure created with optimset or optimoptions.")
    leidas = {}
    for campo, valor in opciones.items():
        nombre = _NOMBRES.get(campo.lower())
        if nombre is None:
            raise ErrorMatlab("no_admitido", f"Option '{campo}' is not supported.")
        if nombre in _AJUSTES and not _vacio(valor):
            valor = _real(valor, campo)
            if not valor > 0:
                raise ErrorMatlab("dominio", f"{campo} must be positive.")
            leidas[_AJUSTES[nombre]] = valor
    return leidas


def _tope(op, clave, defecto):
    """Límite entero de iteraciones o evaluaciones; `Inf` equivale a uno inalcanzable."""
    return int(min(op.get(clave, defecto), 1e9))


class _ValorComplejo(ErrorMatlab):
    """La función del usuario devolvió un valor complejo."""


class _Problema:
    """Función del usuario sobre un vector plano, con la forma de `x0`, el número de evaluaciones y las salidas."""

    def __init__(self, f, x0):
        """Prepara la función y el punto inicial.

        Raises:
            ErrorMatlab: `dominio` si `x0` está vacío, es complejo o no es finito.
        """
        self.f = evaluador(f)
        x0 = numerico(x0)
        if x0.size == 0 or np.iscomplexobj(x0) or not np.isfinite(x0).all():
            raise ErrorMatlab("dominio", "The initial point must be a nonempty array of finite real values.")
        self.forma = x0.shape
        self.x0 = x0.ravel(order="F").copy()
        self.evaluaciones = 0

    def valor(self, x):
        """Copia de un punto con la forma MATLAB de `x0`: los algoritmos reutilizan su memoria."""
        return normalizar(np.array(x, dtype=float).reshape(self.forma, order="F"))

    def matriz(self, x, *args):
        """Valor de la función en `x` como matriz real nueva."""
        self.evaluaciones += 1
        y = numerico(self.f(self.valor(x), *args)[0])
        if np.iscomplexobj(y):
            raise _ValorComplejo("dominio", "The function returned a complex value.")
        return y.copy()

    def escalar(self, x):
        """Valor de una función objetivo escalar."""
        y = self.matriz(x)
        if y.size != 1:
            raise ErrorMatlab("dimensiones", "The objective function must return a scalar value.")
        return float(y[0, 0])

    def informe(self, iteraciones, algoritmo, mensaje):
        """Estructura `output`."""
        return Estructura(iterations=float(iteraciones), funcCount=float(self.evaluaciones), algorithm=algoritmo,
                          message=str(mensaje))


def _minimizar(*args, **opciones):
    """`scipy.optimize.minimize` sin avisos en la consola del motor: el resultado ya informa de los fallos."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return scipy.optimize.minimize(*args, **opciones)


# -- una variable ---------------------------------------------------------------------------------------


class _Abandono(Exception):
    """La búsqueda de un cambio de signo no puede seguir; lleva el `exitflag` de `fzero`."""


def _cambio_de_signo(f, x0):
    """Busca alrededor de `x0`, en pasos crecientes, un intervalo con cambio de signo.

    Raises:
        _Abandono: con -3 si la función deja de ser finita, -4 si da un valor complejo y -6 si no hay cambio.
    """
    f0 = f(x0)
    if f0 == 0:
        return x0, x0

    def probar(x):
        """Indica si la función tiene en `x` el signo contrario al inicial."""
        if not math.isfinite(x):
            raise _Abandono(-6.0)
        try:
            y = f(x)
        except _ValorComplejo:
            raise _Abandono(-4.0) from None
        if not math.isfinite(y):
            raise _Abandono(-3.0)
        return (y > 0) != (f0 > 0)

    paso = x0 / 50 if x0 else 1 / 50
    while True:
        paso *= math.sqrt(2)
        if probar(x0 - paso):
            return x0 - paso, x0
        if probar(x0 + paso):
            return x0, x0 + paso


@matlab("fzero", nargout=True)
def fzero(f, x0, opciones=None, nargout=1):
    """Raíz de una función de una variable.

    `[x, fval, exitflag, output] = fzero(f, x0, opciones)`.

    `x0` es un punto, alrededor del que se busca un cambio de signo, o un intervalo que lo contiene. Si no lo
    encuentra, `x` es NaN y `exitflag` -3 (valor no finito), -4 (valor complejo) o -6; si converge a una
    singularidad, `exitflag` es -5.

    Raises:
        ErrorMatlab: `dominio` si la función no es finita en el punto inicial o no cambia de signo en el intervalo dado.
    """
    op, inicio = _leer_opciones(opciones), numerico(x0)
    if inicio.size not in (1, 2):
        raise ErrorMatlab("dimensiones", "fzero: the second argument must be of length 1 or 2.")
    problema = _Problema(f, x0)
    problema.forma = (1, 1)
    vistos = {}

    def g(x):
        """Valor de la función; guarda los ya calculados."""
        if x not in vistos:
            vistos[x] = problema.escalar(x)
        return vistos[x]

    if inicio.size == 2:
        a, b = sorted(float(v) for v in problema.x0)
        if not math.isfinite(g(a)) or not math.isfinite(g(b)):
            raise ErrorMatlab("dominio", "fzero: function values at the interval endpoints must be finite and real.")
        if g(a) * g(b) > 0:
            raise ErrorMatlab("dominio", "fzero: function values at the interval endpoints must differ in sign.")
        intervalo = (a, b)
    else:
        if not math.isfinite(g(float(problema.x0[0]))):
            raise ErrorMatlab("dominio", "fzero: function value at starting guess must be finite and real.")
        try:
            intervalo = _cambio_de_signo(g, float(problema.x0[0]))
        except _Abandono as e:
            salida = problema.informe(0, "bisection, interpolation", "No sign change was found.")
            return _salidas((math.nan, math.nan, e.args[0], salida), nargout)
    def finita(x):
        """Valor de la función en la búsqueda de la raíz, que no puede seguir desde un NaN."""
        if math.isnan(g(x)):
            raise ErrorMatlab("dominio", f"fzero: the function value at {x:g} is NaN.")
        return g(x)

    a, b = intervalo
    x, vueltas = a, 0
    if a != b:
        x, r = scipy.optimize.brentq(finita, a, b, xtol=op.get("xtol", 2.3e-16), rtol=8.9e-16,
                                     maxiter=_tope(op, "iteraciones", 1000), full_output=True, disp=False)
        vueltas = r.iterations
        if not r.converged:
            return _salidas((x, g(x), 0.0, problema.informe(vueltas, "bisection, interpolation", r.flag)), nargout)
    singular = abs(g(x)) > max(abs(g(a)), abs(g(b)))
    mensaje = "The function may have a singular point." if singular else "Zero found."
    return _salidas((x, g(x), -5.0 if singular else 1.0, problema.informe(vueltas, "bisection, interpolation", mensaje)), nargout)


@matlab("fminbnd", nargout=True)
def fminbnd(f, a, b, opciones=None, nargout=1):
    """Mínimo de una función de una variable en [a, b].

    `[x, fval, exitflag, output] = fminbnd(f, a, b, opciones)`.

    Raises:
        ErrorMatlab: `dominio` si los límites no son finitos.
    """
    op, a, b = _leer_opciones(opciones), _real(a, "x1"), _real(b, "x2")
    if not (math.isfinite(a) and math.isfinite(b)):
        raise ErrorMatlab("dominio", "fminbnd: the bounds must be finite.")
    if a > b:
        vacia = np.zeros((0, 0))
        return _salidas((vacia, vacia, -2.0, Estructura(iterations=0.0, funcCount=0.0, message="The bounds are inconsistent.")), nargout)
    problema = _Problema(f, a)
    r = scipy.optimize.minimize_scalar(problema.escalar, bounds=(a, b), method="bounded",
                                       options={"xatol": op.get("xtol", 1e-4), "maxiter": _tope(op, "iteraciones", 500)})
    salida = problema.informe(r.nit, "golden section search, parabolic interpolation", r.message)
    return _salidas((float(r.x), float(r.fun), float(bool(r.success)), salida), nargout)


# -- varias variables -----------------------------------------------------------------------------------


@matlab("fminsearch", nargout=True)
def fminsearch(f, x0, opciones=None, nargout=1):
    """Mínimo sin derivadas (Nelder-Mead).

    `[x, fval, exitflag, output] = fminsearch(f, x0, opciones)`.
    """
    op, problema = _leer_opciones(opciones), _Problema(f, x0)
    n = problema.x0.size
    r = _minimizar(problema.escalar, problema.x0, method="Nelder-Mead",
                   options={"xatol": op.get("xtol", 1e-4), "fatol": op.get("ftol", 1e-4),
                            "maxiter": _tope(op, "iteraciones", 200 * n), "maxfev": _tope(op, "evaluaciones", 200 * n)})
    salida = problema.informe(r.nit, "Nelder-Mead simplex direct search", r.message)
    return _salidas((problema.valor(r.x), float(r.fun), float(bool(r.success)), salida), nargout)


@matlab("fminunc", nargout=True)
def fminunc(f, x0, opciones=None, nargout=1):
    """Mínimo sin restricciones (BFGS).

    `[x, fval, exitflag, output, grad, hessian] = fminunc(f, x0, opciones)`.
    """
    op, problema = _leer_opciones(opciones), _Problema(f, x0)
    n = problema.x0.size
    r = _minimizar(problema.escalar, problema.x0, method="BFGS",
                   options={"gtol": op.get("ftol", 1e-6), "maxiter": _tope(op, "iteraciones", 400), "xrtol": op.get("xtol", 0)})
    # Con estado 2 la búsqueda no puede mejorar el punto por la precisión de las diferencias: en MATLAB, 5.
    marca = {0: 1.0, 1: 0.0, 2: 5.0}.get(r.status, -1.0) if math.isfinite(r.fun) and r.fun > -1e20 else -3.0
    hessiana = np.linalg.pinv(r.hess_inv) if nargout > 5 else np.zeros((n, n))
    salida = problema.informe(r.nit, "quasi-newton", r.message)
    return _salidas((problema.valor(r.x), float(r.fun), marca, salida, r.jac.reshape(-1, 1), hessiana), nargout)


def _sin_nan(v, nombre, finitos=False):
    """Devuelve los datos de un problema tras comprobar que no contienen NaN ni, si se pide, infinitos."""
    if np.isnan(v).any() or finitos and np.isinf(v).any():
        raise ErrorMatlab("dominio", f"{nombre} must not contain NaN{' or Inf' if finitos else ''}.")
    return v


def _limites(lb, ub, n):
    """Límites como vectores de `n` elementos; los que faltan son infinitos.

    Raises:
        ErrorMatlab: `dimensiones` si hay más límites que variables y `dominio` si alguno es NaN.
    """
    r = []
    for limite, relleno in ((lb, -math.inf), (ub, math.inf)):
        v = np.full(n, relleno)
        if not _vacio(limite):
            dado = numerico(limite).ravel(order="F")
            if dado.size > n:
                raise ErrorMatlab("dimensiones", "The bounds have more elements than the number of variables.")
            v[:dado.size] = _sin_nan(dado, "The bounds")
        r.append(v)
    return r


def _lineales(a, b, n, nombre):
    """Restricciones lineales `a·x` frente a `b` como matriz m×n y vector de m, sin las desigualdades de límite infinito.

    Raises:
        ErrorMatlab: `dimensiones` si los tamaños no son coherentes y `dominio` si los datos no son finitos.
    """
    if _vacio(a) and _vacio(b):
        return np.zeros((0, n)), np.zeros(0)
    if _vacio(a) or _vacio(b):
        raise ErrorMatlab("dimensiones", f"The matrix and the vector of the {nombre} constraints must be given together.")
    a, b = numerico(a), numerico(b).ravel(order="F")
    if a.shape != (b.size, n):
        raise ErrorMatlab("dimensiones", f"The {nombre} constraints must have {n} columns and as many rows as the vector.")
    hay = b != math.inf if nombre == "inequality" else slice(None)
    a, b = a[hay], b[hay]
    return _sin_nan(a, "The constraints", True).copy(), _sin_nan(b, "The constraints", True).copy()


@matlab("fmincon", nargout=True)
def fmincon(f, x0, a=None, b=None, aeq=None, beq=None, lb=None, ub=None, nolineal=None, opciones=None, nargout=1):
    """Mínimo con restricciones (SQP).

    `[x, fval, exitflag, output] = fmincon(f, x0, A, b, Aeq, beq, lb, ub, nonlcon, opciones)`.

    Minimiza `f(x)` con A·x ≤ b, Aeq·x = beq, lb ≤ x ≤ ub y, si `[c, ceq] = nonlcon(x)`, c ≤ 0 y ceq = 0. Los
    argumentos vacíos se omiten.

    Raises:
        ErrorMatlab: `dimensiones` si las restricciones no son coherentes con `x0`.
    """
    op, problema = _leer_opciones(opciones), _Problema(f, x0)
    n = problema.x0.size
    a, b = _lineales(a, b, n, "inequality")
    aeq, beq = _lineales(aeq, beq, n, "equality")
    lb, ub = _limites(lb, ub, n)
    restricciones = []
    if b.size:
        restricciones.append({"type": "ineq", "fun": lambda x: b - a @ x, "jac": lambda x: -a})
    if beq.size:
        # El algoritmo no admite igualdades repetidas: se usa una base ortonormal de sus filas.
        u, s, vt = np.linalg.svd(aeq, full_matrices=False)
        k = s > 1e-12 * s.max()
        base, valores = vt[k], (u.T @ beq)[k] / s[k]
        restricciones.append({"type": "eq", "fun": lambda x: base @ x - valores, "jac": lambda x: base})
    violacion_nolineal = None
    if not _vacio(nolineal):
        g = evaluador(nolineal)

        def curvas(x):
            """Valores de `c` y `ceq` como vectores."""
            return [numerico(v).ravel(order="F").copy() for v in g(problema.valor(x), nargout=2)]

        restricciones.append({"type": "ineq", "fun": lambda x: -curvas(x)[0]})
        restricciones.append({"type": "eq", "fun": lambda x: curvas(x)[1]})

        def violacion_nolineal(x):
            """Mayor incumplimiento de las restricciones no lineales."""
            c, ceq = curvas(x)
            return max(c.max(initial=0.0), np.abs(ceq).max(initial=0.0))

    if (lb > ub).any():
        salida = problema.informe(0, "sqp", "The lower bounds exceed the upper bounds.")
        return _salidas((problema.valor(problema.x0), problema.escalar(problema.x0), -2.0, salida), nargout)
    inicio = np.clip(problema.x0, lb, ub)

    def pendiente(x):
        """Mayor derivada del objetivo en valor absoluto, y al menos 1, por diferencias centradas dentro de los límites."""
        paso, mayor = 6e-6 * np.maximum(1.0, np.abs(x)), 1.0
        for i in np.flatnonzero(lb < ub):
            menos, mas = x.copy(), x.copy()
            menos[i], mas[i] = max(x[i] - paso[i], lb[i]), min(x[i] + paso[i], ub[i])
            try:
                derivada = abs((problema.escalar(mas) - problema.escalar(menos)) / (mas[i] - menos[i]))
            except _ValorComplejo:
                # El punto está en el borde del dominio de la función: esa variable no interviene en la escala.
                continue
            mayor = max(mayor, derivada) if math.isfinite(derivada) else mayor
        return mayor

    # La búsqueda falla si el gradiente es enorme frente a las restricciones, así que el objetivo se divide por
    # él. Al hacerlo la tolerancia se relaja: se repite desde el punto hallado mientras el gradiente baje. Las
    # repeticiones usan diferencias centradas: con curvaturas dispares, el error de las progresivas supera al
    # gradiente que queda.
    escala, diferencias, r = pendiente(inicio), "2-point", None
    if (lb == ub).all():
        r = scipy.optimize.OptimizeResult(x=inicio, fun=0.0, status=0, nit=0, message="All the variables are fixed.")
    while r is None or diferencias == "3-point":
        previo = r
        try:
            r = _minimizar(lambda x, escala=escala: problema.escalar(x) / escala, inicio, jac=diferencias, method="SLSQP",
                           bounds=list(zip(lb, ub)), constraints=restricciones,
                           options={"ftol": min(op.get("ftol", 1e-10), 1e-8), "maxiter": _tope(op, "iteraciones", 400)})
        except _ValorComplejo:
            if previo is None:
                raise
            r = previo
            break
        if escala == 1 or r.status not in (0, 8) or not np.isfinite(r.x).all():
            break
        inicio, previa = np.clip(r.x, lb, ub), escala
        escala, diferencias = pendiente(inicio), "3-point"
        if escala > previa / 10:
            escala = previa
            break
    x = np.clip(r.x, lb, ub)
    incumple = max((a @ x - b).max(initial=0.0), np.abs(aeq @ x - beq).max(initial=0.0),
                   violacion_nolineal(x) if violacion_nolineal else 0.0)
    if not incumple <= 1e-6 * max(1.0, np.abs(x).max()):
        marca = -2.0
    elif not math.isfinite(r.fun) or r.fun * escala < -1e20:
        marca = -3.0
    else:
        # Estado 8: la búsqueda no puede mejorar un punto factible, por la precisión de las diferencias.
        marca = {0: 1.0, 9: 0.0, 8: 2.0}.get(r.status, -2.0)
    return _salidas((problema.valor(x), problema.escalar(x), marca, problema.informe(r.nit, "sqp", r.message)), nargout)


# -- sistemas y mínimos cuadrados -----------------------------------------------------------------------


@matlab("fsolve", nargout=True)
def fsolve(f, x0, opciones=None, nargout=1):
    """Solución de `F(x) = 0`.

    `[x, fval, exitflag, output, jacobian] = fsolve(f, x0, opciones)`.

    `exitflag` es -2 si el punto final no anula la función.
    """
    op, problema = _leer_opciones(opciones), _Problema(f, x0)
    n = problema.x0.size
    y0 = problema.matriz(problema.x0)
    xtol = op.get("xtol", 1.49e-8)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if y0.size == n:
            r = scipy.optimize.root(lambda x: problema.matriz(x).ravel(order="F"), problema.x0, method="hybr",
                                    options={"xtol": xtol, "maxfev": _tope(op, "evaluaciones", 200 * (n + 1))})
        else:
            r = scipy.optimize.least_squares(lambda x: problema.matriz(x).ravel(order="F"), problema.x0, xtol=xtol,
                                             max_nfev=_tope(op, "evaluaciones", 100 * n))
    valor = problema.matriz(r.x)
    if r.status == (2 if y0.size == n else 0):
        marca = 0.0
    else:
        marca = 1.0 if float((valor**2).sum()) < math.sqrt(op.get("ftol", 1e-6)) else -2.0
    jacobiano = np.zeros((y0.size, n))
    if nargout > 4:
        jacobiano = scipy.optimize.approx_fprime(r.x, lambda x: problema.matriz(x).ravel(order="F")).reshape(y0.size, n)
    salida = problema.informe(getattr(r, "nit", None) or getattr(r, "njev", 0), "trust-region-dogleg", r.message)
    return _salidas((problema.valor(r.x), valor, marca, salida, jacobiano), nargout)


def _minimos_cuadrados(problema, residuos, forma, lb, ub, op, nargout):
    """Núcleo de `lsqnonlin` y `lsqcurvefit`: minimiza la suma de cuadrados de `residuos(x)`."""
    n = problema.x0.size
    lb, ub = _limites(lb, ub, n)
    if (lb > ub).any():
        vacia = np.zeros((0, 0))
        salida = problema.informe(0, "trust-region-reflective", "The lower bounds exceed the upper bounds.")
        return _salidas((problema.valor(problema.x0), vacia, vacia, -2.0, salida), nargout)
    # Una variable con los dos límites iguales no es admisible para el algoritmo: se aparta y se deja fija.
    libres = lb < ub
    x = np.clip(problema.x0, lb, ub)

    def completo(z):
        """Punto con las variables fijas en su sitio."""
        y = x.copy()
        y[libres] = z
        return y

    inicial = residuos(x)
    if not np.isfinite(inicial).all():
        raise ErrorMatlab("dominio", "The function returned a NaN or Inf value at the initial point.")
    marca, vueltas, mensaje = 1.0, 0, "The initial point is a solution."
    if libres.any() and inicial.any():
        # El algoritmo apenas avanza desde un punto situado en un límite: en ese caso se prueba también a empezar
        # dentro, y vale el mejor de los dos resultados.
        inicios, ancho = [x[libres]], np.minimum(ub - lb, 2.0)
        pegada = libres & (np.minimum(x - lb, ub - x) < 1e-6 * np.maximum(1.0, np.abs(x)))
        if pegada.any():
            dentro = np.where(pegada, np.where(x - lb <= ub - x, lb + ancho / 2, ub - ancho / 2), x)
            try:
                if np.isfinite(residuos(dentro)).all():
                    inicios.append(dentro[libres])
            except _ValorComplejo:
                pass
        r = min((scipy.optimize.least_squares(lambda z: residuos(completo(z)), z0, bounds=(lb[libres], ub[libres]),
                                              xtol=op.get("xtol", 1e-10), ftol=op.get("ftol", 1e-10), gtol=1e-12, x_scale="jac",
                                              max_nfev=_tope(op, "iteraciones", op.get("evaluaciones", 400))) for z0 in inicios),
                key=lambda r: r.cost)
        x = completo(r.x)
        # Los estados de SciPy (1 gradiente, 2 función, 3 paso) son los exitflag 1, 3 y 2 de MATLAB.
        marca, vueltas, mensaje = {0: 0.0, 1: 1.0, 2: 3.0, 3: 2.0, 4: 3.0}.get(r.status, -1.0), r.njev, r.message
    final = residuos(x)
    salida = problema.informe(vueltas, "trust-region-reflective", mensaje)
    return _salidas((problema.valor(x), float(final @ final), final.reshape(forma, order="F"), marca, salida), nargout)


@matlab("lsqnonlin", nargout=True)
def lsqnonlin(f, x0, lb=None, ub=None, opciones=None, nargout=1):
    """Mínimos cuadrados no lineales.

    `[x, resnorm, residual, exitflag, output] = lsqnonlin(f, x0, lb, ub, opciones)`.
    """
    op, problema = _leer_opciones(opciones), _Problema(f, x0)
    forma = problema.matriz(problema.x0).shape
    return _minimos_cuadrados(problema, lambda x: problema.matriz(x).ravel(order="F"), forma, lb, ub, op, nargout)


@matlab("lsqcurvefit", nargout=True)
def lsqcurvefit(f, x0, xdata, ydata, lb=None, ub=None, opciones=None, nargout=1):
    """Ajuste de `f(x, xdata)` a `ydata` por mínimos cuadrados.

    `[x, resnorm, residual, exitflag, output] = lsqcurvefit(f, x0, xdata, ydata, lb, ub, opciones)`.

    Raises:
        ErrorMatlab: `dimensiones` si la función y los datos no tienen el mismo tamaño.
    """
    op, problema, y = _leer_opciones(opciones), _Problema(f, x0), numerico(ydata)

    def residuos(x):
        """Diferencia entre la función y los datos."""
        valor = problema.matriz(x, ceder(xdata))
        if valor.shape != y.shape:
            raise ErrorMatlab("dimensiones", "Function value and YDATA sizes are not equal.")
        return (valor - y).ravel(order="F")

    return _minimos_cuadrados(problema, residuos, y.shape, lb, ub, op, nargout)


# -- programación lineal y cuadrática -------------------------------------------------------------------


@matlab("linprog", nargout=True)
def linprog(f, a=None, b=None, aeq=None, beq=None, lb=None, ub=None, opciones=None, nargout=1):
    """Programación lineal.

    `[x, fval, exitflag, output] = linprog(f, A, b, Aeq, beq, lb, ub, opciones)`.

    Minimiza fᵀ·x con A·x ≤ b, Aeq·x = beq y lb ≤ x ≤ ub; sin límites, las variables son libres. Si no hay
    solución, `x` y `fval` son vacíos y `exitflag` es -2 (no factible) o -3 (no acotado).

    Raises:
        ErrorMatlab: `dimensiones` si los tamaños no son coherentes.
    """
    op, f = _leer_opciones(opciones), _sin_nan(numerico(f).ravel(order="F"), "f", True)
    a, b = _lineales(a, b, f.size, "inequality")
    aeq, beq = _lineales(aeq, beq, f.size, "equality")
    lb, ub = _limites(lb, ub, f.size)
    ajustes = {"maxiter": _tope(op, "iteraciones", 0)} if "iteraciones" in op else {}
    vacia = np.zeros((0, 0))
    if (lb > ub).any():
        return _salidas((vacia, vacia, -2.0, Estructura(iterations=0.0, algorithm="highs", message="Inconsistent bounds.")), nargout)
    r = scipy.optimize.linprog(f, a, b, aeq, beq, np.column_stack([lb, ub]), method="highs", options=ajustes)
    if r.status == 4 and "unbounded" in r.message.lower():
        # HiGHS puede no distinguir los dos casos: sin objetivo, el problema es factible o no lo es.
        r.status = 3 if scipy.optimize.linprog(0 * f, a, b, aeq, beq, np.column_stack([lb, ub]), method="highs").status == 0 else 2
    marca = {0: 1.0, 1: 0.0, 2: -2.0, 3: -3.0}.get(r.status, -4.0)
    salida = Estructura(iterations=float(r.nit), algorithm="highs", message=str(r.message))
    hay = r.x is not None and marca >= 0
    return _salidas((r.x.reshape(-1, 1) if hay else vacia, float(r.fun) if hay else vacia, marca, salida), nargout)


def _conjunto_activo(h, f, g, d, umbral, tope, ruido):
    """Mínimo de ½·yᵀ·h·y + fᵀ·y con g·y ≤ d, desde y = 0, que debe ser factible, por el método del conjunto activo.

    Args:
        h: matriz semidefinida positiva.
        f: término lineal.
        g: matriz de las desigualdades.
        d: límites de las desigualdades.
        umbral: curvatura por debajo de la cual una dirección se considera plana.
        tope: número máximo de iteraciones.
        ruido: error relativo admitido en los productos, del orden del redondeo.

    Returns:
        Punto, iteraciones y `exitflag`: 1 óptimo, 0 sin converger y -3 no acotado.
    """
    norma = np.linalg.norm(g, axis=1)
    g, d = g / norma[:, None], d / norma
    y, activas = np.zeros(f.size), []
    for vuelta in range(1, tope + 1):
        base = scipy.linalg.null_space(g[activas]) if activas else np.eye(f.size)
        pendiente = h @ y + f
        w, v = np.linalg.eigh(base.T @ h @ base)
        v = base @ v
        proyeccion = v.T @ pendiente
        plana = w <= umbral
        cero = ruido * np.abs(v[:, plana]).T @ (np.abs(h) @ np.abs(y) + np.abs(f))
        # Sin curvatura el objetivo baja en línea recta hasta la primera desigualdad; con ella, hasta el mínimo.
        recta = bool((np.abs(proyeccion[plana]) > cero).any())
        paso = -v[:, plana] @ proyeccion[plana] if recta else -v[:, ~plana] @ (proyeccion[~plana] / w[~plana])
        avance = g @ paso
        avance[activas] = 0
        cerca = np.flatnonzero(avance > 1e-12 * np.linalg.norm(paso))
        margen = np.maximum(d[cerca] - g[cerca] @ y, 0) / avance[cerca]
        tramo = margen.min(initial=math.inf)
        if recta and math.isinf(tramo):
            return y, vuelta, -3.0
        if recta or tramo < 1:
            y = y + tramo * paso
            activas.append(int(cerca[margen.argmin()]))
            continue
        y = y + paso
        if not activas:
            return y, vuelta, 1.0
        pendiente = h @ y + f
        inversa = np.linalg.pinv(g[activas].T)
        multiplicadores = -inversa @ pendiente
        multiplicadores[np.abs(multiplicadores) <= ruido * np.abs(inversa) @ (np.abs(h) @ np.abs(y) + np.abs(f))] = 0
        if multiplicadores.min() >= 0:
            return y, vuelta, 1.0
        # Mientras no haya muchas vueltas sale la peor; después, la de menor índice, que evita los ciclos.
        sobrantes = [k for k, u in enumerate(multiplicadores) if u < 0]
        activas.pop(int(multiplicadores.argmin()) if vuelta < tope / 2 else min(sobrantes, key=activas.__getitem__))
    return y, tope, 0.0


@matlab("quadprog", nargout=True)
def quadprog(h, f, a=None, b=None, aeq=None, beq=None, lb=None, ub=None, x0=None, opciones=None, nargout=1):
    """Programación cuadrática convexa.

    `[x, fval, exitflag, output] = quadprog(H, f, A, b, Aeq, beq, lb, ub, x0, opciones)`.

    Minimiza ½·xᵀ·H·x + fᵀ·x con A·x ≤ b, Aeq·x = beq y lb ≤ x ≤ ub. Si no hay solución, `x` y `fval` son
    vacíos y `exitflag` es -2 (no factible), -3 (no acotado) o -6 (no convexo).

    Raises:
        ErrorMatlab: `dimensiones` si los tamaños no son coherentes.
    """
    op, h = _leer_opciones(opciones), numerico(h)
    n = _sin_nan(h, "H", True).shape[0]
    f = np.zeros(n) if _vacio(f) else numerico(f).ravel(order="F")
    if h.shape != (n, n) or f.size != n or n == 0:
        raise ErrorMatlab("dimensiones", "quadprog: H must be square, with as many rows as elements in f.")
    _sin_nan(f, "f", True)
    a, b = _lineales(a, b, n, "inequality")
    aeq, beq = _lineales(aeq, beq, n, "equality")
    lb, ub = _limites(lb, ub, n)
    h = (h + h.T) / 2
    vacia = np.zeros((0, 0))

    def sin_solucion(marca, mensaje):
        """Salidas cuando no hay mínimo."""
        return _salidas((vacia, vacia, marca, Estructura(iterations=0.0, algorithm="active-set", message=mensaje)), nargout)

    # Los límites finitos se añaden como desigualdades para poder cambiar de variable.
    g = np.vstack([a, np.eye(n)[np.isfinite(ub)], -np.eye(n)[np.isfinite(lb)]])
    d = np.concatenate([b, ub[np.isfinite(ub)], -lb[np.isfinite(lb)]])
    inicio, libre = np.zeros(n), np.eye(n)
    if d.size or beq.size:
        factible = scipy.optimize.linprog(np.zeros(n), g, d, aeq, beq, (None, None), method="highs",
                                          options={"primal_feasibility_tolerance": 1e-10})
        if factible.status != 0:
            return sin_solucion(-2.0, "The problem is infeasible.")
        inicio = factible.x
    if beq.size:
        # Las igualdades se eliminan: x = inicio + libre·y las cumple para cualquier y.
        inicio = inicio + np.linalg.lstsq(aeq, beq - aeq @ inicio, rcond=None)[0]
        libre = scipy.linalg.null_space(aeq)
        if libre.shape[1] == 0:
            salida = Estructura(iterations=0.0, algorithm="active-set", message="The equality constraints determine the solution.")
            return _salidas((inicio.reshape(-1, 1), float(0.5 * inicio @ h @ inicio + f @ inicio), 1.0, salida), nargout)
    w = np.linalg.eigvalsh(libre.T @ h @ libre)
    ruido = 10 * n * np.finfo(float).eps
    umbral = ruido * max(np.abs(w).max(), 1e-300)
    if w[0] < -umbral:
        return sin_solucion(-6.0, "The problem is non-convex.")
    # Una desigualdad que las igualdades ya determinan queda en una fila de ceros con redondeo: no es una restricción.
    vivas = np.linalg.norm(g @ libre, axis=1) > 1e-12 * np.linalg.norm(g, axis=1)
    y, vueltas, marca = _conjunto_activo(libre.T @ h @ libre, libre.T @ (h @ inicio + f), (g @ libre)[vivas], (d - g @ inicio)[vivas],
                                         umbral, _tope(op, "iteraciones", 200 + 10 * (n + d.size)), ruido)
    if marca == -3:
        return sin_solucion(-3.0, "The problem is unbounded.")
    x = np.clip(inicio + libre @ y, lb, ub)
    mensaje = "Minimum found that satisfies the constraints." if marca else "Iteration limit exceeded."
    salida = Estructura(iterations=float(vueltas), algorithm="active-set", message=mensaje)
    return _salidas((x.reshape(-1, 1), float(0.5 * x @ h @ x + f @ x), marca, salida), nargout)
