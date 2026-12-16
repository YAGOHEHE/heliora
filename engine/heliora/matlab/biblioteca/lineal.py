"""Álgebra lineal: descomposiciones, funciones de matriz y subespacios."""
from __future__ import annotations

import numpy as np
import scipy.linalg

from heliora.matlab.biblioteca.base import matlab, numerico
from heliora.matlab.biblioteca.numerica import _cuadrada, inv, norm
from heliora.matlab.valores import ErrorMatlab, normalizar


def _salidas(valores, nargout):
    """Devuelve el valor único o la tupla con las `nargout` primeras salidas."""
    if nargout <= 1:
        return normalizar(valores[0])
    if nargout > len(valores):
        raise ErrorMatlab("demasiadas_salidas", "Too many output arguments.")
    return tuple(normalizar(v) for v in valores[:nargout])


def _finita(a, nombre):
    """Exige que la matriz no contenga NaN ni infinitos."""
    if not np.isfinite(a).all():
        raise ErrorMatlab("dominio", f"Input to {nombre} must not contain NaN or Inf.")


def _economica(modo, forma):
    """Indica si `svd` o `qr` debe devolver la descomposición económica.

    Args:
        modo: segundo argumento de la llamada (None, 0 o 'econ').
        forma: dimensiones (m, n) de la matriz.

    Raises:
        ErrorMatlab: `tipo` si el modo no es 0 ni 'econ'.
    """
    if modo is None:
        return False
    if type(modo) is str and modo.lower() == "econ":
        return True
    if type(modo) is not str and float(numerico(modo)[0, 0]) == 0:
        return forma[0] > forma[1]
    raise ErrorMatlab("tipo", "The second argument must be 0 or 'econ'.")


def _tolerancia(a, s):
    """Umbral de rango numérico de MATLAB: max(size(A)) * eps(max(s))."""
    return max(a.shape) * np.spacing(s[0]) if s.size else 0.0


@matlab("eig", nargout=True)
def eig(x, nargout=1):
    """Valores propios (ascendentes si la matriz es hermitiana) y, si se piden, vectores propios."""
    a = _cuadrada(x)
    _finita(a, "EIG")
    if a.size == 0:
        return _salidas((np.zeros((0, 0)),) * 2, nargout)
    hermitiana = np.array_equal(a, a.conj().T)
    if nargout <= 1:
        w = np.linalg.eigvalsh(a) if hermitiana else np.linalg.eigvals(a)
        return normalizar(w.reshape(-1, 1))
    w, v = np.linalg.eigh(a) if hermitiana else np.linalg.eig(a)
    return _salidas((v, np.diag(w)), nargout)


@matlab("svd", nargout=True)
def svd(x, modo=None, nargout=1):
    """Valores singulares (columna) o descomposición `[U, S, V]`, completa o económica ('econ' o 0)."""
    a = numerico(x)
    _finita(a, "SVD")
    if nargout <= 1:
        return normalizar(np.linalg.svd(a, compute_uv=False).reshape(-1, 1))
    econ = _economica(modo, a.shape)
    u, s, vh = np.linalg.svd(a, full_matrices=not econ)
    forma = (len(s), len(s)) if econ else a.shape
    diagonal = np.zeros(forma)
    diagonal[: len(s), : len(s)] = np.diag(s)
    return _salidas((u, diagonal, vh.conj().T), nargout)


@matlab("lu", nargout=True)
def lu(x, nargout=1):
    """Factorización LU con pivotado parcial: `[L, U]` (L permutada) o `[L, U, P]` con `P*A = L*U`."""
    a = numerico(x)
    if nargout < 2:
        raise ErrorMatlab("no_admitido", "lu with a single output is not supported.")
    p, l, u = scipy.linalg.lu(a)
    return _salidas((p @ l, u) if nargout == 2 else (l, u, p.T), nargout)


@matlab("qr", nargout=True)
def qr(x, modo=None, nargout=1):
    """Factorización QR: `[Q, R]` completa, o económica con 0 o 'econ'; con una salida devuelve R."""
    a = numerico(x)
    if nargout > 2:
        raise ErrorMatlab("no_admitido", "qr with column pivoting is not supported.")
    econ = _economica(modo, a.shape)
    q, r = np.linalg.qr(a, mode="reduced" if econ else "complete")
    return _salidas((q, r), 2) if nargout == 2 else normalizar(r)


