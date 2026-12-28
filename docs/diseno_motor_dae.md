# Diseño: motor acausal multidominio con DAE (Fase 5 del encargo)

Estado (2026-12-28): **construido como solver opcional «dae»** en la rama `motor-dae`. El motor de
siempre sigue siendo el de por defecto. La sección 0 describe lo construido y en qué se aparta de la
propuesta; las secciones 1 a 6 son la propuesta original, que se conserva como contexto.

## 0. Lo construido

| Parte | Cómo quedó | Archivo |
|---|---|---|
| Formulación | `F(t, y, ẏ) = 0` con `y = [x; z]`: estados del diagrama y tensiones/corrientes de la red, resueltos juntos | `sim/dae.py` |
| Almacenes | Cada elemento declara en `estados_en_rama()` qué estado fija qué rama de tensión. En modo DAE esa rama pasa a ser `d(fila·z)/dt = derivada del estado`; el estado se reconstruye de z. No hubo que reescribir ningún elemento (adaptador genérico) | `sim/circuito.py` y 10 clases de `lib/` |
| Solver | BDF de paso variable, orden 1 y 2 (A-estable, el de los simuladores de circuitos), en lugar de orden variable 1-5 | `sim/dae.py` |
| Newton | Jacobiano ∂F/∂y por diferencias finitas, agrupando columnas sin filas comunes (Curtis-Powell-Reid), uno por combinación de interruptores, corregido con Broyden en cada iteración; ∂F/∂ẏ es constante y exacta | `sim/dae.py` |
| Álgebra lineal | LU **densa** (`scipy.linalg.lu_factor`), no `splu`: el Jacobiano se guarda como matriz completa. Newton **sin búsqueda lineal**: como mucho 5 iteraciones; si no converge se recalcula el Jacobiano y, si tampoco, el paso se divide por 4 | `sim/dae.py` |
| Diagnóstico de singularidad | No hay análisis estructural ni de rango. Un pivote nulo o no finito solo descarta la factorización, y tras 12 fallos seguidos o en el paso mínimo se da un error genérico («no converge… incógnita sin ecuación») que no nombra bloques. Sin almacenes, una red singular da «no tiene solución única»; con algún condensador o inercia la red se aproxima por mínimos cuadrados y, por ejemplo, dos fuentes de tensión en paralelo acaban en el error genérico. Los nodos que solo unen corrientes impuestas sí se nombran en un aviso (ver más abajo) | `sim/dae.py`, `sim/circuito.py` |
| Cruces por cero | El instante se localiza sobre la interpolación del paso: parábola si es de orden 2, recta si es de orden 1. En curvas suaves dominadas por el error global el instante no mejora con la parábola, porque el error de la recta compensaba en parte el de la solución: en un RC con comparador y rtol = 1e-6 la mediana pasa de 3.4e-9 a 2.1e-8 s, con un error de interpolación que baja de 1.8e-8 a 4.5e-11 s | `sim/dae.py` |
| Error | Estimación de Milne (predictor frente a corrector, con la constante de BDF2 de paso variable) solo sobre las incógnitas diferenciales: las algebraicas, también las de índice 2 (par del engranaje entre dos inercias), quedan fuera | `sim/dae.py` |
| Condiciones iniciales y conmutaciones | La red se resuelve con los almacenes fijados. Si dos almacenes unidos rígidamente tienen valores incompatibles, se proyectan minimizando Σ C_i·(valor - fijado)² con el resto de la red como restricción: conserva la carga, el momento angular referido al eje o el calor, y se avisa | `Red.consistente`, `Red._proyectar` |
| Reducción de índice (Pantelides) | No hizo falta: BDF resuelve el caso de índice 2 del engranaje (comprobado contra la solución analítica) | — |
| Interfaz | Opción «DAE (BDF implícito)» en el panel del solver | `src/bloques.rs` |

Verificado (banco `pruebas_dae.py`): dos condensadores en paralelo y dos inercias en el mismo eje o
por un engranaje, que el motor de siempre rechaza, contra su solución analítica; proyección que
conserva la carga y el momento angular; acuerdo con Dormand-Prince en el RC y en el arranque del motor
de inducción (diferencia relativa < 1e-3). También el índice 2 con par senoidal y rozamiento (el error
de velocidad baja al apretar rtol), la constante de error con pasos desiguales, el instante de un cruce por
cero, la unión en serie de dos bobinas con corrientes iniciales distintas a través de un amperímetro, y los
casos con 10 Ω a tierra: tres bobinas en serie, una máquina en red infinita y dos fuentes de corriente en serie.

