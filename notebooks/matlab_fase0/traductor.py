"""Traductor de un subconjunto de MATLAB a ``ast`` de Python y ejecución sobre un espacio de trabajo.

El árbol de tree-sitter se convierte en un módulo ``ast`` cuyos nodos llevan como ``lineno`` la
línea MATLAB, de modo que la línea de un error se obtiene del traceback del código generado.
El espacio de trabajo es un ``dict`` normal usado como ``locals`` de ``exec``; la biblioteca y los
auxiliares viven en un ``__builtins__`` privado, de modo que una variable puede ocultar una función.
"""

import ast

import numpy as np
import tree_sitter_matlab as tsm
from tree_sitter import Language, Parser

import semantica
from semantica import ErrorMatlab, Manejador

__all__ = ["ErrorMatlab", "Manejador", "ejecutar", "espacio_nuevo", "variables"]

_PARSER = Parser(Language(tsm.language()))

_BINARIOS = {
    "+": "_m_mas",
    "-": "_m_menos",
    ".*": "_m_por",
    "*": "_m_mtimes",
    "./": "_m_dividir",
    ".\\": "_m_dividir_izquierda",
    "/": "_m_mrdivide",
    "\\": "_m_mldivide",
    ".^": "_m_potencia",
    "^": "_m_mpotencia",
    "&": "_m_y_logico",
    "|": "_m_o_logico",
}
_COMPARACIONES = {
    "==": "_m_igual",
    "~=": "_m_distinto",
    "<": "_m_menor",
    ">": "_m_mayor",
    "<=": "_m_menor_igual",
    ">=": "_m_mayor_igual",
}
_PREFIJOS = {"-": "_m_menos_unario", "+": "_m_mas_unario", "~": "_m_no"}
_POSTFIJOS = {"'": "_m_ctranspuesta", ".'": "_m_transpuesta"}
_LOGICOS = {"&&": ast.And, "||": ast.Or}
_POTENCIAS = ("^", ".^")
# Caracteres que, pegados a un literal acabado en punto, forman con ese punto un operador (2.^x).
_TRAS_PUNTO = (b"*", b"/", b"\\", b"^", b"'")
_IGNORADOS = ("comment", "line_continuation")
# Nombres que Python no admite como identificador en un nodo ``Name``.
_RESERVADOS = ("None", "True", "False")

_NUCLEO = {
    **semantica.BIBLIOTECA,
    **semantica.AUXILIARES,
    "_m_convertir": semantica.convertir_error,
    "_m_locals": locals,
    "_m_globals": globals,
    "NameError": NameError,
}


def _id(nombre):
    """Nombre Python de una variable MATLAB."""
    return nombre + "_" if nombre in _RESERVADOS else nombre


def _recorrer(nodo):
    """Recorre un subárbol de tree-sitter, nodo incluido."""
    pila = [nodo]
    while pila:
        actual = pila.pop()
        yield actual
        pila.extend(actual.children)


def _texto(nodo):
    """Texto fuente de un nodo."""
    return nodo.text.decode()


def _operandos(nodo):
    """Hijos con nombre de un operador, sin comentarios ni continuaciones de línea."""
    return [c for c in nodo.named_children if c.type not in _IGNORADOS]


def _token_operador(nodo):
    """Primer token anónimo de un nodo (el operador)."""
    return next(c for c in nodo.children if not c.is_named)


def _operador(nodo):
    """Texto del operador de un nodo."""
    return _texto(_token_operador(nodo))


def _sin_parentesis(nodo):
    """Desenvuelve los paréntesis redundantes de una expresión."""
    while nodo.type == "parenthesis":
        nodo = _operandos(nodo)[0]
    return nodo


def _verificar_sintaxis(raiz):
    """Lanza ``ErrorMatlab('sintaxis')`` con la línea del primer error de análisis."""
    if not raiz.has_error:
        return
    for nodo in _recorrer(raiz):
        if nodo.type == "ERROR" or nodo.is_missing:
            raise ErrorMatlab("sintaxis", f"Syntax error near '{_texto(nodo)[:20]}'.", nodo.start_point[0] + 1)
    raise ErrorMatlab("sintaxis", "Syntax error.", 1)


