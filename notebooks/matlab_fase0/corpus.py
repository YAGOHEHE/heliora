"""Corpus de aceptación de la fase 0: fragmentos MATLAB con su resultado esperado.

Los valores esperados están escritos a mano a partir de la semántica documentada de MATLAB;
no proceden de una ejecución en MATLAB ni en Octave.
"""

from dataclasses import dataclass, field

import numpy as np


def M(*filas):
    """Construye la matriz real esperada a partir de sus filas."""
    return np.array(filas, dtype=float).reshape(len(filas), -1)


def L(*filas):
    """Construye la matriz lógica esperada a partir de sus filas."""
    return np.array(filas, dtype=bool).reshape(len(filas), -1)


def vacia(filas, columnas):
    """Construye la matriz vacía esperada con la forma indicada."""
    return np.zeros((filas, columnas))


@dataclass
class Caso:
    """Fragmento MATLAB y lo que debe observarse tras ejecutarlo.

    Attributes:
        nombre: identificador legible del caso.
        grupo: área de la semántica que ejercita.
        codigo: código MATLAB.
        espera: variables del espacio de trabajo y su valor esperado.
        ausentes: variables que no deben existir al terminar.
        salida: texto esperado en la salida, comparado tras colapsar los espacios en blanco.
        error: par (identificador, línea) del error esperado.
        mensaje: texto que debe contener el mensaje del error.
    """

    nombre: str
    grupo: str
    codigo: str
    espera: dict = field(default_factory=dict)
    ausentes: tuple = ()
    salida: str | None = None
    error: tuple | None = None
    mensaje: str | None = None


A3 = "A = [1 2 3; 4 5 6; 7 8 9];\n"

