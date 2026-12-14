"""Sonda ciega de la fase 0: casos que no se usaron para desarrollar el traductor.

Mide cuánto generaliza el prototipo fuera de su corpus de aceptación y qué ocurre con los
valores que el resto de la aplicación escribe en el espacio de trabajo desde Python.

Uso:
    .venv/Scripts/python notebooks/matlab_fase0/sonda_ciega.py
"""

from collections import defaultdict

import numpy as np

import traductor
from corpus import Caso
from ejecutar_corpus import evaluar


def m(*filas):
    """Construye una matriz double de dos dimensiones a partir de sus filas."""
    return np.array(filas, dtype=float)


def col(*valores):
    """Construye un vector columna double."""
    return np.array(valores, dtype=float).reshape(-1, 1)


A23 = m([1, 2, 3], [4, 5, 6])
A22 = m([1, 2], [3, 4])

CASOS = [
    Caso("transpuesta", "alias", "A = [1 2 3; 4 5 6];\nB = A';\nB(1,2) = 99;",
         espera={"A": A23, "B": m([1, 99], [2, 5], [3, 6])}),
    Caso("fila extraida", "alias", "A = [1 2 3; 4 5 6];\nr = A(1,:);\nr(1) = 50;",
         espera={"A": A23, "r": m([50, 2, 3])}),
    Caso("anonima identidad", "alias", "f = @(x) x;\nA = [1 2];\nB = f(A);\nB(1) = 9;",
         espera={"A": m([1, 2]), "B": m([9, 2])}),
    Caso("anonima que devuelve su captura", "alias", "A = [1 2];\nf = @() A;\nB = f();\nB(1) = 9;\nC = f();",
         espera={"B": m([9, 2]), "C": m([1, 2])}),
    Caso("funcion identidad", "alias",
         "A = [1 2];\nB = id(A);\nB(1) = 9;\nfunction y = id(x)\n  y = x;\nend",
         espera={"A": m([1, 2]), "B": m([9, 2])}),
    Caso("parametro modificado", "alias",
         "A = [1 2 3];\nB = f(A);\nfunction y = f(x)\n  x(1) = 100;\n  y = x;\nend",
         espera={"A": m([1, 2, 3]), "B": m([100, 2, 3])}),
    Caso("variable de bucle", "alias", "A = [1 2; 3 4];\nfor c = A\n  c(1) = 100;\nend",
         espera={"A": A22, "c": col(100, 4)}),
    Caso("reshape", "alias", "A = 1:6;\nB = reshape(A, 2, 3);\nB(1) = 0;",
         espera={"A": m([1, 2, 3, 4, 5, 6]), "B": m([0, 3, 5], [2, 4, 6])}),
    Caso("dos puntos", "alias", "A = [1 2; 3 4];\nv = A(:);\nv(1) = 0;",
         espera={"A": A22, "v": col(0, 3, 2, 4)}),
    Caso("nombrar una variable no asigna ans", "alias", "A = [1 2];\nA;\nans(1) = 7;",
         espera={"A": m([1, 2]), "ans": 7.0}),
    Caso("varias salidas", "alias",
         "A = [1 2];\n[p, q] = dos(A);\np(1) = 9;\nfunction [a, b] = dos(x)\n  a = x;\n  b = x;\nend",
         espera={"A": m([1, 2]), "p": m([9, 2]), "q": m([1, 2])}),
    Caso("captura previa a la modificacion", "alias", "k = [1 2 3];\nf = @(i) k(i);\nk(2) = 50;\nr = f(2);",
         espera={"r": 2.0}),
    Caso("expresiones que devuelven el operando", "alias",
         "A = [1 2];\nB = [A];\nC = (A);\nD = +A;\nE = A.';\nF = A(:,:);\nG = A(1:end);\n"
         "B(1) = 9; C(1) = 9; D(1) = 9; E(1) = 9; F(1) = 9; G(1) = 9;",
         espera={"A": m([1, 2]), "C": m([9, 2])}),
    Caso("biblioteca que devuelve el operando", "alias",
         "A = [1 2; 3 4];\nB = abs(A);\nC = reshape(A, 2, 2);\nE = A + 0;\nF = A * 1;\nG = A .^ 1;\n"
         "B(1) = 9; C(1) = 9; E(1) = 9; F(1) = 9; G(1) = 9;",
         espera={"A": A22}),

    Caso("unarios y potencia", "precedencia",
         "a = -2^2;\nb = 2^-1;\nc = ~1 == 0;\nd = 1:3+1;\ne = 2^3^2;\nf = -2^-2;\ng = 1 - -1;\nh = ~0 + 1;",
         espera={"a": -4.0, "b": 0.5, "c": True, "d": m([1, 2, 3, 4]), "e": 64.0, "f": -0.25, "g": 2.0, "h": 2.0}),
    Caso("espacios y signos en la concatenacion", "precedencia",
         "a = [1 2]';\nb = [3 4]';\nc = [a' b'];\nd = [1 - 2];\ne = [1 -2];\nf = [1 , -2];\n"
         "g = [a', 5];\nh = [1 - 2 3];\nk = [a b];\nn = [1 +2];\np = [a(1) -1];",
         espera={"c": m([1, 2, 3, 4]), "d": -1.0, "e": m([1, -2]), "f": m([1, -2]), "g": m([1, 2, 5]),
                 "h": m([-1, 3]), "k": m([1, 3], [2, 4]), "n": m([1, 2]), "p": m([1, -1])}),

    Caso("vacios", "semantica",
         "a = [];\nb = [a 1 2];\nc = [a; 3];\nd = isempty(1:0);\ne = size(zeros(0,3));\nf = numel([]);\n"
         "g = sum([]);\nh = [1 2 [] 3];",
         espera={"b": m([1, 2]), "c": 3.0, "d": True, "e": m([0, 3]), "f": 0.0, "g": 0.0, "h": m([1, 2, 3])}),
    Caso("condiciones sobre matrices", "semantica",
         "r = 0;\nif [1 1 0], r = 1; end\ns = 0;\nif [1 1], s = 1; end\nt = 0;\nif [], t = 1; end",
         espera={"r": 0.0, "s": 1.0, "t": 0.0}),
    Caso("crecimiento", "semantica",
         "v = [];\nv(3) = 1;\na = 5;\na(2) = 3;\nI = eye(2);\nI(3,3) = 1;\nc = [1; 2];\nc(4) = 1;\n"
         "r = [1 2 3];\nr(5) = 9;\nz = zeros(2);\nz(:) = 1:4;\nx = 3;\nx(2,2) = 1;",
         espera={"v": m([0, 0, 1]), "a": m([5, 3]), "I": np.eye(3), "c": col(1, 2, 0, 1),
                 "r": m([1, 2, 3, 0, 9]), "z": m([1, 3], [2, 4]), "x": m([3, 0], [0, 1])}),
    Caso("borrado y asignacion por bloques", "semantica",
         "v = 1:10;\nv([1 end]) = [];\nA = [1 2; 3 4];\nA(:, 1) = [];\nB = [1 2; 3 4];\nB(1, :) = 7;\n"
         "C = [1 2; 3 4];\nC(C > 2) = 0;\nD = [1 2; 3 4];\nD(end+1, :) = [5 6];",
         espera={"v": m([2, 3, 4, 5, 6, 7, 8, 9]), "A": col(2, 4), "B": m([7, 7], [3, 4]),
                 "C": m([1, 2], [0, 0]), "D": m([1, 2], [3, 4], [5, 6])}),
    Caso("for por columnas", "semantica",
         "s = 0;\nfor k = [1 2; 3 4]\n  s = s + k(2);\nend\nn = 0;\nfor k = []\n  n = n + 1;\nend\n"
         "p = 0;\nfor k = [1; 2; 3]\n  p = p + 1;\nend",
         espera={"s": 7.0, "n": 0.0, "p": 1.0}),
    Caso("captura escalar por valor", "semantica", "x = 10;\nf = @(y) x + y;\nx = 20;\nr = f(1);",
         espera={"r": 11.0}),
    Caso("algebra", "semantica",
         "A = [1 2; 3 4];\nc = A(:, 1)' * A(:, 2);\nd = A * [1; 1];\ne = A .* A;\nf = A / 2;\n"
         "g = [2 4] ./ [1 2];\nh = A \\ [5; 11];",
         espera={"c": 14.0, "d": col(3, 7), "e": m([1, 4], [9, 16]), "f": m([0.5, 1], [1.5, 2]),
                 "g": m([2, 2]), "h": col(1, 2)}),
    Caso("funciones y tipos", "semantica",
         "a = mod(-1, 3);\nb = true + true;\nc = 0.1 + 0.2 == 0.3;\nd = 5; d(1) = 7;\ne = 3';\n"
         "f = max([3 1 2]);\n[g, h] = max([3 9 2]);\nk = find([0 1 0 1]);\nn = any([0 0 1]);\np = all([1 0 1]);",
         espera={"a": 2.0, "b": 2.0, "c": False, "d": 7.0, "e": 3.0, "f": 3.0, "g": 9.0, "h": 2.0,
                 "k": m([2, 4]), "n": True, "p": False}),
    Caso("rangos", "semantica",
         "a = 5:-1:1;\nb = 0:0.1:0.3;\nc = numel(0:0.1:1);\nd = 1:0;\ne = (1:3)';",
         espera={"a": m([5, 4, 3, 2, 1]), "b": m([0, 0.1, 0.2, 0.3]), "c": 11.0,
                 "d": np.zeros((1, 0)), "e": col(1, 2, 3)}),
    Caso("indices", "semantica",
         "A = [1 2 3; 4 5 6; 7 8 9];\na = A(2, end);\nb = A(end, 1);\nc = A(end);\nd = A([1 3], [1 3]);\n"
         "e = A(:, 2)';\nf = A([true false true], 1);\ng = A(5);\nh = A(end-1, end-1);\nv = 10:10:50;\n"
         "w = v(v > 25);\nx = v([1 1 2]);\ny = v(end:-1:end-1);",
         espera={"a": 6.0, "b": 7.0, "c": 9.0, "d": m([1, 3], [7, 9]), "e": m([2, 5, 8]), "f": col(1, 7),
                 "g": 5.0, "h": 5.0, "w": m([30, 40, 50]), "x": m([10, 10, 20]), "y": m([50, 40])}),
    Caso("end en indices anidados y llamadas", "semantica",
         "v = [4 5 6];\nidx = [3 1];\na = v(idx(end));\nb = v(idx(1) - 1);\nf = @(x) x * 2;\nc = f(v(end));\n"
         "d = sum(v(1:end-1));\ne = v(numel(v));",
         espera={"a": 4.0, "b": 5.0, "c": 12.0, "d": 9.0, "e": 6.0}),
    Caso("manejadores como argumento", "semantica",
         "g = @sin;\na = g(0);\nh = @(f, x) f(x);\nb = h(@cos, 0);", espera={"a": 0.0, "b": 1.0}),

    Caso("no definido dentro de una funcion", "errores",
         "a = 1;\nb = g(2);\nfunction y = g(x)\n  y = x + noexiste;\nend", error=("no_definido", 4)),
    Caso("indice fuera dentro de un bucle", "errores", "v = [1 2 3];\nfor k = 1:5\n  s = v(k);\nend",
         error=("indice_fuera", 3)),
    Caso("suma de formas incompatibles", "errores", "a = [1 2 3];\nb = [1 2];\nc = a + b;",
         error=("dimensiones", 3)),
    Caso("concatenacion incompatible", "errores", "x = 1;\ny = [1 2; 3];", error=("dimensiones", 2)),
    Caso("asignacion de tamano incompatible", "errores", "A = [1 2; 3 4];\nA(:,1) = [1 2 3];",
         error=("dimensiones", 2)),
    Caso("producto de formas incompatibles", "errores", "A = [1 2 3];\nB = A * A;", error=("dimensiones", 2)),

    Caso("eco basico", "eco", "x = [1 2; 3 4]\ny = 0.1\nw = [1.5 2]\n3 + 4",
         salida="x = 1 2 3 4 y = 0.1000 w = 1.5000 2.0000 ans = 7"),
    Caso("eco exponencial", "eco", "b = 1e10", salida="b = 1.0000e+10"),
    Caso("eco de cinco cifras", "eco", "c = 123456.789", salida="c = 1.2346e+05"),
    Caso("eco de entero grande", "eco", "d = 100000", salida="d = 100000"),
    Caso("eco con factor comun", "eco", "f = [0.001 1000]", salida="f = 1.0e+03 * 0.0000 1.0000"),

    Caso("indexado de cadenas", "cadenas", "a = 'abc';\nn = numel(a);\nb = a(2);\nc = [a 'de'];\nd = a(end:-1:1);",
         espera={"n": 3.0, "b": "b", "c": "abcde", "d": "cba"}),
    Caso("continuacion y porcentaje en cadena", "cadenas",
         "x = [1, 2, ... comentario\n     3];\ny = 'a%b'; % comentario\nz = numel(y);",
         espera={"x": m([1, 2, 3]), "y": "a%b", "z": 3.0}),

    Caso("punto pegado a un literal", "gramatica",
         "x = [1 2 3];\na = -1./[1 2];\nb = x.*2./x;\nc = -2.^[1 2];\nd = 2.\\[4 8];\ne = [2 2] .\\ [4 8];",
         espera={"a": m([-1, -0.5]), "b": m([2, 2, 2]), "c": m([-2, -4]), "d": m([2, 4]), "e": m([2, 4])}),
    Caso("potencia asociativa por la izquierda", "gramatica", "a = 2^3^2;\nb = -2^2^3;\nc = 2.^3.^2;",
         espera={"a": 64.0, "b": -64.0, "c": 64.0}),

    Caso("end sobre una variable que oculta una funcion", "pendiente", "max = [3 1 2];\ny = max(end);",
         espera={"y": 2.0}),
    Caso("borrado con indice vacio", "pendiente", "A = [1 2; 3 4];\nA([]) = [];", espera={"A": A22}),
    Caso("max ignora NaN", "pendiente", "y = max([1 NaN 3]);", espera={"y": 3.0}),
    Caso("potencia matricial unidad no comparte memoria", "pendiente", "M = [1 2; 3 4];\nB = M^1;\nB(1,1) = 0;",
         espera={"M": A22}),
    Caso("ans de una expresion entre parentesis", "pendiente", "A = [1 2 3];\n(A);\nans(1) = 9;",
         espera={"A": m([1, 2, 3])}),
    Caso("cortocircuito de | en una condicion", "pendiente",
         "x = [];\nr = 0;\nif isempty(x) | x(1) > 0, r = 1; end", espera={"r": 1.0}),
    Caso("llamada sin salida pedida", "pendiente", "f(1);\nz = 1;\nfunction y = f(x)\nend", espera={"z": 1.0}),
    Caso("clear dentro de una funcion", "pendiente", "a = 5;\nlimpia();\nfunction limpia()\n  clear\nend",
         espera={"a": 5.0}),
    Caso("asignar una funcion sin salida", "pendiente", "y = disp(1);", error=("demasiadas_salidas", 1)),
    Caso("rango infinito", "pendiente", "y = 1:Inf;", error=("tamano_maximo", 1)),
]