class _ContextoFin:
    """Posición del argumento que se traduce dentro de un índice, para resolver ``end``."""

    __slots__ = ("posicion", "total", "usado")

    def __init__(self, total):
        """Crea el contexto de un índice con ``total`` argumentos."""
        self.posicion = 0
        self.total = total
        self.usado = False


class _Traductor:
    """Convierte el árbol de tree-sitter de un script MATLAB en nodos ``ast`` de Python."""

    def __init__(self, funciones_locales):
        """Prepara las tablas de despacho.

        Args:
            funciones_locales: nombres de las funciones definidas en el script.
        """
        self.nombres_funcion = set(semantica.BIBLIOTECA) | set(funciones_locales)
        self.linea = 1
        self.en_funcion = False
        self.salidas = []
        self.contextos = []
        self.lambdas = []
        self.profundidad_switch = 0
        self.expresiones = {
            "number": self._numero,
            "string": self._cadena,
            "identifier": self._identificador,
            "end_keyword": self._fin,
            "spread_operator": lambda n: self._nombre("_m_dp"),
            "parenthesis": lambda n: self.expresion(_operandos(n)[0]),
            "binary_operator": self._binario,
            "comparison_operator": self._comparacion,
            "boolean_operator": self._logico,
            "unary_operator": lambda n: self._prefijo(n, self.expresion),
            "not_operator": lambda n: self._prefijo(n, self.expresion),
            "postfix_operator": self._postfijo,
            "range": self._rango,
            "matrix": self._matriz,
            "function_call": self._llamada_matlab,
            "lambda": self._anonima,
            "handle_operator": self._manejador,
        }
        self.sentencias = {
            "assignment": self._asignacion,
            "if_statement": self._si,
            "for_statement": self._para,
            "while_statement": self._mientras,
            "switch_statement": self._conmutar,
            "try_statement": self._intentar,
            "break_statement": lambda n, mostrar: [self._n(ast.Break)],
            "continue_statement": lambda n, mostrar: [self._n(ast.Continue)],
            "return_statement": lambda n, mostrar: self._retorno(),
            "command": self._orden,
        }

    # -- construcción de nodos ------------------------------------------------

    def _n(self, clase, *args, **campos):
        """Crea un nodo ``ast`` situado en la línea MATLAB actual."""
        nodo = clase(*args, **campos)
        nodo.lineno = nodo.end_lineno = self.linea
        nodo.col_offset = nodo.end_col_offset = 0
        return nodo

    def _nombre(self, nombre, contexto=None):
        """Nodo ``Name`` para una variable MATLAB o un auxiliar interno."""
        return self._n(ast.Name, _id(nombre), contexto or ast.Load())

    def _constante(self, valor):
        """Nodo ``Constant``."""
        return self._n(ast.Constant, valor)

    def _llamada(self, funcion, *args):
        """Nodo ``Call`` a una función interna por su nombre."""
        return self._n(ast.Call, self._nombre(funcion), list(args), [])

    def _tupla(self, elementos):
        """Nodo ``Tuple`` de carga."""
        return self._n(ast.Tuple, list(elementos), ast.Load())

    def _argumentos_funcion(self, parametros, indefinidos):
        """Nodo ``arguments`` con parámetros opcionales y el argumento clave ``_nout``."""
        return ast.arguments(
            posonlyargs=[],
            args=[self._n(ast.arg, _id(p)) for p in parametros],
            kwonlyargs=[self._n(ast.arg, "_nout")],
            kw_defaults=[self._constante(1)],
            defaults=[self._nombre("_m_nd")] * indefinidos,
        )

    # -- despacho -------------------------------------------------------------

    def expresion(self, nodo):
        """Traduce una expresión MATLAB a una expresión Python."""
        previa, self.linea = self.linea, nodo.start_point[0] + 1
        try:
            tratar = self.expresiones.get(nodo.type)
            if tratar is None:
                raise ErrorMatlab("sintaxis", f"Construcción no soportada: {nodo.type}.", self.linea)
            return tratar(nodo)
        finally:
            self.linea = previa

    def sentencia(self, nodo, mostrar):
        """Traduce una sentencia MATLAB a una lista de sentencias Python."""
        previa, self.linea = self.linea, nodo.start_point[0] + 1
        try:
            tratar = self.sentencias.get(nodo.type)
            if tratar is not None:
                return tratar(nodo, mostrar)
            if nodo.type in self.expresiones:
                return self._expresion_suelta(nodo, mostrar)
            raise ErrorMatlab("sintaxis", f"Construcción no soportada: {nodo.type}.", self.linea)
        finally:
            self.linea = previa

    def sentencias_de(self, contenedor):
        """Traduce las sentencias hijas de un bloque o del archivo; ``;`` posterior suprime el eco."""
        hijos = contenedor.children
        resultado = []
        for i, nodo in enumerate(hijos):
            if not nodo.is_named or nodo.type in (*_IGNORADOS, "function_definition"):
                continue
            siguiente = hijos[i + 1] if i + 1 < len(hijos) else None
            suprimido = siguiente is not None and siguiente.type == ";"
            resultado += self.sentencia(nodo, not suprimido)
        return resultado or [self._n(ast.Pass)]

    def _bloque(self, nodo):
        """Traduce el primer ``block`` hijo de un nodo de control de flujo."""
        bloque = next((c for c in nodo.children if c.type == "block"), None)
        return self.sentencias_de(bloque) if bloque else [self._n(ast.Pass)]

    # -- expresiones ----------------------------------------------------------

    def _numero(self, n):
        """Literal numérico: todo literal es double; el sufijo ``i`` o ``j`` da un complejo."""
        texto = _texto(n)
        if texto[-1] in "ij":
            valor = complex(0, float(texto[:-1]))
        elif texto[:2].lower() == "0x":
            valor = float(int(texto, 16))
        else:
            valor = float(texto)
        return self._constante(valor)

    def _cadena(self, n):
        """Literal de cadena; la comilla duplicada representa una comilla."""
        texto = _texto(n)
        return self._constante(texto[1:-1].replace(texto[0] * 2, texto[0]))

    def _identificador(self, n):
        """Identificador suelto: si nombra una función, se llama sin argumentos en ejecución."""
        nombre = _texto(n)
        referencia = self._nombre(nombre)
        return self._llamada("_m_valor", referencia) if nombre in self.nombres_funcion else referencia

    def _fin(self, n):
        """``end`` dentro de un índice."""
        if not self.contextos:
            raise ErrorMatlab("sintaxis", "'end' fuera de un índice.", self.linea)
        contexto = self.contextos[-1]
        contexto.usado = True
        return self._llamada("_m_fin", self._constante(contexto.posicion), self._constante(contexto.total))

    def _binario(self, n):
        """Operador binario aritmético o lógico elemento a elemento."""
        operador = _operador(n)
        if operador in _POTENCIAS:
            return self._potencias(n)
        izquierda, derecha = _operandos(n)
        return self._llamada(_BINARIOS[operador], self.expresion(izquierda), self.expresion(derecha))

    def _potencias(self, n):
        """Traduce ``a^b^c`` como ``(a^b)^c`` y ``-a^b`` como ``-(a^b)``.

        La gramática asocia las potencias por la derecha y enlaza el prefijo antes que la potencia;
        MATLAB las asocia por la izquierda y da a la potencia mayor precedencia que al prefijo.
        """
        base, resto = _operandos(n)
        operador = _operador(n)
        pasos = []
        while resto.type == "binary_operator" and _operador(resto) in _POTENCIAS:
            exponente, siguiente = _operandos(resto)
            pasos.append((operador, exponente))
            operador, resto = _operador(resto), siguiente
        pasos.append((operador, resto))

        def plegar(operando):
            resultado = self.expresion(operando)
            for paso, exponente in pasos:
                resultado = self._llamada(_BINARIOS[paso], resultado, self.expresion(exponente))
            return resultado

        if base.type in ("unary_operator", "not_operator"):
            return self._prefijo(base, plegar)
        return plegar(base)

    def _prefijo(self, n, operando):
        """Operador prefijo; ``operando`` traduce el hijo (permite reasociar con ``^``)."""
        hijo = _operandos(n)[-1]
        return self._llamada(_PREFIJOS[_operador(n)], operando(hijo))

    def _postfijo(self, n):
        """Transpuesta ``'`` o ``.'``."""
        return self._llamada(_POSTFIJOS[_texto(n.children[-1])], self.expresion(_operandos(n)[0]))

    def _comparacion(self, n):
        """Operador relacional."""
        izquierda, derecha = _operandos(n)
        return self._llamada(_COMPARACIONES[_operador(n)], self.expresion(izquierda), self.expresion(derecha))

    def _logico(self, n):
        """``&&`` y ``||`` con cortocircuito; devuelven siempre ``bool``."""
        izquierda, derecha = _operandos(n)
        valores = [self._llamada("_m_cierto", self.expresion(o)) for o in (izquierda, derecha)]
        return self._n(ast.BoolOp, _LOGICOS[_operador(n)](), valores)

    def _rango(self, n):
        """Rango ``a:b`` o ``a:paso:b``."""
        elementos = [self.expresion(o) for o in _operandos(n)]
        if len(elementos) == 3:
            elementos = [elementos[0], elementos[2], elementos[1]]
        return self._llamada("_m_rango", *elementos)

    def _matriz(self, n):
        """Matriz literal: concatenación horizontal de cada fila y vertical de las filas."""
        filas = [
            self._llamada("_m_hcat", *[self.expresion(e) for e in _operandos(f)])
            for f in _operandos(n)
            if f.type == "row"
        ]
        if len(filas) == 1:
            return filas[0]
        return self._llamada("_m_vcat", *filas) if filas else self._llamada("_m_hcat")

    def _nodos_argumentos(self, n):
        """Nodos de los argumentos de una llamada ``nombre(args)``."""
        bloque = next((c for c in n.children if c.type == "arguments"), None)
        return _operandos(bloque) if bloque else []

    def _argumentos_con_fin(self, nodos, transparente):
        """Traduce los argumentos de un índice y devuelve si alguno usa ``end``.

        Las llamadas a funciones conocidas son transparentes: su ``end`` pertenece al índice exterior.
        """
        if transparente:
            return [self.expresion(a) for a in nodos], False
        contexto = _ContextoFin(len(nodos))
        self.contextos.append(contexto)
        try:
            argumentos = []
            for posicion, nodo in enumerate(nodos):
                contexto.posicion = posicion
                argumentos.append(self.expresion(nodo))
        finally:
            self.contextos.pop()
        return argumentos, contexto.usado

    def _llamada_matlab(self, n):
        """``nombre(args)``: llamada o indexado, decidido en ejecución según el valor de ``nombre``."""
        nombre = n.child_by_field_name("name")
        if nombre.type != "identifier":
            raise ErrorMatlab("sintaxis", "Solo se admiten llamadas e índices sobre un nombre.", self.linea)
        objeto = self._nombre(_texto(nombre))
        argumentos, usa_fin = self._argumentos_con_fin(
            self._nodos_argumentos(n), _texto(nombre) in self.nombres_funcion
        )
        if usa_fin:
            return self._llamada("_m_aplicar_fin", self._llamada("_m_apilar", objeto), *argumentos)
        return self._llamada("_m_aplicar", objeto, *argumentos)

    def _anonima(self, n):
        """Función anónima: se compila aparte, sin clausuras, y captura por valor al crearse."""
        bloque = next((c for c in n.children if c.type == "arguments"), None)
        parametros = [_texto(p) for p in _operandos(bloque)] if bloque else []
        cuerpo_ts = n.child_by_field_name("expression")
        exteriores, self.contextos = self.contextos, []
        try:
            cuerpo = self._valor(cuerpo_ts)
        finally:
            self.contextos = exteriores
        funcion = self._n(
            ast.Lambda,
            ast.arguments(
                posonlyargs=[],
                args=[self._n(ast.arg, _id(p)) for p in parametros],
                kwonlyargs=[],
                kw_defaults=[],
                defaults=[],
            ),
            cuerpo,
        )
        self.lambdas.append(compile(ast.fix_missing_locations(ast.Expression(funcion)), "<matlab>", "eval"))
        libres = sorted({_texto(i) for i in _recorrer(cuerpo_ts) if i.type == "identifier"} - set(parametros))
        base = self._n(ast.Subscript, self._nombre("_m_L"), self._constante(len(self.lambdas) - 1), ast.Load())
        return self._llamada(
            "_m_anonima",
            base,
            self._tupla(self._constante(_id(v)) for v in libres),
            self._llamada("_m_locals"),
            self._llamada("_m_globals"),
            self._constante(_texto(n)),
        )

    def _manejador(self, n):
        """``@nombre``: manejador de una función con nombre."""
        nombre = _operandos(n)[0]
        return self._llamada("_m_manejador", self._nombre(_texto(nombre)), self._constante("@" + _texto(nombre)))

    def _valor(self, nodo):
        """Traduce el lado derecho de una asignación; un nombre simple se copia para evitar aliasing."""
        expresion = self.expresion(nodo)
        if _sin_parentesis(nodo).type == "identifier":
            return self._llamada("_m_copia", expresion)
        return expresion

    # -- sentencias -----------------------------------------------------------

    def _eco(self, nombre):
        """Sentencia que muestra una variable."""
        return self._n(ast.Expr, self._llamada("_m_eco", self._constante(_id(nombre)), self._nombre(nombre)))

    def _expresion_suelta(self, nodo, mostrar):
        """Expresión como sentencia: asigna ``ans``; un nombre de variable solo se muestra."""
        if nodo.type == "identifier":
            return self._sentencia_nombre(_texto(nodo), mostrar)
        return [self._sentencia_respuesta(self.expresion(nodo), mostrar)]

    def _sentencia_respuesta(self, expresion, mostrar):
        """Sentencia que asigna ``ans`` (solo en el espacio de trabajo) y muestra el resultado."""
        destino = self._constante(None) if self.en_funcion else self._nombre("_m_ns")
        return self._n(ast.Expr, self._llamada("_m_respuesta", destino, expresion, self._constante(mostrar)))

    def _sentencia_nombre(self, nombre, mostrar):
        """Sentencia formada solo por un identificador: variable que se muestra, o función que se llama."""
        if nombre in self.nombres_funcion:
            return [self._sentencia_respuesta(self._llamada("_m_valor", self._nombre(nombre)), mostrar)]
        return [self._eco(nombre) if mostrar else self._n(ast.Expr, self._nombre(nombre))]

    def _orden(self, n, mostrar):
        """Sintaxis de orden: ``clear``, o un identificador suelto (que el analizador clasifica como orden)."""
        nombre = _texto(next(c for c in n.children if c.type == "command_name"))
        argumentos = [_texto(c) for c in n.children if c.type == "command_argument"]
        if nombre == "clear":
            nombres = self._tupla(self._constante(_id(a)) for a in argumentos)
            return [self._n(ast.Expr, self._llamada("_m_borrar", self._nombre("_m_ns"), nombres))]
        if argumentos:
            raise ErrorMatlab("sintaxis", f"Sintaxis de orden no soportada: '{nombre}'.", self.linea)
        return self._sentencia_nombre(nombre, mostrar)

    def _asignacion(self, n, mostrar):
        """Asignación simple, indexada o múltiple."""
        izquierda = n.child_by_field_name("left")
        derecha = n.child_by_field_name("right")
        destinos = {
            "identifier": self._asignacion_simple,
            "function_call": self._asignacion_indexada,
            "multioutput_variable": self._asignacion_multiple,
        }
        tratar = destinos.get(izquierda.type)
        if tratar is None:
            raise ErrorMatlab("sintaxis", f"Destino de asignación no soportado: {izquierda.type}.", self.linea)
        return tratar(izquierda, derecha, mostrar)

    def _asignacion_simple(self, izquierda, derecha, mostrar):
        """``x = expr``."""
        nombre = _texto(izquierda)
        sentencias = [self._n(ast.Assign, [self._nombre(nombre, ast.Store())], self._valor(derecha))]
        return sentencias + ([self._eco(nombre)] if mostrar else [])

    def _leer_opcional(self, nombre):
        """Valor actual de una variable que puede no existir, o ``None``; devuelve (sentencias, expresión)."""
        if not self.en_funcion:
            lectura = self._n(ast.Attribute, self._nombre("_m_ns"), "get", ast.Load())
            return [], self._n(ast.Call, lectura, [self._constante(_id(nombre))], [])
        sondeo = self._n(
            ast.Try,
            body=[self._n(ast.Expr, self._nombre(nombre))],
            handlers=[
                self._n(
                    ast.ExceptHandler,
                    self._nombre("NameError"),
                    None,
                    [self._n(ast.Assign, [self._nombre(nombre, ast.Store())], self._constante(None))],
                )
            ],
            orelse=[],
            finalbody=[],
        )
        return [sondeo], self._nombre(nombre)

    def _asignacion_indexada(self, izquierda, derecha, mostrar):
        """``x(i, j) = expr``: crea o modifica ``x`` con la semántica de ``asignar``."""
        nombre_ts = izquierda.child_by_field_name("name")
        nombre = _texto(nombre_ts)
        valor = self._valor(derecha)
        indices, usa_fin = self._argumentos_con_fin(self._nodos_argumentos(izquierda), False)
        previas, actual = self._leer_opcional(nombre)
        if usa_fin:
            llamada = self._llamada("_m_asignar_fin", self._llamada("_m_apilar", actual), self._tupla(indices), valor)
        else:
            llamada = self._llamada("_m_asignar", actual, self._tupla(indices), valor)
        sentencias = previas + [self._n(ast.Assign, [self._nombre(nombre, ast.Store())], llamada)]
        return sentencias + ([self._eco(nombre)] if mostrar else [])

    def _asignacion_multiple(self, izquierda, derecha, mostrar):
        """``[a, b] = f(args)``: las salidas ignoradas (``~``) se descartan."""
        derecha = _sin_parentesis(derecha)
        if derecha.type != "function_call":
            raise ErrorMatlab("sintaxis", "La asignación múltiple exige una llamada a función.", self.linea)
        destinos, nombres = [], []
        for elemento in _operandos(izquierda):
            if elemento.type == "identifier":
                nombres.append(_texto(elemento))
                destinos.append(self._nombre(_texto(elemento), ast.Store()))
            else:
                destinos.append(self._n(ast.Subscript, self._nombre("_m_nada"), self._constante(0), ast.Store()))
        funcion = self._nombre(_texto(derecha.child_by_field_name("name")))
        argumentos = [self.expresion(a) for a in self._nodos_argumentos(derecha)]
        llamada = self._llamada("_m_multi", self._constante(len(destinos)), funcion, *argumentos)
        asignacion = self._n(ast.Assign, [self._n(ast.Tuple, destinos, ast.Store())], llamada)
        return [asignacion] + ([self._eco(nombre) for nombre in nombres] if mostrar else [])

    def _condicion(self, nodo):
        """Traduce la condición de ``if`` o ``while`` a un ``bool``."""
        return self._llamada("_m_cierto", self.expresion(nodo))

    def _si(self, n, mostrar):
        """``if`` / ``elseif`` / ``else``."""
        ramas = [(n.child_by_field_name("condition"), self._bloque(n))]
        otro = []
        for clausula in n.children:
            if clausula.type == "elseif_clause":
                ramas.append((clausula.child_by_field_name("condition"), self._bloque(clausula)))
            elif clausula.type == "else_clause":
                otro = self._bloque(clausula)
        for condicion, cuerpo in reversed(ramas):
            self.linea = condicion.start_point[0] + 1
            otro = [self._n(ast.If, self._condicion(condicion), cuerpo, otro)]
        return otro

    def _para(self, n, mostrar):
        """``for var = expr``: itera por columnas."""
        iterador = next(c for c in n.children if c.type == "iterator")
        variable, expresion = _texto(iterador.children[0]), iterador.children[-1]
        return [
            self._n(
                ast.For,
                self._nombre(variable, ast.Store()),
                self._llamada("_m_columnas", self.expresion(expresion)),
                self._bloque(n),
                [],
            )
        ]

    def _mientras(self, n, mostrar):
        """``while``."""
        return [self._n(ast.While, self._condicion(n.child_by_field_name("condition")), self._bloque(n), [])]

    def _conmutar(self, n, mostrar):
        """``switch``: el sujeto se evalúa una vez en un temporal que se elimina siempre al salir."""
        temporal = f"_m_sw{self.profundidad_switch}"
        self.profundidad_switch += 1
        try:
            asignacion = self._n(
                ast.Assign, [self._nombre(temporal, ast.Store())], self.expresion(n.child_by_field_name("condition"))
            )
            cuerpo = []
            for clausula in reversed(n.children):
                if clausula.type == "otherwise_clause":
                    cuerpo = self._bloque(clausula)
                elif clausula.type == "case_clause":
                    valor = self._valores_caso(clausula.child_by_field_name("condition"))
                    prueba = self._llamada("_m_caso", self._nombre(temporal), valor)
                    cuerpo = [self._n(ast.If, prueba, self._bloque(clausula), cuerpo)]
        finally:
            self.profundidad_switch -= 1
        limpieza = self._n(ast.Delete, [self._nombre(temporal, ast.Del())])
        return [asignacion, self._n(ast.Try, [*cuerpo] or [self._n(ast.Pass)], [], [], [limpieza])]

    def _valores_caso(self, nodo):
        """Valor de un ``case``: una celda ``{a, b}`` se traduce a una tupla de alternativas."""
        if nodo.type != "cell":
            return self.expresion(nodo)
        return self._tupla(self.expresion(e) for fila in _operandos(nodo) for e in _operandos(fila))

    def _intentar(self, n, mostrar):
        """``try`` / ``catch``: captura los errores MATLAB y los equivalentes de Python."""
        clausula = next((c for c in n.children if c.type == "catch_clause"), None)
        cuerpo = self._bloque(clausula) if clausula else [self._n(ast.Pass)]
        variable = next((c for c in clausula.children if c.type == "identifier"), None) if clausula else None
        if variable is not None:
            conversion = self._llamada("_m_convertir", self._nombre("_m_exc"))
            cuerpo = [self._n(ast.Assign, [self._nombre(_texto(variable), ast.Store())], conversion)] + cuerpo
        manejador = self._n(ast.ExceptHandler, self._nombre("_m_Capturable"), "_m_exc", cuerpo)
        return [self._n(ast.Try, self._bloque(n), [manejador], [], [])]

    # -- funciones de usuario -------------------------------------------------

    def _retorno(self):
        """Sentencias de retorno de la función actual: la primera salida o la tupla pedida con ``_nout``."""
        if not self.en_funcion:
            raise ErrorMatlab("sintaxis", "'return' solo se admite dentro de una función.", self.linea)
        if not self.salidas:
            return [self._n(ast.Return)]
        primera = self._n(ast.Return, self._nombre(self.salidas[0]))
        pocas = self._n(ast.Compare, self._nombre("_nout"), [ast.LtE()], [self._constante(1)])
        todas = self._llamada("_m_devolver", self._nombre("_nout"), *[self._nombre(s) for s in self.salidas])
        return [self._n(ast.If, pocas, [primera], []), self._n(ast.Return, todas)]

    def funcion(self, n):
        """Traduce una ``function`` local a un ``def`` con ámbito propio.

        Los parámetros ausentes quedan sin definir; los que reciben asignación indexada o se devuelven
        como salida se copian al entrar para no alterar la variable del llamador.
        """
        self.linea = n.start_point[0] + 1
        nombre = _texto(n.child_by_field_name("name"))
        salida = next((c for c in n.children if c.type == "function_output"), None)
        salidas = [_texto(i) for i in _recorrer(salida) if i.type == "identifier"][::-1] if salida else []
        entradas = next((c for c in n.children if c.type == "function_arguments"), None)
        parametros = [
            _texto(p) if p.type == "identifier" else f"_m_ignorado{i}"
            for i, p in enumerate(_operandos(entradas) if entradas else [])
        ]
        indexados = {
            _texto(a.child_by_field_name("left").child_by_field_name("name"))
            for a in _recorrer(n)
            if a.type == "assignment" and a.child_by_field_name("left").type == "function_call"
        }
        usa_nargin = any(i.type == "identifier" and _texto(i) == "nargin" for i in _recorrer(n))

        self.en_funcion, self.salidas = True, salidas
        try:
            cuerpo = self._bloque(n) + self._retorno()
        finally:
            self.en_funcion, self.salidas = False, []
        previas = [
            self._n(ast.Assign, [self._nombre(p, ast.Store())], self._llamada("_m_copia", self._nombre(p)))
            for p in parametros
            if p in indexados or p in salidas
        ]
        if usa_nargin:
            conteo = self._llamada("_m_nargin", *[self._nombre(p) for p in parametros])
            previas.append(self._n(ast.Assign, [self._nombre("nargin", ast.Store())], conteo))
        for p in parametros:
            ausente = self._n(ast.Compare, self._nombre(p), [ast.Is()], [self._nombre("_m_nd")])
            previas.append(self._n(ast.If, ausente, [self._n(ast.Delete, [self._nombre(p, ast.Del())])], []))
        argumentos = self._argumentos_funcion(parametros, len(parametros))
        return self._n(ast.FunctionDef, _id(nombre), argumentos, previas + cuerpo, [], None)


