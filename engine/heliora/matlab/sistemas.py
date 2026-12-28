"""Sistemas lineales invariantes en el tiempo `tf`, `zpk` y `ss`: datos, conversiones y álgebra.

`tf` y `zpk` tienen una entrada y una salida; `ss` admite varias. Los coeficientes son reales.
"""
from __future__ import annotations

import math

import numpy as np
import scipy.linalg

from heliora.matlab.valores import ErrorMatlab, normalizar

# De menor a mayor precedencia: una operación entre dos tipos da el de mayor precedencia.
TIPOS = ("tf", "zpk", "ss")
_EPS = float(np.finfo(float).eps)


class Sistema:
    """Sistema lineal inmutable.

    `datos` es `(num, den)` en `tf`, sin ceros a la izquierda; `(z, p, k)` en `zpk` y `(a, b, c, d)` en `ss`.
    `ts` es el periodo de muestreo: 0 en tiempo continuo y -1 si es discreto sin especificar.
    """

    __slots__ = ("__weakref__", "datos", "tipo", "ts")

    def __init__(self, tipo, datos, ts=0.0):
        """Crea el sistema con datos ya validados."""
        self.tipo, self.datos, self.ts = tipo, datos, ts

    def __repr__(self):
        """Resumen de una línea para el panel de variables."""
        variable = "z" if self.ts else "s"
        if self.tipo == "ss":
            return f"ss {self.forma[0]}×{self.forma[1]}, order {len(self.datos[0])}"
        num, den = (_terminos(v, variable) for v in convertir(self, "tf").datos)
        return f"({num})/({den})"

    @property
    def clase_matlab(self):
        """Nombre de la clase MATLAB."""
        return self.tipo

    @property
    def forma(self):
        """Número de salidas y de entradas."""
        return self.datos[3].shape if self.tipo == "ss" else (1, 1)

    def campo(self, nombre):
        """Valor de la propiedad `nombre`.

        Raises:
            ErrorMatlab: `campo_inexistente` si el tipo no la tiene.
        """
        if nombre == "Ts":
            return self.ts
        if self.tipo == "tf" and nombre in ("Numerator", "num", "Denominator", "den"):
            return _en_celda(coeficientes_alineados(self)[nombre[0] in "Dd"])
        if self.tipo == "zpk" and nombre in ("Z", "z", "P", "p"):
            return _en_celda(normalizar(self.datos[nombre in "Pp"].reshape(-1, 1).copy()))
        if self.tipo == "zpk" and nombre in ("K", "k"):
            return self.datos[2]
        if self.tipo == "ss" and nombre.upper() in ("A", "B", "C", "D"):
            return normalizar(self.datos["ABCD".index(nombre.upper())].copy())
        raise ErrorMatlab("campo_inexistente", f"There is no property '{nombre}' in the '{self.tipo}' class.")


def _en_celda(x):
    """Celda de 1×1 con un valor."""
    c = np.empty((1, 1), dtype=object)
    c[0, 0] = x
    return c


# -- creación -------------------------------------------------------------------------------------------


def crear_tf(num, den, ts=0.0):
    """Función de transferencia con los coeficientes en potencias decrecientes.

    Raises:
        ErrorMatlab: `dominio` si el denominador es cero o algún coeficiente no es finito.
    """
    num, den = (np.trim_zeros(np.asarray(v, dtype=float).ravel(), "f") for v in (num, den))
    if not den.size:
        raise ErrorMatlab("dominio", "The denominator of a transfer function must be nonzero.")
    if not (np.isfinite(num).all() and np.isfinite(den).all()):
        raise ErrorMatlab("dominio", "The coefficients of a transfer function must be finite.")
    return Sistema("tf", (num if num.size else np.zeros(1), den), ts)


