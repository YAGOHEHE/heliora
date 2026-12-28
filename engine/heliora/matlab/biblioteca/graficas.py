"""Figuras con semántica MATLAB: figure, hold, subplot, plot y anotaciones."""
from __future__ import annotations

import numpy as np

from heliora.espacio import figura, figura3d, serie
from heliora.matlab.biblioteca.base import a_texto, matlab, numerico, texto_de_celda
from heliora.matlab.contexto import ctx
from heliora.matlab.valores import ErrorMatlab

__all__ = ["Figuras"]

# Orden de colores por defecto de MATLAB (R2014b en adelante).
_PALETA = ("#0072BD", "#D95319", "#EDB120", "#7E2F8E", "#77AC30", "#4DBEEE", "#A2142F")
_LETRAS = {"r": "#FF0000", "g": "#00FF00", "b": "#0000FF", "c": "#00FFFF",
           "m": "#FF00FF", "y": "#FFFF00", "k": "#000000", "w": "#FFFFFF"}
_NOMBRES = {"red": "r", "green": "g", "blue": "b", "cyan": "c", "magenta": "m", "yellow": "y",
            "black": "k", "white": "w"}
_ESTILOS = ("--", "-.", "-", ":")
_MARCADORES = "ox+*sd^v><.ph"
_IGNORADAS = {"markersize", "markerfacecolor", "markeredgecolor", "facecolor", "edgecolor", "facealpha",
              "fontsize", "fontweight", "fontname", "interpreter", "tag", "visible", "markerindices"}
_PROPIEDADES_LEYENDA = {"location", "orientation", "fontsize", "box", "numcolumns", "interpreter",
                        "textcolor", "edgecolor", "position"}
_AXIS_SIN_EFECTO = {"on", "off", "equal", "square", "normal", "image", "vis3d", "fill", "manual", "xy", "ij",
                    "padded", "tickaligned"}
_SIN_LIMITES = [None] * 4


class Ejes:
    """Ejes de una figura: contenido, rótulos, límites y estado `hold`.

    Attributes:
        fila: fila de la celda superior izquierda en la rejilla de `subplot`, desde 0.
        columna: columna de la celda superior izquierda, desde 0.
        alto: celdas de alto.
        ancho: celdas de ancho.
        hold: si las órdenes de dibujo añaden en lugar de sustituir.
        series: series 2D como diccionarios del protocolo; las auxiliares llevan `auxiliar` y no se nombran en la leyenda.
        superficie: figura 3D del protocolo, o None en unos ejes 2D.
    """

    def __init__(self, fila=0, columna=0, alto=1, ancho=1):
        """Crea unos ejes vacíos en la celda indicada, con `hold off`."""
        self.fila, self.columna, self.alto, self.ancho = fila, columna, alto, ancho
        self.hold = False
        self.reiniciar()

    def reiniciar(self):
        """Devuelve los ejes a su estado inicial, salvo posición y `hold`, como hace `plot` con `hold off`."""
        self.series = []
        self.superficie = None
        self.titulo = self.xlabel = self.ylabel = self.zlabel = ""
        self.limites = list(_SIN_LIMITES)
        self.rejilla = False
        self.leyenda = False
        self.log_x = self.log_y = False
        self.indice_color = 0

    def color_siguiente(self):
        """Siguiente color de la paleta; avanza con cada serie que no fija su color."""
        color = _PALETA[self.indice_color % len(_PALETA)]
        self.indice_color += 1
        return color

    def a_json(self):
        """Figura 2D o 3D del protocolo con el contenido de los ejes."""
        if self.superficie is not None:
            return {**self.superficie, "titulo": self.titulo, "xlabel": self.xlabel, "ylabel": self.ylabel,
                    "zlabel": self.zlabel}
        series = [{k: v for k, v in s.items() if k != "auxiliar"} for s in self.series]
        f = figura(self.titulo, self.xlabel, self.ylabel, series, log_x=self.log_x, log_y=self.log_y)
        f.update(limites=list(self.limites), rejilla=self.rejilla, leyenda=self.leyenda)
        return f


