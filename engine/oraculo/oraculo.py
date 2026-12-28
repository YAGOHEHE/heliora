"""Oráculo de desarrollo: ejecuta los casos MATLAB en GNU Octave y guarda sus resultados.

Octave no se distribuye con la aplicación; solo genera la referencia contra la que se valida el
intérprete propio. Cada caso se ejecuta en un espacio limpio y se anotan sus variables finales en la
forma neutra de `heliora.matlab.volcado`, la salida de texto y el error.

Uso (desde `engine/`):
    python oraculo/oraculo.py heliora/validacion/matlab_casos.py heliora/validacion/matlab_esperado.json
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

import tree_sitter_matlab
from tree_sitter import Language, Parser

AQUI = os.path.dirname(os.path.abspath(__file__))
_PARSER = Parser(Language(tree_sitter_matlab.language()))
_NO_FINITOS = {"NaN": float("nan"), "Inf": float("inf"), "-Inf": float("-inf")}


def buscar_octave():
    """Devuelve la ruta de octave-cli, buscada en el PATH y en las carpetas habituales de Windows."""
    for nombre in ("octave-cli", "octave"):
        if ruta := shutil.which(nombre):
            return ruta
    patrones = [os.path.join(os.environ.get(v, ""), "**", "octave-cli.exe")
                for v in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432")]
    for patron in patrones:
        if halladas := sorted(glob.glob(patron.replace("**", os.path.join("Programs", "GNU Octave", "*", "mingw64", "bin")))
                              + glob.glob(patron.replace("**", os.path.join("GNU Octave", "*", "mingw64", "bin")))):
            return halladas[-1]
    raise FileNotFoundError("No se encuentra octave-cli; indíquese con --octave.")


def cargar_modulo(ruta):
    """Importa un módulo de casos por su ruta: su lista `CASOS` y, si los necesita, los `PAQUETES` de Octave."""
    # Los módulos de familia importan `Caso` del paquete `heliora`, que está junto a esta carpeta.
    motor = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if motor not in sys.path:
        sys.path.insert(0, motor)
    espec = importlib.util.spec_from_file_location("casos_oraculo", ruta)
    modulo = importlib.util.module_from_spec(espec)
    sys.modules[espec.name] = modulo
    espec.loader.exec_module(modulo)
    return modulo


def _escribir(ruta, texto):
    """Escribe un archivo de texto con saltos de línea de Unix."""
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto)


def como_script_octave(codigo, preambulo=""):
    """Antepone las funciones locales al resto del código.

    MATLAB exige las funciones locales al final del script; Octave las define al ejecutarlas, así que
    deben preceder a su primer uso. El `1;` inicial marca el archivo como script y deja `ans`
    definida, por lo que se borra antes del código del caso.
    """
    fuente = codigo.encode()
    funciones = [n for n in _PARSER.parse(fuente).root_node.children if n.type == "function_definition"]
    cuerpo = fuente
    for n in reversed(funciones):
        cuerpo = cuerpo[: n.start_byte] + cuerpo[n.end_byte :]
    partes = [b"1;", preambulo.encode()] + [fuente[n.start_byte : n.end_byte] for n in funciones] + [b"clear ans;", cuerpo]
    return b"\n".join(partes).decode() + "\n"


def _descodificar(volcado):
    """Sustituye las cadenas de los valores no finitos por sus números, en todo el árbol."""
    if isinstance(volcado, dict):
        return {k: _descodificar(v) for k, v in volcado.items()}
    if isinstance(volcado, list):
        return [_descodificar(v) for v in volcado]
    return _NO_FINITOS.get(volcado, volcado) if isinstance(volcado, str) and volcado in _NO_FINITOS else volcado


def ejecutar(casos, octave, paquetes=()):
    """Ejecuta los casos en Octave.

    Args:
        casos: objetos con `nombre` y `codigo`.
        octave: ruta del ejecutable octave-cli.
        paquetes: paquetes de Octave que se cargan antes de los casos.

    Returns:
        dict de nombre de caso a `{"variables", "salida", "error", "id"}`.
    """
    with tempfile.TemporaryDirectory() as carpeta:
        for k, caso in enumerate(casos):
            ruta = ""
            if caso.archivos:
                extra = os.path.join(carpeta, f"ruta_{k:04d}")
                os.mkdir(extra)
                for nombre, texto in caso.archivos.items():
                    _escribir(os.path.join(extra, nombre), texto)
                ruta = f"addpath('{extra.replace(os.sep, '/')}');\n"
            _escribir(os.path.join(carpeta, f"caso_{k:04d}.m"), como_script_octave(caso.codigo, ruta))
        salida = os.path.join(carpeta, "resultados.jsonl")
        carga = "".join(f"pkg load {p}; " for p in paquetes)
        orden = f"{carga}addpath('{AQUI.replace(os.sep, '/')}'); correr('{carpeta.replace(os.sep, '/')}', '{salida.replace(os.sep, '/')}');"
        hecho = subprocess.run([octave, "--no-gui", "--quiet", "--norc", "--eval", orden],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if hecho.returncode != 0 or not os.path.exists(salida):
            raise RuntimeError(f"Octave terminó con código {hecho.returncode}:\n{hecho.stderr[-2000:]}")
        with open(salida, encoding="utf-8") as f:
            lineas = [json.loads(linea) for linea in f if linea.strip()]
    resultados = {}
    for linea in lineas:
        caso = casos[int(linea["caso"].split("_")[1])]
        resultados[caso.nombre] = {
            "variables": {n: _descodificar(v) for n, v in sorted(linea["variables"].items())},
            "salida": linea["salida"].get("texto", ""),
            "error": linea["error"].get("texto", ""),
            "id": linea["id"].get("texto", ""),
        }
    return resultados


def main():
    """Genera el archivo de referencia de un módulo de casos."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("casos", help="módulo Python con la lista CASOS")
    parser.add_argument("destino", help="archivo JSON de referencia que se escribe")
    parser.add_argument("--octave", default=None, help="ruta de octave-cli")
    args = parser.parse_args()
    modulo = cargar_modulo(args.casos)
    casos = [c for c in modulo.CASOS if getattr(c, "octave", True)]
    resultados = ejecutar(casos, args.octave or buscar_octave(), getattr(modulo, "PAQUETES", ()))
    texto = json.dumps(resultados, ensure_ascii=False, indent=1, sort_keys=True)
    # Los avisos de Octave citan rutas de la carpeta personal, y la referencia se publica con el código.
    texto = texto.replace(json.dumps(os.path.expanduser("~"))[1:-1], "~")
    with open(args.destino, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto + "\n")
    print(f"{len(resultados)} casos escritos en {args.destino}")
    for caso in casos:
        fallo_octave = bool(resultados[caso.nombre]["error"])
        if fallo_octave != (caso.error is not None):
            print(f"AVISO {caso.nombre!r}: error anotado {caso.error}, Octave dice {resultados[caso.nombre]['error']!r}")


if __name__ == "__main__":
    main()