def conjugar(raices):
    """Copia de unas raíces con los pares conjugados exactos y sin la parte imaginaria debida al redondeo.

    Raises:
        ErrorMatlab: `no_admitido` si una raíz compleja no tiene su conjugada.
    """
    r = np.array(raices, dtype=complex).ravel()
    abajo = [i for i in range(r.size) if r[i].imag < 0]
    for i in np.flatnonzero(r.imag > 0):
        j = min(abajo, key=lambda j: abs(r[j] - r[i].conjugate()), default=None)
        if j is not None and abs(r[j] - r[i].conjugate()) <= 1e-8 * abs(r[i]):
            abajo.remove(j)
            r[i] = (r[i] + r[j].conjugate()) / 2
            r[j] = r[i].conjugate()
        else:
            abajo.append(i)
    for i in abajo:
        if abs(r[i].imag) > 1e-8 * abs(r[i]):
            raise ErrorMatlab("no_admitido", "Complex poles and zeros must come in conjugate pairs.")
        r[i] = r[i].real
    return r


def polinomio(raices):
    """Coeficientes reales del polinomio mónico con esas raíces, que forman pares conjugados."""
    return np.atleast_1d(np.real(np.poly(raices)))


def crear_zpk(z, p, k, ts=0.0):
    """Sistema con esos ceros, polos y ganancia.

    Raises:
        ErrorMatlab: `no_admitido` si las raíces complejas no forman pares conjugados; `dominio` si algún dato
            no es finito.
    """
    z, p = conjugar(z), conjugar(p)
    if not (np.isfinite(z).all() and np.isfinite(p).all() and math.isfinite(k)):
        raise ErrorMatlab("dominio", "Zeros, poles and gain must be finite.")
    return Sistema("zpk", (z if k else z[:0], p, float(k)), ts)


def crear_ss(a, b, c, d, ts=0.0):
    """Sistema en espacio de estados a partir de matrices 2-D reales.

    Raises:
        ErrorMatlab: `dimensiones` si los tamaños no son coherentes y `dominio` si algún dato no es finito.
    """
    n = a.shape[0]
    if a.shape != (n, n) or b.shape[0] != n or c.shape[1] != n or d.shape != (c.shape[0], b.shape[1]):
        raise ErrorMatlab("dimensiones", "The A, B, C and D matrices do not have compatible sizes.")
    if not all(np.isfinite(m).all() for m in (a, b, c, d)):
        raise ErrorMatlab("dominio", "The matrices of a state-space model must be finite.")
    return Sistema("ss", (a, b, c, d), ts)


def ganancia(d, tipo, ts):
    """Sistema estático del tipo indicado con ganancia `d`, un número o una matriz.

    Raises:
        ErrorMatlab: `no_admitido` si es una matriz y el tipo no es `ss`.
    """
    d = np.atleast_2d(np.asarray(d, dtype=float))
    if tipo == "ss":
        m, n = d.shape
        return crear_ss(np.zeros((0, 0)), np.zeros((0, n)), np.zeros((m, 0)), d, ts)
    if d.size != 1:
        raise ErrorMatlab("no_admitido", f"'{tipo}' models with several inputs or outputs are not supported: use 'ss'.")
    return crear_tf(d, [1.0], ts) if tipo == "tf" else crear_zpk([], [], d.item(), ts)


# -- conversiones ---------------------------------------------------------------------------------------


def coeficientes_alineados(s):
    """Numerador y denominador de un `tf` como filas de la misma longitud."""
    n = max(v.size for v in s.datos)
    return [normalizar(np.concatenate([np.zeros(n - v.size), v]).reshape(1, -1)) for v in s.datos]


def convertir(s, tipo):
    """Sistema equivalente del tipo indicado.

    Raises:
        ErrorMatlab: `no_admitido` si no tiene representación en ese tipo.
    """
    if s.tipo == tipo:
        return s
    if tipo == "ss":
        return _a_estados(convertir(s, "zpk"))
    if s.forma != (1, 1):
        raise ErrorMatlab("no_admitido", f"'{tipo}' models with several inputs or outputs are not supported: use 'ss'.")
    if s.tipo == "ss":
        return convertir(_de_estados(s), tipo)
    if tipo == "zpk":
        num, den = s.datos
        return Sistema("zpk", (np.roots(num).astype(complex), np.roots(den).astype(complex), float(num[0] / den[0])), s.ts)
    z, p, k = s.datos
    return crear_tf(k * polinomio(z), polinomio(p), s.ts)