**Bobinas en serie.** La proyección de `Red._proyectar` solo cubre los almacenes que son ramas de tensión
(condensadores, inercias, capacidades térmicas). La unión directa de dos bobinas no tiene tensión definida y
recibe 10 Ω a tierra en todos los solvers, con un aviso que nombra los elementos. Esa resistencia altera el
resultado: con 10 V, 0,1 H, 0,3 H y 10 Ω en serie, la fuente entrega 2 A en lugar de 1 A (medido). Lo correcto es
sustituir las bobinas por una sola de inductancia L1 + L2.

- En modo DAE, un amperímetro en la unión evita los 10 Ω: el primer paso implícito iguala las corrientes
  conservando el flujo, i = (L1·i1 + L2·i2)/(L1 + L2). La muestra de t = 0 es anterior a la igualación. Con tres o
  más bobinas y una sola precargada, el arranque puede no converger (entre 18 y 30 de cada 80 redes, medido).
  Con dos fuentes de corriente distintas la red no tiene solución: la simulación termina con una tensión del orden de
  ΔI/GMIN y no se avisa.
- Se probó a omitir los 10 Ω en modo DAE y se descartó. Con tres o más bobinas el arranque fallaba igual, y tras una
  conmutación la tensión de la unión registraba muestras falsas de ΔI/GMIN, hasta millones de voltios, que disparan
  relés y comparadores. Para admitir la unión directa habría que reducir las bobinas en serie a una sola al compilar.

Tiempos medidos el 2026-12-28 con rtol = 1e-3 y atol = 1e-6 en los dos solvers (mediana de 3 de
`simular`, un proceso cada vez). Equipo: AMD Ryzen 9 8940HX (16 núcleos), 63 GB, Windows 11, no
dedicado; Python 3.11.9, NumPy 2.4.6, SciPy 1.17.1. Entre sesiones se han visto variaciones de hasta un
35 %, así que las razones próximas a 1 no son concluyentes.

| Ejemplo | Dormand-Prince (s) | DAE (s) | DAE / DP | Pasos DP / DAE |
|---|---|---|---|---|
| rc | 0.003 | 0.008 | 2.7 | 17 / 44 |
| lazo | 0.006 | 0.042 | 7 | 22 / 140 |
| pid_discreto | 0.651 | 0.795 | 1.2 | 3000 / 3006 |
| sombreado | 0.124 | 0.163 | 1.3 | 268 / 665 |
| arranque_induccion | 0.883 | 12.4 | 14 | 811 / 7336 |
| planta_conmutada | 16.9 | 45.5 | 2.7 | 7207 / 25561 |
| planta_promediada | 109 | 88 | 0.81 | 35012 / 50928 |
| planta_con_bateria | 128 | 93 | 0.72 | 35031 / 51269 |
| troceador_termico | 0.294 | falla | — | 508 / — |

El DAE solo gana en las plantas promediada y con batería (rígidas). En `troceador_termico` termina con
«No se alcanza la tolerancia» cerca de t = 0.1 ms.

Comando, desde `engine/`, para un ejemplo y un solver:

    python -c "import json,time,statistics as st; from heliora.sim.diagrama import simular
    d=open('ejemplos/rc.json',encoding='utf-8').read(); T=[]
    for _ in range(3):
        t=time.perf_counter(); simular(json.loads(d),config={'metodo':'dae','rtol':1e-3,'atol':1e-6}); T.append(time.perf_counter()-t)
    print(st.median(T))"

Pendiente:
- La fuente de calor de las uniones sigue usando el estado de energía con retardo τ_e: leer v·i en el
  mismo instante exige reescribir esas estampas, no solo el solver.
- La linealización sigue sobre el motor de siempre; con DAE serían pares de matrices (E, A).
- Orden variable mayor que 2, para acercarse a Dormand-Prince en los modelos suaves.
- `troceador_termico` no alcanza la tolerancia en modo DAE; la causa no está investigada.
- LU dispersa, búsqueda lineal y diagnóstico de singularidad que nombre los bloques (§3).

## Propuesta original (2026-11-19)

Este documento decidía si Heliora seguía como simulador eléctrico (con dominios análogos) sobre la red
actual o pasaba a un motor de redes físicas acausales con ecuaciones diferenciales-algebraicas (DAE). Las
estimaciones de esfuerzo eran **estimadas**, no medidas.

## 1. Situación actual (verificada en el código)

