"""Funciones de forma, clase y comparación de valores."""
from __future__ import annotations

import numpy as np

from heliora.matlab.biblioteca.base import a_texto, entero, forma, matlab
from heliora.matlab.contexto import copiar
from heliora.matlab.sistemas import Sistema
from heliora.matlab.valores import (
    ErrorMatlab,
    Estructuras,
    Excepcion,
    Manejador,
    clase_de,
    como_matriz,
    normalizar,
)


@matlab("size", nargout=True)
def size(x, dim=None, nargout=1):
    """Tamaño: fila `[filas columnas]`, una dimensión, o una salida por dimensión."""
    f, c = forma(x)
    if dim is not None:
        d = entero(dim, "dim")
        if d < 1:
            raise ErrorMatlab("indice_invalido", "Dimension argument must be a positive integer scalar.")
        return float((f, c)[d - 1]) if d <= 2 else 1.0
    if nargout <= 1:
        return np.array([[float(f), float(c)]])
    resto = tuple(1.0 for _ in range(nargout - 2))
    return (float(f), float(c), *resto) if nargout > 2 else (float(f), float(c))


@matlab("numel")
def numel(x):
    """Número de elementos."""
    f, c = forma(x)
    return float(f * c)


@matlab("length")
def length(x):
    """Longitud de la dimensión mayor (0 si está vacío)."""
    f, c = forma(x)
    return float(max(f, c)) if f and c else 0.0


@matlab("ndims")
def ndims(x):
    """Número de dimensiones (siempre 2)."""
    forma(x)
    return 2.0


@matlab("isempty")
def isempty(x):
    """Indica si no tiene elementos."""
    f, c = forma(x)
    return f == 0 or c == 0


@matlab("isscalar")
def isscalar(x):
    """Indica si tiene un solo elemento."""
    return forma(x) == (1, 1)


@matlab("isvector")
def isvector(x):
    """Indica si es una fila o columna con al menos 2 elementos... o 1xN / Nx1 con N >= 1."""
    f, c = forma(x)
    return (f == 1 or c == 1) and f * c >= 1


@matlab("isrow")
def isrow(x):
    """Indica si es una fila (1×N)."""
    return forma(x)[0] == 1


@matlab("iscolumn")
def iscolumn(x):
    """Indica si es una columna (N×1)."""
    return forma(x)[1] == 1


@matlab("class")
def class_(x):
    """Nombre de la clase del valor."""
    return clase_de(x)


@matlab("isa")
def isa(x, nombre):
    """Indica si el valor pertenece a la clase o categoría indicada."""
    clase, nombre = clase_de(x), a_texto(nombre)
    return clase == nombre or (nombre in ("numeric", "float") and clase == "double")


@matlab("isnumeric")
def isnumeric(x):
    """Indica si es numérico (no lógico ni de texto)."""
    return clase_de(x) == "double"


@matlab("isfloat")
def isfloat(x):
    """Indica si es de coma flotante: solo lo son los valores numéricos, que son siempre `double`."""
    return clase_de(x) == "double"


@matlab("isinteger")
def isinteger(x):
    """Siempre falso: el intérprete no tiene tipos enteros."""
    return False


@matlab("isobject")
def isobject(x):
    """Siempre falso: el intérprete no tiene objetos de clases MATLAB."""
    return False


def _tipo_no_admitido(nombre):
    """Crea la función que rechaza un tipo entero o `single`."""
    def convertir(*_):
        """Lanza el error de tipo no admitido."""
        raise ErrorMatlab("no_admitido", f"Integer and single types are not supported: '{nombre}'.")

    return convertir


for _nombre in ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64", "single"):
    matlab(_nombre)(_tipo_no_admitido(_nombre))


@matlab("islogical")
def islogical(x):
    """Indica si es lógico."""
    return clase_de(x) == "logical"


@matlab("ischar")
def ischar(x):
    """Indica si es una cadena."""
    return type(x) is str


@matlab("iscell")
def iscell(x):
    """Indica si es una celda."""
    return clase_de(x) == "cell"


@matlab("isstruct")
def isstruct(x):
    """Indica si es una estructura."""
    return clase_de(x) == "struct"


@matlab("isreal")
def isreal(x):
    """Indica si no es complejo."""
    return clase_de(x) in ("double", "logical", "char") and not np.iscomplexobj(como_matriz(x))


@matlab("is_function_handle")
def is_function_handle(x):
    """Indica si es un manejador de función."""
    return isinstance(x, Manejador)


def _iguales(a, b):
    """Igualdad profunda de valores MATLAB (NaN distinto de NaN, como `isequal`)."""
    if isinstance(a, Excepcion) or isinstance(b, Excepcion):
        return a is b
    if isinstance(a, Sistema) or isinstance(b, Sistema):
        return clase_de(a) == clase_de(b) and a.ts == b.ts and all(map(np.array_equal, a.datos, b.datos))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_iguales(a[k], b[k]) for k in a)
    if isinstance(a, Manejador) or isinstance(b, Manejador):
        return a is b or (isinstance(a, Manejador) and isinstance(b, Manejador) and a.texto == b.texto)
    if isinstance(a, dict) or isinstance(b, dict):
        return False
    ca, cb = clase_de(a) == "cell", clase_de(b) == "cell"
    if ca != cb:
        return False
    ma, mb = (a, b) if ca else (como_matriz(a), como_matriz(b))
    if ma.shape != mb.shape:
        return False
    if ca or isinstance(ma, Estructuras):
        return all(_iguales(x, y) for x, y in zip(ma.flat, mb.flat, strict=True))
    return bool(np.all(ma == mb))


@matlab("isequal")
def isequal(a, b, *otros):
    """Indica si todos los argumentos son iguales en valor."""
    return all(_iguales(a, x) for x in (b, *otros))


@matlab("logical")
def logical(x):
    """Convierte a lógico; NaN da error."""
    m = como_matriz(x)
    if m.dtype == object:
        raise ErrorMatlab("tipo", "Wrong type of argument 'cell'.")
    if np.isnan(m).any():
        raise ErrorMatlab("tipo", "Logical conversion of NaN is not possible.")
    return normalizar(m != 0)


@matlab("double")
def double(x):
    """Convierte a double (copia)."""
    if type(x) is str:
        return normalizar(como_matriz(x).copy())
    m = como_matriz(x)
    if m.dtype == object:
        raise ErrorMatlab("tipo", "Conversion to double from cell is not possible.")
    return normalizar(m.astype(np.complex128 if np.iscomplexobj(m) else np.float64))


@matlab("char")
def char(*args):
    """Convierte códigos numéricos en cadena o concatena cadenas."""
    if len(args) == 1 and type(args[0]) is str:
        return args[0]
    if len(args) == 1:
        m = como_matriz(args[0])
        if m.dtype == object:
            return "".join(a_texto(v) for v in m.ravel(order="F"))
        if m.shape[0] > 1:
            raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")
        return "".join(chr(int(v)) for v in m.ravel().real)
    raise ErrorMatlab("no_admitido", "Character matrices with several rows are not supported.")


@matlab("deal", nargout=True)
def deal(*args, nargout=1):
    """Reparte los argumentos entre las salidas (o copia el único argumento a todas)."""
    n = max(nargout, 1)
    if len(args) == 1:
        return tuple(copiar(args[0]) if not isinstance(args[0], (float, bool, str)) else args[0] for _ in range(n))
    if len(args) != n:
        raise ErrorMatlab("dimensiones", "The number of outputs should match the number of inputs.")
    return tuple(copiar(a) if not isinstance(a, (float, bool, str)) else a for a in args)
