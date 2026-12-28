"""Traductor del árbol de `tree-sitter-matlab` a `ast` de Python.

Cada nodo generado lleva como `lineno` la línea MATLAB, de modo que la línea de un error se obtiene del
traceback del código compilado. El código generado solo llama a funciones auxiliares `_m_*` y a nombres
MATLAB; ambos se resuelven en ejecución (ver `funciones.AYUDANTES` y `interprete.Resolvedor`).
"""
from __future__ import annotations

import ast
import copy
import dataclasses
from types import CodeType

import tree_sitter_matlab as tsm
from tree_sitter import Language, Parser

from heliora.matlab.valores import ErrorMatlab

_PARSER = Parser(Language(tsm.language()))
_IGNORADOS = {"comment", "line_continuation"}
_CON_BLOQUES = {"if_statement", "for_statement", "while_statement", "switch_statement", "try_statement"}
# Nombres de Python que no se pueden usar como identificador de variable en un `ast`.
_PROHIBIDOS = {"None", "True", "False", "__debug__"}
_POTENCIAS = {"^", ".^"}
_CARGA, _ALMACENA = ast.Load(), ast.Store()
# Caracteres que, pegados a un literal acabado en punto, forman con ese punto un operador (2.^x).
_TRAS_PUNTO = (b"*", b"/", b"\\", b"^", b"'")

_BINARIOS = {
    "+": "suma", "-": "resta", ".*": "por", "*": "mtimes", "./": "rdiv", "/": "mrdivide", ".\\": "ldiv",
    "\\": "mldivide", ".^": "pot", "^": "mpower", "&": "y_", "|": "o_",
}
_COMPARACIONES = {
    "==": "igual", "~=": "distinto", "<": "menor", ">": "mayor", "<=": "menor_igual", ">=": "mayor_igual",
}
# Niveles de precedencia de los operadores infijos, de menor a mayor; todos asocian por la izquierda.
_NIVELES = (("|",), ("&",), tuple(_COMPARACIONES), (":",), ("+", "-"), ("*", "/", ".*", "./", "\\", ".\\"))
_OPERACIONES = {**_BINARIOS, **_COMPARACIONES}
_PREFIJOS = {"-": "menos", "+": "mas", "~": "no_"}
_POSTFIJOS = {"'": "ctranspuesta", ".'": "transpuesta"}
_LOGICOS = {"&&": ast.And, "||": ast.Or}


def _fichas_infijas(n):
    """Lista alternada de operandos (nodos) y operadores (cadenas) de una cadena de infijos, relacionales y rangos."""
    if n.type == "range":
        partes = [_fichas_infijas(h) for h in _hijos(n)]
        return [t for i, p in enumerate(partes) for t in ([":"] + p if i else p)]
    if n.type == "comparison_operator" or (n.type == "binary_operator" and _operador(n) not in _POTENCIAS):
        izquierda, derecha = _hijos(n)
        return _fichas_infijas(izquierda) + [_operador(n)] + _fichas_infijas(derecha)
    return [n]


def _arbol_infijo(n):
    """Árbol de operaciones `(operador, izquierda, derecha)` con la precedencia de MATLAB.

    La gramática da a `&` y `|` mayor precedencia que a los relacionales y a los rangos; aquí se reconstruye la
    jerarquía a partir de la lista plana. Un rango es `("rango", inicio, fin[, paso])`; las hojas son nodos.
    """
    fichas = _fichas_infijas(n)
    pos = 0

    def nivel(k):
        """Analiza el nivel `k` de precedencia desde la posición actual."""
        nonlocal pos
        if k == len(_NIVELES):
            pos += 1
            return fichas[pos - 1]
        izquierda = nivel(k + 1)
        while pos < len(fichas) and isinstance(fichas[pos], str) and fichas[pos] in _NIVELES[k]:
            operador = fichas[pos]
            pos += 1
            derecha = nivel(k + 1)
            if operador != ":":
                izquierda = (operador, izquierda, derecha)
            elif pos < len(fichas) and fichas[pos] == ":":
                pos += 1
                izquierda = ("rango", izquierda, nivel(k + 1), derecha)
            else:
                izquierda = ("rango", izquierda, derecha)
        return izquierda

    return nivel(0)


_INFIJOS = {"binary_operator", "comparison_operator", "range"}


def _es_corto(arbol):
    """Indica si el árbol de operaciones es un `&` o un `|`."""
    return isinstance(arbol, tuple) and arbol[0] in ("&", "|")


@dataclasses.dataclass
class Funcion:
    """Función de usuario traducida: firma y código del cuerpo."""

    nombre: str
    entradas: list
    salidas: list
    codigo: CodeType
    linea: int


@dataclasses.dataclass(eq=False, slots=True)
class Fuente:
    """Origen de un código con marcas. Cada traducción tiene la suya, aunque sea del mismo archivo."""

    ruta: str | None
    texto: str
    # Líneas donde empieza una sentencia.
    lineas: frozenset
    # Fecha de modificación del archivo leído; None si el texto no viene del disco.
    fecha: int | None = None


@dataclasses.dataclass
class Unidad:
    """Resultado de traducir un texto MATLAB."""

    codigo: CodeType | None
    funciones: list
    anonimas: list
    asignados: frozenset
    es_funcion: bool
    marcas: frozenset
    # Solo en el código con marcas, para el depurador y el perfilador.
    fuente: Fuente | None = None


def _recorrer(nodo):
    """Itera sobre un nodo y todos sus descendientes."""
    pila = [nodo]
    while pila:
        n = pila.pop()
        yield n
        pila.extend(reversed(n.children))