@matlab("chol", nargout=True)
def chol(x, triangulo="upper", nargout=1):
    """Factor de Cholesky `R` (con `R'*R = A`) o `L` con 'lower'; usa solo el triángulo indicado de A.

    Con dos salidas `[R, p]`, `p` es 0 si A es definida positiva y, si no, el orden del primer menor que falla.

    Raises:
        ErrorMatlab: `dominio` si A no es definida positiva y solo se pide una salida.
    """
    a = _cuadrada(x)
    nombre = str(triangulo).lower()
    if nombre not in ("upper", "lower"):
        raise ErrorMatlab("tipo", "The triangle must be 'upper' or 'lower'.")
    t = np.triu(a) if nombre == "upper" else np.tril(a)
    h = t + t.conj().T
    np.fill_diagonal(h, np.diag(t).real)

    def factor(m):
        """Factor del menor `m` (triangular inferior), o None si no es definido positivo."""
        try:
            return np.linalg.cholesky(m)
        except np.linalg.LinAlgError:
            return None

    def orientar(l):
        """Devuelve el factor en el triángulo pedido."""
        return l.conj().T if nombre == "upper" else l

    l = factor(h)
    if l is not None:
        return _salidas((orientar(l), 0.0), nargout)
    if nargout < 2:
        raise ErrorMatlab("dominio", "Matrix must be positive definite.")
    p = next(k for k in range(1, len(h) + 1) if factor(h[:k, :k]) is None)
    return _salidas((orientar(factor(h[: p - 1, : p - 1])) if p > 1 else np.zeros((0, 0)), float(p)), nargout)


@matlab("pinv")
def pinv(x, tol=None):
    """Pseudoinversa de Moore-Penrose mediante la SVD; el umbral por omisión es el de `rank`."""
    a = numerico(x)
    if a.size == 0:
        return normalizar(np.zeros(a.shape[::-1]))
    u, s, vh = np.linalg.svd(a, full_matrices=False)
    limite = _tolerancia(a, s) if tol is None else float(numerico(tol)[0, 0])
    r = int(np.sum(s > limite))
    return normalizar((vh[:r].conj().T / s[:r]) @ u[:, :r].conj().T)


@matlab("expm")
def expm(x):
    """Exponencial de una matriz cuadrada."""
    a = _cuadrada(x)
    return normalizar(a.copy() if a.size == 0 else scipy.linalg.expm(a))


@matlab("logm")
def logm(x):
    """Logaritmo principal de una matriz cuadrada."""
    a = _cuadrada(x)
    return normalizar(a.copy() if a.size == 0 else scipy.linalg.logm(a))


@matlab("sqrtm")
def sqrtm(x):
    """Raíz cuadrada principal de una matriz cuadrada."""
    a = _cuadrada(x)
    return normalizar(a.copy() if a.size == 0 else scipy.linalg.sqrtm(a))


@matlab("null")
def null(x):
    """Base ortonormal del espacio nulo, a partir de la SVD."""
    a = numerico(x)
    _, s, vh = np.linalg.svd(a)
    r = int(np.sum(s > _tolerancia(a, s)))
    return normalizar(vh[r:].conj().T.copy())


@matlab("orth")
def orth(x):
    """Base ortonormal del espacio de columnas, a partir de la SVD."""
    a = numerico(x)
    u, s, _ = np.linalg.svd(a, full_matrices=False)
    r = int(np.sum(s > _tolerancia(a, s)))
    return normalizar(u[:, :r].copy())


@matlab("cond")
def cond(x, p=2.0):
    """Número de condición en la norma 2 (por omisión), 1, 'fro' o Inf; infinito si la matriz es singular.

    Raises:
        ErrorMatlab: `dimensiones` si la norma no es la 2 y la matriz no es cuadrada.
    """
    a = numerico(x)
    if a.size == 0:
        return 0.0
    if type(p) is not str and float(numerico(p)[0, 0]) == 2:
        s = np.linalg.svd(a, compute_uv=False)
        return float("inf") if s[-1] == 0 else normalizar(s[0] / s[-1])
    _cuadrada(a)
    inversa = inv(a)
    return normalizar(norm(a, p) * norm(inversa, p))
