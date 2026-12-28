"""Casos de compatibilidad MATLAB de la biblioteca y las gráficas, un módulo por familia.

Cada módulo `<familia>.py` define su lista `CASOS` y tiene al lado `<familia>.json` con las referencias de
GNU Octave, generadas con `python oraculo/oraculo.py heliora/validacion/casos_matlab/<familia>.py
heliora/validacion/casos_matlab/<familia>.json`. Una familia puede definir `PAQUETES`, los paquetes de
Octave que necesitan sus casos.
"""
