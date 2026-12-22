"""Casos MATLAB de la familia graficas: lo observable desde el lenguaje, sin dibujar."""
from heliora.validacion.matlab_casos import Caso

CASOS = [
    Caso("graficas: figure devuelve el numero", "graficas", "a = figure; b = figure; c = gcf; ok = b == a + 1 && c == b;", octave=False),
    Caso("graficas: hold y ishold", "graficas", "a = ishold; hold on; b = ishold; hold off; c = ishold; ok = ~a && b && ~c;", octave=False),
    Caso("graficas: close all sin figuras", "graficas", "close all; ok = true;", octave=False),
    Caso("graficas: salida de xlim", "graficas", "plot(1:3); xlim([0 4]); ok = isequal(xlim, [0 4]);", octave=False),
    Caso("graficas: plot sin argumentos", "graficas", "plot();", error=("tipo", 1), octave=False),
]
