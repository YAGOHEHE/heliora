"""Servidor del motor: atiende a la interfaz por entrada y salida estándar, con JSON por líneas.

Petición:  {"id": 1, "metodo": "evaluar", "params": {...}}
Respuesta: {"id": 1, "ok": true, "resultado": ...}   o   {"id": 1, "ok": false, "error": "..."}
Avance:    {"id": 1, "avance": 0.4, "mensaje": "..."}
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import traceback
import warnings

SALIDA = None
CANDADO = threading.Lock()
CANCELAR = threading.Event()


def enviar(obj):
    """Escribe un objeto como una línea JSON en la salida del protocolo."""
    linea = json.dumps(obj, ensure_ascii=False, allow_nan=False, default=_conv)
    with CANDADO:
        SALIDA.write(linea + "\n")
        SALIDA.flush()


def _conv(o):
    import numpy as np
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        v = float(o)
        return v if np.isfinite(v) else None
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return str(o)


def _limpiar(o, no_finitos=None, ruta=""):
    """Prepara un resultado para JSON: NaN e infinitos pasan a null (JSON no los admite).

    Recorre diccionarios, listas, tuplas, arreglos y escalares de NumPy. Cada valor no finito
    sustituido se anota con su ruta en `no_finitos`, para que quien recibe el resultado distinga
    un fallo numérico (null en la ruta anotada) de un valor que simplemente no existe.

    Args:
        o: valor a limpiar.
        no_finitos: lista donde se añaden las rutas de los valores no finitos, o None.
        ruta: ruta del valor dentro del resultado (para las anotaciones).

    Returns:
        El mismo valor con tipos nativos de Python y sin números no finitos.
    """
    import math

    import numpy as np
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        v = float(o)
        if math.isfinite(v):
            return v
        if no_finitos is not None:
            no_finitos.append(ruta or "resultado")
        return None
    if isinstance(o, np.ndarray):
        o = o.tolist()
    if isinstance(o, dict):
        return {k: _limpiar(v, no_finitos, f"{ruta}.{k}" if ruta else str(k)) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_limpiar(v, no_finitos, f"{ruta}[{i}]") for i, v in enumerate(o)]
    return o


def respuesta_ok(ident, res):
    """Respuesta correcta, con `no_finitos` (rutas de los valores NaN o infinitos) si los hay."""
    no_finitos = []
    r = {"id": ident, "ok": True, "resultado": _limpiar(res, no_finitos)}
    if no_finitos:
        r["no_finitos"] = no_finitos[:100]
        r["n_no_finitos"] = len(no_finitos)
    return r


def huella(obj):
    """SHA-256 de un objeto JSON en forma canónica (claves ordenadas, sin espacios)."""
    import hashlib
    texto = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_conv)
    return hashlib.sha256(texto.encode("utf8")).hexdigest()


def _huella_modelo(modelo):
    """Huellas de lo que un modelo compilado ejecuta de verdad.

    Returns:
        (sha256 de los parámetros resueltos de cada bloque, sha256 del código de los bloques y
        del núcleo de simulación, nombres de esos archivos de código).
    """
    import hashlib
    import inspect
    resueltos = {bid: {"tipo": b.tipo, "p": b.p} for bid, b in sorted(modelo.instancias.items())}
    raiz = os.path.dirname(os.path.abspath(__file__))
    archivos = {inspect.getsourcefile(type(b)) for b in modelo.instancias.values()}
    archivos |= {os.path.join(raiz, "sim", n) for n in ("nucleo.py", "diagrama.py", "circuito.py", "solvers.py", "lazos.py")}
    if any(b.tipo == "funcion_matlab" for b in modelo.instancias.values()):
        archivos |= {os.path.join(c, n) for c, _, ns in os.walk(os.path.join(raiz, "matlab")) for n in ns if n.endswith(".py")}
    h = hashlib.sha256()
    nombres = []
    for a in sorted(x for x in archivos if x):
        nombre = os.path.relpath(a, raiz).replace(os.sep, "/")
        nombres.append(nombre)
        with open(a, "rb") as f:
            h.update(nombre.encode() + b"\0" + f.read())
    return huella(resueltos), h.hexdigest(), nombres


def procedencia(entrada=None, sha=None, modelo=None):
    """Lo necesario para reproducir un resultado.

    Args:
        entrada: objeto JSON de entrada (el diagrama) cuya huella se guarda en `sha256`.
        sha: huella ya calculada, en lugar de `entrada`.
        modelo: modelo compilado; si se da, se añaden `sha256_resuelto` (parámetros evaluados con el
            espacio de trabajo), `sha256_codigo` (código de los bloques usados y del núcleo) y
            `archivos_codigo`.

    Returns:
        Diccionario con las huellas, la versión del motor, la de Python y las de las librerías.
    """
    import platform
    from importlib import metadata
    vers = {}
    for nombre, paquete in (("numpy", "numpy"), ("scipy", "scipy"), ("pandas", "pandas"), ("sklearn", "scikit-learn"),
                            ("statsmodels", "statsmodels"), ("pvlib", "pvlib"), ("joblib", "joblib"), ("pyarrow", "pyarrow")):
        try:
            vers[nombre] = metadata.version(paquete)
        except metadata.PackageNotFoundError:
            vers[nombre] = None
    import datetime
    r = {"sha256": sha if sha is not None else huella(entrada), "version": _version(), "python": platform.python_version(),
         "librerias": vers, "cuando": datetime.datetime.now().isoformat(timespec="seconds")}
    if modelo is not None:
        r["sha256_resuelto"], r["sha256_codigo"], r["archivos_codigo"] = _huella_modelo(modelo)
    return r


def variables_del_espacio(diagrama):
    """Nombres del espacio de trabajo que necesitan los parámetros del diagrama (lista ordenada).

    Revisa los parámetros numéricos (y los de texto que se evalúan, como los de `lookup_nd`) de
    todos los niveles, más la variable que lee `desde_espacio`. Una lista vacía indica que el
    diagrama es autosuficiente.
    """
    import ast

    from .sim import diagrama as dg
    from .sim.nucleo import _ESPACIO_MAT, REGISTRO
    dg.cargar_librerias()
    conocidos = set(_ESPACIO_MAT) | {"True", "False", "None"}
    usadas = set()

    def nombres(texto):
        try:
            arbol = ast.parse(str(texto).strip(), mode="eval")
        except SyntaxError:
            return set()   # número con unidad («10 mH»): no usa variables
        leidos = {n.id for n in ast.walk(arbol) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        # Las variables de una comprensión ([a*2 for a in ...]) son locales a la expresión
        return leidos - {n.id for n in ast.walk(arbol) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}

    def revisar(sistema):
        for b in sistema.get("bloques", []):
            params = b.get("params") or {}
            if b.get("tipo") == "subsistema":
                revisar(b.get("sistema") or {})
                continue
            if b.get("tipo") == "desde_espacio":
                usadas.add(str(params.get("variable", "datos")))
            cls = REGISTRO.get(b.get("tipo"))
            if cls is None:
                continue
            evaluados = getattr(cls, "parametros_evaluados", ())
            for d in cls.definicion_parametros(params):
                v = params.get(d.nombre)
                if isinstance(v, str) and (d.tipo == "num" or d.nombre in evaluados):
                    usadas.update(nombres(v) - conocidos)

    revisar(diagrama.get("sistema", diagrama))
    return sorted(usadas)


class Motor:
    """Manejadores de las órdenes que la interfaz envía al motor."""
    def __init__(self):
        from .espacio import Espacio
        self.espacio = Espacio()
        self.espacio.avisar_parada = lambda parada: enviar(_limpiar({"id": EN_CURSO["id"], "parada": parada}))
        self.espacio.atender_en_parada = lambda peticion: _responder(self, peticion)
        self.raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # ---------------------------------------------------------------- consola
    def evaluar(self, codigo, lenguaje="python", puntos=()):
        """Atiende la orden `evaluar`: ejecuta el código en la consola, en Python o en MATLAB."""
        return self.espacio.evaluar(codigo, lenguaje, puntos)

    def cerrar_figuras(self, ids):
        """Atiende la orden `cerrar_figuras`: la ventana ha cerrado esas figuras MATLAB."""
        return self.espacio.cerrar_figuras(ids)

    def ejecutar_script(self, codigo, ruta=None, lenguaje=None, puntos=(), perfilar=False):
        """Atiende la orden `ejecutar_script`: ejecuta el script; un `.m` se ejecuta como MATLAB, se detiene en `puntos` y se puede perfilar."""
        return self.espacio.ejecutar_script(codigo, ruta, lenguaje, puntos, perfilar)

    def depurar(self, orden, puntos=None):
        """Atiende la orden `depurar`: transmite un avance al hilo detenido; devuelve False si no hay ninguna parada."""
        from .matlab.depurador import ORDENES
        depurador = self.espacio.depurador
        if orden not in ORDENES:
            raise ValueError(f"Orden de depuración desconocida: {orden}")
        if puntos is not None and depurador.detenido:
            depurador.fijar_puntos(puntos)
        return depurador.encargar(orden)

    def variables(self):
        """Atiende la orden `variables`: devuelve la descripción de las variables del espacio."""
        return self.espacio.variables()

    def ver_variable(self, nombre):
        """Atiende la orden `ver_variable`: devuelve el contenido tabular de la variable."""
        return self.espacio.ver(nombre)

    def asignar_elemento(self, nombre, fila, columna, valor):
        """Atiende la orden `asignar_elemento`: escribe un elemento de una matriz editable."""
        return self.espacio.asignar_elemento(nombre, fila, columna, valor)

    def completar(self, texto, lenguaje="python"):
        """Atiende la orden `completar`: devuelve los candidatos para la palabra que termina `texto`."""
        return self.espacio.completar(texto, lenguaje)

    def carpeta(self):
        """Atiende la orden `carpeta`: devuelve la carpeta de trabajo de MATLAB."""
        return {"carpeta": self.espacio.carpeta_matlab}

    def borrar_variable(self, nombre):
        """Atiende la orden `borrar_variable`: elimina la variable y devuelve las restantes."""
        self.espacio.borrar(nombre)
        return self.espacio.variables()

    def limpiar_espacio(self):
        """Atiende la orden `limpiar_espacio`: borra todas las variables (también del próximo guardado) y devuelve una lista vacía."""
        self.espacio.borrar_todo()
        return []

    def guardar_variable(self, nombre, ruta):
        """Atiende la orden `guardar_variable`: guarda la variable en `ruta` y devuelve la ruta."""
        self.espacio.guardar(self.espacio.ns[nombre], ruta)
        return ruta

    def importar_datos(self, ruta, nombre):
        """Atiende la orden `importar_datos`: carga el archivo como variable `nombre` y devuelve las variables."""
        self.espacio.cargar(ruta, nombre)
        return self.espacio.variables()

    def guardar_espacio(self, carpeta):
        """Guarda las variables del espacio de trabajo en una carpeta (ver `almacen.guardar`).

        Returns:
            {"guardados": nombres guardados, "omitidos": [{"nombre", "motivo"}] de lo que no se pudo guardar}.
        """
        return self.espacio.guardar_en(carpeta)

    def cargar_espacio(self, carpeta, confiar=False, solo=None, limpiar=False):
        """Carga las variables guardadas en una carpeta, con o sin índice (carpetas antiguas).

        Args:
            carpeta: carpeta `datos` del proyecto.
            confiar: si es True, lee también los objetos joblib (`.pkl`), que pueden ejecutar código.
            solo: lista de nombres que se cargan (p. ej. los pendientes que la persona confirmó).
            limpiar: si es True, vacía antes el espacio de trabajo (abrir un proyecto no mezcla estados).

        Returns:
            {"variables": descripción de las variables del espacio, "errores": mensajes de lo que no se
            pudo leer, "pendientes": objetos `.pkl` sin cargar a la espera de confirmación}.
        """
        if limpiar:
            self.espacio.reiniciar()
        errores, pendientes = self.espacio.cargar_de(carpeta, confiar, solo)
        return {"variables": self.espacio.variables(), "errores": errores, "pendientes": pendientes}

    def columnas(self, ruta):
        """Devuelve los nombres de columna de una tabla (CSV, TSV, TXT o Parquet), para los desplegables."""
        from .lectura import leer_tabla
        return [str(c) for c in leer_tabla(ruta).columns]

    # ---------------------------------------------------------------- bloques
    def catalogo(self):
        """Atiende la orden `catalogo`: devuelve la descripción de los bloques registrados."""
        from .sim import diagrama
        from .sim.nucleo import REGISTRO
        diagrama.cargar_librerias()
        return [c.describir() for k, c in REGISTRO.items() if not k.startswith("_")]

    def ejemplos(self):
        """Atiende la orden `ejemplos`: devuelve la lista de ejemplos disponibles."""
        from .validacion import ejemplos
        return ejemplos.listar()

    def ejemplo(self, clave):
        """Atiende la orden `ejemplo`: devuelve el ejemplo identificado por `clave`."""
        from .validacion import ejemplos
        return ejemplos.obtener(clave)

    def puertos(self, tipo, params):
        """Atiende la orden `puertos`: devuelve los puertos de un bloque de `tipo` con sus `params`."""
        from .sim import diagrama
        from .sim.nucleo import REGISTRO
        diagrama.cargar_librerias()
        return REGISTRO[tipo].puertos(params)

    def simular(self, diagrama, _informe=None, _reenviado=False):
        """Simula un diagrama y devuelve sus figuras, estadísticas, avisos y procedencia.

        `_reenviado` lo pone la interfaz cuando repite la petición tras un reinicio del motor: el
        espacio de trabajo se ha perdido, así que una simulación que dependa de él se rechaza en
        lugar de ejecutarse con otro significado.
        """
        from .espacio import reducir
        from .sim.diagrama import simular
        if _reenviado:
            usadas = variables_del_espacio(diagrama)
            if usadas:
                raise ValueError(
                    "El motor de cálculo se reinició y esta simulación usa variables del espacio de trabajo "
                    f"({', '.join(usadas)}), que se han perdido. Vuelve a crearlas y simula de nuevo.")
        CANCELAR.clear()
        r = simular(diagrama, self.espacio.ns, cancelar=CANCELAR.is_set, informe=_informe)
        figuras = []
        for s in r["senales"]:
            t = s["t"]
            trazas = []
            for j, tr in enumerate(s["trazas"]):
                base = s["nombres"][j] if j < len(s["nombres"]) else f"entrada {j + 1}"
                if tr.ndim == 1:
                    x, y = reducir(t, tr)
                    trazas.append({"nombre": base, "x": x.tolist(), "y": y.tolist()})
                else:
                    for k in range(tr.shape[1]):
                        x, y = reducir(t, tr[:, k])
                        trazas.append({"nombre": f"{base} ({'abc'[k] if tr.shape[1] == 3 else k + 1})", "x": x.tolist(), "y": y.tolist()})
            figuras.append({"bloque": s["bloque"], "etiqueta": s["etiqueta"], "trazas": trazas})
        import numpy as np
        for nombre, v in r["exportados"].items():
            self.espacio.ns[nombre] = np.column_stack([v["t"], v["y"]])
        # Último resultado completo, para analizarlo en la consola
        self.espacio.ns["ultima_simulacion"] = {s["etiqueta"]: {"t": s["t"], "y": s["trazas"]} for s in r["senales"]}
        return {"figuras": figuras, "estadisticas": r["estadisticas"], "avisos": r["avisos"], "lazos": r.get("lazos", []),
                "procedencia": procedencia(diagrama, modelo=r["modelo"]), "variables": self.espacio.variables()}

    def barrido(self, diagrama, parametros, metricas=None, n_jobs=-1, max_combinaciones=2000, _informe=None):
        """Barrido paramétrico en paralelo: simula el diagrama para cada combinación de valores.

        `parametros` asigna a cada destino una lista de valores; se recorre el producto
        cartesiano. Un destino es «solver.<clave>» (p. ej. «solver.paso») o «<id_bloque>.<parám>»
        (p. ej. «boost.D»). Por cada combinación se devuelven las estadísticas y una reducción
        de cada señal de osciloscopio: final, máx, mín, media y rms por muestras, y media_t y rms_t
        en el tiempo (las que se pueden comparar entre configuraciones con paso variable); `metricas`, si se da, filtra
        las señales cuyo nombre contenga alguna de esas subcadenas. El cálculo es por procesos
        (joblib), así que escala con los núcleos. Un error en una combinación no detiene el resto.
        """
        import itertools
        import time
        from joblib import Parallel, delayed
        if not parametros:
            raise ValueError("Da al menos un parámetro con una lista de valores para barrer.")
        destinos = list(parametros)
        listas = [list(parametros[k]) for k in destinos]
        combos = [dict(zip(destinos, vals)) for vals in itertools.product(*listas)]
        if len(combos) > int(max_combinaciones):
            raise ValueError(f"El barrido tiene {len(combos)} combinaciones (> {max_combinaciones}). "
                             f"Reduce los valores o sube max_combinaciones.")
        esp = _espacio_picklable(self.espacio.ns, getattr(self.espacio, "base", ()))
        t0 = time.perf_counter()
        resultados = Parallel(n_jobs=n_jobs)(
            delayed(_barrido_corrida)(diagrama, ov, esp, metricas) for ov in combos)
        if _informe:
            _informe(1.0, "barrido terminado")
        n_ok = sum(1 for r in resultados if r.get("error") is None)
        return {
            "combinaciones": len(combos), "exitosas": n_ok, "fallidas": len(combos) - n_ok,
            "segundos": time.perf_counter() - t0, "n_jobs": n_jobs, "destinos": destinos,
            "resultados": resultados,
        }

    def linealizar(self, diagrama, entradas=None, salidas=None, punto=None):
        """Modelo lineal (A, B, C, D) del diagrama en un punto de operación, con su Bode y sus polos.

        También deja en la consola la variable `lin`, que usan las herramientas de control.
        """
        import numpy as np

        from . import herramientas
        from .sim.linealizar import funcion_transferencia, linealizar
        CANCELAR.clear()
        r = linealizar(diagrama, self.espacio.ns, entradas, salidas, punto, cancelar=CANCELAR.is_set)
        num, den = funcion_transferencia(r)
        polos = np.roots(den) if len(den) > 1 else np.array([])
        ceros = np.roots(num) if len(num) > 1 else np.array([])
        self.espacio.ns["lin"] = {"A": r["A"], "B": r["B"], "C": r["C"], "D": r["D"], "num": num, "den": den,
                                  "estados": r["estados"], "entradas": r["entradas"], "salidas": r["salidas"], "punto": r["punto"]}
        # Informe: punto, función de transferencia, Bode y respuesta al escalón con las herramientas de control
        # Primero G(s) y su Bode (lo que se viene a ver), después el punto, los márgenes y el resto
        secciones = [{"tipo": "texto", "texto": f"G(s) = ({herramientas._polinomio(num)}) / ({herramientas._polinomio(den)})"}]
        modelo = herramientas.MODELO_LIN
        resto = []
        for ident in ("ctl_bode", "ctl_escalon"):
            try:
                inf = herramientas.ejecutar(ident, {"modelo": modelo}, self.espacio)
                graficas = [s for s in inf["secciones"] if s["tipo"] == "grafica"]
                otras = [s for s in inf["secciones"] if s["tipo"] in ("kv", "aviso")]
                if ident == "ctl_bode":
                    secciones.extend(graficas)
                    resto.extend(otras)
                else:
                    resto.extend(otras + graficas)
            except Exception as e:  # p. ej. un modelo inestable no tiene respuesta al escalón
                resto.append({"tipo": "aviso", "nivel": "alerta", "texto": str(e)})
        p = r["punto"]
        secciones.append({"tipo": "kv", "titulo": "Punto de operación", "items": [
            ["Instante", herramientas._fmt(p["t"]), "s"], ["Cómo se obtuvo", p["metodo"], ""],
            ["Entrada", ", ".join(r["entradas"]) + f" = {herramientas._fmt(p['u'][0])}", ""],
            ["Salida", ", ".join(r["salidas"]) + f" = {herramientas._fmt(p['y'][0])}" if len(p["y"]) else "—", ""],
            ["Residuo |f(x*, u*)|", herramientas._fmt(p["residuo_f"]), ""], ["Estados", str(len(r["estados"])), ""]]})
        secciones.append({"tipo": "tabla", "titulo": "Polos y ceros", "columnas": ["Tipo", "Real", "Imaginaria"],
                          "filas": [["polo", herramientas._fmt(z.real), herramientas._fmt(z.imag)] for z in polos] +
                                   [["cero", herramientas._fmt(z.real), herramientas._fmt(z.imag)] for z in ceros]})
        secciones.extend(resto)
        if polos.size or ceros.size:
            from .espacio import figura, serie
            ser = [serie(polos.real, polos.imag, "polos", "puntos")]
            if ceros.size:
                ser.append(serie(ceros.real, ceros.imag, "ceros", "puntos"))
            secciones.append({"tipo": "grafica", "figura": figura("Polos y ceros del modelo linealizado", "Re(s)", "Im(s)", ser)})
        return {"A": r["A"], "B": r["B"], "C": r["C"], "D": r["D"], "estados": r["estados"], "entradas": r["entradas"],
                "salidas": r["salidas"], "punto": r["punto"], "num": num, "den": den,
                "informe": {"titulo": "Modelo linealizado", "secciones": secciones},
                "procedencia": procedencia(diagrama, modelo=r["modelo"]), "variables": self.espacio.variables()}

    def cancelar(self):
        """Atiende la orden `cancelar`: solicita detener el cálculo en curso y devuelve True."""
        CANCELAR.set()
        return True

    # ---------------------------------------------------------------- código de los bloques
    def leer_archivo(self, ruta):
        """Atiende la orden `leer_archivo`: devuelve el texto del archivo UTF-8 en `ruta`."""
        with open(ruta, encoding="utf8") as f:
            return f.read()

    def escribir_archivo(self, ruta, texto):
        """Atiende la orden `escribir_archivo`: escribe `texto` en `ruta` con saltos LF y devuelve True."""
        if str(ruta).endswith(".py"):
            try:
                compile(texto, str(ruta), "exec")
            except SyntaxError as e:
                raise ValueError(f"No se guardó: error de sintaxis en la línea {e.lineno}: {e.msg}") from None
        ruta = str(ruta)
        anterior = None
        es_libreria = ruta.endswith(".py") and os.path.abspath(ruta).startswith(os.path.dirname(os.path.abspath(__file__)) + os.sep)
        if es_libreria and os.path.isfile(ruta):
            with open(ruta, encoding="utf8", newline="") as f:
                anterior = f.read()
        self._escribir_texto(ruta, texto)
        if es_libreria:
            # Un módulo que compila pero falla al importarse (NameError...) dejaría el motor sin
            # catálogo en el próximo arranque: se comprueba ahora y, si falla, se repone el anterior
            try:
                self.recargar_librerias()
            except BaseException as e:
                if anterior is not None:
                    self._escribir_texto(ruta, anterior)
                raise ValueError(f"No se guardó: el código falla al cargarse ({type(e).__name__}: {e})") from None
        return True

    @staticmethod
    def _escribir_texto(ruta, texto):
        """Escribe el texto tal cual, con LF (en Windows el modo texto lo convertiría a CRLF), de forma atómica."""
        tmp = ruta + ".tmp~"
        with open(tmp, "w", encoding="utf8", newline="\n") as f:
            f.write(texto)
        os.replace(tmp, ruta)

    def recargar_librerias(self):
        """Vuelve a leer el código de los bloques tras editarlo."""
        import importlib

        from .lib import almacenamiento, electrica, fotovoltaica, maquinas, mecanica, potencia, senal, termica
        from .sim import bloques_genericos, circuito, nucleo
        from .sim import diagrama as dg
        # Cada librería se recarga después de las que importa
        modulos = (nucleo, circuito, bloques_genericos, termica, electrica, potencia, fotovoltaica, senal,
                   almacenamiento, mecanica, maquinas, dg)
        # Recargar un módulo reescribe su espacio de nombres: si alguno falla, se restaura el anterior entero
        instantaneas = [(m, dict(m.__dict__)) for m in modulos]
        try:
            for m in modulos:
                importlib.reload(m)
        except BaseException:
            for m, d in instantaneas:
                m.__dict__.clear()
                m.__dict__.update(d)
            raise
        return self.catalogo()

    # ---------------------------------------------------------------- herramientas
    def herramientas(self):
        """Atiende la orden `herramientas`: devuelve la lista de herramientas de análisis."""
        from . import herramientas
        return herramientas.listar()

    def ejecutar_herramienta(self, ident, valores):
        """Atiende la orden `ejecutar_herramienta`: ejecuta la herramienta `ident` con `valores` y devuelve su informe."""
        from . import herramientas
        return herramientas.ejecutar(ident, valores, self.espacio)

    # ---------------------------------------------------------------- herramientas: importar tablas y buscar módulos CEC
    def importar_tabla(self, ruta, nombre):
        """Atiende la orden `importar_tabla`: lee un CSV, TSV, TXT o Parquet como variable `nombre` y devuelve las variables."""
        from .entradas import comprobar_nombre_salida
        ruta = os.path.expanduser(str(ruta))
        if not os.path.isfile(ruta):
            raise ValueError(f"No existe el archivo «{ruta}».")
        comprobar_nombre_salida(nombre, "Importar", "Nombre de la tabla", self.espacio.ns, self.espacio.base, set(), set(self.espacio.ns))
        self.espacio.cargar(ruta, nombre)
        return self.espacio.variables()

    def buscar_modulos_cec(self, texto):
        """Atiende la orden `buscar_modulos_cec`: devuelve hasta 50 nombres de la base CEC que contienen todas las palabras del texto."""
        from .lib import fotovoltaica
        return fotovoltaica.buscar_cec(str(texto), 50)

    # ---------------------------------------------------------------- validación
    def pruebas(self):
        """Catálogo del banco: cada fase con sus pruebas (el mismo conjunto que ejecuta validar).

        `huella` identifica el banco y el motor actuales, para saber si la última validación guardada
        sigue valiendo.
        """
        from .validacion import banco
        f = banco.fases()
        return {"total": sum(x["total"] for x in f), "fases": f,
                "huella": {"sha256": banco.huella_pruebas(), "sha256_motor": banco.huella_motor(), "version": _version()}}

    def validar(self, hasta_fase=4, _informe=None):
        """Atiende la orden `validar`: ejecuta el banco de pruebas hasta `hasta_fase` y devuelve el resultado."""
        from .validacion import banco
        CANCELAR.clear()
        import datetime
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fases = banco.ejecutar(int(hasta_fase), CANCELAR.is_set, lambda f, n: _informe(f, n) if _informe else None)
        r = {"cuando": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "fases": _limpiar(fases),
             "procedencia": {**procedencia(sha=banco.huella_pruebas()), "sha256_motor": banco.huella_motor()}}
        # Se guarda para mostrarlo sin repetir las pruebas la próxima vez
        try:
            with open(os.path.join(self.raiz, "ultima_validacion.json"), "w", encoding="utf8") as f:
                json.dump(r, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        return r

    # ---------------------------------------------------------------- mantenimiento
    def plan_inicial(self, hoy, hasta):
        """Atiende la orden `plan_inicial`: devuelve el estado inicial de mantenimiento y su tablero."""
        from .lib import mantenimiento as mt
        e = mt.estado_inicial(hoy)
        mt.generar_ordenes(e, hasta)
        return {"estado": e, "tablero": mt.tablero(e, hoy)}

    def plan_vacio(self, hoy=None):
        """Atiende la orden `plan_vacio`: devuelve un plan de mantenimiento sin datos y su tablero."""
        from .lib import mantenimiento as mt
        e = mt.estado_vacio()
        return {"estado": e, "tablero": mt.tablero(e, hoy)}

    def plan_generar(self, estado, hasta, hoy=None):
        """Atiende la orden `plan_generar`: genera órdenes hasta `hasta` y devuelve el estado, el número de nuevas, los planes omitidos por errores y el tablero."""
        from .lib import mantenimiento as mt
        errores = []
        n = mt.generar_ordenes(estado, hasta, errores)
        msg = f"{n} órdenes nuevas." + "".join(f" {e}; se omitió." for e in errores)
        return {"estado": estado, "nuevas": n, "errores": errores, "mensaje": msg, "tablero": mt.tablero(estado, hoy)}

    def plan_operar(self, estado, operacion, args=None, hoy=None):
        """Atiende la orden `plan_operar`: aplica una operación de edición (órdenes, planes, equipos, AMEF, exportación) y devuelve el estado, el mensaje y el tablero."""
        from .lib import mantenimiento as mt
        r = mt.aplicar(estado, operacion, args, hoy)
        return {"estado": estado, "mensaje": r["mensaje"], "regenerar": r.get("regenerar"), "tablero": mt.tablero(estado, hoy)}

    def plan_tablero(self, estado, hoy=None):
        """Atiende la orden `plan_tablero`: devuelve el tablero del estado de mantenimiento."""
        from .lib import mantenimiento as mt
        return mt.tablero(estado, hoy)

    def plan_cerrar(self, estado, ident, fecha=None, notas="", hoy=None):
        """Atiende la orden `plan_cerrar`: cierra la orden `ident` y devuelve el estado y el tablero."""
        from .lib import mantenimiento as mt
        r = mt.aplicar(estado, "orden_cerrar", {"ident": ident, "fecha": fecha, "notas": notas}, hoy)
        return {"estado": estado, "mensaje": r["mensaje"], "tablero": mt.tablero(estado, hoy)}

    def plan_correctivas(self, estado, hoy=None):
        """Crea órdenes correctivas a partir de la tabla de hallazgos."""
        from .lib import mantenimiento as mt
        h = self.espacio.ns.get("hallazgos")
        if h is None:
            raise ValueError("Primero ejecuta «Detección de fallas».")
        ev = [{"trabajo": f"{f['tipo']}: {f['valor']}", "equipo": str(f["equipo"]), "notas": str(f["detalle"])}
              for _, f in h.iterrows() if f["estado"] == "falla"]
        n = mt.ordenes_de_alarmas(estado, ev, hoy)
        msg = f"{n} correctivas nuevas" + (f"; {len(ev) - n} ya estaban abiertas." if len(ev) > n else ".")
        return {"estado": estado, "nuevas": n, "mensaje": msg, "tablero": mt.tablero(estado, hoy)}

    def plan_guardar(self, estado, ruta):
        """Atiende la orden `plan_guardar`: guarda el estado en `ruta` y devuelve la ruta."""
        from .lib import mantenimiento as mt
        mt.guardar_estado(estado, ruta)
        return ruta

    def plan_cargar(self, ruta, hoy=None):
        """Atiende la orden `plan_cargar`: carga y valida el estado desde `ruta` y devuelve el estado, los avisos y el tablero."""
        from .lib import mantenimiento as mt
        e, avisos = mt.cargar_estado_con_avisos(ruta)
        return {"estado": e, "avisos": avisos, "tablero": mt.tablero(e, hoy)}

    def informe_om(self, estado, carpeta, hoy=None, planta="Planta fotovoltaica"):
        """Informe de O&M en HTML y PDF con los hallazgos y KPIs de la sesión, si los hay."""
        from .lib import informe
        return informe.escribir(estado, carpeta, hoy, self.espacio.ns.get("hallazgos"), self.espacio.ns.get("kpi_inversores"), planta)

    def amef_rpn(self, estado, tipo=None):
        """Atiende la orden `amef_rpn`: devuelve el AMEF por equipo, filtrado por `tipo` si se da."""
        from .lib import mantenimiento as mt
        return mt.amef_por_equipo(estado, tipo)


# Petición en curso: la cancelación necesita saber cuál es y en qué hilo corre
EN_CURSO = {"id": None, "hilo": None}
CANDADO_CURSO = threading.Lock()
ESPERA_INTERRUPCION = 0.3     # s: margen para una cancelación cooperativa antes de interrumpir
SOLO_LECTURA = {"variables", "ver_variable", "completar", "carpeta", "depurar"}
# Peticiones que atiende el hilo de cálculo mientras está detenido en un punto de interrupción
EN_PARADA = {"evaluar", "asignar_elemento", "borrar_variable", "cerrar_figuras"}


def _interrumpir(motor, ident):
    """Lanza KeyboardInterrupt en el hilo de trabajo si sigue con la misma petición.

    Corta un bucle de Python (`while True: pass`). Una llamada bloqueada en C (time.sleep,
    una factorización enorme) no lo recibe hasta que vuelve; para eso la interfaz cierra el
    proceso y lo vuelve a abrir si no hay respuesta en unos segundos.
    """
    import ctypes
    with CANDADO_CURSO:
        if EN_CURSO["id"] != ident or EN_CURSO["hilo"] is None:
            return
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(EN_CURSO["hilo"]), ctypes.py_object(KeyboardInterrupt))
    # Si entretanto se ha detenido en un punto, la excepción espera a que el hilo despierte. El orden importa:
    # una parada posterior a la excepción no llega a producirse.
    motor.espacio.depurador.encargar("detener")


def _cancelar(motor, cola, peticion=None):
    """Pide el fin de una petición; una parada del depurador se abandona.

    `peticion` es su identificador; sin él, la que esté en curso. Si espera en la cola, se retira y se responde en el
    acto. El hilo de trabajo puede haberla terminado y estar ya con la siguiente, que no se toca.
    """
    with cola.mutex:
        en_espera = next((p for p in cola.queue if p and p.get("id") == peticion), None) if peticion is not None else None
        if en_espera:
            cola.queue.remove(en_espera)
    if en_espera:
        enviar({"id": peticion, "ok": False, "error": "Detenido por el usuario", "cancelado": True})
        return
    # Puede haber salido de la cola y no constar todavía como petición en curso.
    with CANDADO_CURSO:
        en_curso = EN_CURSO["id"]
    if peticion is None:
        peticion = en_curso
    if en_curso in (None, peticion):
        CANCELAR.set()
        motor.espacio.depurador.encargar("detener")
    if peticion is not None:
        t = threading.Timer(ESPERA_INTERRUPCION, _interrumpir, args=(motor, peticion))
        t.daemon = True
        t.start()


def _responder(motor, pet):
    """Atiende una petición sin avances y envía su respuesta."""
    try:
        enviar(respuesta_ok(pet.get("id"), getattr(motor, pet["metodo"])(**(pet.get("params") or {}))))
    except BaseException as e:  # incluye la interrupción: la petición siempre recibe respuesta
        enviar({"id": pet.get("id"), "ok": False, "error": str(e) or type(e).__name__})


def _trabajador(motor, cola):
    """Atiende las peticiones de una en una; la cancelación se atiende aparte."""
    while True:
        try:
            _atender(motor, cola)
            return
        except KeyboardInterrupt:
            # Una interrupción que llegó justo al terminar una petición: se sigue atendiendo
            continue


def _atender(motor, cola):
    while True:
        with CANDADO_CURSO:
            EN_CURSO["id"] = None
        pet = cola.get()
        if pet is None:
            return
        ident = pet.get("id")
        with CANDADO_CURSO:
            EN_CURSO["id"] = ident
            EN_CURSO["hilo"] = threading.get_ident()
        try:
            fn = getattr(motor, pet["metodo"])
            params = dict(pet.get("params") or {})
            ultimo = [0.0]

            def informe(fr, mensaje=""):
                # Sin saturar la interfaz: como mucho, un aviso por cada 1 %
                if fr - ultimo[0] >= 0.01 or mensaje:
                    ultimo[0] = fr
                    enviar({"id": ident, "avance": float(fr), "mensaje": mensaje})

            if "_informe" in fn.__code__.co_varnames:
                params["_informe"] = informe
            res = fn(**params)
            with CANDADO_CURSO:
                EN_CURSO["id"] = None
            enviar(respuesta_ok(ident, res))
        except BaseException as e:  # el error se muestra al usuario, el motor sigue vivo
            with CANDADO_CURSO:
                EN_CURSO["id"] = None
            detalle = traceback.format_exc(limit=6)
            nombre = type(e).__name__
            if nombre == "Cancelado" or isinstance(e, KeyboardInterrupt):
                enviar({"id": ident, "ok": False, "error": "Detenido por el usuario", "cancelado": True})
            else:
                print(detalle, file=sys.stderr, flush=True)
                enviar({"id": ident, "ok": False, "error": str(e) or nombre})


def principal():
    """Atiende en bucle las peticiones JSON de la entrada estándar hasta que esta se cierra."""
    global SALIDA
    SALIDA = sys.stdout
    # Lo que un modelo imprima no debe mezclarse con el protocolo
    sys.stdout = sys.stderr
    warnings.filterwarnings("ignore", category=FutureWarning)
    enviar({"evento": "iniciando"})
    motor = Motor()
    cola = queue.Queue()
    hilo = threading.Thread(target=_trabajador, args=(motor, cola), daemon=True)
    hilo.start()
    enviar({"evento": "listo", "version": _version()})
    for linea in sys.stdin:
        linea = linea.strip()
        if not linea:
            continue
        try:
            pet = json.loads(linea)
        except ValueError:
            continue
        metodo = pet.get("metodo")
        if metodo == "cancelar":
            _cancelar(motor, cola, (pet.get("params") or {}).get("peticion"))
            enviar({"id": pet.get("id"), "ok": True, "resultado": True})
            continue
        if metodo not in SOLO_LECTURA and motor.espacio.depurador.detenido:
            if metodo not in EN_PARADA:
                enviar({"id": pet.get("id"), "ok": False, "error": "La ejecución está detenida en un punto de interrupción: "
                        "continúa o detén la depuración y repite la acción."})
                continue
            if motor.espacio.depurador.encargar(pet):
                continue
        with CANDADO_CURSO:
            ocupado = EN_CURSO["id"] is not None
        if metodo in SOLO_LECTURA and ocupado:
            # Mientras el motor trabaja, mirar variables no espera en la cola
            try:
                fn = getattr(motor, metodo)
                enviar(respuesta_ok(pet.get("id"), fn(**dict(pet.get("params") or {}))))
            except Exception as e:
                enviar({"id": pet.get("id"), "ok": False, "error": f"No se pudo leer mientras el motor trabaja: {e}"})
        else:
            cola.put(pet)


def _version():
    from . import __version__
    return __version__


# ------------------------------------------------------------ barrido paramétrico (joblib)

def _fijar_parametro(d, destino, valor):
    """Fija «solver.<clave>» o «<id_bloque>.<parámetro>» en el diagrama (que ya es una copia)."""
    cabeza, _, resto = destino.partition(".")
    if not resto:
        raise ValueError(f"Destino «{destino}» mal escrito: usa «solver.clave» o «bloque.parámetro».")
    if cabeza == "solver":
        d.setdefault("solver", {})[resto] = valor
        return

    def buscar(sistema):
        for b in sistema.get("bloques", []):
            if b.get("id") == cabeza:
                b.setdefault("params", {})[resto] = valor
                return True
            if b.get("tipo") == "subsistema" and b.get("sistema") and buscar(b["sistema"]):
                return True
        return False

    if not buscar(d.get("sistema", d)):
        raise ValueError(f"No encontré el destino «{destino}» (no hay un bloque «{cabeza}»).")


def _espacio_picklable(ns, base=()):
    """Subconjunto del espacio de trabajo que se puede enviar a los procesos de trabajo."""
    import numpy as np
    import pandas as pd
    base = set(base or ())
    ok = (int, float, complex, bool, str, list, tuple, np.ndarray, pd.DataFrame, pd.Series)
    return {k: v for k, v in ns.items()
            if k not in base and not str(k).startswith("_") and isinstance(v, ok)}


def estadisticas_temporales(t, y):
    """Media y RMS en el tiempo (regla del trapecio sobre t), independientes de dónde cayó cada paso.

    Las muestrales (`media`, `rms`) pesan igual cada paso aceptado: con paso variable dependen de la
    distribución de los pasos. Con una sola muestra, o intervalo nulo, las temporales son ese valor.

    Returns:
        {"media_t": ..., "rms_t": ...}
    """
    import numpy as np
    t, y = np.asarray(t, dtype=float), np.asarray(y, dtype=float)
    duracion = float(t[-1] - t[0]) if t.size > 1 else 0.0
    if duracion <= 0.0:
        return {"media_t": float(y[-1]), "rms_t": float(abs(y[-1]))}
    return {"media_t": float(np.trapezoid(y, t) / duracion),
            "rms_t": float(np.sqrt(np.trapezoid(y * y, t) / duracion))}


def _barrido_corrida(diagrama, overrides, espacio, metricas):
    """Una simulación del barrido (en un proceso aparte). Devuelve solo escalares picklables."""
    import copy
    import numpy as np
    from .sim.diagrama import simular
    try:
        d = copy.deepcopy(diagrama)
        for destino, valor in overrides.items():
            _fijar_parametro(d, destino, valor)
        r = simular(d, dict(espacio))
        est = r["estadisticas"]
        senales = {}
        for s in r["senales"]:
            nombres = s.get("nombres", [])
            for j, tr in enumerate(s["trazas"]):
                tr = np.asarray(tr, dtype=float)
                if tr.ndim != 1 or tr.size == 0:
                    continue
                etq = nombres[j] if j < len(nombres) else f"{j + 1}"
                nombre = f"{s['etiqueta']}:{etq}"
                if metricas and not any(str(m).lower() in nombre.lower() for m in metricas):
                    continue
                senales[nombre] = dict(final=float(tr[-1]), media=float(tr.mean()), max=float(tr.max()),
                                       min=float(tr.min()), rms=float(np.sqrt(np.mean(tr * tr))),
                                       **estadisticas_temporales(s["t"], tr))
        return {
            "parametros": overrides,
            "estadisticas": {k: est.get(k) for k in ("pasos", "evaluaciones", "rechazos", "segundos", "lazos")},
            "avisos": r.get("avisos", []), "senales": senales, "error": None,
        }
    except Exception as e:  # un fallo en una combinación no debe tumbar el barrido
        return {"parametros": overrides, "estadisticas": {}, "senales": {}, "avisos": [], "error": str(e)}


if __name__ == "__main__":
    principal()