def _grupos(raices):
    """Raíces en grupos de dos, conjugadas o reales de tamaño parecido, y al final la real que quede suelta."""
    complejas = [(x, x.conjugate()) for x in raices if x.imag > 0]
    reales = sorted((x.real for x in raices if x.imag == 0), key=abs)
    grupos = complejas + [tuple(reales[i:i + 2]) for i in range(0, len(reales) - 1, 2)]
    return sorted(grupos, key=lambda g: abs(g[0])) + ([(reales[-1],)] if len(reales) % 2 else [])


def _a_estados(s):
    """Realización de un `zpk` como cascada de secciones de primer y segundo orden.

    La forma canónica del controlador del sistema completo pierde precisión con polos de tamaños muy distintos.

    Raises:
        ErrorMatlab: `no_admitido` si tiene más ceros que polos.
    """
    z, p, k = s.datos
    if z.size > p.size:
        raise ErrorMatlab("no_admitido", "Models with more zeros than poles have no state-space representation here.")
    numeradores, r = _grupos(z), ganancia(1.0, "ss", s.ts)
    for grupo in _grupos(p):
        cabe = next((g for g in numeradores if len(g) == len(grupo)), None) or next((g for g in numeradores if len(g) < len(grupo)), ())
        if cabe:
            numeradores.remove(cabe)
        r = multiplicar(_seccion(polinomio(cabe), polinomio(grupo), s.ts), r)
    return multiplicar(k, r)


def _seccion(num, den, ts):
    """Realización de una función de transferencia propia de primer o segundo orden con denominador mónico."""
    n = den.size - 1
    num = np.concatenate([np.zeros(den.size - num.size), num])
    a, b, c = np.zeros((n, n)), np.eye(n, 1), (num[1:] - num[0] * den[1:]).reshape(1, n)
    a[0] = -den[1:]
    if n == 2:
        escala = max(math.sqrt(abs(den[2])), abs(den[1])) or 1.0
        a[0, 1], a[1, 0], c[0, 1] = -den[2] / escala, escala, c[0, 1] / escala
    return Sistema("ss", (a, b, c, num[:1].reshape(1, 1)), ts)


def _de_estados(s):
    """Forma `zpk` de un `ss` de una entrada y una salida."""
    p, z = polos(s), ceros(s)
    # La ganancia sale de evaluar la respuesta lejos de los polos y los ceros.
    lejos = 2 * max(np.abs(np.concatenate([p, z])).max(initial=0.0), 0.5)
    k = evaluar(s, np.array([lejos]))[0, 0, 0] * np.prod(lejos - p) / np.prod(lejos - z)
    return Sistema("zpk", (z if k else z[:0], p, float(k.real)), s.ts)


def equilibrar(a, b, c):
    """Cambia la escala de cada estado para que sus acoplamientos con los demás, la entrada y la salida se parezcan."""
    n, m, p = len(a), b.shape[1], c.shape[0]
    todo = np.zeros((n + m + p, n + m + p))
    todo[:n, :n], todo[:n, n:n + m], todo[n + m:, :n] = a, b, c
    escala = scipy.linalg.matrix_balance(todo, permute=False, separate=True)[1][0][:n]
    return a / escala[:, None] * escala, b / escala[:, None], c * escala


def _descartar_salidas(a, b, c, d):
    """Reduce un sistema, sin cambiar sus ceros finitos, hasta que `d` tiene rango completo por filas.

    Es el paso de Emami-Naeini y Van Dooren: las salidas en las que no interviene la entrada fijan parte de
    los estados, cuyas derivadas pasan a ser salidas. Los datos llegan con norma del orden de 1.
    """
    while d.shape[0]:
        tol = 10 * max(a.shape[0] + d.shape[0], a.shape[0] + d.shape[1]) * _EPS
        u, s, _ = np.linalg.svd(d)
        rango = int((s > tol * max(1.0, s.max(initial=0.0))).sum())
        if rango == d.shape[0]:
            break
        con, sin = u[:, :rango].T, u[:, rango:].T
        _, s, v = np.linalg.svd(sin @ c)
        fijos = int((s > tol).sum())
        libre, fijo = v[fijos:].T, v[:fijos].T
        a, b, c, d = (libre.T @ a @ libre, libre.T @ b, np.vstack([con @ c @ libre, fijo.T @ a @ libre]),
                      np.vstack([con @ d, fijo.T @ b]))
    return a, b, c, d