def _texto(nodo):
    """Texto fuente de un nodo."""
    return nodo.text.decode("utf-8")


def _hijos(nodo):
    """Hijos con nombre de un nodo, sin comentarios ni continuaciones de línea.

    La gramática envuelve en `_expression` el operando de `~` cuando es un argumento, como en `f(~x)`.
    """
    return [c.named_children[0] if c.type == "_expression" else c for c in nodo.named_children if c.type not in _IGNORADOS]


def _operador(nodo):
    """Token del operador de un nodo binario, unario o postfijo."""
    return next(_texto(c) for c in nodo.children if not c.is_named)


def _tiene_fin(nodo):
    """Indica si el subárbol usa `end` ligado a un índice de este nivel (las anónimas tienen el suyo)."""
    if nodo.type == "end_keyword":
        return True
    return nodo.type != "lambda" and any(_tiene_fin(c) for c in nodo.children)


def _aplanar(nodo):
    """Descompone una cadena de accesos en su base y la lista de accesos `(tipo, carga)`.

    Los tipos son `()` y `{}` (carga: nodos de los argumentos), `.` (carga: nombre del campo) y `.()` (carga:
    nodo de la expresión del campo dinámico).
    """
    t = nodo.type
    if t == "function_call":
        base, accesos = _aplanar(nodo.child_by_field_name("name"))
        accesos.append(_acceso_de_llamada(nodo))
        return base, accesos
    if t == "field_expression":
        base, accesos = _aplanar(nodo.child_by_field_name("object"))
        for campo in nodo.children_by_field_name("field"):
            accesos.extend(_accesos_de_campo(campo))
        return base, accesos
    return nodo, []


def _acceso_de_llamada(nodo):
    """Acceso `()` o `{}` de un nodo `function_call`."""
    argumentos = next((c for c in nodo.children if c.type == "arguments"), None)
    tipo = "{}" if any(c.type == "{" for c in nodo.children) else "()"
    return tipo, [] if argumentos is None else _hijos(argumentos)


def _accesos_de_campo(campo):
    """Accesos que introduce un hijo `field` de un `field_expression`."""
    if campo.type == "identifier":
        return [(".", _texto(campo))]
    if campo.type == "indirect_access":
        return [(".()", _hijos(campo)[0])]
    if campo.type == "field_expression":
        # La gramática agrupa `S.s.q{2}{1}` como `S . ((s.q{2}){1})`: el campo es a su vez una cadena de accesos
        # cuya base es el nombre del primer campo.
        base, accesos = _aplanar(campo)
        return _accesos_de_campo(base) + accesos
    base, accesos = _aplanar_campo(campo)
    return base + accesos


def _aplanar_campo(llamada):
    """Accesos de un campo con índices (`s.a(2)`): el nombre del campo seguido de sus índices."""
    interior = llamada.child_by_field_name("name")
    if interior.type == "function_call":
        base, accesos = _aplanar_campo(interior)
    else:
        base, accesos = _accesos_de_campo(interior), []
    return base, accesos + [_acceso_de_llamada(llamada)]


def _raiz(nodo):
    """Nombre de la variable que se asigna en un destino, o None si no es un destino válido."""
    base, _ = _aplanar(nodo)
    return _texto(base) if base.type == "identifier" else None


def _asignados(nodo, nombres):
    """Acumula los nombres asignados en un subárbol."""
    t = nodo.type
    if t in ("function_definition", "lambda"):
        return
    if t == "assignment":
        izquierda = nodo.child_by_field_name("left")
        destinos = _hijos(izquierda) if izquierda.type == "multioutput_variable" else [izquierda]
        for d in destinos:
            raiz = _raiz(d) if d.type != "ignored_argument" else None
            if raiz:
                nombres.add(raiz)
    elif t == "iterator":
        nombres.add(_texto(_hijos(nodo)[0]))
    elif t == "catch_clause":
        ident = next((c for c in nodo.children if c.type == "identifier"), None)
        if ident is not None:
            nombres.add(_texto(ident))
    for c in nodo.children:
        _asignados(c, nombres)


def _separar_puntos(fuente):
    """Separa del literal el punto que pertenece al operador siguiente.

    MATLAB lee `2.^x` como `2 .^ x`; la gramática lo analiza como el literal `2.` y el operador `^`.
    Insertar un espacio antes del punto no altera las líneas.
    """
    cortes = sorted(
        (
            n.end_byte - 1
            for n in _recorrer(_PARSER.parse(fuente).root_node)
            if n.type == "number" and n.text.endswith(b".") and fuente[n.end_byte:n.end_byte + 1] in _TRAS_PUNTO
        ),
        reverse=True,
    )
    for corte in cortes:
        fuente = fuente[:corte] + b" " + fuente[corte:]
    return fuente


def _validar(raiz):
    """Lanza `ErrorMatlab('sintaxis')` con la línea del primer error de análisis."""
    if not raiz.has_error:
        return
    malo = next((n for n in _recorrer(raiz) if n.type == "ERROR" or n.is_missing), raiz)
    raise ErrorMatlab("sintaxis", "Parse error: invalid syntax.", malo.start_point[0] + 1)


