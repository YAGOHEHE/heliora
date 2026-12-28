# Validación: cobertura física del mantenimiento preventivo de inversores FV

Generado por `validacion/informe.py` a partir de los resultados **ejecutados** (`salida/*.json`).
Cada fila es un contraste Heliora frente a su valor esperado; [OK] o [REVISAR] según el criterio del encargo.

## Resumen

| Banco | Criterio | Resultado |
|---|---|---|
| [1] ESR del condensador | v = v0 + I·t/C + I·ESR (EDO y DAE) | [OK] |
| [2] Bus DC conmutado | 6/6 comprobaciones | [OK] |
| [3] Módulo IGBT conmutado | 14/14 comprobaciones | [OK] |
| [4] Estimador de Tj a 5 min | 19/19 comprobaciones | [OK] |

## [1] ESR del condensador de bus

Bloque `capacitor` con el parámetro nuevo `ESR` (Ω): `v_p - v_n = v_C + ESR·i`, `C·dv_C/dt = i`. Con ESR = 0 es la
capacidad ideal anterior. Caso: I = 2 A, C = 1 mF, ESR = 50 mΩ, v0 = 1 V, t = 10 ms.

| Solver | Heliora v(10 ms) [V] | Esperado [V] | Error relativo |
|---|---|---|---|
| dopri | 21.100000000 | 21.100000000 | 5.31e-12 |
| dae | 21.100000000 | 21.100000000 | 2.83e-12 |

La prueba de regresión `engine/heliora/validacion/pruebas_condensador.py` añade la descarga RC con ESR
(τ = (R + ESR)·C) y el rechazo de un ESR negativo.

## [2] Bus DC excitado por la conmutación del puente

Fuente 1100 V con Z serie 10 mΩ, inversor conmutado SPWM m = 0.8 a 5000 Hz, carga RL trifásica (1 Ω, 1 mH). Rizado en el último periodo de 50 Hz.

| a | ESR [mΩ] | C [mF] | V media [V] | Rizado pico a pico [V] | Rizado RMS [V] |
|---|---|---|---|---|---|
| 0 | 1.00 | 25.00 | 1097.6203 | 0.8317 | 0.1940 |
| 0.25 | 1.25 | 23.75 | 1097.6204 | 0.9207 | 0.2261 |
| 0.5 | 1.50 | 22.50 | 1097.6205 | 1.0076 | 0.2580 |
| 0.75 | 1.75 | 21.25 | 1097.6205 | 1.0930 | 0.2895 |
| 1 | 2.00 | 20.00 | 1097.6206 | 1.1772 | 0.3202 |

- [OK] El rizado pico a pico crece de forma monótona con a: 0.8317 → 1.1772 V
- [OK] El rizado RMS crece de forma monótona con a
- [OK] a=0.25: tensión media igual a la del condensador nuevo: Heliora 1097.62 V | esperado 1097.62 V | error 0.0000 % (tol 0.01 %)
- [OK] a=0.5: tensión media igual a la del condensador nuevo: Heliora 1097.62 V | esperado 1097.62 V | error 0.0000 % (tol 0.01 %)
- [OK] a=0.75: tensión media igual a la del condensador nuevo: Heliora 1097.62 V | esperado 1097.62 V | error 0.0000 % (tol 0.01 %)
- [OK] a=1: tensión media igual a la del condensador nuevo: Heliora 1097.62 V | esperado 1097.62 V | error 0.0000 % (tol 0.01 %)

Vale la tendencia, no el valor absoluto: la carga es un banco, no la planta.

## [3] Módulo IGBT conmutado y envejecido

Troceador desde 1089 V, ~1000 A, f_sw = 2000 Hz, D = 0.5; cápsula fijada a 45 °C; red Foster nativa del IGBT por «th».
`Vf` del encargo (IGBT de Simulink) = `Vce0` del IGBT de Heliora.

| a | Vce0 [V] | ΣRth [K/W] | Vce(sat) [V] | P total [W] | P conducción [W] | Tj medio [°C] | T_case + P·ΣRth [°C] | Error |
|---|---|---|---|---|---|---|---|---|
| 0 | 0.800 | 0.0250 | 2.5236 | 2139.2 | 1257.6 | 98.312 | 98.480 | 0.1708 % |
| 0.25 | 0.900 | 0.0281 | 2.7282 | 2271.3 | 1359.3 | 108.897 | 108.879 | 0.0166 % |
| 0.5 | 1.000 | 0.0312 | 2.9384 | 2407.4 | 1463.7 | 120.008 | 120.232 | 0.1868 % |
| 0.75 | 1.100 | 0.0344 | 3.1627 | 2554.8 | 1575.1 | 132.563 | 132.821 | 0.1944 % |
| 1 | 1.200 | 0.0375 | 3.4013 | 2713.5 | 1693.6 | 146.596 | 146.755 | 0.1085 % |