def ceros(s):
    """Ceros invariantes del sistema."""
    if s.tipo != "ss":
        return convertir(s, "zpk").datos[0]
    a, b, c, d = s.datos
    if not a.size:
        return np.zeros(0, dtype=complex)
    # Con un muestreo rápido todo queda en torno a z = 1: se trabaja con la distancia a ese punto.
    origen = 1.0 if s.ts else 0.0
    a, b, c = equilibrar(a - origen * np.eye(len(a)), b, c)
    # Los ceros no cambian al escalar entradas, salidas y tiempo; así las tolerancias se comparan con 1.
    na, nb, nc = (np.linalg.norm(m) or 1.0 for m in (a, b, c))
    a, b, c, d = _descartar_salidas(a / na, b / nb, c / nc, d * na / (nb * nc))
    a, c, b, d = (m.T for m in _descartar_salidas(a.T, c.T, b.T, d.T))
    return origen + na * np.linalg.eigvals(a - b @ np.linalg.solve(d, c)).astype(complex)


def cancelar(z, p, tolerancia):
    """Quita los pares de cero y polo que distan menos de `tolerancia`, relativa si pasan de 1."""
    ceros_, polos_ = [], list(p)
    for x in z:
        i = min(range(len(polos_)), key=lambda i: abs(polos_[i] - x), default=None)
        if i is not None and abs(polos_[i] - x) <= tolerancia * max(1.0, abs(x)):
            polos_.pop(i)
        else:
            ceros_.append(x)
    # Si se cancela una sola raíz de un par conjugado, la otra era real salvo redondeo.
    for r in (ceros_, polos_):
        for i, x in enumerate(r):
            if x.imag and r.count(x) > r.count(x.conjugate()):
                r[i] = x.real
    return np.array(ceros_, dtype=complex), np.array(polos_, dtype=complex)


def canal(s, i, j):
    """Sistema de la entrada `j` a la salida `i`."""
    if s.tipo != "ss":
        return s
    a, b, c, d = s.datos
    return Sistema("ss", (a, b[:, [j]], c[[i]], d[[i]][:, [j]]), s.ts)


def polos(s):
    """Polos del sistema."""
    if s.tipo == "ss":
        return np.linalg.eigvals(s.datos[0]).astype(complex)
    return convertir(s, "zpk").datos[1]


def evaluar(s, puntos):
    """Valor de la función de transferencia en puntos complejos, como array salidas×entradas×puntos; infinito en un polo."""
    puntos = np.asarray(puntos, dtype=complex)
    with np.errstate(all="ignore"):
        if s.tipo == "ss":
            a, b, c, d = s.datos
            r = np.empty((*d.shape, puntos.size), dtype=complex)
            for i, x in enumerate(puntos):
                try:
                    r[:, :, i] = c @ np.linalg.solve(x * np.eye(a.shape[0]) - a, b) + d
                except np.linalg.LinAlgError:
                    # Es un polo del sistema, pero no necesariamente de todos los canales.
                    for fila, columna in np.ndindex(*d.shape):
                        z, p, k = _de_estados(canal(s, fila, columna)).datos
                        z, p = cancelar(z, p, 1e-8)
                        r[fila, columna, i] = 0 if not k else k * np.prod(x - z) / np.prod(x - p) if (p != x).all() else math.inf
            return r
        if s.tipo == "tf":
            num, den = (np.polyval(v, puntos) for v in s.datos)
        else:
            z, p, k = s.datos
            num, den = k * np.prod(puntos[:, None] - z, axis=1), np.prod(puntos[:, None] - p, axis=1)
        r = np.where(den == 0, np.where(num == 0, math.nan, math.inf), num / np.where(den == 0, 1, den))
    return r.reshape(1, 1, -1)


# -- álgebra --------------------------------------------------------------------------------------------


