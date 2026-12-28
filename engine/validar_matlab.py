"""Compatibilidad del intérprete MATLAB: corpus contrastado con Octave, frontera con Python y memoria.

Uso (desde `engine/`):
    python validar_matlab.py [--grupo G] [--detalle] [--rendimiento]

Bloques que evalúa:
    corpus    Variables finales frente a `matlab_esperado.json` (GNU Octave); salida de texto e
              identificador y línea de los errores frente a lo anotado en `matlab_casos.py`.
    frontera  Valores escritos en el espacio de trabajo desde Python y canonicidad de lo que escribe MATLAB.
    memoria   Ninguna función de la biblioteca devuelve memoria compartida con sus argumentos.
    graficas  JSON de las figuras que produce el intérprete a través de `Espacio` (protocolo del §9.2 del diseño).
    simulacion  `sim` frente al motor de simulación: señales, variables, parámetros y errores.
    perfil      Tiempos y pasadas por línea y función de `profile`, y `timeit`, `tic` y `toc`.
    depuracion  Puntos de interrupción, avances y consola durante la parada; el corpus da lo mismo con marcas.
"""
from __future__ import annotations

import argparse
import ctypes
import importlib
import json
import os
import pathlib
import pkgutil
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from unittest import mock

import numpy as np
import pandas as pd
from heliora import servidor
from heliora.espacio import Espacio
from heliora.matlab import depurador as depurador_m
from heliora.matlab import perfilador, traductor
from heliora.matlab.biblioteca import sistema
from heliora.matlab.depurador import Depurador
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


def evaluar_caso(caso, referencia, depurador=None):
    """Ejecuta un caso y devuelve la lista de discrepancias (vacía si pasa).

    Args:
        caso: `Caso` del corpus.
        referencia: resultado de Octave para el caso (`variables`, `error`), o None si no hay.
        depurador: si se indica, el código se ejecuta con sus marcas.

    Returns:
        Lista de textos, uno por discrepancia.
    """
    fallos, ns, salida, error = [], {}, "", None
    with tempfile.TemporaryDirectory() as carpeta:
        for nombre, texto in (caso.archivos or {}).items():
            with open(os.path.join(carpeta, nombre), "w", encoding="utf-8", newline="\n") as f:
                f.write(texto)
        interprete = Interprete(ruta=[carpeta])
        interprete.depurador = depurador
        try:
            salida = interprete.ejecutar(caso.codigo, ns)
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
        # Sin Octave, la comprobación es la del propio caso: su variable `ok`.
        ok = np.asarray(ns.get("ok", False))
        if caso.salida is None and not (ok.size and ok.all()):
            fallos.append(f"ok: {ns.get('ok', 'no definida')}, se esperaba verdadero")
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


def leer_corpus():
    """Devuelve todos los casos y el diccionario de sus referencias de Octave por nombre."""
    referencias, todos = {}, []
    for lista, ruta in fuentes():
        todos += lista
        if os.path.exists(ruta):
            with open(ruta, encoding="utf-8") as f:
                referencias.update(json.load(f))
    return todos, referencias


def evaluar_corpus(grupo, detalle):
    """Ejecuta el corpus e imprime el resumen por grupo. Devuelve (pasan, total, sin referencia)."""
    todos, referencias = leer_corpus()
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

    def senal_sin_salidas_dibuja():
        f, w, p, s = orden("freqz([1 1], [1 0.5]);", "clf; pwelch(sin(1:200), 50, 25, 64, 100);", "findpeaks([0 2 1 3 0]);",
                           "spectrogram(sin(1:200), 32, 16, 32, 100, 'yaxis');")
        ejes = f["figuras"][0].get("ejes", [])
        espectro, picos, mapa = (r["figuras"][0] for r in (w, p, s))
        return comprobar(len(ejes) == 2 and len(espectro["series"][0]["x"]) == 33 and [x["x"] for x in picos["series"]][1] == [2.0, 4.0]
                         and mapa["tipo"] == "superficie", [f["figuras"][0].keys(), espectro["series"][0].keys(), picos["series"]])

    def control_sin_salidas_dibuja():
        g = "g = tf(4, [1 0.4 4]); h = tf(1, [1 1]);"
        e, m, b, n, r, c = orden(g + "step(g, h, 'r--', 0:0.1:20);", "clf; step(ss([-1 0; 0 -2], eye(2), eye(2), 0));", "clf; bode(g, h);",
                                 "clf; nyquist(tf(1, [1 1 0]));", "clf; rlocus(tf(1, [1 3 2 0]));", "clf; step(c2d(h, 0.5), 2);")
        escalon, canales, frecuencia, critico, ramas, discreto = (x["figuras"][0] for x in (e, m, b, n, r, c))
        return comprobar(len(escalon["series"]) == 2 and escalon["titulo"] == "Step Response" and len(canales["ejes"]) == 4
                         and [len(x["figura"]["series"]) for x in frecuencia["ejes"]] == [2, 2] and critico["series"][-1]["x"] == [-1.0]
                         and len(ramas["series"]) == 4 and len(discreto["series"][0]["x"]) == 9,
                         [escalon.keys(), critico.keys(), len(ramas["series"]), discreto["series"][0]["x"]])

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
        scatter_bar_histogram, surf_es_3d_con_id, plot3_es_3d, senal_sin_salidas_dibuja, control_sin_salidas_dibuja, la_consola_de_python_sigue_sin_id,
        sin_estado_no_rompe, errores_de_argumentos_son_error_matlab)]


def evaluar_graficas(detalle):
    """Ejecuta las comprobaciones del JSON de figuras. Devuelve (pasan, total)."""
    return _correr("Graficas", _graficas(), detalle)