def _separar_puntos(fuente):
    """Separa del literal el punto que pertenece al operador siguiente.

    MATLAB lee ``2.^x`` como ``2 .^ x``; la gramática lo analiza como el literal ``2.`` y el
    operador ``^``. Insertar un espacio antes del punto no altera las líneas.
    """
    cortes = sorted(
        (
            n.end_byte - 1
            for n in _recorrer(_PARSER.parse(fuente).root_node)
            if n.type == "number" and n.text.endswith(b".") and fuente[n.end_byte : n.end_byte + 1] in _TRAS_PUNTO
        ),
        reverse=True,
    )
    for corte in cortes:
        fuente = fuente[:corte] + b" " + fuente[corte:]
    return fuente


def traducir(codigo):
    """Traduce un script MATLAB.

    Args:
        codigo: texto del script; las funciones locales pueden ir en cualquier posición.

    Returns:
        Tupla (módulo del script, módulo con las funciones locales, códigos de las anónimas).

    Raises:
        ErrorMatlab: ``sintaxis`` si el código no se puede analizar o usa construcciones no soportadas.
    """
    raiz = _PARSER.parse(_separar_puntos(codigo.encode())).root_node
    _verificar_sintaxis(raiz)
    definiciones = [c for c in raiz.children if c.type == "function_definition"]
    traductor = _Traductor({_texto(d.child_by_field_name("name")) for d in definiciones})
    funciones = [traductor.funcion(d) for d in definiciones]
    guion = traductor.sentencias_de(raiz)
    modulos = (ast.Module(body=cuerpo, type_ignores=[]) for cuerpo in (guion, funciones))
    guion, funciones = (ast.fix_missing_locations(m) for m in modulos)
    return guion, funciones, traductor.lambdas