def _numero(x, simbolo):
    """Matriz real de un operando que no es un sistema.

    Raises:
        ErrorMatlab: `tipo` si no es numérico y `no_admitido` si es complejo.
    """
    x = x if isinstance(x, np.ndarray) else np.array([[x]])
    if x.dtype.kind not in "fb":
        if x.dtype.kind == "c":
            raise ErrorMatlab("no_admitido", "Models with complex coefficients are not supported.")
        raise ErrorMatlab("tipo", f"Operator '{simbolo}' is not supported for these operands.")
    return x.astype(float)


def emparejar(a, b, simbolo, expandir=False):
    """Lleva dos operandos, uno de ellos al menos un sistema, al mismo tipo.

    Args:
        a: sistema o valor numérico.
        b: sistema o valor numérico.
        simbolo: operador, para el mensaje de error.
        expandir: repite un escalar numérico en todos los canales del otro operando.

    Raises:
        ErrorMatlab: `dominio` si los periodos de muestreo son distintos.
    """
    sistemas = [x for x in (a, b) if isinstance(x, Sistema)]
    tipo, ts = max((x.tipo for x in sistemas), key=TIPOS.index), sistemas[0].ts
    if sistemas[-1].ts != ts:
        raise ErrorMatlab("dominio", "The sampling times of the two models must agree.")
    r = []
    for x in (a, b):
        if not isinstance(x, Sistema):
            d = _numero(x, simbolo)
            x = ganancia(np.full(sistemas[0].forma, d.item()) if expandir and d.size == 1 else d, tipo, ts)
        r.append(convertir(x, tipo))
    return r


def _dimensiones(correcto):
    """Exige que las entradas y salidas de dos sistemas encajen."""
    if not correcto:
        raise ErrorMatlab("dimensiones", "The numbers of inputs and outputs of the models do not match.")


def _diagonal(a, b):
    """Matriz diagonal por bloques, también con bloques vacíos."""
    return np.block([[a, np.zeros((len(a), len(b)))], [np.zeros((len(b), len(a))), b]])


def sumar(a, b):
    """Conexión en paralelo `a + b`."""
    a, b = emparejar(a, b, "+", True)
    _dimensiones(a.forma == b.forma)
    if a.tipo == "ss":
        (a1, b1, c1, d1), (a2, b2, c2, d2) = a.datos, b.datos
        return Sistema("ss", (_diagonal(a1, a2), np.vstack([b1, b2]), np.hstack([c1, c2]), d1 + d2), a.ts)
    if a.tipo == "zpk":
        (z1, p1, k1), (z2, p2, k2) = a.datos, b.datos
        num = np.polyadd(k1 * polinomio(np.append(z1, p2)), k2 * polinomio(np.append(z2, p1)))
        return _con_polinomio(num, np.append(p1, p2), a.ts)
    (n1, d1), (n2, d2) = a.datos, b.datos
    return crear_tf(np.polyadd(np.polymul(n1, d2), np.polymul(n2, d1)), np.polymul(d1, d2), a.ts)


def _con_polinomio(num, p, ts):
    """Sistema `zpk` con los coeficientes del numerador y los polos."""
    num = np.trim_zeros(num, "f")
    return crear_zpk(np.roots(num), p, float(num[0]) if num.size else 0.0, ts)


def multiplicar(a, b):
    """Conexión en serie `a * b`: la salida de `b` entra en `a`."""
    for x, y, izquierda in ((a, b, True), (b, a, False)):
        if not isinstance(x, Sistema) and y.tipo == "ss" and np.size(x) == 1:
            x = _numero(x, "*").item()
            m, n, c, d = y.datos
            return Sistema("ss", (m, n, x * c, x * d) if izquierda else (m, x * n, c, x * d), y.ts)
    a, b = emparejar(a, b, "*")
    _dimensiones(a.forma[1] == b.forma[0])
    if a.tipo == "tf":
        return crear_tf(np.polymul(a.datos[0], b.datos[0]), np.polymul(a.datos[1], b.datos[1]), a.ts)
    if a.tipo == "zpk":
        (z1, p1, k1), (z2, p2, k2) = a.datos, b.datos
        return crear_zpk(np.concatenate([z1, z2]), np.concatenate([p1, p2]), k1 * k2, a.ts)
    (a1, b1, c1, d1), (a2, b2, c2, d2) = a.datos, b.datos
    return Sistema("ss", (np.block([[a1, b1 @ c2], [np.zeros((len(a2), len(a1))), a2]]), np.vstack([b1 @ d2, b2]),
                          np.hstack([c1, d1 @ c2]), d1 @ d2), a.ts)


