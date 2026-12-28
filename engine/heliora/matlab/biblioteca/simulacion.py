"""Simulación de diagramas de bloques desde MATLAB."""
from __future__ import annotations

import json
import os
import re
import unicodedata

import numpy as np

from heliora.matlab.biblioteca.base import a_texto, matlab
from heliora.matlab.biblioteca.sistema import _avisar, en_carpeta
from heliora.matlab.contexto import ctx
from heliora.matlab.valores import PALABRAS_CLAVE, ErrorMatlab, Estructura, normalizar
from heliora.sim.nucleo import evaluar_numero

# Parámetros de `sim`: clave del solver que sustituyen y si solo actúan con paso fijo (True) o variable (False).
_PARAMETROS = {"starttime": ("t_ini", None), "stoptime": ("t_fin", None), "fixedstep": ("paso", True),
               "maxstep": ("paso_max", False), "reltol": ("rtol", False), "abstol": ("atol", False)}


def _leer_diagrama(modelo):
    """Lee el diagrama `modelo` (con o sin `.json`) de la carpeta de trabajo.

    Raises:
        ErrorMatlab: `no_definido` si el archivo no existe y `tipo` si no contiene un diagrama.
    """
    ruta = en_carpeta(modelo if modelo.lower().endswith(".json") else modelo + ".json")
    if not os.path.isfile(ruta):
        raise ErrorMatlab("no_definido", f"Unable to find model '{modelo}': '{ruta}' does not exist.")
    try:
        with open(ruta, encoding="utf-8-sig") as f:
            diagrama = json.load(f)
    except ValueError as e:
        raise ErrorMatlab("tipo", f"Unable to read model '{modelo}': '{ruta}' is not a valid JSON file.") from e
    # Un JSON de otro tipo (un proyecto, por ejemplo) se simularía como un diagrama vacío, sin error.
    sistema = diagrama.get("sistema") if isinstance(diagrama, dict) else None
    if not isinstance(sistema, dict) or not isinstance(sistema.get("bloques"), list):
        raise ErrorMatlab("tipo", f"'{ruta}' is not a block diagram.")
    return diagrama


def _configuracion(args, metodo):
    """Convierte los pares nombre-valor de `sim` en la configuración del solver `metodo`.

    Raises:
        ErrorMatlab: `faltan_argumentos` si un nombre no tiene valor; `no_admitido` si el parámetro no existe o
            el solver no lo usa; `tipo` si el valor no es un escalar real ni un texto que lo represente;
            `dominio` si un paso o una tolerancia no es positivo.
    """
    if len(args) % 2:
        raise ErrorMatlab("faltan_argumentos", "sim: parameters must be given as name-value pairs.")
    config = {}
    for nombre, valor in zip(args[::2], args[1::2]):
        clave, paso_fijo = _PARAMETROS.get(a_texto(nombre).lower(), (None, None))
        if clave is None:
            raise ErrorMatlab("no_admitido", f"sim: parameter '{nombre}' is not supported.")
        # Un parámetro sin efecto daría el mismo resultado sin avisar, y un estudio de convergencia lo creería bueno.
        if paso_fijo is not None and paso_fijo != (metodo in ("euler", "rk4")):
            raise ErrorMatlab("no_admitido", f"sim: '{nombre}' has no effect with the solver of this model ('{metodo}').")
        if type(valor) is str:
            try:
                valor = normalizar(evaluar_numero(valor, ctx.pila_espacios[0]))
            except (ValueError, SyntaxError) as e:
                raise ErrorMatlab("tipo", f"sim: invalid value '{valor}' for '{nombre}': {e}") from e
        if type(valor) is not float:
            raise ErrorMatlab("tipo", f"sim: the value of '{nombre}' must be a real scalar.")
        if clave not in ("t_ini", "t_fin") and not valor > 0:
            raise ErrorMatlab("dominio", f"sim: the value of '{nombre}' must be positive.")
        config[clave] = valor
    return config


def _campo(nombre, usados):
    """Nombre de campo MATLAB para una señal: ASCII, sin repetir y de 63 caracteres como máximo."""
    ascii_ = unicodedata.normalize("NFKD", nombre.strip()).encode("ascii", "ignore").decode()
    base = re.sub(r"\W", "_", ascii_)
    if not base[:1].isalpha() or base in PALABRAS_CLAVE:
        base = "x" + base
    campo, k = base[:63], 1
    while campo in usados:
        k += 1
        campo = f"{base[:63 - len(f'_{k}')]}_{k}"
    return campo


@matlab("sim")
def sim(modelo, *args):
    """Simula el diagrama `modelo`.json de la carpeta de trabajo con las variables del espacio de trabajo base.

    Lee el archivo guardado: los cambios sin guardar del editor de bloques no se tienen en cuenta. Los avisos
    de la simulación se escriben como `warning`.

    Args:
        modelo: nombre o ruta del diagrama, con o sin la extensión `.json`.
        args: pares nombre-valor que sustituyen la configuración guardada: `StartTime`, `StopTime`, `FixedStep`,
            `MaxStep`, `RelTol` y `AbsTol`.

    Returns:
        Estructura con un campo por osciloscopio y por bloque «Exportar a espacio», cada uno con `Time` (N×1) y
        `Data` (N×señales), como las `timeseries` de Simulink.

    Raises:
        ErrorMatlab: `no_definido` si el modelo no existe, `tipo` si no es un diagrama, `simulacion` si no se
            puede simular, y los de `_configuracion` si un parámetro no es válido.
    """
    from heliora.sim.diagrama import simular

    modelo = a_texto(modelo)
    diagrama = _leer_diagrama(modelo)
    config = _configuracion(args, (diagrama.get("solver") or {}).get("metodo", "dopri"))
    try:
        # Como en Simulink, el modelo ve el espacio base aunque `sim` se llame desde una función.
        r = simular(diagrama, ctx.pila_espacios[0], config=config)
    except Exception as e:
        raise ErrorMatlab("simulacion", f"Error simulating '{modelo}': {e}") from e
    for aviso in r["avisos"]:
        _avisar("Heliora:sim", aviso)
    salida = Estructura()
    for s in r["senales"]:
        nombre = str(r["modelo"].instancias[s["bloque"]].p["variable"]) if s["exportado"] else s["etiqueta"]
        n = len(s["t"])
        datos = np.column_stack(s["trazas"]) if s["trazas"] else np.zeros((n, 0))
        salida[_campo(nombre, salida)] = Estructura(Time=normalizar(np.array(s["t"], dtype=float).reshape(n, 1)),
                                                    Data=normalizar(datos))
    return salida
