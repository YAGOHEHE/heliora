"""Compatibilidad del intérprete MATLAB: corpus contrastado con Octave, frontera con Python y memoria.

Uso (desde `engine/`):
    python validar_matlab.py [--grupo G] [--detalle] [--rendimiento]

Bloques que evalúa:
    corpus    Variables finales frente a `matlab_esperado.json` (GNU Octave); salida de texto e
              identificador y línea de los errores frente a lo anotado en `matlab_casos.py`.
    frontera  Valores escritos en el espacio de trabajo desde Python y canonicidad de lo que escribe MATLAB.
    memoria   Ninguna función de la biblioteca devuelve memoria compartida con sus argumentos.
    graficas  JSON de las figuras que produce el intérprete a través de `Espacio` (protocolo del §9.2 del diseño).
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import pkgutil
import sys
import tempfile
import time
from collections import Counter

import numpy as np
import pandas as pd

from heliora.espacio import Espacio
from heliora.matlab.interprete import ErrorMatlab, Interprete
from heliora.matlab.volcado import diferencia, volcar
from heliora.validacion import casos_matlab, matlab_casos

ESPERADO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "heliora", "validacion", "matlab_esperado.json")


def fuentes():
    """Devuelve los pares (casos, ruta de las referencias de Octave): el núcleo y cada familia de `casos_matlab`."""
    pares = [(matlab_casos.CASOS, ESPERADO)]
    carpeta = os.path.dirname(casos_matlab.__file__)
    for modulo in pkgutil.iter_modules([carpeta]):
        familia = importlib.import_module(f"heliora.validacion.casos_matlab.{modulo.name}")
        pares.append((familia.CASOS, os.path.join(carpeta, f"{modulo.name}.json")))
    return pares


def _plano(texto):
    """Colapsa los espacios en blanco de un texto."""
    return " ".join(texto.split())


def evaluar_caso(caso, referencia):
    """Ejecuta un caso y devuelve la lista de discrepancias (vacía si pasa).

    Args:
        caso: `Caso` del corpus.
        referencia: resultado de Octave para el caso (`variables`, `error`), o None si no hay.

    Returns:
        Lista de textos, uno por discrepancia.
    """
    fallos, ns, salida, error = [], {}, "", None
    with tempfile.TemporaryDirectory() as carpeta:
        for nombre, texto in (caso.archivos or {}).items():
            with open(os.path.join(carpeta, nombre), "w", encoding="utf-8", newline="\n") as f:
                f.write(texto)
        try:
            salida = Interprete(ruta=[carpeta]).ejecutar(caso.codigo, ns)
        except ErrorMatlab as e:
            error = e
        except Exception as e:  # noqa: BLE001 - una excepción sin convertir cuenta como fallo del caso
            return [f"excepción sin convertir {type(e).__name__}: {e}"]
    if caso.error is not None:
        obtenido = (error.identificador, error.linea) if error else None
        if obtenido != tuple(caso.error):
            fallos.append(f"error {obtenido}, se esperaba {tuple(caso.error)}" + (f" [{error}]" if error else ""))
        return fallos
    if error is not None:
        return [f"error inesperado ({error.identificador}, línea {error.linea}): {error}"]
    if caso.salida is not None and _plano(salida) != _plano(caso.salida):
        fallos.append(f"salida {_plano(salida)!r}, se esperaba {_plano(caso.salida)!r}")
    if referencia is None or not caso.octave or referencia["error"]:
        return fallos
    esperadas = referencia["variables"]
    for nombre in sorted(set(ns) | set(esperadas)):
        if nombre not in ns:
            fallos.append(f"falta la variable {nombre}")
        elif nombre not in esperadas:
            fallos.append(f"sobra la variable {nombre}")
        else:
            try:
                d = diferencia(volcar(ns[nombre]), esperadas[nombre], ruta=nombre)
            except TypeError as e:
                d = f"{nombre}: {e}"
            if d:
                fallos.append(d)
    return fallos


def evaluar_corpus(grupo, detalle):
    """Ejecuta el corpus e imprime el resumen por grupo. Devuelve (pasan, total, sin referencia)."""
    referencias, todos = {}, []
    for lista, ruta in fuentes():
        todos += lista
        if os.path.exists(ruta):
            with open(ruta, encoding="utf-8") as f:
                referencias.update(json.load(f))
    repetidos = [n for n, k in Counter(c.nombre for c in todos).items() if k > 1]
    if repetidos:
        raise SystemExit(f"Nombres de caso repetidos: {repetidos}")
    casos = [c for c in todos if grupo in (None, c.grupo)]
    total, bien, sin_referencia = Counter(), Counter(), 0
    for caso in casos:
        referencia = referencias.get(caso.nombre)
        compara_variables = caso.error is None and caso.octave
        if compara_variables and (referencia is None or referencia["error"]):
            sin_referencia += 1
        fallos = evaluar_caso(caso, referencia)
        total[caso.grupo] += 1
        bien[caso.grupo] += not fallos
        if fallos and detalle:
            print(f"FALLA [{caso.grupo}] {caso.nombre}")
            for f in fallos:
                print(f"    {f}")
    print("\nCorpus          pasan/total")
    for g in total:
        print(f"  {g:14s} {bien[g]:3d}/{total[g]}")
    print(f"  {'TOTAL':14s} {sum(bien.values()):3d}/{sum(total.values())}"
          f"   ({sin_referencia} sin referencia de Octave: solo se comprueba que no fallan)")
    return sum(bien.values()), sum(total.values()), sin_referencia


def _frontera():
    """Devuelve las comprobaciones de frontera como pares (nombre, función que devuelve None o el fallo)."""

    def correr(codigo, ns, **opciones):
        Interprete(**opciones).ejecutar(codigo, ns)
        return ns

    def vector_1d():
        ns = correr("a = v(2); s = size(v); t = v'; w = v * 2; v(2) = 20;", {"v": np.array([1.0, 2.0, 3.0])})
        ok = ns["a"] == 2.0 and ns["s"].tolist() == [[1.0, 3.0]] and ns["t"].shape == (3, 1) and ns["v"].shape == (1, 3)
        return None if ok and ns["w"].tolist() == [[2.0, 4.0, 6.0]] else f"{ns}"

    def enteros_y_listas():
        ns = correr("a = n / 2; b = sum(l); c = e / 2; d = x + 1; f = m(2, 1);",
                    {"n": 5, "l": [1, 2, 3], "e": np.array([1, 2, 3]), "x": np.float64(3), "m": [[1, 2], [3, 4]]})
        ok = (ns["a"], ns["b"], ns["d"], ns["f"]) == (2.5, 6.0, 4.0, 3.0) and ns["c"].tolist() == [[0.5, 1.0, 1.5]]
        return None if ok and type(ns["d"]) is float else f"{ns}"

    def no_modifica_el_array_de_python():
        fuera = np.array([[1.0, 2.0], [3.0, 4.0]])
        ns = correr("M(1) = 99; N(2, 2) = 0;", {"M": fuera, "N": fuera})
        ok = fuera.tolist() == [[1.0, 2.0], [3.0, 4.0]] and ns["M"][0, 0] == 99.0 and ns["N"][1, 1] == 0.0
        return None if ok and ns["N"][0, 0] == 1.0 else f"fuera={fuera.tolist()} M={ns['M'].tolist()} N={ns['N'].tolist()}"

    def no_modifica_entre_ordenes():
        interprete, ns = Interprete(), {}
        interprete.ejecutar("A = [1 2 3]; A(1) = 5;", ns)
        guardado = ns["A"]
        copia = guardado.copy()
        interprete.ejecutar("A(2) = 77;", ns)
        return None if np.array_equal(guardado, copia) and ns["A"][0, 1] == 77.0 else "la segunda orden modificó en sitio"

    def solo_lectura():
        fuera = np.arange(4.0).reshape(2, 2)
        fuera.flags.writeable = False
        ns = correr("M(1) = 5; c = {M}; c{1}(2) = 6;", {"M": fuera})
        return None if ns["M"][0, 0] == 5.0 and fuera[0, 0] == 0.0 else "no se pudo escribir sobre una copia"

    def contenedores_de_python():
        celda = np.empty((1, 2), dtype=object)
        celda[0, 0], celda[0, 1] = np.array([[1.0, 2.0]]), "a"
        estructura = {"k": np.array([[1.0, 2.0]])}
        ns = correr("c{1}(1) = 9; s.k(1) = 9; t = s; t.k(2) = 8;", {"c": celda, "s": estructura})
        ok = celda[0, 0].tolist() == [[1.0, 2.0]] and estructura["k"].tolist() == [[1.0, 2.0]]
        return None if ok and ns["s"]["k"].tolist() == [[9.0, 2.0]] and ns["t"]["k"].tolist() == [[9.0, 8.0]] else f"{ns}"

    def objeto_opaco():
        objeto = object()
        ns = correr("p = o; c = {o};", {"o": objeto})
        if ns["p"] is not objeto or ns["c"][0, 0] is not objeto:
            return "el objeto no se conserva"
        try:
            correr("q = o + 1;", {"o": objeto})
        except ErrorMatlab as e:
            return None if e.identificador == "tipo" else f"identificador {e.identificador}"
        return "operar con un objeto opaco no da error"

    def funcion_de_python():
        ns = correr("y = doble(4); z = doble([1 2]); f = @doble; w = f(1);", {"doble": lambda x: x * 2})
        return None if (ns["y"], ns["w"]) == (8.0, 2.0) and ns["z"].tolist() == [[2.0, 4.0]] else f"{ns}"

    def tres_dimensiones():
        try:
            correr("y = t + 1;", {"t": np.zeros((2, 2, 2))})
        except ErrorMatlab as e:
            return None if e.identificador == "no_admitido" else f"identificador {e.identificador}"
        return "una matriz de 3 dimensiones no da error"

    def clear_respeta_lo_ajeno():
        ns = correr("clear", {"np": np, "x": 1.0, "y": 2.0}, es_usuario=lambda n: n != "np")
        if list(ns) != ["np"]:
            return f"clear dejó {list(ns)}"
        ns = correr("clear x", {"np": np, "x": 1.0, "y": 2.0}, es_usuario=lambda n: n != "np")
        return None if list(ns) == ["np", "y"] else f"clear x dejó {list(ns)}"

    def conserva_lo_previo_al_error():
        ns = {}
        try:
            Interprete().ejecutar("a = 1;\nb = [1 2 3];\nb(2) = 7;\nc = b(9);", ns)
        except ErrorMatlab as e:
            ok = ns.get("a") == 1.0 and ns["b"].tolist() == [[1.0, 7.0, 3.0]] and "c" not in ns and e.linea == 4
            return None if ok else f"{ns}, línea {e.linea}"
        return "no hubo error"

    def tipos_canonicos():
        ns = correr("a = 5; b = true; c = [1 2]; d = 'x'; e = {1}; f.g = 1; h = 1:0; k = 2 + 0i; m = [1 2] > 1;", {})
        tipos = {n: type(v) for n, v in ns.items()}
        ok = (tipos["a"], tipos["b"], tipos["d"], tipos["k"]) == (float, bool, str, float) and isinstance(ns["f"], dict)
        ok = ok and ns["c"].dtype == np.float64 and ns["e"].dtype == object and ns["h"].shape == (1, 0)
        return None if ok and ns["m"].dtype == np.bool_ and all(type(n) is str for n in ns) else f"{tipos}"

    def sin_nombres_internos():
        ns = correr("x = 1;\ny = f(x);\nz = @(t) t + x;\nfunction r = f(a)\n  r = a + 1;\nend", {})
        return None if sorted(ns) == ["x", "y", "z"] else f"espacio {sorted(ns)}"

    def argumentos_a_python():
        guardados = []
        ns = correr("a = [1 2]; a(3) = 3; guarda(a); a(1) = 9;", {"guarda": guardados.append})
        return None if guardados[0].tolist() == [[1.0, 2.0, 3.0]] and ns["a"][0, 0] == 9.0 else f"{guardados}"

    def valor_de_python_sin_equivalente():
        tabla = pd.DataFrame({"a": [1.0, 2.0]})
        ns = {"df": tabla}
        try:
            Interprete().ejecutar("x = 1;\ny = df + 1;", ns)
        except ErrorMatlab as e:
            ok = e.identificador == "tipo" and e.linea == 2 and "y" not in ns and ns["df"] is tabla
            return None if ok else f"({e.identificador}, {e.linea}) {e}; espacio {sorted(ns)}"
        return "operar con un DataFrame no da error"

    def ejecucion_anidada():
        interior = Interprete()
        ns_interior = {}

        def anidada():
            interior.ejecutar("q = [1 2];\nq(3) = 3;\ndisp(5)", ns_interior)

        ns = {"anidada": anidada}
        salida = Interprete().ejecutar("a = [1 2];\na(3) = 3;\ndisp(1)\nanidada();\nb = a;\nb(1) = 9;\ndisp(2)", ns)
        ok = ns["a"].tolist() == [[1.0, 2.0, 3.0]] and ns["b"].tolist() == [[9.0, 2.0, 3.0]]
        ok = ok and ns_interior["q"].tolist() == [[1.0, 2.0, 3.0]] and salida.split() == ["1", "2"]
        return None if ok else f"salida {salida!r}, a {ns['a']}, b {ns.get('b')}, q {ns_interior.get('q')}"

    def resultado_anidado_de_python():
        ns = correr("c = {{[1 2]}};\nc{1}{1}(3) = 3;\nh = primero(c);\nh(1) = 0;", {"primero": lambda c: c[0, 0][0, 0]})
        return None if ns["c"][0, 0][0, 0].tolist() == [[1.0, 2.0, 3.0]] else f"c{{1}}{{1}} = {ns['c'][0, 0][0, 0]}"

    def ejecucion_anidada_sobre_el_mismo_espacio():
        interior, ns = Interprete(), {}
        ns["sub"] = lambda: interior.ejecutar("b = a;", ns)
        correr("a = [1 2];\na(3) = 3;\nsub();\na(1) = 0;", ns)
        return None if ns["b"].tolist() == [[1.0, 2.0, 3.0]] and ns["a"][0, 0] == 0.0 else f"a {ns['a']}, b {ns['b']}"

    def python_que_toca_el_espacio():
        ns = {}
        ns["copia"] = lambda: ns.__setitem__("b", ns["a"])
        correr("a = [1 2];\na(3) = 3;\ncopia();\na(1) = 0;", ns)
        return None if ns["b"].tolist() == [[1.0, 2.0, 3.0]] else f"b {ns['b']}"

    def archivo_del_error():
        with tempfile.TemporaryDirectory() as carpeta:
            with open(os.path.join(carpeta, "falla_hx.m"), "w", encoding="utf-8") as f:
                f.write("function y = falla_hx(x)\nv = [1 2];\ny = v(5);\nend\n")
            try:
                Interprete([carpeta]).ejecutar("a = 1;\nb = falla_hx(a);", {})
            except ErrorMatlab as e:
                ok = e.linea == 3 and e.archivo and os.path.basename(e.archivo) == "falla_hx.m"
                return None if ok else f"línea {e.linea}, archivo {e.archivo}"
        return "no hubo error"

    return [(f.__name__, f) for f in (
        vector_1d, enteros_y_listas, no_modifica_el_array_de_python, no_modifica_entre_ordenes, solo_lectura,
        contenedores_de_python, objeto_opaco, funcion_de_python, tres_dimensiones, clear_respeta_lo_ajeno,
        conserva_lo_previo_al_error, tipos_canonicos, sin_nombres_internos, argumentos_a_python,
        valor_de_python_sin_equivalente, ejecucion_anidada, archivo_del_error, resultado_anidado_de_python,
        ejecucion_anidada_sobre_el_mismo_espacio, python_que_toca_el_espacio)]


def _correr(titulo, pruebas, detalle):
    """Ejecuta pares (nombre, comprobación) e imprime el resumen del bloque. Devuelve (pasan, total)."""
    bien = 0
    for nombre, prueba in pruebas:
        try:
            fallo = prueba()
        except Exception as e:  # noqa: BLE001 - una excepción cuenta como fallo de la comprobación
            fallo = f"{type(e).__name__}: {e}"
        bien += fallo is None
        if fallo and detalle:
            print(f"FALLA [{titulo.lower()}] {nombre}\n    {fallo}")
    print(f"\n{titulo:15s} {bien:3d}/{len(pruebas)}")
    return bien, len(pruebas)


def evaluar_frontera(detalle):
    """Ejecuta las comprobaciones de frontera. Devuelve (pasan, total)."""
    return _correr("Frontera", _frontera(), detalle)


def _graficas():
    """Devuelve las comprobaciones del JSON de figuras como pares (nombre, función que devuelve None o el fallo)."""

    def orden(*codigos):
        """Ejecuta cada orden sobre un `Espacio` nuevo y devuelve las respuestas; una orden con error aborta."""
        espacio, respuestas = Espacio(), []
        for codigo in codigos:
            r = espacio.evaluar(codigo, "matlab")
            if r["error"]:
                raise AssertionError(f"{codigo!r}: {r['error']}")
            respuestas.append(r)
        return respuestas

    def comprobar(condicion, datos):
        return None if condicion else json.dumps(datos, default=str)[:400]

    def sin_hold_sustituye():
        (r,) = orden("plot([1 2 3]); plot([4 5 6]);")
        series = r["figuras"][0]["series"]
        return comprobar(len(series) == 1 and series[0]["y"] == [4.0, 5.0, 6.0], r["figuras"])

    def hold_on_acumula_y_avanza_el_color():
        (r,) = orden("plot([1 2]); hold on; plot([2 3]); plot([3 4]);")
        colores = [s["color"] for s in r["figuras"][0]["series"]]
        return comprobar(colores == ["#0072BD", "#D95319", "#EDB120"], colores)

    def hold_off_vuelve_a_sustituir():
        (r,) = orden("plot([1 2]); hold on; plot([2 3]); hold off; plot([5 6]);")
        return comprobar(len(r["figuras"][0]["series"]) == 1, r["figuras"])

    def figure_n_y_solo_se_envia_la_tocada():
        a, b, c = orden("figure(2); plot([1 2]);", "figure(1); plot([3 4]);", "plot([5 6]);")
        ids = ([f["id"] for f in a["figuras"]], [f["id"] for f in b["figuras"]], [f["id"] for f in c["figuras"]])
        return comprobar(ids == ([2], [1], [1]), ids)

    def figure_devuelve_el_numero():
        (r,) = orden("a = figure; b = figure; c = gcf; disp([a b c ishold]);")
        return comprobar(r["salida"].split() == ["1", "2", "2", "0"], r["salida"])

    def subplot_produce_rejilla():
        (r,) = orden("subplot(2,1,1); plot([1 2]); subplot(2,1,2); plot([3 4]);")
        f = r["figuras"][0]
        posiciones = [(e["fila"], e["columna"], e["alto"], e["ancho"]) for e in f.get("ejes", [])]
        ok = f["clase"] == "rejilla" and (f["filas"], f["columnas"]) == (2, 1) and posiciones == [(0, 0, 1, 1), (1, 0, 1, 1)]
        return comprobar(ok and "id" in f and all(e["figura"]["clase"] == "2d" for e in f["ejes"]), f)

    def subplot_con_posiciones_contiguas():
        (r,) = orden("subplot(2,2,1:2); plot([1 2]); subplot(2,2,3); plot([3 4]);")
        e = r["figuras"][0]["ejes"]
        return comprobar((e[0]["fila"], e[0]["columna"], e[0]["alto"], e[0]["ancho"]) == (0, 0, 1, 2), e)

    def linespec_y_propiedades():
        (r,) = orden("plot([1 2 3], 'r--o', 'LineWidth', 2, 'DisplayName', 'a'); hold on; plot([3 2 1], 'Color', [0 0.5 0]);")
        a, b = r["figuras"][0]["series"]
        ok = (a["color"], a["estilo"], a["marcador"], a["ancho"], a["nombre"]) == ("#FF0000", "--", "o", 2.0, "a")
        return comprobar(ok and b["color"] == "#008000", (a, b))

    def varios_trios_y_columnas():
        (r,) = orden("plot([1 2], [3 4], 'g', [1 2], [5 6]); hold on; plot([1 2 3], [1 2; 3 4; 5 6]);")
        series = r["figuras"][0]["series"]
        return comprobar(len(series) == 4 and series[0]["color"] == "#00FF00" and series[3]["y"] == [2.0, 4.0, 6.0], series)

    def legend_pone_nombres():
        (r,) = orden("plot([1 2]); hold on; plot([2 3]); legend('uno', 'dos');")
        f = r["figuras"][0]
        return comprobar(f["leyenda"] is True and [s["nombre"] for s in f["series"]] == ["uno", "dos"], f)

    def legend_con_celda_y_off():
        a, b = orden("plot([1 2]); hold on; plot([2 3]); legend({'p', 'q'});", "legend off;")
        return comprobar(b["figuras"][0]["leyenda"] is False and [s["nombre"] for s in a["figuras"][0]["series"]] == ["p", "q"], b)

    def grid_on():
        a, b = orden("plot([1 2]); grid on;", "grid;")
        return comprobar(a["figuras"][0]["rejilla"] is True and b["figuras"][0]["rejilla"] is False, (a, b))

    def titulos_y_etiquetas():
        (r,) = orden("plot([1 2]); title('T'); xlabel('x'); ylabel('y');")
        f = r["figuras"][0]
        return comprobar((f["titulo"], f["xlabel"], f["ylabel"]) == ("T", "x", "y"), f)

    def xlim_ylim_fijan_limites():
        (r,) = orden("plot([1 2]); xlim([0 5]); ylim([-1 1]);")
        return comprobar(r["figuras"][0]["limites"] == [0.0, 5.0, -1.0, 1.0], r["figuras"][0])

    def lectura_de_limites():
        (r,) = orden("plot([1 2 3]); xlim([0 9]); disp(xlim);")
        return comprobar(r["salida"].split() == ["0", "9"], r["salida"])

    def axis_fija_limites():
        (r,) = orden("plot([1 2]); axis([0 3 -2 2]);")
        return comprobar(r["figuras"][0]["limites"] == [0.0, 3.0, -2.0, 2.0], r["figuras"][0])

    def close_n_envia_cerrar():
        _, b = orden("figure(1); plot([1 2]); figure(2); plot([1 2]);", "close(2);")
        return comprobar(b["cerrar"] == [2] and b["figuras"] == [], b)

    def close_all():
        _, b, c = orden("figure(1); plot([1 2]); figure(2); plot([1 2]);", "close all;", "plot([1 2]);")
        return comprobar(sorted(b["cerrar"]) == [1, 2] and [f["id"] for f in c["figuras"]] == [1], (b["cerrar"], c["figuras"]))

    def clf_vacia_los_ejes():
        (r,) = orden("plot([1 2]); title('T'); clf; plot([3 4]);")
        f = r["figuras"][0]
        return comprobar(len(f["series"]) == 1 and f["titulo"] == "", f)

    def ejes_logaritmicos():
        a, b, c = orden("semilogy([1 10 100]);", "semilogx([1 10 100]);", "loglog([1 10 100]);")
        flags = [(r["figuras"][0]["log_x"], r["figuras"][0]["log_y"]) for r in (a, b, c)]
        return comprobar(flags == [(False, True), (True, False), (True, True)], flags)

    def stem_con_nan_y_marcadores():
        (r,) = orden("stem([1 2 3]);")
        lineas, marcas = r["figuras"][0]["series"]
        ok = np.isnan(np.array(lineas["x"], dtype=float)).sum() == 3 and marcas["marcador"] == "o" and marcas["estilo"] == ""
        return comprobar(ok, r["figuras"][0]["series"])

    def stairs_con_escalones():
        (r,) = orden("stairs([1 2 3]);")
        s = r["figuras"][0]["series"][0]
        return comprobar(s["x"] == [1.0, 2.0, 2.0, 3.0, 3.0] and s["y"] == [1.0, 1.0, 2.0, 2.0, 3.0], s)

    def scatter_bar_histogram():
        a, b, c = orden("scatter([1 2 3], [4 5 6]);", "bar([3 5 2]);", "histogram([1 1 2 3 3 3], 3);")
        tipos = [r["figuras"][0]["series"][0]["tipo"] for r in (a, b, c)]
        return comprobar(tipos == ["puntos", "barras", "barras"], tipos)

    def surf_es_3d_con_id():
        (r,) = orden("surf(magic(4));")
        f = r["figuras"][0]
        return comprobar(f["clase"] == "3d" and f["id"] == 1 and f["tipo"] == "superficie", f.keys())

    def plot3_es_3d():
        (r,) = orden("plot3([1 2 3], [1 2 3], [1 4 9]);")
        return comprobar(r["figuras"][0]["clase"] == "3d" and r["figuras"][0]["tipo"] == "linea3d", r["figuras"][0].keys())

    def la_consola_de_python_sigue_sin_id():
        espacio = Espacio()
        r = espacio.evaluar("plot([1, 2, 3])", "python")
        return comprobar(len(r["figuras"]) == 1 and "id" not in r["figuras"][0] and "cerrar" not in r, r["figuras"])

    def sin_estado_no_rompe():
        ns = {}
        Interprete().ejecutar("figure; plot([1 2 3]); hold on; legend('a'); close all;", ns)

    def errores_de_argumentos_son_error_matlab():
        for codigo in ("plot();", "plot([1 2], [1 2 3]);", "subplot(2,2,9);", "hold foo;", "legend(1);", "figure(-1);"):
            try:
                Interprete().ejecutar(codigo, {})
            except ErrorMatlab:
                continue
            return f"{codigo} no falló"
        return None

    return [(f.__name__, f) for f in (
        sin_hold_sustituye, hold_on_acumula_y_avanza_el_color, hold_off_vuelve_a_sustituir,
        figure_n_y_solo_se_envia_la_tocada, figure_devuelve_el_numero, subplot_produce_rejilla, subplot_con_posiciones_contiguas,
        linespec_y_propiedades, varios_trios_y_columnas, legend_pone_nombres, legend_con_celda_y_off, grid_on,
        titulos_y_etiquetas, xlim_ylim_fijan_limites, lectura_de_limites, axis_fija_limites, close_n_envia_cerrar,
        close_all, clf_vacia_los_ejes, ejes_logaritmicos, stem_con_nan_y_marcadores, stairs_con_escalones,
        scatter_bar_histogram, surf_es_3d_con_id, plot3_es_3d, la_consola_de_python_sigue_sin_id,
        sin_estado_no_rompe, errores_de_argumentos_son_error_matlab)]


def evaluar_graficas(detalle):
    """Ejecuta las comprobaciones del JSON de figuras. Devuelve (pasan, total)."""
    return _correr("Graficas", _graficas(), detalle)


# Valor de partida y formas de llamar a cada función de la biblioteca en la comprobación de memoria.
_ARGUMENTOS = {
    "matriz": "[1 2; 3 4]", "fila": "[3 1 2]", "celda": "{1, [1 2], 'a'}", "estructura": "struct('a', [1 2], 'b', 3)",
    "texto": "' ab,c '", "celda de textos": "{'ab', ' c d'}",
}
_LLAMADAS = (
    "{f}(A)", "{f}(A, 1)", "{f}(A, 2)", "{f}(A, A)", "{f}(A, 1, 2)", "{f}(A, 2, 2)", "{f}(1, A)", "{f}(A, 'a')",
    "{f}(A, ',')", "{f}(A, 'b', 'z')", "{f}('%s', A)", "{f}(@(x) x, A)", "{f}(@(x) x, A, 'UniformOutput', false)",
)


def _comparte(a, b):
    """Indica si dos valores del espacio de trabajo son el mismo objeto mutable o comparten memoria."""
    if isinstance(a, (float, bool, complex, str)) or isinstance(b, (float, bool, complex, str)):
        return False
    if a is b:
        return True
    return isinstance(a, np.ndarray) and isinstance(b, np.ndarray) and np.shares_memory(a, b)


def evaluar_memoria(detalle):
    """Comprueba que ninguna función de la biblioteca devuelve memoria compartida con sus argumentos.

    Cada llamada se ejecuta dentro de una sola ejecución, tras una asignación indexada que hace propio el
    argumento, que es la situación en la que el intérprete modifica en sitio. Se comprueba que el
    resultado no comparte memoria con el argumento y que modificar uno no altera el otro.

    Returns:
        Par (funciones sin memoria compartida, funciones probadas).
    """
    # Las sondas llaman también a funciones con efectos en disco (`save`): se ejecutan en una carpeta temporal.
    previa = os.getcwd()
    with tempfile.TemporaryDirectory() as carpeta:
        os.chdir(carpeta)
        try:
            return _sondear_memoria(detalle)
        finally:
            os.chdir(previa)


def _sondear_memoria(detalle):
    """Cuerpo de `evaluar_memoria`, ejecutado en la carpeta actual."""
    from heliora.matlab.biblioteca import REGISTRO

    probadas, culpables = set(), {}

    def probar(funcion, codigo, motivo):
        """Ejecuta `codigo` (que deja `A` y `B`, y `A0`/`B0` como volcados previos) y anota el resultado."""
        ns = {}
        try:
            Interprete().ejecutar(codigo, ns)
        except ErrorMatlab as e:
            if e.identificador == "interno":
                culpables.setdefault(funcion, f"{motivo}: error interno ({e})")
            return
        except (TypeError, KeyError):
            return
        probadas.add(funcion)
        if "A" in ns and _comparte(ns["A"], ns["B"]):
            culpables.setdefault(funcion, f"{motivo}: el resultado comparte memoria con el argumento")

    for funcion in sorted(REGISTRO):
        for clase, literal in _ARGUMENTOS.items():
            # En una celda también se hace propio y se modifica un elemento, que el nivel superior no ve.
            preparar = "A(1) = A(1); A{2}(1) = 1;" if clase == "celda" else "A(1) = A(1);"
            mutar = "A(1) = A(end); A{2}(1) = 9;" if clase == "celda" else "A(1) = A(end);"
            for llamada in _LLAMADAS:
                expresion = llamada.format(f=funcion)
                # Una lectura y una escritura que no cambian nada dejan A como propia.
                probar(funcion, f"A = {literal}; A(1) = A(1); B = {expresion};", expresion)
                ns = {}
                try:
                    Interprete().ejecutar(f"A = {literal}; B = {expresion};", ns)
                    esperado = json.dumps(volcar(ns["B"]), sort_keys=True)
                    Interprete().ejecutar(f"A = {literal}; B = {expresion};", ns)
                    repetido = json.dumps(volcar(ns["B"]), sort_keys=True)
                    Interprete().ejecutar(f"A = {literal}; {preparar} B = {expresion}; {mutar}", ns)
                    obtenido = json.dumps(volcar(ns["B"]), sort_keys=True)
                except (ErrorMatlab, TypeError, KeyError):
                    continue
                probadas.add(funcion)
                # Una función no determinista (rand) no admite comparar el resultado.
                if esperado == repetido and esperado != obtenido:
                    culpables.setdefault(funcion, f"{expresion}: modificar el argumento altera el resultado")
        probar(funcion, f"B = {funcion}(); B(1) = B(1); A = {funcion}();", f"{funcion}()")
    if detalle:
        for funcion, motivo in culpables.items():
            print(f"FALLA [memoria] {funcion}: {motivo}")
        print("Sin probar: " + ", ".join(sorted(set(REGISTRO) - probadas)))
    print(f"\nMemoria         {len(probadas) - len(culpables):3d}/{len(probadas)} funciones "
          f"(de {len(REGISTRO)} en la biblioteca)")
    return len(probadas) - len(culpables), len(probadas)


RENDIMIENTO = [
    ("acumulador escalar", "s = 0;\nfor k = 1:N\n  s = s + k * 2;\nend", 200_000),
    ("asignacion con reserva previa", "v = zeros(1, N);\nfor k = 1:N\n  v(k) = k;\nend", 100_000),
    ("crecimiento con end+1", "v = [];\nfor k = 1:N\n  v(end+1) = k;\nend", 100_000),
    ("campo de estructura", "s.t = 0;\nfor k = 1:N\n  s.t = s.t + k;\nend", 100_000),
    ("llamada a funcion de usuario", "s = 0;\nfor k = 1:N\n  s = s + f(k);\nend\nfunction y = f(x)\n  y = x + 1;\nend", 50_000),
    ("vectorizado", "x = linspace(0, 1, N);\ny = sum(sin(x) .^ 2 + cos(x) .^ 2);", 1_000_000),
]


def medir_rendimiento():
    """Imprime el coste por iteración de los bucles típicos (una ejecución tras un calentamiento)."""
    print("\nRendimiento (una ejecución tras un calentamiento; orientativo)")
    for nombre, codigo, n in RENDIMIENTO:
        Interprete().ejecutar(codigo, {"N": 100.0})
        t = time.perf_counter()
        Interprete().ejecutar(codigo, {"N": float(n)})
        dt = time.perf_counter() - t
        print(f"  {nombre:30s} n={n:>9,d}  {dt:7.3f} s  {dt / n * 1e6:8.3f} µs/elemento")


def main():
    """Ejecuta los bloques pedidos y termina con código 0 solo si todos pasan por completo."""
    analizador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analizador.add_argument("--grupo", help="limita el corpus a un grupo")
    analizador.add_argument("--detalle", action="store_true", help="imprime cada discrepancia")
    analizador.add_argument("--rendimiento", action="store_true", help="mide el coste de los bucles")
    args = analizador.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    bien, total, _ = evaluar_corpus(args.grupo, args.detalle)
    completo = bien == total
    if args.grupo is None:
        for evaluar in (evaluar_frontera, evaluar_memoria, evaluar_graficas):
            bien, total = evaluar(args.detalle)
            completo = completo and bien == total
    if args.rendimiento:
        medir_rendimiento()
    sys.exit(0 if completo else 1)


if __name__ == "__main__":
    main()