def _escritorio():
    """Devuelve las comprobaciones de las órdenes del escritorio como pares (nombre, función que devuelve None o el fallo)."""

    def preparar(codigo="", lenguaje="matlab"):
        """Espacio nuevo tras ejecutar `codigo`; un error de la orden aborta."""
        espacio = Espacio()
        r = espacio.evaluar(codigo, lenguaje)
        if r["error"]:
            raise AssertionError(f"{codigo!r}: {r['error']}")
        return espacio

    def comprobar(condicion, datos):
        return None if condicion else json.dumps(datos, default=str)[:400]

    def lanza(llamada):
        try:
            llamada()
        except ValueError as e:
            return str(e)
        return None

    def completar_campos_de_estructura():
        e = preparar("s.alfa = 1; s.beta.gamma = 2; _x = 1;")
        a, b, c = e.completar("s.", "matlab"), e.completar("s.al", "matlab"), e.completar("s.beta.", "matlab")
        return comprobar(a == {"inicio": 2, "candidatos": ["alfa", "beta"]} and b["candidatos"] == ["alfa"] and b["inicio"] == 2
                         and c["candidatos"] == ["gamma"], [a, b, c])

    def completar_biblioteca_palabras_y_variables():
        e = preparar("zeta_var = 1;")
        r = e.completar("ze", "matlab")["candidatos"]
        q = e.completar("x = pl", "matlab")
        w = e.completar("whi", "matlab")["candidatos"]
        return comprobar(r == ["zero", "zeros", "zeta_var"] and q["inicio"] == 4 and "plot" in q["candidatos"] and w == ["while"], [r, q, w])

    def completar_nunca_ofrece_nombres_internos():
        e = preparar("_oculta = 1; visible = 2;")
        todos = [c for t in ("", "_", "v") for c in e.completar(t, "matlab")["candidatos"]]
        return comprobar(not any(c.startswith("_") for c in todos) and "visible" in todos, todos[:20])

    def completar_archivos_m_de_la_carpeta():
        with tempfile.TemporaryDirectory() as d:
            for n in ("mi_funcion_xyz.m", "otro.txt"):
                open(os.path.join(d, n), "w").close()
            e = preparar(f"cd('{d}')")
            r = e.completar("mi_fun", "matlab")["candidatos"]
        return comprobar(r == ["mi_funcion_xyz"], r)

    def completar_python_usa_modulos_y_diccionarios():
        e = preparar("import numpy as np\nd = {'clave': 1, 'otra': 2}\nx = 3", "python")
        a, b, c = e.completar("np.lin", "python"), e.completar("d.", "python"), e.completar("x = 1 + np.linalg.no", "python")
        return comprobar("linalg" in a["candidatos"] and a["inicio"] == 3 and b["candidatos"] == ["clave", "otra"]
                         and c["candidatos"] == ["norm"] and c["inicio"] == 18, [a, b, c])

    def completar_no_ejecuta_codigo():
        e = preparar(
            "class Trampa:\n    def __getattr__(self, n):\n        BANDERA.append(n)\n        return self\n"
            "    @property\n    def prop(self):\n        BANDERA.append('prop')\n        return 1\n"
            "    def __dir__(self):\n        BANDERA.append('dir')\n        return ['a']\n"
            "BANDERA = []\nobj = Trampa()\nobj.otra = Trampa()\n", "python")
        e.ns["BANDERA"].clear()
        r = [e.completar(t, "python") for t in ("obj.", "obj.otra.", "obj.p", "obj.otra.p")]
        s = e.completar("obj.", "matlab")
        return comprobar(e.ns["BANDERA"] == [] and all(x["candidatos"] == [] for x in r) and s["candidatos"] == [],
                         [e.ns["BANDERA"], r, s])

    def completar_resiste_a_cambios_del_espacio():
        e = preparar("a = 1;")
        e.ns.update({f"v{i}": i for i in range(200)})
        return comprobar(len(e.completar("v1", "matlab")["candidatos"]) > 10, None)

    def ver_matriz_editable_con_texto_exacto():
        e = preparar("m = [0.1 NaN; -Inf 1e-20]; z = [1+2i 3-0.5i]; l = [true false]; k = 5;")
        m, z, lg, k = (e.ver(n) for n in "mzlk")
        return comprobar(m["filas"] == [["0.1", "NaN"], ["-Inf", "1e-20"]] and m["editable"] and m["clase"] == "double"
                         and z["filas"] == [["1.0+2.0i", "3.0-0.5i"]] and lg["filas"] == [["true", "false"]]
                         and lg["clase"] == "logical" and k["filas"] == [["5.0"]] and k["editable"], [m, z, lg, k])

    def ver_ida_y_vuelta_exacta():
        e = preparar("m = [0.1 1/3 pi 1e300 2+3i];")
        antes = e.ns["m"].copy()
        for j, t in enumerate(e.ver("m")["filas"][0]):
            e.asignar_elemento("m", 1, j + 1, t)
        return comprobar(np.array_equal(e.ns["m"], antes), [e.ns["m"], antes])

    def ver_celda_como_rejilla_de_resumenes():
        e = preparar("c = {1, 'texto'; [1 2 3; 4 5 6; 7 8 9], @(x) x+1; struct('a', 1), {1; 2}};")
        r = e.ver("c")
        esperado = [["1", "'texto'"], ["[3×3 double]", "@(x) x+1"], ["1×1 struct", "{2×1 cell}"]]
        rutas = [[f"c{{{i},{j}}}" for j in (1, 2)] for i in (1, 2, 3)]
        return comprobar(r["filas"] == esperado and r["rutas"] == rutas and r["clase"] == "cell" and not r["editable"]
                         and r["total"] == 3, r)

    def ver_estructura_como_campo_valor():
        e = preparar("s.a = 1; s.nombre = 'hola'; s.m = [1 2 3]; s.sub.x = 1;")
        r = e.ver("s")
        return comprobar(r["columnas"] == ["campo", "valor"] and [f[0] for f in r["filas"]] == ["a", "nombre", "m", "sub"]
                         and r["filas"][1][1] == "'hola'" and r["filas"][2][1] == "[1×3 double]"
                         and [x[1] for x in r["rutas"]] == ["s.a", "s.nombre", "s.m", "s.sub"] and r["clase"] == "struct", r)

    def ver_matriz_de_estructuras():
        e = preparar("t(1).x = 1; t(2).x = 2;")
        r = e.ver("t")
        return comprobar(r["filas"] == [["1×1 struct", "1×1 struct"]] and r["rutas"] == [["t(1)", "t(2)"]], r)

    def ver_ruta_con_celda_y_estructura():
        e = preparar("c = {1, struct('b', [1 2; 3 4])}; c{2}.b(1) = 9;")
        r, s = e.ver("c{2}.b"), e.ver("c{2}")
        return comprobar(r["filas"] == [["9.0", "2.0"], ["3.0", "4.0"]] and s["rutas"] == [["", "c{2}.b"]]
                         and e.ver("c{1,1}")["filas"] == [["1.0"]], [r, s])

    def ver_ruta_invalida_da_error():
        e = preparar("c = {1, 2}; s.a = 1;")
        fallos = [lanza(lambda r=r: e.ver(r)) for r in ("c{3}", "c{0}", "s.zz", "s(2)", "c{end}", "c{1+1}", "noexiste.a", "s..a", "s.a b")]
        return comprobar(all(fallos), fallos)

    def estructura_1x1_admite_el_indice_1():
        e = preparar("s.a = [1 2]; s.b = 'x';")
        vista, campos, base = e.ver("s(1)"), e.completar("s(1).", "matlab")["candidatos"], e.ver("s")
        r = e.asignar_elemento("s(1).a", 1, 3, "5")
        return comprobar(vista["filas"] == base["filas"] and campos == ["a", "b"] and r["tabla"]["filas"] == [["1.0", "2.0", "5.0"]]
                         and type(e.ns["s"]).__name__ == "Estructura" and set(e.ns["s"]) == {"a", "b"},
                         [vista, campos, r["tabla"], sorted(e.ns["s"])])

    def ver_array_object_de_python_muestra_valores():
        e = preparar("import numpy as np, pandas as pd\n"
                     "o = np.array([[1, 'a'], [None, pd.Timestamp('2024-01-02')], [np.int64(3), np.True_],\n"
                     "              [np.longdouble(2), np.datetime64('2024-01-02T00:00:00.000000000')]], dtype=object)", "python")
        filas = e.ver("o")["filas"]
        return comprobar(filas == [["1", "'a'"], ["", "2024-01-02 00:00:00"], ["3", "true"], ["2.0", "2024-01-02T00:00:00.000000000"]],
                         filas)

    def completar_no_llama_a_contains_de_un_dict_del_usuario():
        e = preparar("class D(dict):\n    def __contains__(self, k):\n        raise RuntimeError('ejecutado')\n"
                     "d = D(x={'y': 1})", "python")
        try:
            candidatos = e.completar("d.x.", "matlab")["candidatos"]
        except RuntimeError as exc:
            return str(exc)
        return comprobar(candidatos == ["y"], candidatos)

    def ver_no_cambia_dataframe_serie_y_otros():
        e = preparar("import pandas as pd\nimport numpy as np\ndf = pd.DataFrame({'a': [1, 2], 'b': ['x', 'y']})\n"
                     "se = pd.Series([1.5, 2.5], name='v')\nv1 = np.array([1, 2, 3])\nn = 7\n", "python")
        d, s, v, n = e.ver("df"), e.ver("se"), e.ver("v1"), e.ver("n")
        return comprobar(d["columnas"] == ["a", "b"] and d["filas"] == [["1", "x"], ["2", "y"]] and d["total"] == 2
                         and s["columnas"] == ["v"] and v["columnas"] == ["1"] and v["total"] == 3
                         and n["filas"] == [["7"]] and not d["editable"] and not v["editable"], [d, s, v, n])

    def asignar_escribe_y_devuelve_variables_y_tabla():
        e = preparar("m = [1 2; 3 4];")
        r = e.asignar_elemento("m", 2, 1, "-7.5e2")
        return comprobar(e.ns["m"][1, 0] == -750.0 and r["tabla"] == e.ver("m") and any(v["nombre"] == "m" for v in r["variables"]),
                         [r["tabla"], e.ns["m"]])

    def asignar_no_modifica_el_array_que_python_conserva():
        e = preparar("import numpy as np\nm = np.array([[1.0, 2.0], [3.0, 4.0]])\nalias = m\nlista = [m]\n", "python")
        original = e.ns["m"]
        e.asignar_elemento("m", 1, 1, "99")
        return comprobar(original[0, 0] == 1.0 and e.ns["alias"][0, 0] == 1.0 and e.ns["lista"][0][0, 0] == 1.0
                         and e.ns["m"][0, 0] == 99.0 and e.ns["m"] is not original, [original, e.ns["m"]])

    def asignar_no_modifica_lo_que_matlab_comparte():
        e = preparar("a = [1 2; 3 4]; b = a; c = {a}; s.x = a;")
        e.asignar_elemento("a", 1, 1, "9")
        e.asignar_elemento("s.x", 2, 2, "8")
        n = e.ns
        return comprobar(n["a"][0, 0] == 9 and n["b"][0, 0] == 1 and n["c"][0, 0][0, 0] == 1 and n["s"]["x"][1, 1] == 8
                         and n["a"][1, 1] == 4, [n["a"], n["b"], n["c"], n["s"]])

    def asignar_en_ruta_no_muta_contenedores_compartidos():
        e = preparar("s.x = [1 2]; t = s; c = {s};")
        e.asignar_elemento("s.x", 1, 2, "5")
        return comprobar(e.ns["t"]["x"][0, 1] == 2 and e.ns["c"][0, 0]["x"][0, 1] == 2 and e.ns["s"]["x"][0, 1] == 5,
                         [e.ns["s"], e.ns["t"]])

    def asignar_crece_con_ceros():
        e = preparar("m = [1 2; 3 4]; l = [true false];")
        e.asignar_elemento("m", 4, 3, "5")
        e.asignar_elemento("l", 2, 3, "true")
        return comprobar(e.ns["m"].shape == (4, 3) and e.ns["m"][3, 2] == 5 and e.ns["m"][2, 0] == 0
                         and e.ns["l"].shape == (2, 3) and e.ns["l"].dtype == bool and not e.ns["l"][0, 2]
                         and e.ns["l"][1, 2], [e.ns["m"], e.ns["l"]])

    def asignar_crece_desde_vacia_y_escalar():
        e = preparar("v = []; k = 3;")
        e.asignar_elemento("v", 1, 2, "4")
        e.asignar_elemento("k", 1, 2, "1")
        return comprobar(e.ns["v"].tolist() == [[0.0, 4.0]] and e.ns["k"].tolist() == [[3.0, 1.0]], [e.ns["v"], e.ns["k"]])

    def asignar_complejos_y_especiales():
        e = preparar("m = [1 2 3];")
        for j, t in enumerate(("1+2i", "-3.5j", "4-i", "NaN", "-Inf")):
            e.asignar_elemento("m", 1, j + 1, t)
        v = e.ns["m"][0]
        return comprobar(v[0] == 1 + 2j and v[1] == -3.5j and v[2] == 4 - 1j and np.isnan(v[3]) and v[4].real == -np.inf, v)

    def asignar_vuelve_a_real_canonico():
        e = preparar("m = [1 2];")
        e.asignar_elemento("m", 1, 1, "1+2i")
        e.asignar_elemento("m", 1, 1, "1")
        return comprobar(e.ns["m"].dtype == np.float64, e.ns["m"].dtype)

    def asignar_texto_invalido_da_error_y_no_escribe():
        e = preparar("m = [1 2]; l = [true false];")
        malos = ["abc", "", "1 2", "__import__('os')", "1+", "0x10", "1_0", "infinity", "1e", "i+1"]
        fallos = [lanza(lambda t=t: e.asignar_elemento("m", 1, 1, t)) for t in malos]
        fallo_l = lanza(lambda: e.asignar_elemento("l", 1, 1, "2"))
        return comprobar(all(fallos) and fallo_l and e.ns["m"].tolist() == [[1.0, 2.0]], fallos)

    def asignar_indices_y_objetivos_invalidos():
        e = preparar("m = [1 2]; c = {1}; x = 'texto'; s.a = 1;")
        malos = [("m", 0, 1), ("m", 1, 0), ("m", -1, 1), ("m", 1, 100000), ("m", 1.5, 1), ("m", "1", 1),
                 ("c", 1, 1), ("x", 1, 1), ("s", 1, 1), ("noexiste", 1, 1)]
        fallos = [lanza(lambda a=a: e.asignar_elemento(a[0], a[1], a[2], "1")) for a in malos]
        return comprobar(all(fallos), list(zip(malos, fallos)))

    def carpeta_y_campo_carpeta_en_las_respuestas():
        e = Espacio()
        with tempfile.TemporaryDirectory() as d:
            e.evaluar(f"cd('{d}')", "matlab")
            r_m, r_p = e.evaluar("x = 1;", "matlab"), e.evaluar("x = 2", "python")
            r_s = e.ejecutar_script("y = 1;", os.path.join(d, "s.m"))
            igual = os.path.normcase(os.path.realpath(d))
            return comprobar(all(os.path.normcase(os.path.realpath(r["carpeta"])) == igual for r in (r_m, r_p, r_s)),
                             [r_m["carpeta"], r_p["carpeta"], r_s["carpeta"], d])

    def clc_marca_limpiar_solo_si_se_ejecuta():
        e = Espacio()
        a, b, c = e.evaluar("clc", "matlab"), e.evaluar("x = 1;", "matlab"), e.evaluar("if false, clc, end", "matlab")
        d = e.ejecutar_script("disp(1)\nclc\ndisp(2)\n", "s.m")
        # Como en MATLAB, lo escrito antes de `clc` no se ve: la salida empieza tras la limpieza.
        return comprobar(a.get("limpiar") is True and not b.get("limpiar") and not c.get("limpiar") and d.get("limpiar") is True
                         and d["salida"] == "2\n",
                         [a.get("limpiar"), b.get("limpiar"), c.get("limpiar"), d.get("limpiar"), d["salida"]])

    def error_en_un_m_da_ruta_y_linea():
        with tempfile.TemporaryDirectory() as d:
            archivo = os.path.join(d, "falla.m")
            with open(archivo, "w") as f:
                f.write("function y = falla(x)\n  y = x;\n  error('a:b', 'boom');\nend\n")
            principal = os.path.join(d, "principal.m")
            r = Espacio().ejecutar_script("x = 1;\ny = falla(2);\n", principal)
            return comprobar(r["error"] and os.path.samefile(r["error_ruta"], archivo) and r["error_linea"] == 3, r)

    def error_en_el_propio_script_da_ruta_del_script():
        ruta = os.path.join(tempfile.gettempdir(), "propio.m")
        r = Espacio().ejecutar_script("x = 1;\nerror('boom');\n", ruta)
        return comprobar(r["error_ruta"] == ruta and r["error_linea"] == 2, r)

    def sin_error_no_hay_ruta():
        r = Espacio().evaluar("x = 1;", "matlab")
        return comprobar(r["error"] is None and "error_ruta" not in r and "error_linea" not in r, r)

    def servidor_despacha_las_ordenes():
        motor = servidor.Motor()
        motor.evaluar("m = [1 2];", "matlab")
        r = [motor.completar("m", "matlab"), motor.carpeta(), motor.asignar_elemento("m", 1, 2, "7")]
        return comprobar({"completar", "carpeta"} <= servidor.SOLO_LECTURA and "m" in r[0]["candidatos"]
                         and os.path.isdir(r[1]["carpeta"]) and r[2]["tabla"]["filas"] == [["1.0", "7.0"]], r)

    def la_carpeta_de_trabajo_va_en_la_ruta_y_addpath_persiste():
        espacio, a, b = Espacio(), tempfile.mkdtemp(), tempfile.mkdtemp()
        for carpeta, nombre, k in ((a, "fa_hx", 2), (b, "fb_hx", 3)):
            with open(os.path.join(carpeta, f"{nombre}.m"), "w", encoding="utf-8") as f:
                f.write(f"function y = {nombre}(x)\ny = {k}*x;\nend\n")
        r = [espacio.evaluar(f"cd('{a}'); disp(fa_hx(1))", "matlab"), espacio.evaluar(f"cd('{b}');", "matlab"),
             espacio.evaluar("disp(fa_hx(1))", "matlab"), espacio.evaluar(f"addpath('{a}');", "matlab"),
             espacio.evaluar("disp(fa_hx(1) + fb_hx(1))", "matlab")]
        return comprobar(r[0]["salida"].strip() == "2" and r[2]["error"] is not None
                         and r[4]["salida"].strip() == "5", [x.get("error") for x in r])

    def addpath_relativo_se_resuelve_contra_pwd_y_rmpath_lo_quita():
        espacio, raiz = Espacio(), tempfile.mkdtemp()
        os.mkdir(os.path.join(raiz, "lib"))
        with open(os.path.join(raiz, "lib", "fr_hx.m"), "w", encoding="utf-8") as f:
            f.write("function y = fr_hx(x)\ny = 7*x;\nend\n")
        r = [espacio.evaluar(f"cd('{raiz}'); addpath('lib'); cd('{tempfile.gettempdir()}'); disp(fr_hx(1))", "matlab"),
             espacio.evaluar(f"rmpath('{os.path.join(raiz, 'lib').upper() if os.name == 'nt' else os.path.join(raiz, 'lib')}');",
                             "matlab"),
             espacio.evaluar("fr_hx(1)", "matlab")]
        return comprobar(r[0]["salida"].strip() == "7" and r[1]["error"] is None and r[2]["error"] is not None,
                         [x.get("error") or x.get("salida") for x in r])

    def exist_antes_de_addpath_no_oculta_la_funcion():
        espacio, carpeta = Espacio(), tempfile.mkdtemp()
        with open(os.path.join(carpeta, "fe_hx.m"), "w", encoding="utf-8") as f:
            f.write("function y = fe_hx(x)\ny = 4*x;\nend\n")
        r = espacio.evaluar(f"if exist('fe_hx') == 0, addpath('{carpeta}'); end\ndisp(fe_hx(1))", "matlab")
        return comprobar(r["error"] is None and r["salida"].strip() == "4", [r.get("error"), r.get("salida")])

    def cd_sin_salida_no_crea_ans():
        espacio, a, b = Espacio(), tempfile.mkdtemp(), tempfile.mkdtemp()
        r1 = espacio.evaluar(f"cd('{a}')", "matlab")
        r2 = espacio.evaluar("cd", "matlab")
        espacio.evaluar(f"previa = cd('{b}');", "matlab")
        return comprobar(r1["salida"] == "" and "ans" not in espacio.ns and r2["salida"].strip() == os.path.normpath(a)
                         and "ans" not in espacio.ns and espacio.ns.get("previa") == os.path.normpath(a),
                         [r1["salida"], r2["salida"], sorted(k for k in espacio.ns if not k.startswith("_"))[:10]])

    return [(f.__name__, f) for f in (
        cd_sin_salida_no_crea_ans, addpath_relativo_se_resuelve_contra_pwd_y_rmpath_lo_quita, exist_antes_de_addpath_no_oculta_la_funcion,
        estructura_1x1_admite_el_indice_1, ver_array_object_de_python_muestra_valores,
        completar_no_llama_a_contains_de_un_dict_del_usuario,
        la_carpeta_de_trabajo_va_en_la_ruta_y_addpath_persiste, completar_campos_de_estructura, completar_biblioteca_palabras_y_variables, completar_nunca_ofrece_nombres_internos,
        completar_archivos_m_de_la_carpeta, completar_python_usa_modulos_y_diccionarios, completar_no_ejecuta_codigo,
        completar_resiste_a_cambios_del_espacio, ver_matriz_editable_con_texto_exacto, ver_ida_y_vuelta_exacta,
        ver_celda_como_rejilla_de_resumenes, ver_estructura_como_campo_valor, ver_matriz_de_estructuras,
        ver_ruta_con_celda_y_estructura, ver_ruta_invalida_da_error, ver_no_cambia_dataframe_serie_y_otros,
        asignar_escribe_y_devuelve_variables_y_tabla, asignar_no_modifica_el_array_que_python_conserva,
        asignar_no_modifica_lo_que_matlab_comparte, asignar_en_ruta_no_muta_contenedores_compartidos,
        asignar_crece_con_ceros, asignar_crece_desde_vacia_y_escalar, asignar_complejos_y_especiales,
        asignar_vuelve_a_real_canonico, asignar_texto_invalido_da_error_y_no_escribe,
        asignar_indices_y_objetivos_invalidos, carpeta_y_campo_carpeta_en_las_respuestas,
        clc_marca_limpiar_solo_si_se_ejecuta, error_en_un_m_da_ruta_y_linea, error_en_el_propio_script_da_ruta_del_script,
        sin_error_no_hay_ruta, servidor_despacha_las_ordenes)]