- **Red MNA densa reducida a EDO** (`engine/heliora/sim/circuito.py`). Cada evaluación resuelve
  `M(estado discreto)·z = b(t, x, u)`. Condensadores, inercias y capacidades térmicas son fuentes de
  tensión con valor igual a su estado; bobinas y resortes, fuentes de corriente. Así la red queda en
  `dx/dt = f(t, x, u)` y la integran los solvers explícitos (Euler, RK4, Dormand-Prince) o `scipy` BDF.
- **Matriz densa e inversa guardada** por combinación de interruptores (`_usar_clave`): `np.linalg.inv`
  sobre la matriz completa. Con el inversor térmico (12 uniones) la matriz pasa de unos 30 a unos 130
  nodos y ramas y cada combinación nueva cuesta una inversión O(n³).
- **No linealidades por punto fijo** (`Red._resolver`): hasta 30 iteraciones con parada en 1e-8 y
  **sin error si no converge**: el último iterado se usa en silencio. Lo usan el arreglo FV, el par de
  carga cuadrático y el cargador DC-DC.
- **Lazos algebraicos de señal** por región de confianza (`sim/lazos.py`), aparte de la red.
- Los dominios térmico y mecánico de las Fases 2 y 4 comparten esa misma red por analogía, con
  comprobación de que un nodo no mezcla dominios.

## 2. Lo que las Fases 1-4 han mostrado

| Síntoma | Dónde | Causa de fondo |
|---|---|---|
| Dos inercias unidas por un engranaje ideal (o dos condensadores en paralelo) dan una matriz singular | Fase 4, ejemplo de arranque | Cada inercia fija su nodo; unidas rígidamente, el estado está duplicado. Es una DAE de índice 2 que la reducción a EDO no admite. Hoy se avisa y se pide sumar las inercias a mano |
| La fuente de calor de una unión no puede depender de v·i en el mismo instante | Fase 2 | `rhs` no puede leer la solución `z` (sería un lazo algebraico dentro de la red). Se resolvió con un estado de energía y un retardo τ_e |
| Parámetros que dependen de la temperatura obligan a refactorizar | Fase 2 | Matriz densa factorizada por combinación de interruptores; cada cambio vacía la caché. Se cuantizó en saltos de 0.1 K |
| Pasos rechazados en masa si un bloque cambia su entrada a la red al final de cada paso | Fase 2 (corregido) | La entrada discreta no se avisa al solver (el k1 reutilizado queda viejo) |
| Modos rápidos (R0·C de una batería con condensador, ω_c del cargador) obligan a pasos pequeños con solvers explícitos | Fase 3 | La red es rígida; BDF de `scipy` ayuda, pero no admite matriz de masa ni eventos internos |
| Punto fijo que puede no converger sin avisar | Fases 1-4 | Falta Newton con Jacobiano y un criterio de fallo |

## 3. Propuesta

### 3.1 Formulación

Sistema semiexplícito, con matriz de masa posiblemente singular:

    E · dy/dt = F(t, y, u),     y = [x; z]

`x` son los estados diferenciales (los de hoy) y `z` las incógnitas algebraicas de la red (tensiones,
temperaturas y velocidades de nodo; corrientes, flujos de calor y pares de rama). Las filas algebraicas
de `E` son cero. Cada elemento estampa **residuos** y su **Jacobiano** en lugar de `rhs` y `derivada_e`:

    estampar_residuo(R, J, t, y, dy, u)   # suma su contribución a R = F - E·dy y a ∂R/∂y, ∂R/∂dy

Un condensador pasa a ser `C·dv/dt - i = 0` con `v = v_p - v_n` (variable de nodo, no fuente). Dos
condensadores en paralelo ya no duplican estado: comparten la misma variable de nodo.

### 3.2 Condiciones iniciales consistentes

Antes de integrar: fijar `x(0)`, resolver las filas algebraicas `F_alg(0, x0, z) = 0` por Newton y, si
el usuario fija valores incompatibles (dos inercias rígidas con velocidades distintas), proyectar y avisar.
Para índice 1 basta Newton sobre `z`; para índice 2 (inercias por engranaje) hace falta una reducción de
índice. Propuesta: **no** implementar Pantelides al principio; detectar la singularidad estructural
(rango de `∂F_alg/∂z` con `E`) y avisar con el bloque responsable, como hoy pero con nombre.

### 3.3 Solver implícito

| Opción | A favor | En contra |
|---|---|---|
| `scipy.integrate.BDF` / `Radau` | ya es dependencia | **no admite matriz de masa** ni residuos implícitos: no sirve para la DAE sin reformular |
| IDA (SUNDIALS) vía `scikits.odes` | DAE de índice 1 probado, BDF de orden variable, eventos | dependencia nueva con compilado nativo (Windows y macOS); el encargo pide justificarla |
| BDF propio de orden 1-2 (o TR-BDF2, como los simuladores de circuitos) con Newton y LU dispersa | control total de eventos, conmutación e interruptores; sin dependencias nuevas | hay que escribir y validar control de paso, orden y convergencia de Newton |