DESDE_PYTHON = [
    ("escalar float", {"Kp": 2.0}, "y = Kp * 3;", "y"),
    ("escalar int", {"n": 3}, "x = n / 2;\nz = zeros(1, n);", "x"),
    ("vector 1-D float", {"v": np.arange(1.0, 4.0)}, "a = v(2);\ns = size(v);\nw = v';\nt = v * 2;", "s"),
    ("vector 1-D int", {"vi": np.array([1, 2, 3])}, "q = vi / 2;\nvi(1) = 0.5;", "vi"),
    ("lista de Python", {"li": [1.0, 2.0, 3.0]}, "s = sum(li);\nn = numel(li);", "n"),
]


def sondear_interoperabilidad():
    """Ejecuta MATLAB sobre valores escritos desde Python e imprime lo observado."""
    print("\nValores escritos desde Python en el espacio de trabajo (informativo)")
    for nombre, previas, codigo, observada in DESDE_PYTHON:
        ns = traductor.espacio_nuevo()
        ns.update(previas)
        try:
            traductor.ejecutar(codigo, ns)
            valor = traductor.variables(ns).get(observada)
            forma = getattr(valor, "shape", "")
            print(f"  {nombre:18s} ok     {observada} = {np.asarray(valor).tolist()} {type(valor).__name__} {forma}")
        except Exception as e:  # noqa: BLE001 - una excepción sin convertir cuenta como fallo del caso
            print(f"  {nombre:18s} FALLA  {type(e).__name__}: {e}")

    ns = traductor.espacio_nuevo()
    ns["M"] = np.array([[1.0, 2.0], [3.0, 4.0]])
    externa = ns["M"]
    traductor.ejecutar("N = M;\nN(1) = 0;\nM(2) = 77;", ns)
    print(f"  matriz externa: N(1)=0 deja M(1)={ns['M'][0, 0]}; M(2)=77 deja el array de Python en {externa.tolist()}")


def main():
    """Ejecuta la sonda e imprime los fallos y el recuento por grupo."""
    por_grupo = defaultdict(lambda: [0, 0])
    for caso in CASOS:
        fallos = evaluar(caso)
        por_grupo[caso.grupo][1] += 1
        if not fallos:
            por_grupo[caso.grupo][0] += 1
            continue
        print(f"FALLA [{caso.grupo}] {caso.nombre}")
        for f in fallos:
            print(f"    {f}")
    print("\nGrupo            pasan/total")
    for grupo, (bien, total) in por_grupo.items():
        print(f"  {grupo:14s} {bien:3d}/{total}")
    sondear_interoperabilidad()


if __name__ == "__main__":
    main()