def evaluar_escritorio(detalle):
    """Ejecuta las comprobaciones de las órdenes del escritorio. Devuelve (pasan, total)."""
    return _correr("Escritorio", _escritorio(), detalle)


def _simulacion():
    """Devuelve las comprobaciones de `sim` como pares (nombre, función que devuelve None o el fallo)."""
    from heliora.sim.diagrama import bloque, diagrama, hilo, simular

    ejemplos = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ejemplos")
    # y = k·t, de modo que el valor final descubre la ganancia y el tiempo final empleados.
    rampa = diagrama("rampa", [bloque("r", "reloj"), bloque("g", "ganancia", k="Kp"),
                               bloque("o", "osciloscopio", nombre="Señal de salida", n=1)],
                     [hilo("r.t", "g.u"), hilo("g.y", "o.u1")], metodo="rk4", paso=0.1, t_fin=2.0)

    def orden(codigo, **archivos):
        """Ejecuta una orden en un `Espacio` cuya carpeta contiene `archivos`; devuelve la respuesta y el espacio."""
        with tempfile.TemporaryDirectory() as carpeta:
            for nombre, contenido in archivos.items():
                nombre = nombre if nombre.endswith("_m") else nombre + "_json"
                ruta = os.path.join(carpeta, ".".join(nombre.rsplit("_", 1)))
                with open(ruta, "w", encoding="utf-8") as f:
                    f.write(contenido if isinstance(contenido, str) else json.dumps(contenido))
            espacio = Espacio()
            espacio.evaluar(f"cd('{carpeta}')", "matlab")
            return espacio.evaluar(codigo, "matlab"), espacio.ns

    def coincide_con_el_motor():
        with open(os.path.join(ejemplos, "arranque_induccion.json"), encoding="utf-8") as f:
            modelo = json.load(f)
        # Dos osciloscopios con muestreo distinto, uno de ellos con una señal trifásica.
        esperado = simular(modelo, {}, config={"t_fin": 0.05})["senales"]
        r, ns = orden("s = sim('m', 'StopTime', 0.05);", m=modelo)
        if r["error"]:
            return r["error"]
        for señal, campo in zip(esperado, ns["s"].values()):
            if not (np.array_equal(campo["Time"][:, 0], señal["t"]) and np.array_equal(campo["Data"], np.column_stack(señal["trazas"]))):
                return f"«{señal['etiqueta']}» difiere: {campo['Data'].shape}"
        filas = [c["Time"].shape[0] for c in ns["s"].values()]
        return None if len(esperado) == 2 and filas[0] != filas[1] else f"el ejemplo ya no cubre dos muestreos: {filas}"

    def usa_las_variables_del_espacio():
        r, ns = orden("Kp = 3; s = sim('m'); y = s.Senal_de_salida.Data(end); t = s.Senal_de_salida.Time(end);", m=rampa)
        return None if not r["error"] and np.allclose([ns["y"], ns["t"]], [6.0, 2.0]) else f"{r['error']} {ns.get('y')}"

    def desde_una_funcion_usa_el_espacio_base():
        r, ns = orden("Kp = 3; y = f_sim();", m=rampa,
                      f_sim_m="function y = f_sim()\nKp = 100;\ns = sim('m');\ny = s.Senal_de_salida.Data(end);\nend\n")
        return None if not r["error"] and np.isclose(ns["y"], 6.0) else f"{r['error']} {ns.get('y')}"

    def parametros_por_nombre():
        r, ns = orden("Kp = 1; a = sim('m.json', 'stoptime', 1); b = sim('m', 'StartTime', '1', 'StopTime', '3');", m=rampa)
        if r["error"]:
            return r["error"]
        tiempos = [ns[n]["Senal_de_salida"]["Time"][[0, -1], 0].tolist() for n in "ab"]
        return None if np.allclose(tiempos, [[0.0, 1.0], [1.0, 3.0]]) else f"{tiempos}"

    def nombres_de_campo():
        osc = [bloque(f"o{k}", "osciloscopio", nombre=n, n=1) for k, n in enumerate(["Par", "Par", "2ª fase", "", "end"])]
        exportar = [bloque(f"e{k}", "a_espacio", variable="par") for k in range(2)]
        modelo = diagrama("n", [bloque("c", "constante", c=1), *osc, *exportar],
                          [hilo("c.y", f"o{k}.u1") for k in range(5)] + [hilo("c.y", f"e{k}.u") for k in range(2)], t_fin=1.0)
        r, ns = orden("s = sim('m');", m=modelo)
        if r["error"]:
            return r["error"]
        ok = sorted(ns["s"]) == sorted(["Par", "Par_2", "x2a_fase", "Osciloscopio", "xend", "par", "par_2"])
        return None if ok and "par" not in ns else f"{list(ns['s'])}"

    def errores_claros():
        roto = diagrama("x", [bloque("z", "no_existe")], [])
        variable = {**rampa, "solver": {"metodo": "dopri", "t_fin": 2.0}}
        casos = [("sim('nada')", "Unable to find model"), ("sim('texto')", "not a valid JSON"), ("sim('proyecto')", "not a block diagram"),
                 ("sim('m', 'Inventado', 1)", "not supported"), ("sim('m', 'StopTime')", "name-value"),
                 ("sim('m', 'StopTime', [1 2])", "real scalar"), ("sim('roto')", "no_existe"), ("sim('m')", "Kp"), ("sim(3)", "character"),
                 ("sim('m', 'StopTime', '')", "invalid value"), ("sim('m', 'FixedStep', 0)", "must be positive"),
                 ("sim('m', 'RelTol', 1e-6)", "no effect"), ("sim('variable', 'FixedStep', 1e-3)", "no effect")]
        malos = []
        for codigo, fragmento in casos:
            r, _ = orden(f"x = 1;\ns = {codigo};", m=rampa, texto="no es json", proyecto={"formato": "heliora-proyecto/1"}, roto=roto,
                         variable=variable)
            if fragmento not in (r["error"] or "") or "línea 2" not in r["error"]:
                malos.append((codigo, r["error"]))
        r, ns = orden("try\n  sim('roto');\ncatch e\n  c = e.identifier;\nend", roto=roto)
        return None if not malos and ns.get("c") == "simulacion" else f"{malos} {ns.get('c')}"

    def cada_parametro_llega_al_solver():
        filtro = [bloque("e", "escalon", t0=0.0), bloque("h", "funcion_transferencia"), bloque("o", "osciloscopio", nombre="o", n=1)]
        hilos = [hilo("e.y", "h.u"), hilo("h.y", "o.u1")]
        for metodo, nombre, clave, valor in (("rk4", "FixedStep", "paso", 0.05), ("dopri", "MaxStep", "paso_max", 0.01),
                                             ("dopri", "RelTol", "rtol", 1e-9), ("dopri", "AbsTol", "atol", 1e-12)):
            modelo = diagrama("p", filtro, hilos, metodo=metodo, paso=0.1, t_fin=1.0, rtol=1e-8 if clave == "atol" else 1e-3)
            esperado, base = (simular(modelo, {}, config=c)["senales"][0]["trazas"][0] for c in ({clave: valor}, {}))
            r, ns = orden(f"s = sim('m', '{nombre}', {valor});", m=modelo)
            if r["error"] or np.array_equal(esperado, base) or not np.array_equal(ns["s"]["o"]["Data"][:, 0], esperado):
                return f"{nombre}: {r['error'] or 'no cambia el resultado como en el motor'}"
        return None

    def vectores_de_matlab():
        bloques = [bloque("c", "constante", c="v"), bloque("k", "constante", c="col"), bloque("e", "escalon", t0=0.0),
                   bloque("h", "funcion_transferencia", num="1", den="den"), bloque("f", "funcion_python", n=1, codigo="u[0] *= 2; y = u[0]"),
                   bloque("o", "osciloscopio", nombre="o", n=3), bloque("w", "osciloscopio", nombre="w", n=1)]
        modelo = diagrama("v", bloques, [hilo("c.y", "o.u1"), hilo("k.y", "o.u2"), hilo("e.y", "h.u"), hilo("h.y", "o.u3"),
                                         hilo("c.y", "f.u1"), hilo("f.y", "w.u1")], metodo="rk4", paso=0.5, t_fin=1.0)
        r, ns = orden("v = [1 2 3]; col = [4; 5]; den = [1 2 1]; s = sim('m');", m=modelo)
        if r["error"]:
            return r["error"]
        ok = ns["s"]["o"]["Data"].shape == (3, 6) and ns["s"]["o"]["Data"][0, 3:5].tolist() == [4.0, 5.0]
        return None if ok and ns["v"].tolist() == [[1.0, 2.0, 3.0]] else f"{ns['s']['o']['Data']} v={ns['v']}"

    def la_ventana_simula_con_vectores_de_matlab():
        from heliora.servidor import Motor

        motor = Motor()
        motor.evaluar("v = [1 2 3];", "matlab")
        modelo = diagrama("v", [bloque("c", "constante", c="v"), bloque("o", "osciloscopio", n=1)], [hilo("c.y", "o.u1")], t_fin=1.0)
        trazas = motor.simular(modelo)["figuras"][0]["trazas"]
        return None if [t["y"][-1] for t in trazas] == [1.0, 2.0, 3.0] else f"{trazas}"

    def una_muestra_da_escalares_y_los_avisos_son_warning():
        r, ns = orden("Kp = 1; s = sim('m', 'StopTime', '0'); r = sim('m', 'StopTime', s.Senal_de_salida.Time + 1);", m=rampa)
        if r["error"] or type(ns["s"]["Senal_de_salida"]["Time"]) is not float or type(ns["s"]["Senal_de_salida"]["Data"]) is not float:
            return f"{r['error']} {ns.get('s')}"
        # u = 1 - u es un lazo algebraico, del que el motor avisa.
        lazo = diagrama("l", [bloque("c", "constante", c=1), bloque("s", "suma", signos="+-"), bloque("o", "osciloscopio", n=1)],
                        [hilo("c.y", "s.u1"), hilo("s.y", "s.u2"), hilo("s.y", "o.u1")], t_fin=1.0)
        r, _ = orden("s = sim('m');", m=lazo)
        return None if not r["error"] and "Warning: Lazo algebraico" in r["salida"] else f"{r['error']} {r['salida']!r}"

    def bloque_matlab(codigo, *entradas, metodo="rk4", **solver):
        """Diagrama con un bloque «Función MATLAB» alimentado por `entradas` (bloques) y un osciloscopio."""
        hilos = [hilo(f"{b['id']}.{'t' if b['tipo'] == 'reloj' else 'y'}", f"f.u{k}") for k, b in enumerate(entradas, 1)]
        return diagrama("f", [*entradas, bloque("f", "funcion_matlab", nombre="F", n=max(len(entradas), 1), codigo=codigo),
                              bloque("o", "osciloscopio", n=1)], [*hilos, hilo("f.y", "o.u1")], metodo=metodo, paso=0.1, t_fin=1.0, **solver)

    def traza(modelo):
        return simular(modelo, {})["senales"][0]["trazas"][0]

    def funcion_matlab_equivale_a_funcion_python():
        # Realimentado por un integrador, el bloque decide también los pasos del solver.
        def lazo(tipo, codigo, metodo):
            return diagrama("l", [bloque("f", tipo, n=2, codigo=codigo), bloque("i", "integrador", x0=0.5), bloque("r", "reloj"),
                                  bloque("o", "osciloscopio", n=1)],
                            [hilo("i.y", "f.u1"), hilo("r.t", "f.u2"), hilo("f.y", "i.u"), hilo("i.y", "o.u1")],
                            metodo=metodo, paso=0.05, t_fin=2.0)
        python = "y = -3*u[0] + math.sin(5*t)*u[1]\nif y > 0.2:\n    y = 0.2"
        matlab = "y = -3*u1 + sin(5*t)*u2;\nif y > 0.2\n  y = 0.2;\nend"
        for metodo in ("rk4", "dopri", "bdf"):
            a, b = traza(lazo("funcion_python", python, metodo)), traza(lazo("funcion_matlab", matlab, metodo))
            if a.shape != b.shape or not np.allclose(a, b, rtol=1e-12, atol=1e-14):
                return f"{metodo}: {a.shape} {b.shape}"
        return None

    def funcion_matlab_con_vectores_y_funciones_locales():
        v = bloque("v", "constante", c=[1, 2, 3])
        casos = [("y = u1' * u1;", 14.0), ("y = [u1(3) 5];", [3.0, 5.0]), ("y = 2 * u1;", [2.0, 4.0, 6.0]), ("u1(1) = u1(1) + 1; y = u1;", [2.0, 2.0, 3.0]),
                 ("y = g(u1);\nfunction r = g(x)\n  r = sum(x) + numel(x);\nend", 9.0), ("y = u1(1) > 0;", 1.0)]
        malos = [(c, r.tolist()) for c, e in casos if not np.array_equal(r := traza(bloque_matlab(c, v))[-1], e)]
        m = traza(bloque_matlab("y = [u1(2) size(u1)];", bloque("m", "constante", c=[[1, 2, 3], [4, 5, 6]])))[-1].tolist()
        malos += [("matriz", m)] if m != [4.0, 2.0, 3.0] else []
        return None if not malos else f"{malos}"

    def funcion_matlab_errores_con_bloque_y_linea():
        reloj = bloque("r", "reloj")
        casos = [("y = 1;\ny = u1 +* 2;", "«F», línea 2"), ("x = 1;\ny = noexiste(u1);", "«F», línea 2"), ("z = u1;", "asignar la salida «y»"),
                 ("function y = f(u)\n  y = u;\nend", "asignar la salida «y»"), ("if t > 5, y = 1; end", "no la ha asignado"),
                 ("y = g(u1);\nfunction r = g(x)\n  r = x;\n  break\nend", "«F», línea 4"), ("y = 'a';", "escalar o un vector real"), ("y = [1 2; 3 4];", "escalar o un vector real"), ("y = 1i;", "escalar o un vector real")]
        malos = []
        for codigo, fragmento in casos:
            try:
                simular(bloque_matlab(codigo, reloj), {})
                malos.append((codigo, "sin error"))
            except ValueError as e:
                if fragmento not in str(e) or "«F»" not in str(e):
                    malos.append((codigo, str(e)))
        return None if not malos else f"{malos}"

    def funcion_matlab_dentro_de_sim_no_altera_la_ejecucion():
        modelo = bloque_matlab("a = [7 8]; a(1) = 0; disp(a); y = a(2) * u1;", bloque("r", "reloj"))
        r, ns = orden("a = [1 2]; a(3) = 3; s = sim('m'); a(1) = 9; disp(a(1)); y = s.Osciloscopio.Data(end);", m=modelo)
        ok = not r["error"] and ns["a"].tolist() == [[9.0, 2.0, 3.0]] and r["salida"].strip() == "9" and np.isclose(ns["y"], 8.0)
        return None if ok else f"{r['error']} {r['salida']!r} {ns.get('a')} {ns.get('y')}"

    def funcion_matlab_aleatoria_se_repite_y_no_altera_el_script():
        modelo = bloque_matlab("y = rand;", bloque("r", "reloj"))
        r, ns = orden("rng(1); a = rand; rng(1); s = sim('m'); b = rand; z = sim('m'); d = s.Osciloscopio.Data;\n"
                      "ok = [a == b, isequal(d, z.Osciloscopio.Data), numel(unique(d)) > 1];", m=modelo)
        return None if not r["error"] and ns["ok"].all() else f"{r['error']} {ns.get('ok')}"

    return [(f.__name__, f) for f in (
        funcion_matlab_aleatoria_se_repite_y_no_altera_el_script,
        funcion_matlab_equivale_a_funcion_python, funcion_matlab_con_vectores_y_funciones_locales,
        funcion_matlab_errores_con_bloque_y_linea, funcion_matlab_dentro_de_sim_no_altera_la_ejecucion,
        cada_parametro_llega_al_solver, vectores_de_matlab, la_ventana_simula_con_vectores_de_matlab,
        una_muestra_da_escalares_y_los_avisos_son_warning, coincide_con_el_motor, usa_las_variables_del_espacio, desde_una_funcion_usa_el_espacio_base, parametros_por_nombre,
        nombres_de_campo, errores_claros)]