class _Traductor:
    """Traduce las sentencias y expresiones de una unidad (script o cuerpo de función)."""

    def __init__(self, nombre_archivo, anonimas, marcar=False):
        """Crea el traductor.

        Args:
            nombre_archivo: nombre con el que se compila el código (determina el archivo de los errores).
            anonimas: lista compartida donde se añaden los cuerpos compilados de las funciones anónimas.
            marcar: inserta `_m_marca(línea)` delante de cada sentencia que no siga en la línea de la anterior,
                `_m_pasada(línea)` en la condición de los `while` y `_m_salida()` al terminar cada unidad.
        """
        self.nombre_archivo = nombre_archivo
        self.anonimas = anonimas
        self.asignados = frozenset()
        self.linea = 1
        self.marcar = marcar
        self.marcas = []
        # Línea cuya marca es con certeza la última ejecutada al llegar a este punto del código, o None.
        self.abierta = None
        self.niveles = []
        self.sentencias_de = {
            "assignment": self._asignacion, "command": self._orden, "identifier": self._nombre_suelto,
            "if_statement": self._si, "for_statement": self._para, "while_statement": self._mientras,
            "switch_statement": self._conmutar, "try_statement": self._intentar,
            "break_statement": self._romper, "continue_statement": self._continuar,
            "return_statement": self._retornar,
        }
        self.expresiones_de = {
            "number": self._numero, "string": self._cadena, "identifier": self._identificador,
            "range": self._infijo, "matrix": self._matriz, "cell": self._celda,
            "binary_operator": self._binario, "comparison_operator": self._infijo,
            "boolean_operator": self._logico, "unary_operator": self._prefijo, "not_operator": self._prefijo,
            "postfix_operator": self._postfijo, "parenthesis": self._parentesis,
            "function_call": self._cadena_de_accesos, "field_expression": self._cadena_de_accesos,
            "lambda": self._anonima, "handle_operator": self._manejador, "end_keyword": self._fin,
            "spread_operator": self._dos_puntos,
        }

    # -- construcción de nodos ------------------------------------------------------------------------------

    def _n(self, clase, *args, **kwargs):
        """Crea un nodo `ast` situado en la línea MATLAB actual."""
        nodo = clase(*args, **kwargs)
        nodo.lineno = nodo.end_lineno = self.linea
        nodo.col_offset = nodo.end_col_offset = 0
        return nodo

    def _nombre(self, identificador, contexto=_CARGA):
        """Referencia a un nombre."""
        return self._n(ast.Name, identificador, contexto)

    def _const(self, valor):
        """Constante literal."""
        return self._n(ast.Constant, valor)

    def _tupla(self, elementos):
        """Tupla de expresiones."""
        return self._n(ast.Tuple, list(elementos), _CARGA)

    def _ayuda(self, nombre, *args, **claves):
        """Llamada a la función auxiliar `_m_nombre`."""
        return self._n(
            ast.Call, self._nombre("_m_" + nombre), list(args),
            [self._n(ast.keyword, k, v) for k, v in claves.items()],
        )

    def _sentencia_expr(self, valor):
        """Sentencia que evalúa una expresión."""
        return self._n(ast.Expr, valor)

    # -- unidades ---------------------------------------------------------------------------------------------

    def cuerpo(self, nodos, asignados):
        """Traduce una lista de sentencias con el conjunto dado de nombres asignados.

        Args:
            nodos: nodos hermanos (hijos de `source_file` o `block`).
            asignados: nombres que el código de la unidad asigna.

        Returns:
            Lista de sentencias `ast`.
        """
        previos = self.asignados
        self.asignados = asignados
        self.abierta = None
        try:
            sentencias = self._sentencias(nodos)
            if self.marcar and sentencias:
                return [self._n(ast.Try, sentencias, [], [], [self._sentencia_expr(self._ayuda("salida"))])]
            return sentencias
        finally:
            self.asignados = previos

    def _sentencias(self, nodos):
        """Traduce sentencias; una sentencia sin `;` detrás muestra su resultado."""
        salida = []
        for i, nodo in enumerate(nodos):
            if not nodo.is_named or nodo.type in _IGNORADOS or nodo.type == "function_definition":
                continue
            siguiente = nodo.next_sibling
            while siguiente is not None and siguiente.type in _IGNORADOS:
                siguiente = siguiente.next_sibling
            mostrar = siguiente is None or siguiente.type != ";"
            self.linea = nodo.start_point[0] + 1
            if self.marcar and self.linea != self.abierta:
                # Tras un `end` o en otra vuelta de un `for`, la línea puede ser o no la última ejecutada.
                sigue = [self._const(True)] if self.linea in self.marcas else []
                self.marcas.append(self.linea)
                self.abierta = self.linea
                salida.append(self._sentencia_expr(self._ayuda("marca", self._const(self.linea), *sigue)))
            metodo = self.sentencias_de.get(nodo.type, self._expresion_suelta)
            salida.extend(metodo(nodo, mostrar))
            if nodo.type in _CON_BLOQUES:
                self.abierta = self._si_una_linea(nodo)
        return salida

    def _bloque(self, nodo, abierta):
        """Traduce un `block` (o su ausencia) como lista de sentencias no vacía; `abierta` es la línea en curso al entrar."""
        if nodo is None:
            return [self._n(ast.Pass)]
        self.abierta = abierta
        return self._sentencias(nodo.children) or [self._n(ast.Pass)]

    @staticmethod
    def _si_una_linea(nodo):
        """Línea de una sentencia que ocupa solo una, o None."""
        return nodo.start_point[0] + 1 if nodo.start_point[0] == nodo.end_point[0] else None

    # -- expresiones --------------------------------------------------------------------------------------------

    def expresion(self, nodo):
        """Traduce una expresión a un `ast.expr`."""
        metodo = self.expresiones_de.get(nodo.type)
        if metodo is None:
            raise ErrorMatlab("no_admitido", f"Unsupported construct: {nodo.type}.", nodo.start_point[0] + 1)
        previa, self.linea = self.linea, nodo.start_point[0] + 1
        try:
            return metodo(nodo)
        finally:
            self.linea = previa

    def _numero(self, n):
        """Literal numérico."""
        texto = _texto(n).lower()
        if texto[-1] in "ij":
            return self._const(complex(0.0, float(texto[:-1])))
        return self._const(float(int(texto, 16)) if texto.startswith("0x") else float(texto))

    def _cadena(self, n):
        """Literal de cadena; la comilla doblada es una comilla."""
        texto = _texto(n)
        return self._const(texto[1:-1].replace(texto[0] * 2, texto[0]))

    def _identificador(self, n):
        """Identificador suelto: variable o función sin argumentos.

        Un nombre asignado en la unidad puede no ser aún variable (`i`, `j`), así que lo que se carga es un dato
        solo si su tipo es de datos; en otro caso se resuelve como en un nombre no asignado.
        """
        nombre = self._variable(n)
        carga = self._nombre(nombre)
        if nombre not in self.asignados:
            return self._ayuda("valor", carga)
        clase = self._n(ast.Attribute, self._nombre(nombre), "__class__", _CARGA)
        es_dato = self._n(ast.Compare, clase, [self._n(ast.In)], [self._nombre("_m_datos")])
        return self._n(ast.IfExp, es_dato, carga, self._ayuda("valor", self._nombre(nombre)))

    def _variable(self, n):
        """Nombre de un identificador, rechazando los que Python no admite como variable."""
        nombre = _texto(n)
        if nombre in _PROHIBIDOS:
            raise ErrorMatlab("no_admitido", f"The name '{nombre}' is reserved.", self.linea)
        return nombre

    def _dos_puntos(self, n):
        """Índice `:` completo."""
        return self._const(":")

    def _parentesis(self, n):
        """Expresión entre paréntesis."""
        return self.expresion(_hijos(n)[0])

    def _binario(self, n):
        """Operador binario aritmético o lógico elemento a elemento."""
        if _operador(n) in _POTENCIAS:
            return self._potencias(n)
        return self._infijo(n)

    def _infijo(self, n):
        """Cadena de infijos, relacionales y rangos con la precedencia de MATLAB."""
        return self._emitir(_arbol_infijo(n))

    def _emitir(self, arbol):
        """Traduce un árbol de `_arbol_infijo`."""
        if not isinstance(arbol, tuple):
            return self.expresion(arbol)
        operandos = [self._emitir(a) for a in arbol[1:]]
        if arbol[0] == "rango":
            return self._ayuda("rango", *operandos)
        return self._ayuda(_OPERACIONES[arbol[0]], *operandos)

    def _potencias(self, n):
        """Traduce `a^b^c` como `(a^b)^c` y `-a^b` como `-(a^b)`.

        La gramática asocia las potencias por la derecha y enlaza el prefijo antes que la potencia; MATLAB las
        asocia por la izquierda y da a la potencia mayor precedencia que al prefijo.
        """
        base, resto = _hijos(n)
        operador = _operador(n)
        pasos = []
        while resto.type == "binary_operator" and _operador(resto) in _POTENCIAS:
            exponente, siguiente = _hijos(resto)
            pasos.append((operador, exponente))
            operador, resto = _operador(resto), siguiente
        pasos.append((operador, resto))

        def plegar(operando):
            resultado = self.expresion(operando)
            for paso, exponente in pasos:
                resultado = self._ayuda(_BINARIOS[paso], resultado, self.expresion(exponente))
            return resultado

        if base.type in ("unary_operator", "not_operator"):
            return self._ayuda(_PREFIJOS[_operador(base)], plegar(_hijos(base)[-1]))
        return plegar(base)

    def _prefijo(self, n):
        """Operador prefijo; el menos de un literal se pliega."""
        operando = self.expresion(_hijos(n)[-1])
        operador = _operador(n)
        if operador == "-" and isinstance(operando, ast.Constant) and not isinstance(operando.value, str):
            return self._const(-operando.value)
        return self._ayuda(_PREFIJOS[operador], operando)

    def _postfijo(self, n):
        """Transpuesta `'` o `.'`."""
        return self._ayuda(_POSTFIJOS[_operador(n)], self.expresion(_hijos(n)[0]))

    def _logico(self, n):
        """`&&` y `||` con cortocircuito; devuelven siempre `bool`."""
        operandos = [self._ayuda("cond", self.expresion(o)) for o in _hijos(n)]
        return self._n(ast.BoolOp, _LOGICOS[_operador(n)](), operandos)

    def _elemento(self, n):
        """Elemento de una lista de argumentos o de un literal; las listas separadas por comas se expanden."""
        if n.type in ("function_call", "field_expression"):
            _, accesos = _aplanar(n)
            if accesos and accesos[-1][0] in ("{}", ".", ".()"):
                return self._n(ast.Starred, self._lectura(n, lista=True), _CARGA)
        return self.expresion(n)

    def _elementos(self, nodos):
        """Traduce elementos de una lista (filas de un literal)."""
        return [self._elemento(n) for n in nodos]

    def _argumentos(self, nodos):
        """Traduce argumentos de una llamada o índice registrando la posición de cada uno para `end`."""
        salida = []
        for k, nodo in enumerate(nodos):
            self.niveles.append((k, len(nodos)))
            try:
                salida.append(self._elemento(nodo))
            finally:
                self.niveles.pop()
        return salida

    def _matriz(self, n):
        """Literal de matriz `[a, b; c, d]`."""
        filas = [self._ayuda("hcat", *self._elementos(_hijos(f))) for f in _hijos(n) if f.type == "row"]
        if not filas:
            return self._ayuda("vacio")
        return filas[0] if len(filas) == 1 else self._ayuda("vcat", *filas)

    def _celda(self, n):
        """Literal de celda `{a, b; c, d}`."""
        filas = [self._n(ast.List, self._elementos(_hijos(f)), _CARGA) for f in _hijos(n) if f.type == "row"]
        return self._ayuda("celda", self._n(ast.List, filas, _CARGA))

    def _fin(self, n):
        """`end` dentro de un índice: se resuelve en ejecución contra el objeto indexado en ese nivel."""
        if not self.niveles:
            raise ErrorMatlab("sintaxis", "'end' is not inside an index expression.", self.linea)
        niveles = [self._tupla([self._const(k), self._const(t)]) for k, t in reversed(self.niveles)]
        return self._ayuda("fin", self._tupla(niveles))

    def _manejador(self, n):
        """Manejador `@nombre`; el nombre se resuelve al crearlo."""
        nombre = _texto(_hijos(n)[0])
        return self._ayuda("manejador", self._const(nombre), self._nombre(nombre))

    def _anonima(self, n):
        """Función anónima `@(a, b) expresión`: el cuerpo se compila aparte y captura por valor al crearse."""
        parametros = [_texto(p) for p in _hijos(_hijos(n)[0])] if _hijos(n)[0].type == "arguments" else []
        cuerpo = _hijos(n)[-1]
        previos = (self.asignados, self.niveles)
        self.asignados, self.niveles = frozenset(parametros), []
        try:
            libres = sorted({_texto(i) for i in _recorrer(cuerpo) if i.type == "identifier"} - set(parametros))
            expresion = self._expresion_con_salidas(cuerpo)
        finally:
            self.asignados, self.niveles = previos
        modulo = ast.fix_missing_locations(self._n(ast.Expression, expresion))
        self.anonimas.append(compile(modulo, self.nombre_archivo, "eval"))
        return self._ayuda(
            "anonima", self._const(_texto(n)), self._const(tuple(parametros)),
            self._n(ast.Subscript, self._nombre("_m_anon"), self._const(len(self.anonimas) - 1), _CARGA),
            self._const(tuple(libres)), self._nombre("_m_g"),
        )

    def _expresion_con_salidas(self, cuerpo):
        """Cuerpo de una anónima: si es una llamada, pide tantas salidas como se pidan a la anónima."""
        if cuerpo.type == "function_call":
            return self._lectura(cuerpo, nargout=self._ayuda("nsal"))
        if cuerpo.type == "identifier" and _texto(cuerpo) not in self.asignados:
            return self._ayuda("valor", self._nombre(self._variable(cuerpo)), nargout=self._ayuda("nsal"))
        return self.expresion(cuerpo)

    # -- cadenas de accesos -------------------------------------------------------------------------------------

    def _cadena_de_accesos(self, n):
        """Lectura de una expresión con índices, llaves o campos que da un único valor."""
        return self._lectura(n)

    def _lectura(self, n, nargout=1, lista=False):
        """Traduce una cadena de accesos de lectura.

        Args:
            n: nodo `function_call` o `field_expression`.
            nargout: salidas que se piden al último acceso `()` (entero o expresión `ast`).
            lista: si es True, un último `{}` o `.` da la tupla de todos los valores en lugar de uno.
        """
        base, accesos = _aplanar(n)
        salidas = nargout if isinstance(nargout, ast.AST) else self._const(nargout)
        if base.type == "identifier":
            nombre = self._variable(base)
            if accesos and accesos[0][0] == "()":
                actual = self._llamada(self._nombre(nombre), accesos[0][1], salidas if len(accesos) == 1 else None)
                accesos = accesos[1:]
            else:
                actual = self._identificador(base)
        else:
            actual = self.expresion(base)
        for i, (tipo, carga) in enumerate(accesos):
            ultimo = i == len(accesos) - 1
            if tipo == "()":
                actual = self._llamada(actual, carga, salidas if ultimo else None)
            elif tipo == "{}":
                actual = self._indice_de_celda(actual, carga, ultimo and lista)
            else:
                nombre_campo = self._const(carga) if tipo == "." else self.expresion(carga)
                actual = self._ayuda("campos" if ultimo and lista else "campo", actual, nombre_campo)
        return actual

    def _indice_de_celda(self, actual, nodos, como_lista):
        """Lectura `x{args}`."""
        return self._ayuda("llaves" if como_lista else "llave", *self._argumentos_de(actual, nodos))

    def _llamada(self, cabeza, nodos, nargout):
        """Llamada o indexado `cabeza(args)`; en ejecución se decide según sea la cabeza una función o un dato."""
        salidas = self._const(1) if nargout is None else nargout
        return self._n(ast.Call, self._nombre("_m_ll"), self._argumentos_de(cabeza, nodos),
                       [self._n(ast.keyword, "nargout", salidas)])

    def _argumentos_de(self, cabeza, nodos):
        """Argumentos `[cabeza, *args]` de una llamada; con `end` en algún argumento se apila la cabeza antes."""
        args = self._argumentos(nodos)
        if not any(_tiene_fin(a) for a in nodos):
            return [cabeza, *args]
        cierre = self._ayuda("cierra", self._tupla([self._ayuda("abre", cabeza), *args]))
        return [self._n(ast.Starred, cierre, _CARGA)]

    # -- sentencias ---------------------------------------------------------------------------------------------

    def _expresion_suelta(self, n, mostrar):
        """Expresión sin asignación: asigna `ans` y la muestra, salvo que sea un nombre de variable."""
        if n.type in ("function_call", "field_expression"):
            valor = self._lectura(n, nargout=0)
        else:
            valor = self.expresion(n)
        return [self._sentencia_expr(self._ayuda("ans", self._ceder_si_referencia(n, valor), self._const(mostrar)))]

    def _nombre_suelto(self, n, mostrar):
        """Sentencia formada por un nombre: muestra la variable o llama a la función sin argumentos."""
        nombre = self._variable(n)
        return [self._sentencia_expr(self._ayuda("nombre", self._const(nombre), self._nombre(nombre),
                                                self._const(mostrar)))]

    def _orden(self, n, mostrar):
        """Sintaxis de orden: `nombre palabra ...` equivale a `nombre('palabra', ...)` sin salidas."""
        nodo_nombre, *palabras = [c for c in n.named_children if c.type not in _IGNORADOS]
        nombre = _texto(nodo_nombre)
        if not palabras:
            return self._nombre_suelto(nodo_nombre, mostrar)
        llamada = self._n(ast.Call, self._nombre("_m_ll"),
                          [self._nombre(nombre), *(self._const(_texto(p)) for p in palabras)],
                          [self._n(ast.keyword, "nargout", self._const(0))])
        return [self._sentencia_expr(self._ayuda("ans", llamada, self._const(False)))]

    def _es_referencia(self, n):
        """Indica si el nodo es una expresión que devuelve un valor ya referenciado por otro lugar."""
        if n.type == "parenthesis":
            return self._es_referencia(_hijos(n)[0])
        if n.type == "identifier":
            return True
        if n.type in ("function_call", "field_expression"):
            _, accesos = _aplanar(n)
            return bool(accesos) and accesos[-1][0] in ("{}", ".", ".()")
        return False

    def _ceder_si_referencia(self, n, valor):
        """Envuelve en `ceder` el valor de una expresión de referencia (la segunda referencia lo hace compartido)."""
        return self._ayuda("ceder", valor) if self._es_referencia(n) else valor

    def _asignacion(self, n, mostrar):
        """Asignación a una variable, a una ruta de accesos o a varias salidas."""
        izquierda, derecha = n.child_by_field_name("left"), n.child_by_field_name("right")
        if izquierda.type == "multioutput_variable":
            return self._asignacion_multiple(izquierda, derecha, mostrar)
        nombre = _raiz(izquierda)
        if nombre is None:
            raise ErrorMatlab("sintaxis", "Invalid assignment target.", self.linea)
        if nombre in _PROHIBIDOS:
            raise ErrorMatlab("no_admitido", f"The name '{nombre}' is reserved.", self.linea)
        _, accesos = _aplanar(izquierda)
        if not accesos:
            valor = self._ceder_si_referencia(derecha, self._derecha(derecha))
            sentencias = [self._n(ast.Assign, [self._nombre(nombre, _ALMACENA)], valor)]
        else:
            borrar = (derecha.type == "matrix" and not _hijos(derecha) and accesos[-1][0] == "()")
            valor = self._nombre("_m_BORRAR") if borrar else self._derecha(derecha)
            ruta = self._ruta(nombre, accesos)
            sentencias = [self._sentencia_expr(self._ayuda("asignar", self._const(nombre), ruta, valor))]
        if mostrar:
            sentencias.append(self._sentencia_expr(
                self._ayuda("mostrar", self._const(nombre), self._nombre(nombre))))
        return sentencias

    def _derecha(self, n):
        """Lado derecho de una asignación de un solo valor."""
        if n.type in ("function_call", "field_expression"):
            return self._lectura(n)
        return self.expresion(n)

    def _ruta(self, nombre, accesos):
        """Ruta de escritura `((tipo, carga), ...)`; las cargas con `end` se evalúan contra el valor previo."""
        pasos = []
        for tipo, carga in accesos:
            if tipo in ("()", "{}"):
                args = self._argumentos(carga)
                if any(_tiene_fin(a) for a in carga):
                    previa = self._tupla(copy.deepcopy(pasos))
                    objeto = self._ayuda("prefijo", self._const(nombre), previa)
                    cierre = self._ayuda("cierra", self._tupla([self._ayuda("abre", objeto), *args]))
                    valor = self._n(ast.Subscript, cierre, self._n(ast.Slice, self._const(1), None, None), _CARGA)
                else:
                    valor = self._tupla(args)
            elif tipo == ".":
                valor = self._const(carga)
            else:
                valor = self.expresion(carga)
            pasos.append(self._tupla([self._const(tipo.replace(".()", ".")), valor]))
        return self._tupla(pasos)

    def _asignacion_multiple(self, izquierda, derecha, mostrar):
        """Asignación `[a, b] = f(...)`: la llamada devuelve exactamente tantos valores como destinos."""
        destinos = _hijos(izquierda)
        if derecha.type in ("function_call", "field_expression"):
            _, accesos = _aplanar(derecha)
            ultimo = accesos[-1][0] if accesos else None
            lectura = self._lectura(derecha, nargout=len(destinos), lista=True)
            if ultimo in ("{}", ".", ".()"):
                valor = self._ayuda("exactas", lectura, self._const(len(destinos)))
            else:
                valor = lectura if len(destinos) > 1 else self._tupla([lectura])
        elif derecha.type == "identifier" and len(destinos) > 1 and _texto(derecha) not in self.asignados:
            # `[a, b] = f` llama a la función `f` sin argumentos pidiendo todas las salidas. Una variable de la
            # unidad (también un manejador) es un solo valor y sigue la rama general.
            valor = self._llamada(self._nombre(self._variable(derecha)), [], self._const(len(destinos)))
        else:
            valor = self._ayuda("exactas", self._tupla([self.expresion(derecha)]), self._const(len(destinos)))
        elementos = [self._destino(d) for d in destinos]
        sentencias = [self._n(ast.Assign, [self._n(ast.Tuple, elementos, _ALMACENA)], valor)]
        if mostrar:
            for d in destinos:
                nombre = _raiz(d) if d.type != "ignored_argument" else None
                if nombre:
                    sentencias.append(self._sentencia_expr(
                        self._ayuda("mostrar", self._const(nombre), self._nombre(nombre))))
        return sentencias

    def _destino(self, d):
        """Destino de una asignación múltiple: variable, `~` o ruta (mediante un objeto con `__setitem__`)."""
        if d.type == "ignored_argument":
            sumidero = self._nombre("_m_vertedero")
        elif d.type == "identifier":
            return self._nombre(self._variable(d), _ALMACENA)
        else:
            nombre = _raiz(d)
            _, accesos = _aplanar(d)
            sumidero = self._ayuda("destino", self._const(nombre), self._ruta(nombre, accesos))
        return self._n(ast.Subscript, sumidero, self._const(0), _ALMACENA)

    def _condicion(self, n):
        """Condición de `if`/`while`: `&` y `|` cortocircuitan cuando el operando izquierdo es escalar."""
        while n.type == "parenthesis":
            n = _hijos(n)[0]
        if n.type == "boolean_operator":
            return self.expresion(n)
        arbol = _arbol_infijo(n) if n.type in _INFIJOS else n
        if _es_corto(arbol):
            return self._corto(arbol)
        return self._ayuda("cond", self._emitir(arbol))

    def _corto(self, arbol):
        """`izquierda & derecha` o `izquierda | derecha` en una condición, con cortocircuito."""
        y = arbol[0] == "&"
        izquierda, derecha = (self._operando_corto(a) for a in arbol[1:])
        return self._n(ast.BoolOp, ast.And() if y else ast.Or(),
                       [self._ayuda("corto_y" if y else "corto_o", izquierda), self._ayuda("resto_y" if y else "resto_o", derecha)])

    def _operando_corto(self, a):
        """Operando de un `&` o `|` en una condición: sin reducir a `bool` si es otro `&`/`|` anidado."""
        if not isinstance(a, tuple):
            while a.type == "parenthesis":
                a = _hijos(a)[0]
            if a.type in _INFIJOS:
                a = _arbol_infijo(a)
        return self._ayuda("valor_logico", self._corto(a)) if _es_corto(a) else self._emitir(a)

    def _si(self, n, mostrar):
        """Sentencia `if / elseif / else`."""
        cabecera = self.linea
        condicion = self._condicion(_hijos(n)[0])
        cuerpo = self._bloque(next((c for c in n.children if c.type == "block"), None), cabecera)
        # Los bloques se traducen en el orden del texto, del que dependen las marcas, y después se encadenan.
        ramas = []
        for clausula in (c for c in n.children if c.type in ("elseif_clause", "else_clause")):
            self.linea = clausula.start_point[0] + 1
            alternativa = self._condicion(_hijos(clausula)[0]) if clausula.type == "elseif_clause" else None
            ramas.append((alternativa, self._bloque(next((c for c in clausula.children if c.type == "block"), None), cabecera)))
        resto = []
        for alternativa, bloque in reversed(ramas):
            resto = bloque if alternativa is None else [self._n(ast.If, alternativa, bloque, resto)]
        return [self._n(ast.If, condicion, cuerpo, resto)]

    def _mientras(self, n, mostrar):
        """Sentencia `while`."""
        condicion = self._condicion(_hijos(n)[0])
        if self.marcar:
            condicion = self._n(ast.BoolOp, ast.And(), [self._ayuda("pasada", self._const(self.linea)), condicion])
        cuerpo = self._bloque(next((c for c in n.children if c.type == "block"), None), self.linea)
        return [self._n(ast.While, condicion, cuerpo, [])]

    def _para(self, n, mostrar):
        """Sentencia `for`: itera sobre las columnas del valor (los rangos no se materializan)."""
        iterador = next(c for c in n.children if c.type == "iterator")
        variable, valor = _hijos(iterador)
        nombre = self._const(self._variable(variable))
        if valor.type == "range":
            origen = self._ayuda("para_rango", nombre, *[self.expresion(o) for o in self._extremos_de_rango(valor)])
        else:
            origen = self._ayuda("para_columnas", nombre, self.expresion(valor))
        cuerpo = self._bloque(next((c for c in n.children if c.type == "block"), None), self._si_una_linea(n))
        return [self._n(ast.For, self._nombre(self._variable(variable), _ALMACENA), origen, cuerpo, [])]

    def _extremos_de_rango(self, n):
        """Nodos `[inicio, fin, paso]` (o `[inicio, fin]`) de un rango."""
        elementos = _hijos(n)
        return [elementos[0], elementos[2], elementos[1]] if len(elementos) == 3 else elementos

    def _conmutar(self, n, mostrar):
        """Sentencia `switch`: se calcula una vez el caso que coincide y se compara el índice."""
        cabecera = self.linea
        valor = self.expresion(_hijos(n)[0])
        casos = [c for c in n.children if c.type == "case_clause"]
        otro = next((c for c in n.children if c.type == "otherwise_clause"), None)
        etiquetas = self._tupla([self.expresion(_hijos(c)[0]) for c in casos])
        empuja = self._sentencia_expr(self._ayuda("conmutar", valor, etiquetas))
        bloques = [self._bloque(next((b for b in c.children if b.type == "block"), None), cabecera) for c in casos]
        resto = [] if otro is None else self._bloque(next((c for c in otro.children if c.type == "block"), None), cabecera)
        for i, bloque in reversed(list(enumerate(bloques))):
            resto = [self._n(ast.If, self._ayuda("es_caso", self._const(i)), bloque, resto)]
        desempila = [self._sentencia_expr(self._ayuda("fin_conmutar"))]
        return [empuja, self._n(ast.Try, resto or [self._n(ast.Pass)], [], [], desempila)]

    def _intentar(self, n, mostrar):
        """Sentencia `try / catch`: captura exactamente lo que `ejecutar` informaría como `ErrorMatlab`."""
        cuerpo = self._bloque(next((c for c in n.children if c.type == "block"), None), self.linea)
        clausula = next((c for c in n.children if c.type == "catch_clause"), None)
        captura = self._ayuda("capturar")
        manejador = []
        if clausula is not None:
            ident = next((c for c in clausula.children if c.type == "identifier"), None)
            manejador.append(
                self._n(ast.Assign, [self._nombre(self._variable(ident), _ALMACENA)], captura)
                if ident is not None else self._sentencia_expr(captura))
            manejador.extend(self._bloque(next((c for c in clausula.children if c.type == "block"), None), self._si_una_linea(n)))
        else:
            manejador.append(self._sentencia_expr(captura))
        gestor = self._n(ast.ExceptHandler, self._nombre("_m_Exception"), None, manejador)
        return [
            self._sentencia_expr(self._ayuda("marcar")),
            self._n(ast.Try, cuerpo, [gestor], [], [self._sentencia_expr(self._ayuda("desmarcar"))]),
        ]

    def _romper(self, n, mostrar):
        """Sentencia `break`."""
        return [self._n(ast.Break)]

    def _continuar(self, n, mostrar):
        """Sentencia `continue`."""
        return [self._n(ast.Continue)]

    def _retornar(self, n, mostrar):
        """Sentencia `return`."""
        return [self._sentencia_expr(self._ayuda("retorno"))]

    # -- funciones ----------------------------------------------------------------------------------------------

    def funcion(self, n):
        """Traduce una `function_definition` a `Funcion`."""
        self.linea = n.start_point[0] + 1
        nombre = _texto(n.child_by_field_name("name"))
        salidas = self._nombres_de(next((c for c in n.children if c.type == "function_output"), None))
        argumentos = next((c for c in n.children if c.type == "function_arguments"), None)
        entradas = self._nombres_de(argumentos)
        bloque = next((c for c in n.children if c.type == "block"), None)
        nombres = set(entradas) | set(salidas)
        if bloque is not None:
            _asignados(bloque, nombres)
        nodos = [] if bloque is None else bloque.children
        cuerpo = self.cuerpo(nodos, frozenset(nombres)) or [self._n(ast.Pass)]
        codigo = _a_codigo(cuerpo, self.nombre_archivo).replace(co_name=nombre)
        return Funcion(nombre, entradas, salidas, codigo, self.linea)

    def _nombres_de(self, nodo):
        """Identificadores de una lista de parámetros o salidas (`~` se conserva como `~`)."""
        if nodo is None:
            return []
        if nodo.type == "identifier":
            return [_texto(nodo)]
        if nodo.type == "ignored_argument":
            return ["~"]
        salida = []
        for c in nodo.children:
            if c.type in ("identifier", "ignored_argument"):
                salida.append(_texto(c) if c.type == "identifier" else "~")
            elif c.type == "multioutput_variable":
                salida.extend(self._nombres_de(c))
        return salida