def _linea_matlab(traza):
    """Línea MATLAB del marco más interno del código generado en un traceback."""
    linea = None
    while traza is not None:
        if traza.tb_frame.f_code.co_filename == "<matlab>":
            linea = traza.tb_lineno
        traza = traza.tb_next
    return linea


def espacio_nuevo():
    """Crea un espacio de trabajo vacío: un ``dict`` de variables MATLAB a valores nativos."""
    return {}


def variables(ns):
    """Devuelve las variables del usuario con su nombre MATLAB."""
    return {k[:-1] if k[:-1] in _RESERVADOS else k: v for k, v in ns.items() if not k.startswith("_")}


def ejecutar(codigo, ns):
    """Ejecuta código MATLAB sobre el espacio de trabajo.

    Args:
        codigo: texto del script.
        ns: espacio de trabajo; las variables asignadas antes de un error se conservan.

    Returns:
        Texto de salida: ecos, ``disp`` y ``fprintf``.

    Raises:
        ErrorMatlab: con identificador y línea MATLAB del fallo.
    """
    semantica.reiniciar()
    try:
        guion, funciones, lambdas = traducir(codigo)
        biblioteca = {**_NUCLEO, "_m_ns": ns}
        globales = {"__builtins__": biblioteca}
        biblioteca["_m_L"] = [eval(c, {"__builtins__": biblioteca}) for c in lambdas]
        with np.errstate(all="ignore"):
            exec(compile(funciones, "<matlab>", "exec"), globales)  # noqa: S102 - ejecutar el código traducido es el propósito del módulo
            for nombre, funcion in globales.items():
                if nombre != "__builtins__":
                    funcion.multisalida = True
                    biblioteca[nombre] = funcion
            exec(compile(guion, "<matlab>", "exec"), globales, ns)  # noqa: S102
    except Exception as excepcion:
        error = semantica.convertir_error(excepcion)
        if error is None:
            raise
        if error.linea is None:
            error.linea = _linea_matlab(excepcion.__traceback__)
        raise error from None
    return semantica.leer_salida()