def evaluar_simulacion(detalle):
    """Ejecuta las comprobaciones de `sim`. Devuelve (pasan, total)."""
    return _correr("Simulacion", _simulacion(), detalle)


# Valor de partida y formas de llamar a cada función de la biblioteca en la comprobación de memoria.
_ARGUMENTOS = {
    "matriz": "[1 2; 3 4]", "fila": "[3 1 2]", "celda": "{1, [1 2], 'a'}", "estructura": "struct('a', [1 2], 'b', 3)",
    "texto": "' ab,c '", "celda de textos": "{'ab', ' c d'}",
}
_LLAMADAS = (
    "{f}(A)", "{f}(A, 1)", "{f}(A, 2)", "{f}(A, A)", "{f}(A, 1, 2)", "{f}(A, 2, 2)", "{f}(1, A)", "{f}(A, 'a')",
    "{f}(A, ',')", "{f}(A, 'b', 'z')", "{f}('%s', A)", "{f}(@(x) x, A)", "{f}(@(x) x, A, 'UniformOutput', false)",
)


_DOBLE = "function y = doble(x)\n  % nota\n  t = 2*x;\n  y = t;\nend\n"


def _depuracion():
    """Comprobaciones del depurador a través de `Espacio`: dónde se detiene, qué se ve y qué cambia en la parada."""
    def depurar(codigo, puntos, ordenes=(), consola=(), ruta=None, espacio=None, archivos=None, repetir=1):
        """Ejecuta un script cuyas paradas reciben por turno las órdenes dadas y, al final, `continuar`.

        Returns:
            Pilas de las paradas como `[(función, línea), ...]`, paradas, respuestas de la consola y resultado.
        """
        e = espacio or Espacio()
        paradas, respuestas, pendientes = [], [], list(ordenes)

        def avisar(parada):
            for peticion in consola if not paradas else ():
                e.depurador.encargar({"codigo": peticion})
            paradas.append(parada)
            e.depurador.encargar(pendientes.pop(0) if pendientes else "continuar")

        e.avisar_parada = avisar
        e.atender_en_parada = lambda p: respuestas.append(e.evaluar(p["codigo"], "matlab"))
        with tempfile.TemporaryDirectory() as carpeta:
            for nombre, texto in {"doble.m": _DOBLE, **(archivos or {})}.items():
                with open(os.path.join(carpeta, nombre), "w", encoding="utf-8", newline="\n") as f:
                    f.write(texto)
            principal = os.path.join(carpeta, ruta or "guion.m")
            rutas = {"guion": principal, **{n: os.path.join(carpeta, n + ".m") for n in ("doble", *(n[:-2] for n in archivos or ()))}}
            for _ in range(repetir):
                r = e.ejecutar_script(codigo, principal, None, [[rutas[n], lineas] for n, lineas in puntos.items()])
        return [[(m["funcion"], m["linea"]) for m in p["pila"]] for p in paradas], paradas, respuestas, r

    def lineas(codigo, puntos, ordenes=(), **claves):
        return [p[0][1] for p in depurar(codigo, {"guion": puntos}, ordenes, **claves)[0]]

    def comprobar(condicion, datos):
        return None if condicion else json.dumps(datos, default=str)[:400]

    def el_corpus_da_lo_mismo_con_marcas():
        fallos = []
        casos, referencias = leer_corpus()
        for caso in casos:
            d = Depurador(None)
            d.iniciar([])
            if evaluar_caso(caso, referencias.get(caso.nombre), d):
                fallos.append(caso.nombre)
        return comprobar(not fallos, fallos)

    def la_rama_que_no_se_ejecuta_no_detiene():
        codigo = "a = 1;\nif a > 2\n  b = 1;\nelseif a > 3\n  b = 2;\nelse\n  b = 3;\nend\nswitch a\n  case 2\n    c = 1;\n  otherwise\n    c = 2;\nend"
        r = lineas(codigo, [3, 5, 7, 11, 13]), lineas(codigo, [2, 9])
        return comprobar(r == ([7, 13], [2, 9]), r)

    def un_punto_sin_sentencia_pasa_a_la_siguiente():
        codigo = "% nota\n\na = 1 + ...\n    2;\nfor k = 1:2\n  a = a + k;\nend\nb = a;\n% final"
        r = [lineas(codigo, [p]) for p in (1, 3, 4, 7, 9)]
        return comprobar(r == [[3], [3], [5], [8], []], r)

    def los_bucles_detienen_una_vez_en_la_cabecera():
        r = [lineas("s = 0;\nfor k = 1:3\n  s = s + k;\nend", [2]), lineas("s = 0;\nfor k = 1:3\n  s = s + k;\nend", [3]),
             lineas("s = 0;\nfor k = 1:3, s = s + k; end", [2]), lineas("a = 1; b = 2; c = 3;", [1])]
        return comprobar(r == [[2], [3, 3, 3], [2], [1]], r)

    def una_linea_compartida_con_un_end_detiene_una_vez():
        codigo = "a = {};\nif a\n  x = 1; end, y = 2;\nfor k = 1:2, x = k;\n  y = k; end"
        r = [lineas(codigo.format(a), [3]) for a in (0, 1)] + [lineas(codigo.format(1), [2], ["paso", "paso"]), lineas(codigo.format(1), [4])]
        # Entre las dos sentencias de la línea se llama a una función propia, se repite un `while` o empieza otra rama.
        casos = [("a = 1;\nif a\n  y = f(1); end, z = 2;\nw = 3;\nfunction r = f(x)\n  r = x;\nend", [3], ["paso"]),
                 ("k = 0;\nwhile k < 3, if k == 1\n    a = 1; end, k = k + 1;\nend", [3], []),
                 ("a = 2;\nif a == 1\n  x = 1;\nelseif a == 2\n  for i = 1:3\n    y = i; end, else, w = 1; end", [6], []),
                 ("switch 1\n  case 1\n    for i = 1:3\n      y = i; end, otherwise, y = 0; end", [4], [])]
        r += [lineas(*c) for c in casos]
        return comprobar(r == [[3], [3], [2, 3, 4], [4, 4], [3, 4], [3, 3, 3], [6, 6, 6], [4, 4, 4]], r)

    def ejecutar_un_fragmento_de_un_archivo_no_quita_sus_puntos():
        aux = "function y = resta(x)\n  y = x;\n  a = 1;\n  y = y + a;\nend\n"
        e, vistas = Espacio(), []

        def avisar(parada):
            vistas.append(parada["pila"][0]["linea"])
            e.depurador.encargar("continuar")

        e.avisar_parada = avisar
        with tempfile.TemporaryDirectory() as carpeta:
            guion, ruta = os.path.join(carpeta, "guion.m"), os.path.join(carpeta, "resta.m")
            pathlib.Path(ruta).write_text(aux, encoding="utf-8")
            for codigo, archivo, puntos in (("r = resta(1);", guion, [2, 4]), ("\n\na = 1;", ruta, [3]), ("r = resta(1);", guion, [2, 4])):
                e.ejecutar_script(codigo, archivo, None, [[ruta, puntos]])
        return comprobar(vistas == [2, 4, 3, 2, 4], vistas)

    def paso_entrar_y_salir():
        codigo = "a = 1;\nb = doble(a);\nc = doble(b) + local(b);\nd = 4;\nfunction z = local(w)\n  z = w;\nend"
        r = [depurar(codigo, {"guion": [2]}, o)[0] for o in (["paso"] * 3, ["entrar", "entrar", "entrar"], ["entrar", "salir", "paso"], ["paso", "entrar", "salir"])]
        dentro = [("doble", 3), ("<module>", 2)]
        return comprobar(
            [[p[0] for p in x] for x in r] == [
                [("<module>", 2), ("<module>", 3), ("<module>", 4)],
                [("<module>", 2), ("doble", 3), ("doble", 4), ("<module>", 3)],
                [("<module>", 2), ("doble", 3), ("<module>", 3), ("<module>", 4)],
                [("<module>", 2), ("<module>", 3), ("doble", 3), ("<module>", 4)]]
            and r[1][1] == dentro, r)

    def un_punto_en_otro_archivo_tambien_por_manejador():
        pilas, _, _, r = depurar("f = @doble;\ny = arrayfun(f, [1 2]);\nz = arrayfun(@(x) doble(x) + 1, 3);", {"doble": [2]})
        return comprobar([p[0] for p in pilas] == [("doble", 3)] * 3 and pilas[0][-1] == ("<module>", 2) and r["error"] is None, pilas)

    def el_paso_en_una_funcion_recursiva_no_baja_de_nivel():
        archivos = {"fac.m": "function y = fac(n)\n  if n < 2\n    y = 1;\n  else\n    y = n*fac(n - 1);\n  end\n  y = y + 0;\nend\n"}
        pilas = depurar("r = fac(4);", {"guion": [1]}, ["entrar", "paso", "paso", "paso"], archivos=archivos)[0]
        return comprobar([(len(p), p[0][1]) for p in pilas] == [(1, 1), (2, 2), (2, 5), (2, 7)], pilas)

    def se_ven_y_se_cambian_las_variables_del_marco():
        e = Espacio()
        _, paradas, resp, r = depurar("a = 5;\nb = doble(a);", {"doble": [4]}, consola=["t = t + 1; x", "nuevo = 3;"], espacio=e)
        nombres = [v["nombre"] for v in paradas[0]["variables"]]
        return comprobar(nombres == ["t", "x"] and resp[0]["salida"] == "x = 5\n" and [v["nombre"] for v in resp[1]["variables"]] == ["nuevo", "t", "x"]
                         and e.ns["b"] == 11 and "nuevo" not in e.ns and [v["nombre"] for v in r["variables"]] == ["a", "b"], [nombres, resp, r])

    def la_consola_llama_a_las_funciones_locales():
        _, _, resp, _ = depurar("a = 1;\nfunction z = local(w)\n  z = w + 100;\nend", {"guion": [1]}, consola=["local(1)", "doble(2)", "error('uy')", "disp(3)"])
        return comprobar([x["salida"] for x in resp] == ["ans = 101\n", "ans = 4\n", "", "3\n"] and "uy" in resp[2]["error"], resp)

    def la_salida_y_las_figuras_llegan_en_la_parada():
        _, paradas, _, r = depurar("a = 1\nplot([1 2]);\nb = 2\nc = 3", {"guion": [3]}, consola=["disp(7)"])
        return comprobar(paradas[0]["salida"] == "a = 1\n" and len(paradas[0]["figuras"]) == 1 and r["salida"] == "b = 2\nc = 3\n"
                         and r["figuras"] == [], [paradas[0]["salida"], r["salida"], len(r["figuras"])])

    def detener_conserva_las_variables_y_no_lo_captura_try():
        e = Espacio()
        r = depurar("a = 1;\ntry\n  a = 2;\n  a = 3;\ncatch\n  a = 9;\nend", {"guion": [4]}, ["detener"], espacio=e)[3]
        return comprobar(e.ns["a"] == 2 and r["error"] == "Detenido por el usuario." and not e.depurador.activo and not e.depurador.detenido, r)

    def un_error_tras_la_parada_conserva_su_linea():
        r = depurar("a = 1;\nb = 2;\nc = noexiste(3);", {"guion": [2]})[3]
        return comprobar(r["error_linea"] == 3 and "noexiste" in r["error"], r)

    def los_puntos_se_pueden_cambiar_en_la_parada():
        e = Espacio()
        original = e.depurador.encargar

        def encargar(peticion):
            if peticion == "continuar":
                e.depurador.fijar_puntos([[ruta[0], [4]]])
            return original(peticion)

        ruta = []
        e.depurador.encargar = encargar
        fijar = e.depurador.fijar_puntos
        e.depurador.fijar_puntos = lambda puntos: (ruta.append(puntos[0][0]), fijar(puntos))
        r = lineas("a = 1;\nb = 2;\nc = 3;\nd = 4;", [1, 2], espacio=e)
        return comprobar(r == [1, 4], r)

    def sin_puntos_no_hay_marcas():
        e = Espacio()
        pilas = depurar("x = doble(1);", {"doble": [3]}, espacio=e)[0]
        interprete = e.matlab
        unidad, _ = interprete.compilar("a = 1;\nb = 2;")
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "doble.m")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(_DOBLE)
            limpio = interprete._cargar(ruta).definicion.codigo
        return comprobar(len(pilas) == 1 and not unidad.marcas and "_m_marca" not in unidad.codigo.co_names + limpio.co_names, pilas)

    def un_manejador_con_marcas_no_detiene_sin_puntos():
        e = Espacio()
        depurar("f = @doble;", {"doble": [3]}, espacio=e)
        r = e.evaluar("y = f(3);", "matlab")
        return comprobar(r["error"] is None and e.ns["y"] == 6, r)

    def una_interrupcion_al_preparar_la_parada_devuelve_el_espacio():
        e = Espacio()
        volcado, fallos = e._volcado_matlab, [KeyboardInterrupt]

        def interrumpido(texto):
            if fallos:
                raise fallos.pop()
            return volcado(texto)

        e._volcado_matlab = interrumpido
        r = depurar("a = 1;\nb = doble(a);", {"doble": [3]}, espacio=e)[3]
        return comprobar(r["error"] == "Detenido por el usuario." and e.ns.get("a") == 1 and "np" in e.ns and not e.depurador.detenido, r)

    def lo_que_llega_tras_la_orden_se_contesta_dentro_de_la_parada():
        e = Espacio()
        original = e.depurador.encargar

        def encargar(peticion):
            entregada = original(peticion)
            if peticion == "continuar":
                original({"codigo": "x"})
            return entregada

        e.depurador.encargar = encargar
        _, _, resp, r = depurar("b = doble(5);", {"doble": [3]}, espacio=e)
        return comprobar([x["salida"] for x in resp] == ["x = 5\n"] and r["error"] is None and not original("continuar"), resp)

    def borrar_una_local_no_toca_los_archivos_del_proyecto():
        e = Espacio()
        original = e.evaluar
        e.evaluar = lambda codigo, *_: (e.borrar(codigo), original("1;", "matlab"))[1]
        depurar("b = doble(5);", {"doble": [4]}, consola=["t"], espacio=e)
        local = set(e.borradas)
        depurar("b = 5;", {"guion": [1]}, consola=["b"], espacio=e)
        return comprobar(local == set() and e.borradas == {"b"}, [sorted(local), sorted(e.borradas)])

    def una_funcion_de_otro_script_conserva_su_archivo():
        e, paradas = Espacio(), []

        def avisar(parada):
            paradas.append([(os.path.basename(m["ruta"]), m["linea"]) for m in parada["pila"]])
            e.depurador.encargar("continuar")

        e.avisar_parada = avisar
        with tempfile.TemporaryDirectory() as carpeta:
            a, b = (os.path.join(carpeta, n) for n in ("a.m", "b.m"))
            e.ejecutar_script("g = @cuadrado;\nfunction y = cuadrado(x)\n  t = x + 0;\n  y = t^2;\nend", a, None, [[a, [1]]])
            e.ejecutar_script("c = g(3);\nd = 1;\nd = 2;\nd = 3;", b, None, [[a, [4]], [b, [3]]])
            e.ejecutar_script("h = @falla;\nfunction falla()\n  x = 1;\n  noexiste\nend", a)
            r = e.ejecutar_script("h()", b)
        return comprobar(paradas == [[("a.m", 1)], [("a.m", 4), ("b.m", 1)], [("b.m", 3)]] and os.path.basename(r["error_ruta"]) == "a.m" and r["error_linea"] == 4, [paradas, r])

    def guardar_un_archivo_en_la_parada_no_descoloca_sus_puntos():
        suma = "function y = suma(x)\n  y = 0;\n  for k = 1:3\n    y = y + x;\n  end\n  y = -y;\nend\n"
        e, vistas = Espacio(), []
        with tempfile.TemporaryDirectory() as carpeta:
            guion, f, g = (os.path.join(carpeta, n + ".m") for n in ("guion", "suma", "otra"))
            pathlib.Path(f).write_text(suma, encoding="utf-8")
            pathlib.Path(g).write_text("function y = otra(x)\n  y = x;\nend\n", encoding="utf-8")

            def avisar(parada):
                m = parada["pila"][0]
                vistas.append((m["funcion"], m["linea"]))
                if len(vistas) == 1:
                    # Se inserta una línea en ambos archivos, uno cargado y otro sin llamar todavía, y se guardan.
                    for ruta in (f, g):
                        nuevo = pathlib.Path(ruta).read_text(encoding="utf-8").replace("\n", "\n  % nota\n", 1)
                        pathlib.Path(ruta).write_text(nuevo, encoding="utf-8")
                        os.utime(ruta, (1e9, 1e9))
                    e.depurador.fijar_puntos([[f, [5]], [g, [3]]])
                e.depurador.encargar("continuar")

            e.avisar_parada = avisar
            for puntos in ([[f, [4]], [g, [2]]], [[f, [5]]]):
                e.ejecutar_script("r = suma(2);\ns = otra(1);", guion, None, puntos)
        return comprobar(vistas == [("suma", 4)] * 3 + [("otra", 3)] + [("suma", 5)] * 3, vistas)

    def guardar_un_archivo_ya_cargado_no_descoloca_sus_puntos():
        texto = "function y = suma(x)\n  y = x;\n  y = y + 1;\n  y = y * 2;\n  y = y - 1;\nend\n"
        # Órdenes de cada parada, guion y paradas esperadas: se entra en el archivo con un avance o por un manejador.
        ensayos = [("r = suma(1);\nb = 1;", ["entrar", "continuar", "continuar"], [("s", 1), ("suma", 2), ("suma", 4)]),
                   ("h = @suma;\nr = h(1);", ["entrar", "continuar", "continuar"], [("s", 1), ("s", 2), ("suma", 4)]),
                   ("q = 0;\nr = g(1);", ["continuar", "continuar"], [("s", 1), ("suma", 4)])]
        obtenidas = []
        for guion, ordenes, esperadas in ensayos:
            e, vistas = Espacio(), []
            with tempfile.TemporaryDirectory() as carpeta:
                s, f = (os.path.join(carpeta, n + ".m") for n in ("s", "suma"))
                pathlib.Path(f).write_text(texto, encoding="utf-8")

                def avisar(parada, e=e, vistas=vistas, f=f, ordenes=ordenes, esperadas=esperadas):
                    m = parada["pila"][0]
                    vistas.append((m["funcion"] if m["ruta"] == f else "s", m["linea"]))
                    if len(vistas) == len(esperadas) - 1:
                        pathlib.Path(f).write_text("% nota\n" + texto, encoding="utf-8")
                        os.utime(f, (1e9, 1e9))
                        e.depurador.fijar_puntos([[f, [5]]])
                    e.depurador.encargar(ordenes[min(len(vistas), len(ordenes)) - 1])

                e.ejecutar_script("g = @suma;\nr = g(1);", s)
                e.avisar_parada = lambda parada, e=e: e.depurador.encargar("continuar")
                e.ejecutar_script("g = @suma;\nr = g(1);", s, None, [[f, [4]]])
                e.avisar_parada = avisar
                e.ejecutar_script(guion, s, None, [[f, [4]], [s, [1]]])
            obtenidas.append((vistas, esperadas))
        return comprobar(all(vistas == esperadas for vistas, esperadas in obtenidas), obtenidas)

    def cambiar_los_puntos_de_un_archivo_guardado_en_la_parada_surte_efecto():
        texto = "function y = suma(x)\n  y = x;\n  y = y + 1;\n  y = y * 2;\nend\n"
        obtenidas = []
        # Texto que se guarda en la primera parada, puntos numerados en él y líneas donde se detiene el texto cargado.
        for guardado, puntos, esperadas in ((texto, [3], [2, 3, 3]), (texto, [], [2]), ("% nota\n" + texto, [1, 4], [2, 3, 3])):
            e, vistas = Espacio(), []
            with tempfile.TemporaryDirectory() as carpeta:
                f = os.path.join(carpeta, "suma.m")
                pathlib.Path(f).write_text(texto, encoding="utf-8")

                def avisar(parada, e=e, vistas=vistas, f=f, guardado=guardado, puntos=puntos):
                    vistas.append(parada["pila"][0]["linea"])
                    if len(vistas) == 1:
                        pathlib.Path(f).write_text(guardado, encoding="utf-8")
                        os.utime(f, (1e9, 1e9))
                        e.depurador.fijar_puntos([[f, puntos]])
                    e.depurador.encargar("continuar")

                e.avisar_parada = avisar
                e.ejecutar_script("for k = 1:2\n  r = suma(1);\nend", os.path.join(carpeta, "s.m"), None, [[f, [2]]])
            obtenidas.append((vistas, esperadas))
        return comprobar(all(vistas == esperadas for vistas, esperadas in obtenidas), obtenidas)

    def un_archivo_muy_editado_en_la_parada_se_compara_una_vez():
        # Líneas muy repetidas y una de cada seis renombrada, como tras «Reemplazar todo».
        texto = "for k = 1:3\n  if total > 0\n    total = total + 1;\n  end\nend\n\n" * 500
        depurador = Espacio().depurador
        with tempfile.TemporaryDirectory() as carpeta:
            f = os.path.join(carpeta, "largo.m")
            pathlib.Path(f).write_text(texto, encoding="utf-8")
            fuente = traductor.Fuente(f, texto, frozenset(range(1, 3001)), os.stat(f).st_mtime_ns)
            pathlib.Path(f).write_text("% nota\n" + texto.replace("total", "suma"), encoding="utf-8")
            os.utime(f, (1e9, 1e9))
            with mock.patch.object(depurador_m, "_traslado", wraps=depurador_m._traslado) as comparar:
                inicio = time.perf_counter()
                # La línea 3 del texto guardado ha cambiado; la 2999 sigue siendo la 2998 del cargado.
                depurador.iniciar([[f, [3, 2999]]])
                situados = [depurador.situar(fuente)]
                depurador.fijar_puntos([[f, [3, 2999]]])
                situados.append(depurador.situar(fuente))
                segundos = time.perf_counter() - inicio
        # El margen es amplio: la comparación cúbica tarda más de diez segundos.
        return comprobar(situados == [{2998}] * 2 and comparar.call_count == 1 and segundos < 5, [situados, comparar.call_count, segundos])

    def los_puntos_siguen_a_su_linea_entre_varias_ediciones():
        bloque = "if y > 1\n  y = y * 2;\nend\n"
        texto = "y = x;\nz = 1;\nq = 0;\nq = 0;\nw = 1;\n" + bloque
        # Textos que se guardan uno tras otro, puntos numerados en cada uno y líneas del texto cargado que les corresponden.
        guardados = [("% nota\n" + texto + bloque.replace("1", "5"), [8], {7}),
                     (texto.replace("y = x", "y = 2 * x").replace("z = 1", "z = 2").replace("w = 1", "w = 2"), [1, 3, 4, 7], {3, 4, 7}),
                     ("% a\n% b\n" + texto.replace("z = 1", "z = 3"), [4, 9], {7}),
                     (texto, [2, 8], {2, 8})]
        depurador, situados = Espacio().depurador, []
        with tempfile.TemporaryDirectory() as carpeta:
            f = os.path.join(carpeta, "varias.m")
            pathlib.Path(f).write_text(texto, encoding="utf-8")
            fuente = traductor.Fuente(f, texto, frozenset(range(1, 9)), os.stat(f).st_mtime_ns)
            for k, (guardado, puntos, _) in enumerate(guardados):
                pathlib.Path(f).write_text(guardado, encoding="utf-8")
                os.utime(f, (1e9 + k, 1e9 + k))
                depurador.iniciar([[f, puntos]])
                situados.append(set(depurador.situar(fuente)))
        return comprobar(situados == [esperadas for _, _, esperadas in guardados], situados)

    def cancelar_alcanza_a_una_peticion_que_aun_no_se_ha_recogido():
        # Las dos líneas llegan juntas: `cancelar` se lee antes de que el hilo de trabajo recoja la primera.
        peticiones = [{"id": 1, "metodo": "ejecutar_script", "params": {"codigo": "while true, q = 1; end", "lenguaje": "matlab"}}, {"id": 2, "metodo": "cancelar", "params": {"peticion": 1}}]
        with subprocess.Popen([sys.executable, "-u", "-m", "heliora.servidor"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd=os.path.dirname(os.path.abspath(__file__)), text=True, encoding="utf-8") as p:
            limite = threading.Timer(60, p.kill)
            limite.start()
            p.stdin.write("".join(json.dumps(x) + "\n" for x in peticiones))
            p.stdin.flush()
            r = next((x for x in map(json.loads, p.stdout) if x.get("id") == 1), None)
            limite.cancel()
            p.kill()
        return comprobar(r is not None and "Detenido por el usuario" in json.dumps(r, ensure_ascii=False), r)

    def cancelar_no_alcanza_a_la_peticion_siguiente():
        ordenes, motor = [], mock.Mock()
        motor.espacio.depurador.encargar = ordenes.append
        interrumpida = False
        servidor.CANCELAR.clear()
        with mock.patch.dict(servidor.EN_CURSO, id=2, hilo=threading.get_ident()), mock.patch.object(servidor, "ESPERA_INTERRUPCION", 0):
            try:
                servidor._cancelar(motor, queue.Queue(), 1)
                time.sleep(0.1)
            except KeyboardInterrupt:
                interrumpida = True
        return comprobar(not interrumpida and not ordenes and not servidor.CANCELAR.is_set(), [interrumpida, ordenes])

    def una_segunda_ejecucion_vuelve_a_detenerse():
        pilas = depurar("x = doble(1);", {"doble": [3]}, repetir=2)[0]
        return comprobar(len(pilas) == 2, pilas)

    return [(f.__name__, f) for f in (
        el_corpus_da_lo_mismo_con_marcas, la_rama_que_no_se_ejecuta_no_detiene, un_punto_sin_sentencia_pasa_a_la_siguiente,
        los_bucles_detienen_una_vez_en_la_cabecera, una_linea_compartida_con_un_end_detiene_una_vez,
        ejecutar_un_fragmento_de_un_archivo_no_quita_sus_puntos, paso_entrar_y_salir, un_punto_en_otro_archivo_tambien_por_manejador,
        el_paso_en_una_funcion_recursiva_no_baja_de_nivel, se_ven_y_se_cambian_las_variables_del_marco,
        la_consola_llama_a_las_funciones_locales, la_salida_y_las_figuras_llegan_en_la_parada,
        detener_conserva_las_variables_y_no_lo_captura_try, un_error_tras_la_parada_conserva_su_linea,
        los_puntos_se_pueden_cambiar_en_la_parada, sin_puntos_no_hay_marcas, un_manejador_con_marcas_no_detiene_sin_puntos,
        una_interrupcion_al_preparar_la_parada_devuelve_el_espacio, lo_que_llega_tras_la_orden_se_contesta_dentro_de_la_parada,
        borrar_una_local_no_toca_los_archivos_del_proyecto, una_funcion_de_otro_script_conserva_su_archivo,
        guardar_un_archivo_en_la_parada_no_descoloca_sus_puntos, guardar_un_archivo_ya_cargado_no_descoloca_sus_puntos,
        cambiar_los_puntos_de_un_archivo_guardado_en_la_parada_surte_efecto,
        un_archivo_muy_editado_en_la_parada_se_compara_una_vez,
        los_puntos_siguen_a_su_linea_entre_varias_ediciones,
        cancelar_alcanza_a_una_peticion_que_aun_no_se_ha_recogido,
        cancelar_no_alcanza_a_la_peticion_siguiente, una_segunda_ejecucion_vuelve_a_detenerse)]


def evaluar_depuracion(detalle):
    """Ejecuta las comprobaciones del depurador. Devuelve (pasan, total)."""
    return _correr("Depuracion", _depuracion(), detalle)


_ESPERA = "function y = espera(s)\n  tic;\n  while toc < s\n  end\n  y = corta(s);\nend\nfunction y = corta(s)\n  y = s;\nend\n"


class _RelojVirtual:
    """Sustituto del módulo `time` que avanza un tick por lectura: la carga del equipo no altera las medidas."""

    def __init__(self):
        self.ahora = 0.0

    def perf_counter(self):
        """Instante actual, un tick después de la lectura anterior."""
        self.ahora += 1e-5
        return self.ahora

    def sleep(self, segundos):
        """Adelanta el reloj sin esperar."""
        self.ahora += segundos


def _perfil():
    """Comprobaciones del perfilador con esperas de duración conocida."""
    reloj = _RelojVirtual()

    def perfilar(codigo, perfilar=True, espacio=None, puntos=(), **archivos):
        """Ejecuta un script que puede llamar a `espera(s)` y a otros `archivos`, por nombre y texto.

        Devuelve el resultado y `{función: (datos, líneas)}`.
        """
        with tempfile.TemporaryDirectory() as carpeta:
            for nombre, texto in {"espera": _ESPERA, **archivos}.items():
                archivo = pathlib.Path(carpeta, nombre + ".m")
                archivo.write_text(texto, encoding="utf-8")
                # Windows retiene a veces unas décimas la primera lectura de un archivo nuevo: que no caiga en la medida.
                archivo.read_text(encoding="utf-8")
            ruta = os.path.join(carpeta, "guion.m")
            r = (espacio or Espacio()).ejecutar_script(codigo, ruta, None, [[ruta, list(puntos)]] if puntos else [], perfilar)
        funciones = r.get("perfil", {}).get("funciones", [])
        return r, {f["nombre"]: (f, {x["linea"]: x for x in f["lineas"]}) for f in funciones}

    def comprobar(condicion, datos):
        return None if condicion else json.dumps(datos, default=str)[:600]

    def cerca(valor, esperado):
        # Una espera activa nunca dura menos; el margen superior absorbe los ticks de las marcas.
        return esperado - 1e-3 <= valor <= esperado * 1.05 + 1e-3

    def el_total_cuadra_con_el_tiempo_medido():
        r, f = perfilar("t0 = tic;\nfor k = 1:3\n  a = espera(0.04);\nend\nb = espera(0.06) + espera(0.02);\nmedido = toc(t0);", espacio=(e := Espacio()))
        lineas, total = f["guion.m"][1], r["perfil"]["total"]
        propios = sum(x[0]["propio"] for x in f.values())
        return comprobar(abs(total - e.ns["medido"]) < 0.01 and abs(propios - total) < 1e-6 and abs(sum(x["tiempo"] for x in lineas.values()) - total) < 1e-3
                         and cerca(lineas[3]["tiempo"], 0.12) and cerca(lineas[5]["tiempo"], 0.08), [total, e.ns["medido"], propios, lineas])

    def pasadas_llamadas_y_texto():
        _, f = perfilar("for k = 1:4\n  if k > 2\n    a = espera(0);\n  end\nend\nk = 0;\nwhile k < 3\n  k = k + 1;\nend")
        lineas = f["guion.m"][1]
        return comprobar({n: x["pasadas"] for n, x in lineas.items()} == {1: 1, 2: 4, 3: 2, 6: 1, 7: 4, 8: 3} and lineas[3]["texto"] == "a = espera(0);"
                         and f["espera"][0]["llamadas"] == 2 and f["corta"][0]["llamadas"] == 2, lineas)

    def el_tiempo_propio_excluye_las_llamadas():
        _, f = perfilar("a = espera(0.05);")
        return comprobar(f["guion.m"][0]["propio"] < 0.02 and cerca(f["guion.m"][0]["total"], 0.05) and cerca(f["espera"][0]["propio"], 0.05), f)

    def la_recursion_no_cuenta_dos_veces():
        r, f = perfilar("a = fac(4);\nfunction y = fac(n)\n  b = espera(0.02);\n  if n < 2\n    y = 1;\n  else\n    y = n*fac(n - 1);\n  end\nend")
        fac = f["fac"]
        return comprobar(fac[0]["llamadas"] == 4 and cerca(fac[0]["total"], 0.08) and cerca(fac[1][7]["tiempo"], 0.06) and fac[0]["total"] <= r["perfil"]["total"], fac)

    def la_condicion_de_un_while_se_mide_en_su_linea():
        _, f = perfilar("k = 0;\nwhile espera(0.02) + k < 3\n  k = k + 1;\nend")
        lineas = f["guion.m"][1]
        return comprobar(cerca(lineas[2]["tiempo"], 0.08) and lineas[3]["tiempo"] < 0.01, lineas)

    def cada_sentencia_se_mide_en_su_linea_aunque_la_comparta():
        def medidas(codigo):
            return {n: (x["pasadas"], round(x["tiempo"], 2)) for n, x in perfilar(codigo)[1]["guion.m"][1].items()}

        r = [medidas(c) for c in (
            "for k = 1:3, a = espera(0.02);\n  b = k; end", "k = 0;\nwhile k < 3\n  k = k + 1; end, a = espera(0.02);",
            "a = 0;\nif a\n  b = 1; end, a = espera(0.02);", "a = 1;\nif a\n  b = 1; end, a = espera(0.02);",
            "try, error('x');\n  a = 1; catch, a = espera(0.02); end, a = espera(0.02);")]
        return comprobar(r == [{1: (3, 0.06), 2: (3, 0.0)}, {1: (1, 0.0), 2: (4, 0.0), 3: (4, 0.02)}, {1: (1, 0.0), 2: (1, 0.0), 3: (1, 0.02)},
                               {1: (1, 0.0), 2: (1, 0.0), 3: (1, 0.02)}, {1: (1, 0.0), 2: (1, 0.04)}], r)

    def profile_on_y_off_acotan_la_medida():
        r, f = perfilar("a = espera(0.03);\nprofile on\nb = espera(0.05);\nprofile off\nc = espera(0.03);\nprofile viewer", perfilar=False)
        return comprobar(cerca(r["perfil"]["total"], 0.05) and f["espera"][0]["llamadas"] == 1 and sorted(f["guion.m"][1]) == [3, 4], [r["error"], r["perfil"]])

    def se_acumula_entre_ordenes_de_la_consola():
        e = Espacio()
        with tempfile.TemporaryDirectory() as carpeta:
            with open(os.path.join(carpeta, "espera.m"), "w", encoding="utf-8") as f:
                f.write(_ESPERA)
            e.evaluar(f"cd('{carpeta}')", "matlab")
            r = [e.evaluar(c, "matlab") for c in ("profile on", "a = espera(0);", "a = espera(0);", "profile viewer", "a = espera(0);", "profile viewer", "profile clear", "profile viewer")]
            e.evaluar("cd('..')", "matlab")
        llamadas = [{f["nombre"]: f["llamadas"] for f in x["perfil"]["funciones"]}.get("espera") if "perfil" in x else None for x in r]
        return comprobar(llamadas == [None, None, None, 2, None, 2, None, None] and r[-1]["perfil"]["funciones"] == [], llamadas)

    def un_error_cierra_la_medida():
        e = Espacio()
        r, _ = perfilar("a = espera(0.02);\nb = noexiste(1);", espacio=e)
        _, g = perfilar("a = 1;", espacio=e)
        return comprobar(r["error_linea"] == 2 and cerca(r["perfil"]["total"], 0.02) and not e.matlab.perfilador.activo and list(g) == ["guion.m"], r)

    def una_interrupcion_en_cualquier_punto_deja_la_medida_en_orden():
        # El bucle casi solo ejecuta marcas: la interrupción cae a menudo dentro del propio perfilador.
        codigo = "k = 0;\nwhile true\n  k = f(k);\nend\nfunction y = f(x)\n  y = x;\nend"
        for i in range(60):
            e, hilo = Espacio(), threading.get_ident()
            e.evaluar("profile on", "matlab")
            t = threading.Timer(0.01 + i * 1.7e-4, ctypes.pythonapi.PyThreadState_SetAsyncExc, (ctypes.c_ulong(hilo), ctypes.py_object(KeyboardInterrupt)))
            t.start()
            r = e.ejecutar_script(codigo, None, "matlab")
            time.sleep(0.03)
            inicio = time.perf_counter()
            e.evaluar("a = 1;", "matlab")
            tras = time.perf_counter() - inicio
            antes = e.matlab.perfilador.total
            v = e.evaluar("profile viewer", "matlab")
            f = next((x for x in v.get("perfil", {}).get("funciones", []) if x["nombre"] == "f"), None)
            if r["error"] != "Detenido por el usuario." or v["error"] or f is None or f["propio"] <= 0 or f["total"] > antes or v["perfil"]["total"] - antes > tras + 0.02:
                return json.dumps([i, r["error"], v, antes, tras], default=str)[:600]
        return None

    def la_recursion_sin_fin_capturada_cuadra():
        r, f = perfilar("try\n  sinfin(1);\ncatch\nend\na = espera(0.02);\nfunction sinfin(n)\n  sinfin(n + 1);\nend")
        total = r["perfil"]["total"]
        return comprobar(r["error"] is None and 0 < f["sinfin"][0]["total"] <= total and abs(sum(x[0]["propio"] for x in f.values()) - total) < 1e-6 and cerca(f["guion.m"][1][5]["tiempo"], 0.02), [r["error"], total, {n: x[0]["total"] for n, x in f.items()}])

    def profile_on_dentro_de_un_archivo_llamado():
        _, f = perfilar("medir", perfilar=False, medir="function medir\n  profile on\n  lenta();\n  profile viewer\nend\nfunction lenta\n  espera(0.03);\nend\n")
        return comprobar({"medir", "lenta", "espera"} <= set(f) and cerca(f["medir"][1][3]["tiempo"], 0.03), f)

    def las_ordenes_de_consola_se_distinguen():
        e = Espacio()
        for c in ("profile on", "a = 1;", "b = 2;", "b = 2;"):
            e.evaluar(c, "matlab")
        r = e.evaluar("profile viewer", "matlab")
        return comprobar({f["nombre"]: f["llamadas"] for f in r["perfil"]["funciones"]} == {"a = 1;": 1, "b = 2;": 2, "profile viewer": 1}, r["perfil"])

    def una_funcion_local_conserva_su_archivo():
        e = Espacio()
        e.evaluar("profile on", "matlab")
        perfilar("g = @local;\nfunction y = local(x)\n  y = x;\nend", perfilar=False, espacio=e)
        e.evaluar("y = g(1);", "matlab")
        r = e.evaluar("profile viewer", "matlab")
        f = next(f for f in r["perfil"]["funciones"] if f["nombre"] == "local")
        return comprobar((f["ruta"] or "").endswith("guion.m") and f["lineas"][0]["texto"] == "y = x;", f)

    def viewer_muestra_lo_medido_hasta_ese_momento():
        f = [perfilar("profile on\na = espera(0);\nprofile viewer\nprofile clear", perfilar=con_boton)[1] for con_boton in (False, True)]
        # Con el botón cuenta también lo que se mida después.
        g = perfilar("a = 1;\nprofile viewer\nprofile resume\nb = espera(0);")[1]
        return comprobar(all("espera" in x for x in (*f, g)), [f, g])

    def cada_version_de_un_archivo_conserva_su_texto():
        e = Espacio()
        e.evaluar("profile on", "matlab")
        for codigo in ("a = 1;\nb = 2;", "\n\nc = 3;"):
            e.ejecutar_script(codigo, "guion.m", "matlab")
        f = e.evaluar("profile viewer", "matlab")["perfil"]["funciones"]
        textos = sorted([x["texto"] for x in g["lineas"]] for g in f if g["nombre"] == "guion.m")
        return comprobar(textos == [["a = 1;", "b = 2;"], ["c = 3;"]], f)

    def detenido(orden_en_parada, orden):
        """Mide un script con un punto donde la ejecución se detiene 0,2 s; devuelve el total y las paradas."""
        e, paradas = Espacio(), []

        def avisar(_):
            paradas.append(1)
            reloj.sleep(0.2)
            if orden_en_parada:
                e.evaluar(orden_en_parada, "matlab")
            e.depurador.encargar(orden)

        e.avisar_parada = avisar
        e.evaluar("profile on", "matlab")
        perfilar("a = 1;\nb = 2;\nc = 3;", perfilar=False, espacio=e, puntos=[2])
        return e.evaluar("profile viewer", "matlab")["perfil"]["total"], len(paradas)

    def la_parada_del_depurador_no_cuenta():
        casos = [detenido(*c) for c in ((None, "continuar"), (None, "detener"), ("profile off", "continuar"), ("profile viewer", "detener"))]
        return comprobar(all(0 < total < 0.1 and n == 1 for total, n in casos), casos)

    def tic_toc_y_timeit():
        ns = {}
        salida = Interprete().ejecutar("t = tic;\nu = tic;\nwhile toc(u) < 0.03\nend\na = toc(t);\ntic\ntoc\nb = timeit(@() pause(0.002), 0);\nc = timeit(@() 1 + 1);", ns)
        return comprobar(ns["a"] >= 0.03 - 1e-3 and salida.startswith("Elapsed time is ") and "ans" not in ns and 0.0019 < ns["b"] and 0 < ns["c"] < ns["b"], [salida, ns])

    def timeit_admite_funciones_sin_salidas():
        ns = {}
        Interprete().ejecutar("a = timeit(@() pause(0.002));\nb = timeit(@nada);\nfunction nada\n  pause(0.002);\nend", ns)
        return comprobar(0.002 <= ns["a"] and 0.002 <= ns["b"], ns)

    def tic_y_toc_sin_parentesis_en_una_anonima():
        ns = {}
        salida = Interprete().ejecutar("g = @() tic;\ntic\npause(0.05);\ng();\na = toc;\nf = @() toc;\nf();\nx = 3;\nh = @() x;\nb = h();", ns)
        return comprobar(ns["a"] < 0.04 and salida.startswith("Elapsed time is ") and ns["b"] == 3, [salida, ns])

    def toc_sin_tic_es_un_error():
        errores = []
        for codigo in ("a = toc;", "t = tic;\ntoc"):
            with mock.patch.object(sistema, "_MARCA_TIC", [None]):
                try:
                    Interprete().ejecutar(codigo, {})
                except ErrorMatlab as error:
                    errores.append(error.identificador)
        return comprobar(errores == ["no_definido"] * 2, errores)

    def pause_no_termina_antes_de_tiempo():
        ns = {}
        Interprete().ejecutar("a = zeros(1, 8);\nfor k = 1:8\n  t = tic;\n  pause(0.02 + k/500);\n  a(k) = toc(t) - 0.02 - k/500;\nend\nm = min(a);", ns)
        return comprobar(ns["m"] > -1e-5, ns)

    def sin_carga(prueba):
        """Ejecuta la comprobación con el reloj virtual en el perfilador y en `tic` y `toc`."""
        def con_reloj():
            with mock.patch.object(perfilador, "time", reloj), mock.patch.object(sistema, "time", reloj):
                return prueba()
        return con_reloj

    # La interrupción llega de otro hilo y `timeit` repite hasta acumular tiempo: necesitan el reloj real, igual que `pause`.
    reales = (una_interrupcion_en_cualquier_punto_deja_la_medida_en_orden, tic_toc_y_timeit, timeit_admite_funciones_sin_salidas,
              tic_y_toc_sin_parentesis_en_una_anonima, pause_no_termina_antes_de_tiempo)
    return [(f.__name__, f if f in reales else sin_carga(f)) for f in (
        el_total_cuadra_con_el_tiempo_medido, pasadas_llamadas_y_texto, el_tiempo_propio_excluye_las_llamadas, la_recursion_no_cuenta_dos_veces,
        la_condicion_de_un_while_se_mide_en_su_linea, cada_sentencia_se_mide_en_su_linea_aunque_la_comparta, profile_on_y_off_acotan_la_medida, se_acumula_entre_ordenes_de_la_consola,
        un_error_cierra_la_medida, una_interrupcion_en_cualquier_punto_deja_la_medida_en_orden, la_recursion_sin_fin_capturada_cuadra,
        profile_on_dentro_de_un_archivo_llamado, las_ordenes_de_consola_se_distinguen, una_funcion_local_conserva_su_archivo,
        viewer_muestra_lo_medido_hasta_ese_momento, cada_version_de_un_archivo_conserva_su_texto, la_parada_del_depurador_no_cuenta,
        tic_toc_y_timeit, timeit_admite_funciones_sin_salidas, tic_y_toc_sin_parentesis_en_una_anonima, toc_sin_tic_es_un_error,
        pause_no_termina_antes_de_tiempo)]


def evaluar_perfil(detalle):
    """Ejecuta las comprobaciones del perfilador. Devuelve (pasan, total)."""
    return _correr("Perfil", _perfil(), detalle)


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
                    Interprete().ejecutar(f"rng(1); A = {literal}; B = {expresion};", ns)
                    esperado = json.dumps(volcar(ns["B"]), sort_keys=True)
                    Interprete().ejecutar(f"rng(1); A = {literal}; B = {expresion};", ns)
                    repetido = json.dumps(volcar(ns["B"]), sort_keys=True)
                    Interprete().ejecutar(f"rng(1); A = {literal}; {preparar} B = {expresion}; {mutar}", ns)
                    obtenido = json.dumps(volcar(ns["B"]), sort_keys=True)
                except (ErrorMatlab, TypeError, KeyError):
                    continue
                probadas.add(funcion)
                # Una función que depende del reloj (tic, toc) no admite comparar el resultado.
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
        for evaluar in (evaluar_frontera, evaluar_memoria, evaluar_graficas, evaluar_escritorio, evaluar_simulacion, evaluar_depuracion,
                        evaluar_perfil):
            bien, total = evaluar(args.detalle)
            completo = completo and bien == total
    if args.rendimiento:
        medir_rendimiento()
    sys.exit(0 if completo else 1)


if __name__ == "__main__":
    main()