def negar(s):
    """Sistema cambiado de signo."""
    return multiplicar(-1.0, s)


def invertir(s):
    """Sistema inverso.

    Raises:
        ErrorMatlab: `dominio` si es nulo y `no_admitido` si es un `ss` sin transmisión directa invertible.
    """
    if s.tipo == "tf":
        return crear_tf(s.datos[1], s.datos[0], s.ts)
    if s.tipo == "zpk":
        z, p, k = s.datos
        if not k:
            raise ErrorMatlab("dominio", "The model is zero and has no inverse.")
        return Sistema("zpk", (p, z, 1 / k), s.ts)
    a, b, c, d = s.datos
    _dimensiones(d.shape[0] == d.shape[1])
    if np.linalg.matrix_rank(d) < len(d):
        raise ErrorMatlab("no_admitido", "The inverse of a state-space model requires an invertible D matrix: use 'tf'.")
    i = np.linalg.inv(d)
    return Sistema("ss", (a - b @ i @ c, b @ i, -i @ c, i), s.ts)


def dividir(a, b):
    """Cociente `a / b`.

    Raises:
        ErrorMatlab: `dominio` si `b` es una matriz sin inversa.
    """
    if isinstance(b, Sistema):
        return multiplicar(a, invertir(b))
    d = _numero(b, "/")
    if d.shape[0] != d.shape[1] or np.linalg.matrix_rank(d) < len(d):
        raise ErrorMatlab("dominio", "A model can only be divided by a nonzero scalar or an invertible matrix.")
    return multiplicar(a, 1 / d.item() if d.size == 1 else np.linalg.inv(d))


def potencia(s, n):
    """Potencia entera de un sistema.

    Raises:
        ErrorMatlab: `tipo` si el exponente no es un entero.
    """
    if type(n) is not float or not n.is_integer():
        raise ErrorMatlab("tipo", "The exponent of a model must be an integer.")
    _dimensiones(s.forma[0] == s.forma[1])
    r, base = ganancia(np.eye(s.forma[0]), s.tipo, s.ts), s if n >= 0 else invertir(s)
    for _ in range(int(abs(n))):
        r = multiplicar(r, base)
    return r


def realimentar(g, h, signo=-1.0):
    """Lazo cerrado de `g` con `h` en la realimentación, negativa por omisión.

    Raises:
        ErrorMatlab: `dominio` si el lazo algebraico no tiene solución.
    """
    g, h = emparejar(g, h, "feedback")
    _dimensiones(g.forma == h.forma[::-1])
    if g.tipo == "zpk":
        (z1, p1, k1), (z2, p2, k2) = g.datos, h.datos
        den = np.polysub(polinomio(np.append(p1, p2)), signo * k1 * k2 * polinomio(np.append(z1, z2)))
        if not den.any():
            raise ErrorMatlab("dominio", "The feedback loop is singular.")
        return invertir(_con_polinomio(den / k1, np.append(z1, p2), g.ts)) if k1 else g
    if g.tipo == "tf":
        (n1, d1), (n2, d2) = g.datos, h.datos
        den = np.polysub(np.polymul(d1, d2), signo * np.polymul(n1, n2))
        if not den.any():
            raise ErrorMatlab("dominio", "The feedback loop is singular.")
        return crear_tf(np.polymul(n1, d2), den, g.ts)
    (a1, b1, c1, d1), (a2, b2, c2, d2) = g.datos, h.datos
    lazo = np.eye(len(d1)) - signo * d1 @ d2
    if np.linalg.matrix_rank(lazo) < len(lazo):
        raise ErrorMatlab("dominio", "The feedback loop is singular.")
    # y = d1·u1 + c1·x1 con u1 = u + signo·(c2·x2 + d2·y).
    i = np.linalg.inv(lazo)
    cy, dy = i @ np.hstack([c1, signo * d1 @ c2]), i @ d1
    cu = signo * (np.hstack([np.zeros((len(c2), len(a1))), c2]) + d2 @ cy)
    du = np.eye(d1.shape[1]) + signo * d2 @ dy
    return Sistema("ss", (_diagonal(a1, a2) + np.vstack([b1 @ cu, b2 @ cy]), np.vstack([b1 @ du, b2 @ dy]), cy, dy), g.ts)