**Recomendación:** BDF propio de orden variable 1-2 con Newton modificado (Jacobiano reutilizado
mientras converge) y factorización dispersa `scipy.sparse.linalg.splu`. Mantener RK4 / Dormand-Prince
para diagramas sin red. Evaluar IDA como opción si el BDF propio no alcanza la precisión de las pruebas.

### 3.4 Matrices dispersas y Newton

- Ensamblar `J = ∂R/∂y + (α/h)·∂R/∂dy` en formato COO → CSC; factorizar con `splu` y reutilizar el patrón
  simbólico entre pasos (el patrón solo cambia con la topología, no con los interruptores, si estos se
  estampan como conductancias variables).
- Sustituir el punto fijo de `Red._resolver` por Newton con búsqueda lineal y **error explícito** si no
  converge en N iteraciones (hoy falla en silencio). Este cambio es útil también sin DAE (ver §4, paso 1).
- Interruptores: conductancia por estado como hoy; un cambio de estado solo cambia valores, no el patrón.

## 4. Migración sin romper las Fases 1-4

1. **Newton y dispersión en la red actual** (sin DAE). `Red._resolver` con Newton para los elementos no
   lineales y `splu` en lugar de `inv`. Mantiene la interfaz `Elemento`. Criterio: las pruebas actuales
   pasan y los ejemplos dan el mismo resultado dentro de la tolerancia del solver (ya no bit a bit).
2. **Interfaz de residuos con adaptador.** Nueva interfaz `estampar_residuo`. Un adaptador genérico
   traduce los elementos actuales (`estampar_fijo`, `estampar_estado`, `rhs`, `derivada_e`) a residuos:
   sus estados siguen siendo diferenciales y sus ramas, algebraicas. Ningún bloque de las Fases 1-4 se
   reescribe para empezar.
3. **Motor DAE opcional** (`solver: "dae"`) junto al actual. Se reescriben primero los elementos que se
   benefician: capacidad, inercia, capacidad térmica, engranaje y transformador (dejan de ser fuentes) y
   las uniones térmicas (la fuente de calor puede leer v·i sin retardo τ_e).
4. **Comparación cruzada.** Cada ejemplo de `engine/ejemplos/` se simula con los dos motores; el banco
   compara las señales con tolerancia. El motor actual sigue por defecto hasta que el DAE las pase todas.
5. **Cambio de motor por defecto** solo tras revisión humana de esa comparación.

## 5. Esfuerzo y riesgos (estimados)

| Paso | Esfuerzo estimado | Riesgo principal |
|---|---|---|
| 1. Newton + `splu` en la red actual | 1-2 semanas | cambios numéricos pequeños en los ejemplos conmutados (orden de eventos) |
| 2. Interfaz de residuos y adaptador | 2-3 semanas | el adaptador debe reproducir la semántica de `paso_mayor`, `tras_paso` y las compuertas |
| 3. BDF propio con eventos y conmutación | 4-6 semanas | control de paso y de orden en presencia de miles de conmutaciones (PWM a 5-20 kHz) |
| 4. Comparación cruzada y validación | 2 semanas | discrepancias que haya que atribuir a uno u otro motor |
| Reducción de índice (Pantelides) | 3-4 semanas, opcional | complejidad; se puede posponer con un aviso claro |

Riesgos transversales: rendimiento en Python puro (el ensamblado por elemento en cada iteración de Newton
cuesta; puede requerir vectorizar las estampas), y la linealización actual (`sim/linealizar.py`), que
habría que rehacer sobre `E·dy/dt = F` (pares de matrices `(E, A)` en lugar de `A`).

## 6. Decisión que se pide

- **Quedarse** con la red actual más el paso 1 (Newton y dispersión): Heliora sigue como simulador
  eléctrico con dominios análogos, con las limitaciones del §2 documentadas. Esfuerzo bajo.
- **Ir a DAE** (pasos 1 a 5): Heliora pasa a motor acausal multidominio. Esfuerzo estimado de 2 a 3
  meses de una persona, con el motor actual como red de seguridad mientras dure la migración.

Recomendación: aprobar el **paso 1** ya (corrige el fallo silencioso del punto fijo y prepara la
dispersión) y decidir los pasos 2-5 tras ver cuántos casos reales tropiezan con las limitaciones del §2.