class Figura:
    """Figura numerada con una rejilla de ejes y unos ejes actuales."""

    def __init__(self, numero):
        """Crea la figura `numero` sin ejes, con rejilla 1x1."""
        self.id = numero
        self.filas = self.columnas = 1
        self.ejes = []
        self.actual = None

    def ejes_actuales(self):
        """Ejes actuales; los crea si la figura no tiene."""
        if self.actual is None:
            self.actual = Ejes()
            self.ejes = [self.actual]
        return self.actual

    def subdividir(self, filas, columnas, posiciones):
        """Activa los ejes que ocupan `posiciones` (desde 1, por filas) en una rejilla `filas` x `columnas`.

        Una rejilla distinta descarta los ejes anteriores; unos ejes nuevos sustituyen a los que solapan.
        """
        if (filas, columnas) != (self.filas, self.columnas):
            self.filas, self.columnas, self.ejes = filas, columnas, []
        fs = [(p - 1) // columnas for p in posiciones]
        cs = [(p - 1) % columnas for p in posiciones]
        f0, c0 = min(fs), min(cs)
        alto, ancho = max(fs) - f0 + 1, max(cs) - c0 + 1
        for e in self.ejes:
            if (e.fila, e.columna, e.alto, e.ancho) == (f0, c0, alto, ancho):
                self.actual = e
                return e
        self.ejes = [e for e in self.ejes if e.fila + e.alto <= f0 or f0 + alto <= e.fila
                     or e.columna + e.ancho <= c0 or c0 + ancho <= e.columna]
        self.actual = Ejes(f0, c0, alto, ancho)
        self.ejes.append(self.actual)
        return self.actual

    def a_json(self):
        """Figura del protocolo: 2D o 3D con `id` si hay unos solos ejes; `rejilla` con `subplot`."""
        if self.filas == self.columnas == 1:
            return {**(self.ejes[0] if self.ejes else Ejes()).a_json(), "id": self.id}
        return {"clase": "rejilla", "id": self.id, "filas": self.filas, "columnas": self.columnas,
                "ejes": [{"fila": e.fila, "columna": e.columna, "alto": e.alto, "ancho": e.ancho,
                          "figura": e.a_json()} for e in self.ejes]}


class Figuras:
    """Figuras abiertas de una sesión, la figura actual y los cambios pendientes de enviar a la ventana."""

    def __init__(self):
        """Crea un estado sin figuras."""
        self.figuras = {}
        self.recientes = []
        self.tocadas = set()
        self.cerradas = set()

    def activar(self, numero=None):
        """Activa la figura `numero`, creándola si no existe; sin número crea la primera libre."""
        if numero is None:
            numero = next(n for n in range(1, len(self.figuras) + 2) if n not in self.figuras)
        if numero not in self.figuras:
            self.figuras[numero] = Figura(numero)
            self.cerradas.discard(numero)
        if numero in self.recientes:
            self.recientes.remove(numero)
        self.recientes.append(numero)
        self.tocadas.add(numero)
        return self.figuras[numero]

    def figura(self):
        """Figura actual; crea la 1 si no hay ninguna."""
        return self.figuras[self.recientes[-1]] if self.recientes else self.activar(1)

    def ejes(self):
        """Ejes actuales de la figura actual, marcándola como modificada."""
        f = self.figura()
        self.tocadas.add(f.id)
        return f.ejes_actuales()

    def cerrar(self, numeros):
        """Cierra las figuras existentes entre `numeros`."""
        for n in numeros:
            if n in self.figuras:
                del self.figuras[n]
                self.recientes.remove(n)
                self.tocadas.discard(n)
                self.cerradas.add(n)

    def volcar(self):
        """Devuelve las figuras modificadas (completas) y los números cerrados, y vacía los pendientes."""
        # La figura actual va la última: la ventana activa la pestaña de la última figura recibida.
        actual = self.recientes[-1] if self.recientes else None
        orden = sorted(self.tocadas, key=lambda n: (n == actual, n))
        modificadas = [self.figuras[n].a_json() for n in orden]
        cerradas = sorted(self.cerradas)
        self.tocadas, self.cerradas = set(), set()
        return modificadas, cerradas


def _estado():
    """Figuras del intérprete en ejecución."""
    return ctx.interprete.figuras


def _natural(x, nombre):
    """Entero positivo de un escalar.

    Raises:
        ErrorMatlab: `dominio` si no es un escalar entero mayor que cero.
    """
    v = _naturales(x, nombre)
    if len(v) != 1:
        raise ErrorMatlab("dominio", f"{nombre} must be a positive integer scalar.")
    return v[0]


def _naturales(x, nombre):
    """Lista de enteros positivos de un valor numérico no vacío.

    Raises:
        ErrorMatlab: `dominio` si está vacío o algún elemento no es un entero mayor que cero.
    """
    m = numerico(x).real.ravel()
    if m.size == 0 or not np.all(np.isfinite(m)) or np.any(m < 1) or np.any(m != np.floor(m)):
        raise ErrorMatlab("dominio", f"{nombre} must be positive integers.")
    return [int(v) for v in m]


def _texto(x):
    """Texto de una cadena o de una celda de cadenas (unidas por saltos de línea)."""
    return x if type(x) is str else "\n".join(texto_de_celda(x))


def _especificacion(texto):
    """Tupla (color, estilo, marcador) de una especificación de línea como `r--o`; None si no lo es."""
    partes = {"color": None, "estilo": None, "marcador": None}
    i = 0
    while i < len(texto):
        if texto[i:i + 2] in ("--", "-."):
            clave, valor, i = "estilo", texto[i:i + 2], i + 2
        elif texto[i] in "-:":
            clave, valor, i = "estilo", texto[i], i + 1
        elif texto[i] in _LETRAS:
            clave, valor, i = "color", _LETRAS[texto[i]], i + 1
        elif texto[i] in _MARCADORES:
            clave, valor, i = "marcador", texto[i], i + 1
        else:
            return None
        if partes[clave] is not None:
            return None
        partes[clave] = valor
    return partes["color"], partes["estilo"], partes["marcador"]


def _color(valor):
    """Color `#RRGGBB` de una letra, un nombre de color o un vector RGB en [0, 1].

    Raises:
        ErrorMatlab: `dominio` si no es un color válido.
    """
    if type(valor) is str:
        clave = valor.lower()
        color = _LETRAS.get(_NOMBRES.get(clave, clave))
        if color is None:
            raise ErrorMatlab("dominio", f"Invalid color '{valor}'.")
        return color
    v = numerico(valor).real.ravel()
    if v.size != 3 or not np.all((v >= 0) & (v <= 1)):
        raise ErrorMatlab("dominio", "A color must be a letter, a name or an RGB triplet with values in [0, 1].")
    return "#" + "".join(f"{round(255 * c):02X}" for c in v)


def _opciones(pares):
    """Opciones de serie de unos pares nombre-valor: `ancho`, `color`, `nombre`, `estilo` y `marcador`.

    Raises:
        ErrorMatlab: `tipo` si faltan valores; `dominio` si una propiedad o su valor no se admiten.
    """
    if len(pares) % 2:
        raise ErrorMatlab("tipo", "Name-value arguments must come in pairs.")
    opciones = {}
    for nombre, valor in zip(pares[::2], pares[1::2]):
        clave = a_texto(nombre).lower()
        if clave == "linewidth":
            ancho = numerico(valor).real.ravel()
            if ancho.size != 1 or not ancho[0] > 0 or not np.isfinite(ancho[0]):
                raise ErrorMatlab("dominio", "LineWidth must be a positive scalar.")
            opciones["ancho"] = float(ancho[0])
        elif clave == "color":
            opciones["color"] = _color(valor)
        elif clave == "displayname":
            opciones["nombre"] = a_texto(valor)
        elif clave == "marker":
            marcador = a_texto(valor)
            if marcador != "none" and (len(marcador) != 1 or marcador not in _MARCADORES):
                raise ErrorMatlab("dominio", f"Invalid marker '{marcador}'.")
            opciones["marcador"] = "" if marcador == "none" else marcador
        elif clave == "linestyle":
            estilo = a_texto(valor)
            if estilo != "none" and estilo not in _ESTILOS:
                raise ErrorMatlab("dominio", f"Invalid line style '{estilo}'.")
            opciones["estilo"] = "" if estilo == "none" else estilo
        elif clave not in _IGNORADAS:
            raise ErrorMatlab("dominio", f"Unrecognized property '{nombre}'.")
    return opciones


def _bloques(args):
    """Divide los argumentos de `plot` en bloques (x, y, especificación) y las opciones nombre-valor finales.

    Raises:
        ErrorMatlab: `tipo` si no hay datos.
    """
    bloques, i = [], 0
    while i < len(args) and type(args[i]) is not str:
        x, y = None, numerico(args[i])
        i += 1
        if i < len(args) and type(args[i]) is not str:
            x, y = y, numerico(args[i])
            i += 1
        especificacion = (None, None, None)
        if i < len(args) and type(args[i]) is str and _especificacion(args[i]) is not None:
            especificacion = _especificacion(args[i])
            i += 1
        bloques.append((x, y, especificacion))
    if not bloques:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    return bloques, _opciones(args[i:])


def _vectores(m, n):
    """Vectores de longitud `n` de `m`: sus columnas o, si no coinciden, sus filas."""
    if m.shape[0] == n:
        return [m[:, j] for j in range(m.shape[1])]
    if m.shape[1] == n:
        return [m[i, :] for i in range(m.shape[0])]
    raise ErrorMatlab("dimensiones", "Vectors must be the same length.")


def _pares(x, y):
    """Parejas de vectores (x, y), una por columna, según las reglas de `plot`; `x` es None si no se dio."""
    if x is None and np.iscomplexobj(y):
        return [(y.real.ravel(order="F"), y.imag.ravel(order="F"))]
    y = y.real
    if x is None:
        n = y.size if min(y.shape) <= 1 else y.shape[0]
        return [(np.arange(1.0, n + 1), v) for v in _vectores(y, n)]
    x = x.real
    if min(x.shape) <= 1:
        return [(x.ravel(order="F"), v) for v in _vectores(y, x.size)]
    if min(y.shape) <= 1:
        return [(v, y.ravel(order="F")) for v in _vectores(x, y.size)]
    if x.shape != y.shape:
        raise ErrorMatlab("dimensiones", "X and Y must have the same size.")
    return [(x[:, j], y[:, j]) for j in range(x.shape[1])]


def _ejes_para_dibujar():
    """Ejes actuales listos para dibujar: vacíos salvo con `hold on` sobre contenido 2D."""
    ejes = _estado().ejes()
    if not ejes.hold or ejes.superficie is not None:
        ejes.reiniciar()
    return ejes


def _resolver(opciones, especificacion, tallo=False):
    """Estilo y marcador definitivos de una serie: las opciones mandan sobre la especificación.

    Sin estilo explícito, un marcador solo (`o`) dibuja sin línea salvo en `stem`, cuyo tallo siempre existe.
    """
    _, estilo, marcador = especificacion
    estilo = opciones.get("estilo", estilo)
    marcador = opciones.get("marcador", marcador) or ""
    if estilo is None:
        estilo = "" if marcador and not tallo else "-"
    return estilo, marcador


def _anadir(ejes, x, y, color, nombre="", tipo="linea", estilo=None, marcador=None, ancho=None, auxiliar=False):
    """Añade una serie con los campos del protocolo que se hayan dado."""
    s = serie(x, y, nombre, tipo, color)
    if estilo is not None:
        s["estilo"] = estilo
    if marcador is not None:
        s["marcador"] = marcador
    if ancho is not None:
        s["ancho"] = ancho
    if auxiliar:
        s["auxiliar"] = True
    elif ejes.leyenda and not nombre:
        # Con la leyenda visible, una serie nueva entra en ella con el nombre por defecto (AutoUpdate de MATLAB).
        s["nombre"] = f"data{sum(not e.get('auxiliar') for e in ejes.series) + 1}"
    ejes.series.append(s)


def _trazar(args, forma="plot", log_x=False, log_y=False):
    """Dibuja series de línea (`plot`, `stairs` o `stem`) en los ejes actuales."""
    bloques, opciones = _bloques(args)
    ejes = _ejes_para_dibujar()
    for x, y, especificacion in bloques:
        for xv, yv in _pares(x, y):
            color = opciones.get("color") or especificacion[0] or ejes.color_siguiente()
            estilo, marcador = _resolver(opciones, especificacion, tallo=forma == "stem")
            nombre, ancho = opciones.get("nombre", ""), opciones.get("ancho")
            if forma == "stairs":
                xv, yv = np.repeat(xv, 2)[1:], np.repeat(yv, 2)[:-1]
            elif forma == "stem":
                nan = np.full(xv.size, np.nan)
                _anadir(ejes, np.column_stack([xv, xv, nan]).ravel(),
                        np.column_stack([np.zeros(xv.size), yv, nan]).ravel(),
                        color, estilo=estilo, marcador="", ancho=ancho, auxiliar=True)
                estilo, marcador = "", marcador or "o"
            _anadir(ejes, xv, yv, color, nombre, "linea", estilo, marcador, ancho)
    ejes.log_x, ejes.log_y = ejes.log_x or log_x, ejes.log_y or log_y


def _numericos(args):
    """Argumentos numéricos iniciales, hasta el primer texto.

    Raises:
        ErrorMatlab: `tipo` si no hay ninguno.
    """
    datos = []
    for a in args:
        if type(a) is str:
            break
        datos.append(numerico(a))
    if not datos:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    return datos


@matlab("plot")
def plot(*args):
    """Dibuja líneas: `plot(y)`, `plot(x, y)`, varias series con especificación y pares nombre-valor."""
    _trazar(args)


@matlab("semilogx")
def semilogx(*args):
    """Como `plot` con el eje x logarítmico."""
    _trazar(args, log_x=True)


@matlab("semilogy")
def semilogy(*args):
    """Como `plot` con el eje y logarítmico."""
    _trazar(args, log_y=True)


@matlab("loglog")
def loglog(*args):
    """Como `plot` con ambos ejes logarítmicos."""
    _trazar(args, log_x=True, log_y=True)


@matlab("stairs")
def stairs(*args):
    """Dibuja `y` como escalones, en una serie de línea."""
    _trazar(args, "stairs")


@matlab("stem")
def stem(*args):
    """Dibuja `y` como tallos verticales con marcador: una serie de segmentos y una de marcadores."""
    _trazar(args, "stem")


@matlab("scatter")
def scatter(*args):
    """Dibuja `y` frente a `x` como puntos; el tamaño y el color de los puntos se ignoran."""
    datos = _numericos(args)
    if len(datos) < 2:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    ejes = _ejes_para_dibujar()
    for xv, yv in _pares(datos[0], datos[1]):
        _anadir(ejes, xv, yv, ejes.color_siguiente(), tipo="puntos", estilo="", marcador="o")


@matlab("bar")
def bar(*args):
    """Dibuja `y` (o `y` frente a `x`) como barras; una serie por columna y sin agrupar."""
    datos = _numericos(args)
    x, y = (datos[0], datos[1]) if len(datos) > 1 and not (datos[1].size == 1 and datos[0].size > 1) \
        else (None, datos[0])
    ejes = _ejes_para_dibujar()
    for xv, yv in _pares(x, y):
        _anadir(ejes, xv, yv, ejes.color_siguiente(), tipo="barras")


@matlab("histogram")
def histogram(x, *args):
    """Dibuja el histograma de los valores finitos de `x`: bordes automáticos de numpy, un número o un vector."""
    datos = numerico(x).real.ravel(order="F")
    datos = datos[np.isfinite(datos)]
    bordes = "auto"
    if args and type(args[0]) is not str:
        b = numerico(args[0]).real.ravel()
        bordes = b if b.size > 1 else _natural(args[0], "The number of bins")
        args = args[1:]
    if args:
        # `Normalization`, `BinWidth` y demás opciones cambiarían lo dibujado: se rechazan en lugar de ignorarse.
        raise ErrorMatlab("no_admitido", f"histogram: option '{a_texto(args[0])}' is not supported.")
    try:
        cuentas, bordes = np.histogram(datos, bins=bordes)
    except ValueError as e:
        raise ErrorMatlab("dominio", f"Invalid bins: {e}.") from None
    ejes = _ejes_para_dibujar()
    _anadir(ejes, 0.5 * (bordes[:-1] + bordes[1:]), cuentas, ejes.color_siguiente(), tipo="barras")


def _malla(args):
    """Coordenadas (X, Y, Z) de las llamadas `(Z)` y `(X, Y, Z)`; un cuarto argumento de color se ignora."""
    datos = [d.real for d in _numericos(args)]
    if len(datos) >= 3:
        X, Y, Z = datos[:3]
        if min(X.shape) <= 1 and min(Y.shape) <= 1:
            X, Y = X.ravel(), Y.ravel()
        return X, Y, Z
    Z = datos[0]
    X, Y = np.meshgrid(np.arange(1.0, Z.shape[1] + 1), np.arange(1.0, Z.shape[0] + 1))
    return X, Y, Z


def _ejes_3d(figura_3d):
    """Fija una figura 3D como contenido de los ejes actuales, que sustituye al anterior."""
    ejes = _estado().ejes()
    ejes.reiniciar()
    ejes.superficie = figura_3d


@matlab("surf", "mesh")
def surf(*args):
    """Dibuja la superficie `Z` o la malla `X`, `Y`, `Z`; `mesh` se dibuja igual que `surf`."""
    X, Y, Z = _malla(args)
    try:
        _ejes_3d(figura3d("", X, Y, Z))
    except ValueError as e:
        raise ErrorMatlab("dimensiones", str(e)) from None


@matlab("plot3")
def plot3(*args):
    """Dibuja una línea 3D con los tres primeros vectores; la especificación y las series siguientes se ignoran."""
    datos = _numericos(args)
    if len(datos) < 3:
        raise ErrorMatlab("tipo", "Not enough input arguments.")
    try:
        _ejes_3d(figura3d("", datos[0].real, datos[1].real, datos[2].real, tipo="linea3d"))
    except ValueError as e:
        raise ErrorMatlab("dimensiones", str(e)) from None


@matlab("figure", nargout=True)
def figure(*args, nargout=0):
    """Crea la figura siguiente libre, activa o crea la `n`; devuelve su número si se pide."""
    numero = _natural(args[0], "Figure number") if args and type(args[0]) is not str else None
    f = _estado().activar(numero)
    return float(f.id) if nargout else None


@matlab("gcf")
def gcf():
    """Número de la figura actual; crea la 1 si no hay ninguna."""
    return float(_estado().figura().id)


@matlab("gca")
def gca():
    """Identificador numérico de los ejes actuales: su posición, desde 1, en la figura actual."""
    est = _estado()
    ejes = est.ejes()
    return float(est.figura().ejes.index(ejes) + 1)


@matlab("clf")
def clf():
    """Vacía la figura actual conservando su número."""
    est = _estado()
    f = est.figura()
    f.filas = f.columnas = 1
    f.ejes, f.actual = [], None
    est.tocadas.add(f.id)


@matlab("close")
def close(*args):
    """Cierra la figura actual, la `n` o todas con `all`."""
    est = _estado()
    if not args:
        numeros = est.recientes[-1:]
    elif type(args[0]) is str:
        if args[0].lower() != "all":
            raise ErrorMatlab("dominio", f"Invalid close option '{args[0]}'.")
        numeros = list(est.figuras)
    else:
        m = numerico(args[0]).real.ravel()
        numeros = [int(v) for v in m[np.isfinite(m) & (m == np.floor(m))]]
    est.cerrar(numeros)


@matlab("hold")
def hold(modo=None):
    """Fija (`on`, `off`) o alterna el estado `hold` de los ejes actuales."""
    ejes = _estado().ejes()
    if modo is None:
        ejes.hold = not ejes.hold
        return
    palabra = a_texto(modo).lower()
    if palabra not in ("on", "off", "all"):
        raise ErrorMatlab("dominio", f"hold: unrecognized option '{modo}'.")
    ejes.hold = palabra != "off"


@matlab("ishold")
def ishold():
    """Indica si los ejes actuales están en `hold on`."""
    return _estado().ejes().hold


@matlab("subplot", nargout=True)
def subplot(*args, nargout=0):
    """Activa los ejes de `subplot(m, n, p)` o `subplot(mnp)`; `p` puede ser un vector de posiciones."""
    if len(args) == 1:
        codigo = _natural(args[0], "The subplot index")
        filas, columnas, posiciones = codigo // 100, codigo // 10 % 10, [codigo % 10]
    elif len(args) == 3:
        filas, columnas = _natural(args[0], "The number of rows"), _natural(args[1], "The number of columns")
        posiciones = _naturales(args[2], "The subplot position")
    else:
        raise ErrorMatlab("tipo", "subplot: expected subplot (m, n, p) or subplot (mnp).")
    if filas < 1 or columnas < 1 or min(posiciones) < 1 or max(posiciones) > filas * columnas:
        raise ErrorMatlab("dominio", "subplot: the position must be between 1 and m*n.")
    est = _estado()
    ejes = est.figura().subdividir(filas, columnas, posiciones)
    est.tocadas.add(est.figura().id)
    return float(est.figura().ejes.index(ejes) + 1) if nargout else None


@matlab("title")
def title(texto, *_):
    """Fija el título de los ejes actuales."""
    _estado().ejes().titulo = _texto(texto)


@matlab("xlabel")
def xlabel(texto, *_):
    """Fija la etiqueta del eje x."""
    _estado().ejes().xlabel = _texto(texto)


@matlab("ylabel")
def ylabel(texto, *_):
    """Fija la etiqueta del eje y."""
    _estado().ejes().ylabel = _texto(texto)


@matlab("zlabel")
def zlabel(texto, *_):
    """Fija la etiqueta del eje z."""
    _estado().ejes().zlabel = _texto(texto)


@matlab("legend")
def legend(*args):
    """Muestra la leyenda con los textos dados o, sin ellos, con los `DisplayName`; `off` la oculta."""
    ejes = _estado().ejes()
    if len(args) == 1 and type(args[0]) is str and args[0].lower() in ("off", "hide"):
        ejes.leyenda = False
        return
    textos = []
    if args and type(args[0]) is not str:
        textos = texto_de_celda(args[0])
    elif not (len(args) == 1 and args[0].lower() in ("show", "on")):
        for a in args:
            if type(a) is not str or a.lower() in _PROPIEDADES_LEYENDA:
                break
            textos.append(a)
    principales = [s for s in ejes.series if not s.get("auxiliar")]
    if textos:
        # Con textos, la leyenda muestra solo esas entradas: las series restantes quedan sin nombre.
        for k, s in enumerate(principales):
            s["nombre"] = textos[k] if k < len(textos) else ""
    else:
        for k, s in enumerate(principales, 1):
            s["nombre"] = s["nombre"] or f"data{k}"
    ejes.leyenda = True


@matlab("grid")
def grid(modo=None):
    """Activa, desactiva o alterna la rejilla de los ejes actuales."""
    ejes = _estado().ejes()
    if modo is None:
        ejes.rejilla = not ejes.rejilla
        return
    palabra = a_texto(modo).lower()
    if palabra not in ("on", "off", "minor"):
        raise ErrorMatlab("dominio", f"grid: unrecognized option '{modo}'.")
    ejes.rejilla = palabra != "off"


def _par_de_limites(v):
    """Límites [a, b] de un vector de dos elementos; un valor no finito deja ese extremo automático.

    Raises:
        ErrorMatlab: `dominio` si `a` no es menor que `b`.
    """
    a, b = (None if not np.isfinite(t) else float(t) for t in v)
    if a is not None and b is not None and not a < b:
        raise ErrorMatlab("dominio", "Limits must be increasing: the first value must be less than the second.")
    return [a, b]


def _rango(ejes, eje):
    """Límites actuales de un eje (0 x, 1 y): los fijados o, en su defecto, el rango de los datos.

    A diferencia de MATLAB, el rango automático no se redondea a valores `bonitos`.
    """
    valores = [v for s in ejes.series for v in s["xy"[eje]] if v is not None]
    auto = [min(valores), max(valores)] if valores else [0.0, 1.0]
    fijos = ejes.limites[2 * eje:2 * eje + 2]
    return [a if f is None else f for f, a in zip(fijos, auto)]


def _limite(eje, args):
    """Lee (sin argumentos) o fija los límites de un eje; `auto` los devuelve a automáticos."""
    ejes = _estado().ejes()
    if not args:
        return np.array([_rango(ejes, eje)])
    if type(args[0]) is str:
        modo = args[0].lower()
        if modo == "auto":
            ejes.limites[2 * eje:2 * eje + 2] = [None, None]
        elif modo not in ("manual", "tickaligned"):
            raise ErrorMatlab("dominio", f"Invalid limit mode '{args[0]}'.")
        return None
    v = numerico(args[0]).real.ravel()
    if v.size != 2:
        raise ErrorMatlab("dimensiones", "Limits must be a two-element vector.")
    ejes.limites[2 * eje:2 * eje + 2] = _par_de_limites(v)
    return None


@matlab("xlim")
def xlim(*args):
    """Devuelve `[a b]` sin argumentos; con un vector o `auto`, fija los límites del eje x."""
    return _limite(0, args)


@matlab("ylim")
def ylim(*args):
    """Devuelve `[a b]` sin argumentos; con un vector o `auto`, fija los límites del eje y."""
    return _limite(1, args)


@matlab("axis")
def axis(*args):
    """Fija los límites con `[x0 x1 y0 y1]`, los ajusta a los datos con `tight`, los libera con `auto`.

    Sin argumentos devuelve `[x0 x1 y0 y1]`. Otras opciones de aspecto se aceptan sin efecto.
    """
    ejes = _estado().ejes()
    if not args:
        return np.array([_rango(ejes, 0) + _rango(ejes, 1)])
    if type(args[0]) is str:
        modo = args[0].lower()
        if modo == "auto":
            ejes.limites = list(_SIN_LIMITES)
        elif modo == "tight":
            ejes.limites = _rango(ejes, 0) + _rango(ejes, 1)
        elif modo not in _AXIS_SIN_EFECTO:
            raise ErrorMatlab("dominio", f"axis: unrecognized option '{args[0]}'.")
        return None
    v = numerico(args[0]).real.ravel()
    if v.size not in (4, 6):
        raise ErrorMatlab("dimensiones", "axis: the limits must be a vector of 4 or 6 elements.")
    ejes.limites = _par_de_limites(v[:2]) + _par_de_limites(v[2:4])
    return None