# -- presentación ---------------------------------------------------------------------------------------


def _terminos(coeficientes, variable, producto=" "):
    """Texto de un polinomio, `s^2 + 3 s + 5`."""
    texto, grado = "", len(coeficientes) - 1
    for i, c in enumerate(coeficientes):
        if not c:
            continue
        potencia_ = {0: "", 1: variable}.get(grado - i, f"{variable}^{grado - i}")
        numero = "" if abs(c) == 1 and potencia_ else f"{abs(c):.4g}"
        signo = (" - " if c < 0 else " + ") if texto else ("-" if c < 0 else "")
        texto += signo + numero + (producto if numero and potencia_ else "") + potencia_
    return texto or "0"


def _factores(raices, variable):
    """Texto del producto de los factores reales de primer y segundo grado."""
    r = []
    for x in sorted(raices, key=lambda x: (abs(x), x.real)):
        if abs(x.imag) <= 1e-10 * abs(x):
            r.append(variable if x == 0 else f"({variable}{-x.real:+.4g})")
        elif x.imag > 0:
            r.append(f"({_terminos([1.0, -2 * x.real, abs(x) ** 2], variable, '')})")
    return [f"{t}^{r.count(t)}" if r.count(t) > 1 else t for t in dict.fromkeys(r)]


def _tabla(nombre, m, filas, columnas):
    """Líneas de una matriz de `ss` con las filas y columnas rotuladas."""
    celdas = [["", *(f"{columnas}{j + 1}" for j in range(m.shape[1]))]]
    celdas += [[f"{filas}{i + 1}", *(f"{v:.4g}" for v in fila)] for i, fila in enumerate(m)]
    anchos = [max(len(f[j]) for f in celdas) for j in range(len(celdas[0]))]
    return [f"  {nombre} = ", *("   " + "  ".join(t.rjust(a) for t, a in zip(f, anchos, strict=True)) for f in celdas), ""]


def texto(s):
    """Descripción del sistema como la que muestra la consola."""
    variable = "z" if s.ts else "s"
    clase = {"tf": "transfer function", "zpk": "zero/pole/gain model", "ss": "state-space model"}[s.tipo]
    if s.tipo == "ss":
        a, b, c, d = s.datos
        lineas = [] if not a.size else [*_tabla("A", a, "x", "x"), *_tabla("B", b, "x", "u"), *_tabla("C", c, "y", "x")]
        lineas += _tabla("D", d, "y", "u")
        estatico = not a.size
    else:
        if s.tipo == "tf":
            arriba, abajo = (_terminos(v, variable) for v in s.datos)
        else:
            z, p, k = s.datos
            factores = _factores(z, variable)
            numero = f"{k:.4g}" if not factores or abs(k) != 1 else "-" if k < 0 else ""
            arriba, abajo = " ".join([numero, *factores]).strip(), " ".join(_factores(p, variable)) or "1"
        estatico = abajo == "1" and variable not in arriba
        ancho = max(len(arriba), len(abajo))
        lineas = [f"  {arriba}"] if abajo == "1" else [f"  {arriba.center(ancho).rstrip()}", f"  {'-' * ancho}", f"  {abajo.center(ancho).rstrip()}"]
        lineas.append("")
    if estatico:
        return "\n".join([*lineas, "Static gain."])
    if s.ts:
        lineas.append(f"Sample time: {s.ts:.5g} seconds" if s.ts > 0 else "Sample time: unspecified")
    return "\n".join([*lineas, f"{'Discrete' if s.ts else 'Continuous'}-time {clase}."])