CASOS = [
    # Construcción
    Caso("escalar", "construccion", "x = 5;", {"x": 5.0}),
    Caso("matriz", "construccion", "A = [1 2; 3 4];", {"A": M([1, 2], [3, 4])}),
    Caso("fila con comas", "construccion", "v = [1, 2, 3];", {"v": M([1, 2, 3])}),
    Caso("columna", "construccion", "c = [1; 2; 3];", {"c": M([1], [2], [3])}),
    Caso("rango con paso", "construccion", "t = 0:0.25:1;", {"t": M([0, 0.25, 0.5, 0.75, 1])}),
    Caso("rango descendente", "construccion", "r = 5:-2:1;", {"r": M([5, 3, 1])}),
    Caso("matriz vacia", "construccion", "e = [];", {"e": vacia(0, 0)}),
    Caso("rango vacio", "construccion", "n = 1:0;", {"n": vacia(1, 0)}),
    Caso(
        "concatenacion",
        "construccion",
        "A = [1 2; 3 4];\nB = [A; 5 6];\nC = [A, [7; 8]];",
        {"B": M([1, 2], [3, 4], [5, 6]), "C": M([1, 2, 7], [3, 4, 8])},
    ),
    Caso(
        "constructores",
        "construccion",
        "z = zeros(2, 3);\no = ones(2);\nI = eye(2);\nl = linspace(0, 1, 5);",
        {"z": M([0, 0, 0], [0, 0, 0]), "o": M([1, 1], [1, 1]), "I": M([1, 0], [0, 1]), "l": M([0, 0.25, 0.5, 0.75, 1])},
    ),
    Caso(
        "espacio y signo en corchetes",
        "construccion",
        "x = [1 -2];\ny = [1 - 2];\nw = [1 -2 + 3];",
        {"x": M([1, -2]), "y": -1.0, "w": M([1, 1])},
    ),
    Caso("cadenas", "construccion", "s = 'hola';\nu = [s ' ' 'mundo'];\nq = 'it''s';", {"u": "hola mundo", "q": "it's"}),
    Caso("complejo", "construccion", "z = 3 + 4i;\nm = abs(z);", {"z": complex(3, 4), "m": 5.0}),
    Caso("variable con nombre reservado en Python", "construccion", "lambda = 0.5;\ny = lambda * 2;", {"lambda": 0.5, "y": 1.0}),
    # Operadores
    Caso("producto matricial", "operadores", "A = [1 2; 3 4];\nB = A * A;", {"B": M([7, 10], [15, 22])}),
    Caso("producto elemento a elemento", "operadores", "A = [1 2; 3 4];\nC = A .* A;", {"C": M([1, 4], [9, 16])}),
    Caso("transpuesta", "operadores", "A = [1 2; 3 4];\nD = A';\ny = 2*[1 2]';", {"D": M([1, 3], [2, 4]), "y": M([2], [4])}),
    Caso("division izquierda", "operadores", "A = [1 2; 3 4];\nx = A \\ [5; 6];", {"x": M([-4], [4.5])}),
    Caso(
        "potencias",
        "operadores",
        "p = 2^3;\nq = [1 2 3].^2;\nr = 2.^[1 2 3];\nP = [1 2; 3 4]^2;",
        {"p": 8.0, "q": M([1, 4, 9]), "r": M([2, 4, 8]), "P": M([7, 10], [15, 22])},
    ),
    Caso(
        "divisiones",
        "operadores",
        "d = [1 2; 3 4] / 2;\nf = 2 ./ [1 2 4];",
        {"d": M([0.5, 1], [1.5, 2]), "f": M([2, 1, 0.5])},
    ),
    Caso("expansion implicita", "operadores", "m = [1 2 3] + [10; 20];", {"m": M([11, 12, 13], [21, 22, 23])}),
    Caso("relacionales", "operadores", "g = [1 2 3] > 2;\nh = 3 ~= 4;\nk = [1 2] == [1 3];", {"g": L([0, 0, 1]), "h": True, "k": L([1, 0])}),
    Caso(
        "logicos",
        "operadores",
        "a = true && false;\nb = ~[1 0 2];\nc = [1 0] | [0 0];\nd = false || true;",
        {"a": False, "b": L([0, 1, 0]), "c": L([1, 0]), "d": True},
    ),
    Caso("precedencia", "operadores", "u = -2^2;\nv = 2^-1;\nw = 1:3+1;", {"u": -4.0, "v": 0.5, "w": M([1, 2, 3, 4])}),
    Caso(
        "aritmetica escalar",
        "operadores",
        "x = 7;\ny = x / 2;\nz = mod(x, 3);\nq = floor(y);",
        {"y": 3.5, "z": 1.0, "q": 3.0},
    ),
    Caso("dimensiones incompatibles", "operadores", "x = 1;\ny = [1 2 3] + [1 2];", error=("dimensiones", 2)),
    Caso("producto matricial incompatible", "operadores", "y = [1 2] * [3 4];", error=("dimensiones", 1)),
    # Indexado
    Caso("subindices", "indexado", A3 + "a = A(2, 3);", {"a": 6.0}),
    Caso("indice lineal por columnas", "indexado", A3 + "b = A(3);\nc = A(4);", {"b": 7.0, "c": 2.0}),
    Caso("end", "indexado", A3 + "c = A(end, end);\nd = A(end);\ne = A(end-1, 1);", {"c": 9.0, "d": 9.0, "e": 4.0}),
    Caso("dos puntos", "indexado", A3 + "r = A(2, :);\nk = A(:, 2);", {"r": M([4, 5, 6]), "k": M([2], [5], [8])}),
    Caso("aplanado por columnas", "indexado", A3 + "f = A(:)';", {"f": M([1, 4, 7, 2, 5, 8, 3, 6, 9])}),
    Caso("submatriz", "indexado", A3 + "S = A(1:2, [1 3]);", {"S": M([1, 3], [4, 6])}),
    Caso(
        "vector con end",
        "indexado",
        "v = 10:10:50;\nw = v([1 end]);\nu = v(end:-1:1);\nt = v(2:end-1);",
        {"w": M([10, 50]), "u": M([50, 40, 30, 20, 10]), "t": M([20, 30, 40])},
    ),
    Caso(
        "indexado logico",
        "indexado",
        "v = 10:10:50;\nm = v(v > 25);\n" + A3 + "g = A(A > 5)';",
        {"m": M([30, 40, 50]), "g": M([7, 8, 6, 9])},
    ),
    Caso("indice matricial sobre vector", "indexado", "v = 10:10:50;\nq = v([1 2; 3 4]);", {"q": M([10, 20], [30, 40])}),
    Caso(
        "orientacion del resultado",
        "indexado",
        "c = [1; 2; 3; 4];\nx = c([1 2]);\nr = 1:4;\ny = r([1; 2]);",
        {"x": M([1], [2]), "y": M([1, 2])},
    ),
    Caso("end anidado", "indexado", "v = 10:10:50;\nidx = [2 5 3];\nn = v(idx(end));", {"n": 30.0}),
    Caso("indexar un escalar", "indexado", "x = 5;\ny = x(1);", {"y": 5.0}),
    Caso(
        "llamada frente a indice",
        "indexado",
        "f = @(x) x + 1;\na = f(2);\ns = sin(0);\nv = [5 6 7];\nb = v(2);",
        {"a": 3.0, "s": 0.0, "b": 6.0},
    ),
    Caso(
        "tamanos",
        "indexado",
        A3 + "n = numel(A);\n[r, c] = size(A);\nsz = size(A);\nl = length(1:7);",
        {"n": 9.0, "r": 3.0, "c": 3.0, "sz": M([3, 3]), "l": 7.0},
    ),
    Caso("indice fuera de rango", "indexado", "v = 1:3;\nx = v(5);", error=("indice_fuera", 2)),
    Caso("indice cero", "indexado", "v = 1:3;\nx = v(0);", error=("indice_invalido", 2)),
    Caso("indice no entero", "indexado", "v = 1:3;\nx = v(1.5);", error=("indice_invalido", 2)),
    # Asignación indexada
    Caso("asignar elemento", "asignacion", "A = zeros(2, 2);\nA(1, 2) = 5;\nv = [1 2 3];\nv(2) = 20;", {"A": M([0, 5], [0, 0]), "v": M([1, 20, 3])}),
    Caso("crecer un vector", "asignacion", "v = [1 2 3];\nv(5) = 9;", {"v": M([1, 2, 3, 0, 9])}),
    Caso("crecer desde vacio", "asignacion", "x = [];\nx(3) = 1;", {"x": M([0, 0, 1])}),
    Caso("crear al asignar", "asignacion", "y(2, 3) = 7;", {"y": M([0, 0, 0], [0, 0, 7])}),
    Caso("acumular con end+1", "asignacion", "v = [];\nfor k = 1:4\n  v(end+1) = k^2;\nend", {"v": M([1, 4, 9, 16])}),
    Caso(
        "filas y columnas",
        "asignacion",
        "A = zeros(2, 3);\nA(2, :) = [1 2 3];\nA(:, 1) = 9;",
        {"A": M([9, 0, 0], [9, 2, 3])},
    ),
    Caso("rellenar por columnas", "asignacion", "B = zeros(2, 2);\nB(:) = 1:4;", {"B": M([1, 3], [2, 4])}),
    Caso("asignacion logica", "asignacion", "v = [1 -2 3 -4];\nv(v < 0) = 0;", {"v": M([1, 0, 3, 0])}),
    Caso(
        "borrado",
        "asignacion",
        "v = 1:5;\nv([2 4]) = [];\nA = [1 2 3; 4 5 6];\nA(:, 2) = [];",
        {"v": M([1, 3, 5]), "A": M([1, 3], [4, 6])},
    ),
    Caso("crecer una matriz", "asignacion", "A = [1 2; 3 4];\nA(3, 3) = 9;", {"A": M([1, 2, 0], [3, 4, 0], [0, 0, 9])}),
    Caso("crecer un escalar", "asignacion", "x = 5;\nx(3) = 7;", {"x": M([5, 0, 7])}),
    Caso("crecer una columna", "asignacion", "c = [1; 2];\nc(4) = 9;", {"c": M([1], [2], [0], [9])}),
    Caso("tamanos distintos al asignar", "asignacion", "v = 1:3;\nv(1:2) = [1 2 3];", error=("dimensiones", 2)),
    # Semántica de copia
    Caso("copia al asignar", "copia", "A = [1 2 3];\nB = A;\nA(1) = 99;", {"A": M([99, 2, 3]), "B": M([1, 2, 3])}),
    Caso("la transpuesta no comparte memoria", "copia", "A = [1 2; 3 4];\nB = A';\nB(1, 1) = 0;", {"A": M([1, 2], [3, 4])}),
    Caso("una fila extraida no comparte memoria", "copia", "A = [1 2; 3 4];\nr = A(1, :);\nr(1) = 50;", {"A": M([1, 2], [3, 4])}),
    Caso(
        "reshape no comparte memoria",
        "copia",
        "A = 1:4;\nB = reshape(A, 2, 2);\nB(1) = 0;",
        {"A": M([1, 2, 3, 4]), "B": M([0, 3], [2, 4])},
    ),
    Caso(
        "argumento por valor",
        "copia",
        "v = [1 2 3];\nw = poner_cero(v);\nfunction x = poner_cero(x)\n  x(1) = 0;\nend",
        {"v": M([1, 2, 3]), "w": M([0, 2, 3])},
    ),
    Caso("captura por valor", "copia", "a = 2;\nf = @(x) a * x;\na = 10;\ny = f(3);", {"y": 6.0}),
    Caso("captura de matriz por valor", "copia", "k = [1 2];\ng = @() k(1);\nk(1) = 5;\nz = g();", {"z": 1.0}),
    Caso("cadena de copias", "copia", "A = [1 2];\nB = A;\nC = B;\nC(2) = 0;", {"A": M([1, 2]), "B": M([1, 2]), "C": M([1, 0])}),
    Caso("crecer una copia", "copia", "x = 1:3;\ny = x;\ny(end+1) = 4;", {"x": M([1, 2, 3]), "y": M([1, 2, 3, 4])}),
    # Control de flujo
    Caso("if elseif else", "control", "x = 7;\nif x > 10\n  r = 1;\nelseif x > 5\n  r = 2;\nelse\n  r = 3;\nend", {"r": 2.0}),
    Caso("if en una linea", "control", "x = 7; if x > 10, r = 1; elseif x > 5, r = 2; else, r = 3; end", {"r": 2.0}),
    Caso("for sobre un rango", "control", "s = 0;\nfor k = 1:10\n  s = s + k;\nend", {"s": 55.0, "k": 10.0}),
    Caso(
        "for sobre columnas",
        "control",
        "M = [1 2; 3 4];\nt = 0;\nfor col = M\n  t = t + col(2);\nend",
        {"t": 7.0, "col": np.array([[2.0], [4.0]])},
    ),
    Caso(
        "while con break y continue",
        "control",
        "n = 0; k = 0;\nwhile true\n  k = k + 1;\n  if mod(k, 2) == 0, continue, end\n  if k > 7, break, end\n  n = n + k;\nend",
        {"n": 16.0, "k": 9.0},
    ),
    Caso(
        "condicion matricial",
        "control",
        "r = 0;\nif [1 1 0], r = 1; end\nq = 0;\nif [1 2 3], q = 1; end\np = 0;\nif [], p = 1; end",
        {"r": 0.0, "q": 1.0, "p": 0.0},
    ),
    Caso(
        "switch",
        "control",
        "m = 'b';\nswitch m\n  case 'a'\n    r = 1;\n  case {'b', 'c'}\n    r = 2;\n  otherwise\n    r = 3;\nend\nswitch 4\n  case 3\n    s = 1;\n  otherwise\n    s = 0;\nend",
        {"r": 2.0, "s": 0.0},
    ),
    Caso("for vacio", "control", "c = 0;\nfor k = 1:0\n  c = c + 1;\nend", {"c": 0.0}),
    Caso("try catch", "control", "try\n  v = [1 2];\n  x = v(5);\ncatch\n  x = -1;\nend", {"x": -1.0}),
    # Funciones
    Caso("dos salidas", "funciones", "[m, i] = max([3 9 2]);\nn = max([3 9 2]);\nmm = max([1 5; 7 2]);", {"m": 9.0, "i": 2.0, "n": 9.0, "mm": M([7, 5])}),
    Caso(
        "reducciones",
        "funciones",
        "s = sum([1 2; 3 4]);\nt = sum([1 2; 3 4], 2);\nu = sum([1 2 3]);\nc = cumsum(1:4);\np = prod([1 2 3 4]);\nmn = min([4 2 8]);\nmu = mean([1 2 3 4]);",
        {"s": M([4, 6]), "t": M([3], [7]), "u": 6.0, "c": M([1, 3, 6, 10]), "p": 24.0, "mn": 2.0, "mu": 2.5},
    ),
    Caso(
        "funcion local con dos salidas",
        "funciones",
        "[a, b] = dos(4);\nc = dos(4);\nfunction [p, q] = dos(x)\n  p = x + 1;\n  q = x * 2;\nend",
        {"a": 5.0, "b": 8.0, "c": 5.0},
    ),
    Caso("manejadores", "funciones", "f = @sin;\ny = f(0);\ng = @(a, b) a + b;\nz = g(1, 2);", {"y": 0.0, "z": 3.0}),
    Caso("funcion sin parentesis", "funciones", "x = pi;\nr = rand;\nok = r >= 0 && r < 1;", {"x": float(np.pi), "ok": True}),
    Caso(
        "busqueda y predicados",
        "funciones",
        "f = find([0 3 0 5]);\nn = any([0 0 1]);\na = all([1 1 0]);\nA = [0 2; 3 4];\ng = find(A > 1)';\ne = isempty([]);\nz = size(zeros(0, 3));",
        {"f": M([2, 4]), "n": True, "a": False, "g": M([2, 3, 4]), "e": True, "z": M([0, 3])},
    ),
    Caso(
        "nargin",
        "funciones",
        "a = cuenta(1, 2);\nb = cuenta(1);\nfunction n = cuenta(x, y)\n  n = nargin;\nend",
        {"a": 2.0, "b": 1.0},
    ),
    Caso(
        "recursion",
        "funciones",
        "f = fact(5);\nfunction r = fact(n)\n  if n <= 1\n    r = 1;\n  else\n    r = n * fact(n - 1);\n  end\nend",
        {"f": 120.0},
    ),
    Caso(
        "una funcion no ve el espacio de trabajo",
        "funciones",
        "oculta = 3;\ny = lee();\nfunction r = lee()\n  r = oculta;\nend",
        error=("no_definido", 4),
    ),
    Caso("una variable oculta a una funcion", "funciones", "sum = 3;\ny = sum + 1;\nclear sum\nz = sum([1 2]);", {"y": 4.0, "z": 3.0}, ausentes=("sum",)),
    # Salida
    Caso("eco de una asignacion", "salida", "x = 5", {"x": 5.0}, salida="x = 5"),
    Caso("punto y coma suprime", "salida", "x = 5;", {"x": 5.0}, salida=""),
    Caso("ans", "salida", "3 + 4", {"ans": 7.0}, salida="ans = 7"),
    Caso("eco de una matriz", "salida", "A = [1 2; 3 4]", salida="A = 1 2 3 4"),
    Caso("formato corto", "salida", "x = 0.5\ny = pi", salida="x = 0.5000 y = 3.1416"),
    Caso("disp y fprintf", "salida", "disp('hola');\nfprintf('%d-%s\\n', 3, 'a');", salida="hola 3-a"),
    Caso("la coma no suprime", "salida", "x = 1, y = 2;", salida="x = 1"),
    Caso("eco de una cadena", "salida", "s = 'abc'", salida="s = 'abc'"),
    Caso("eco de un logico", "salida", "t = 3 > 2", {"t": True}, salida="t = logical 1"),
    # Errores y número de línea
    Caso("variable no definida", "errores", "x = 1;\ny = z + 1;", error=("no_definido", 2)),
    Caso("sintaxis", "errores", "x = (1 + ;", error=("sintaxis", 1)),
    Caso("error dentro de un bucle", "errores", "v = 1:3;\nfor k = 1:5\n  s = v(k);\nend", error=("indice_fuera", 3)),
    Caso(
        "error dentro de una funcion",
        "errores",
        "a = f(1);\nfunction y = f(x)\n  y = x + [1 2] * [3 4];\nend",
        error=("dimensiones", 3),
    ),
    Caso("error del usuario", "errores", "x = 1;\nerror('mi:id', 'fallo %d', 3);", error=("mi:id", 2), mensaje="fallo 3"),
    # Órdenes, comentarios y continuación
    Caso("clear con nombre", "ordenes", "x = 1;\ny = 2;\nclear x", {"y": 2.0}, ausentes=("x",)),
    Caso("clear sin argumentos", "ordenes", "x = 1;\ny = 2;\nclear", ausentes=("x", "y")),
    Caso(
        "comentarios y continuacion",
        "ordenes",
        "a = 1 + ... primera parte\n    2; % fin\n%{\nb = 5;\n%}\nc = 3;\n%% Seccion\nd = 4;",
        {"a": 3.0, "c": 3.0, "d": 4.0},
        ausentes=("b",),
    ),
]