- [OK] Vce(sat) crece de forma monótona con a
- [OK] Las pérdidas crecen de forma monótona con a
- [OK] Tj crece de forma monótona con a
- [OK] Tj cruza la alarma de 125 °C dentro del barrido: Tj(a=0) = 98.3 °C, Tj(a=1) = 146.6 °C
- [OK] a=0: Tj medio frente a T_case + P·ΣRth: Heliora 98.3117 °C | esperado 98.4799 °C | error 0.1708 % (tol 1 %)
- [OK] a=0: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms): +0.0003 K
- [OK] a=0.25: Tj medio frente a T_case + P·ΣRth: Heliora 108.897 °C | esperado 108.879 °C | error 0.0166 % (tol 1 %)
- [OK] a=0.25: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms): +0.0012 K
- [OK] a=0.5: Tj medio frente a T_case + P·ΣRth: Heliora 120.008 °C | esperado 120.232 °C | error 0.1868 % (tol 1 %)
- [OK] a=0.5: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms): +0.0034 K
- [OK] a=0.75: Tj medio frente a T_case + P·ΣRth: Heliora 132.563 °C | esperado 132.821 °C | error 0.1944 % (tol 1 %)
- [OK] a=0.75: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms): +0.0085 K
- [OK] a=1: Tj medio frente a T_case + P·ΣRth: Heliora 146.596 °C | esperado 146.755 °C | error 0.1085 % (tol 1 %)
- [OK] a=1: régimen alcanzado (la media de Tj cambia < 0.1 K entre las dos últimas ventanas de 50 ms): +0.0189 K

### Pérdidas de conmutación del bloque `igbt`

El bloque suma cada energía de conmutación con la tensión **bloqueada** del lado apagado del evento, la misma
regla que el inversor conmutado aplica con la tensión de bus:

- encendido del IGBT: `Eon·(|i_después|/I_ref)^k_i·(|v_antes|/V_ref)`, en la unión del IGBT;
- apagado del IGBT: `Eoff·(|i_antes|/I_ref)^k_i·(|v_después|/V_ref)`, en la unión del IGBT;
- recuperación del diodo: `Err·(|i_antes|/I_ref)^k_i·(|v_después|/V_ref)`, en la unión del diodo;

cada una con el factor térmico `1 + a_E·(Tj − T_ref)` si el puerto «th» está conectado. La prueba
`engine/heliora/validacion/pruebas_igbt.py` lo fija contra el cálculo analítico por evento (rama de medio puente
desde 1000 V, 500 A, `k_i` = 1 y 2; criterio de la prueba: error ≤ 0.2 %; mayor error medido: 0.052 %).
La columna «P total − P conducción» de la tabla es la
pérdida de conmutación medida en este banco.

## [4] Estimador de Tj / ΔTj observable a 5 minutos

Red Foster del IGBT (`red_termica_rc`, misma Rth(a) y τ(a) que el banco [3]) alimentada por la pérdida media
retenida 5 min (`retenedor_zoh`, Ts = 300 s) y muestreada cada 300 s (`muestreo`); exporta `Tj_5min` y `dTj_5min`.

### A. Pérdida media del banco [3], T_case = 45 °C

| a | P [W] | Tj a 5 min [°C] | T_case + P·ΣRth [°C] | Error | Tj medio conmutado [3] [°C] | Error | ΔTj [K] |
|---|---|---|---|---|---|---|---|
| 0 | 2139.2 | 98.4799 | 98.4799 | 0.0000 % | 98.3117 | 0.1711 % | 53.480 |
| 0.25 | 2271.3 | 108.8792 | 108.8792 | 0.0000 % | 108.8972 | 0.0166 % | 63.879 |
| 0.5 | 2407.4 | 120.2325 | 120.2325 | 0.0000 % | 120.0078 | 0.1872 % | 75.232 |
| 0.75 | 2554.8 | 132.8209 | 132.8209 | 0.0000 % | 132.5627 | 0.1947 % | 87.821 |
| 1 | 2713.5 | 146.7548 | 146.7548 | 0.0000 % | 146.5955 | 0.1087 % | 101.755 |

### B. Perfil de pérdidas que cambia cada 5 min: peor error relativo 5.57e-14

### C. cal_model_termico

cal_model calibrado (los parámetros de la reproducción validada de OPDENERGY) con la rama del estimador; la cápsula
sigue a `PE_Temp` y P_igbt = F_PE·P_loss/N_IGBT. Peor error relativo de Tj a 5 min frente a
PE_Temp + P_igbt·ΣRth: 5.04e-14.

| Señal | Heliora (1 h) | Simulink | Error |
|---|---|---|---|
| Vdc_N01 | 1089.02 | 1089.02 | 0.0000 % |
| Pac | 2.11202e+06 | 2.11202e+06 | 0.0001 % |
| PE_Temp | 33.8277 | 33.8283 | 0.0016 % |
| CE_Temp | 33.8662 | 33.8664 | 0.0005 % |
| PF1_2_3 | 0.99 | 0.99 | 0.0000 % |