def _a_codigo(cuerpo, nombre_archivo):
    """Compila las sentencias generadas; lo que Python rechaza (`break` fuera de un bucle) es un error de sintaxis MATLAB."""
    try:
        return compile(ast.fix_missing_locations(ast.Module(cuerpo, [])), nombre_archivo, "exec")
    except SyntaxError as e:
        raise ErrorMatlab("sintaxis", str(e.msg), e.lineno) from None


def traducir(codigo, nombre_archivo="<matlab>", marcar=False):
    """Traduce un texto MATLAB (script o archivo de función) a código ejecutable.

    Args:
        codigo: texto MATLAB.
        nombre_archivo: nombre con el que se compila; los errores lo devuelven para situar el archivo.
        marcar: prepara el código para el depurador y el perfilador, con una marca por línea con sentencias.

    Returns:
        `Unidad` con el código del script y las funciones definidas en el texto.

    Raises:
        ErrorMatlab: `sintaxis` si el texto no se puede analizar o `no_admitido` si usa algo fuera del lenguaje.
    """
    fuente = _separar_puntos(codigo.encode("utf-8"))
    raiz = _PARSER.parse(fuente).root_node
    _validar(raiz)
    anonimas = []
    traductor = _Traductor(nombre_archivo, anonimas, marcar)
    hijos = [c for c in raiz.children if c.type not in _IGNORADOS]
    funciones = [traductor.funcion(c) for c in hijos if c.type == "function_definition"]
    sentencias = [c for c in raiz.children if c.type != "function_definition"]
    nombres = set()
    _asignados(raiz, nombres)
    cuerpo = traductor.cuerpo(sentencias, frozenset(nombres))
    codigo_script = _a_codigo(cuerpo, nombre_archivo) if cuerpo else None
    es_funcion = bool(funciones) and not any(c.type not in _IGNORADOS | {"function_definition"}
                                             for c in raiz.named_children)
    return Unidad(codigo_script, funciones, anonimas, frozenset(nombres), es_funcion, frozenset(traductor.marcas))