P_loss = 32163 W, P_igbt = 1876.2 W, Tj a 1 h = 80.732 °C.

- [OK] A a=0: Tj a 5 min frente a T_case + P·ΣRth: Heliora 98.4799 °C | esperado 98.4799 °C | error 0.0000 % (tol 1 %)
- [OK] A a=0: Tj a 5 min frente al Tj medio del banco conmutado: Heliora 98.4799 °C | esperado 98.3117 °C | error 0.1711 % (tol 1 %)
- [OK] A a=0.25: Tj a 5 min frente a T_case + P·ΣRth: Heliora 108.879 °C | esperado 108.879 °C | error 0.0000 % (tol 1 %)
- [OK] A a=0.25: Tj a 5 min frente al Tj medio del banco conmutado: Heliora 108.879 °C | esperado 108.897 °C | error 0.0166 % (tol 1 %)
- [OK] A a=0.5: Tj a 5 min frente a T_case + P·ΣRth: Heliora 120.232 °C | esperado 120.232 °C | error 0.0000 % (tol 1 %)
- [OK] A a=0.5: Tj a 5 min frente al Tj medio del banco conmutado: Heliora 120.232 °C | esperado 120.008 °C | error 0.1872 % (tol 1 %)
- [OK] A a=0.75: Tj a 5 min frente a T_case + P·ΣRth: Heliora 132.821 °C | esperado 132.821 °C | error 0.0000 % (tol 1 %)
- [OK] A a=0.75: Tj a 5 min frente al Tj medio del banco conmutado: Heliora 132.821 °C | esperado 132.563 °C | error 0.1947 % (tol 1 %)
- [OK] A a=1: Tj a 5 min frente a T_case + P·ΣRth: Heliora 146.755 °C | esperado 146.755 °C | error 0.0000 % (tol 1 %)
- [OK] A a=1: Tj a 5 min frente al Tj medio del banco conmutado: Heliora 146.755 °C | esperado 146.596 °C | error 0.1087 % (tol 1 %)
- [OK] A: Tj a 5 min crece de forma monótona con a
- [OK] A: Tj a 5 min cruza la alarma de 125 °C: 98.5 → 146.8 °C
- [OK] B: cada muestra de 5 min = T_case + P(ventana anterior)·ΣRth (error <= 1 %): peor error 5.57e-12 %
- [OK] C: Vdc_N01 igual al cal_model de Simulink: Heliora 1089.02  | esperado 1089.02  | error 0.0000 % (tol 1 %)
- [OK] C: Pac igual al cal_model de Simulink: Heliora 2.11202e+06  | esperado 2.11202e+06  | error 0.0001 % (tol 1 %)
- [OK] C: PE_Temp igual al cal_model de Simulink: Heliora 33.8277  | esperado 33.8283  | error 0.0016 % (tol 1 %)
- [OK] C: CE_Temp igual al cal_model de Simulink: Heliora 33.8662  | esperado 33.8664  | error 0.0005 % (tol 1 %)
- [OK] C: PF1_2_3 igual al cal_model de Simulink: Heliora 0.99  | esperado 0.99  | error 0.0000 % (tol 1 %)
- [OK] C: Tj a 5 min = PE_Temp + P_igbt·ΣRth en cada muestra (error <= 1 %): peor error 5.04e-12 %

## Supuestos y pendientes

- **τ Foster del banco** (1/5/15/40 ms, escaladas con 1 + 0.5·a): la tarea solo da Rth0. Solo afectan al
  transitorio; el régimen y la cota a 5 min dependen de ΣRth.
- **N_IGBT = 12** en cal_model_termico: reparto de la pérdida PE entre posiciones IGBT+diodo
  (2 nodos × 6). Hace falta la topología real (puentes en paralelo, reparto IGBT/diodo) para fijar P_igbt.
- Energías de conmutación de referencia del banco: las del bloque por defecto (módulo de 1200 V / 600 A,
  Eon/Eoff de hoja a 600 V, Err estimada; ver MECHANICS.md). Sustituirlas por las del módulo real cambia los valores
  absolutos, no las tendencias.
- El banco del bus DC usa una carga RL de banco (~260 kW), no la planta de 2.1 MW: vale la tendencia.

## Cómo reproducir

Desde la raíz del repositorio, con el entorno del motor:

    .venv\Scripts\python validacion_inversores\validacion\build_bus_dc.py
    .venv\Scripts\python validacion_inversores\validacion\build_igbt.py
    .venv\Scripts\python validacion_inversores\validacion\build_estimador_tj.py
    .venv\Scripts\python validacion_inversores\validacion\informe.py

Cada `build_*` reescribe el diagrama de su carpeta (proyecto abrible en la aplicación), simula headless e imprime
[OK]/[REVISAR]. `build_estimador_tj.py` necesita antes `salida/banco_igbt.json`.
