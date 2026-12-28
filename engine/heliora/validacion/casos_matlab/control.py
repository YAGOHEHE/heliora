"""Casos de control: sistemas, conexiones, respuestas, márgenes, discretización y realimentación de estados."""
from heliora.validacion.matlab_casos import Caso

G = "control"
PAQUETES = ("control",)

_SIN_REFERENCIA = {"octave": False}

CASOS = [
    Caso("control: tf datos", G, "[n, d, t] = tfdata(tf([1 2], [2 3 5]), 'v');"),
    Caso("control: tf discreto", G, "[n, d, t] = tfdata(tf([0 0.5], [1 -0.9 0.2], 0.1), 'v');"),
    Caso("control: tf suma y producto", G,
         "a = tf([1 2], [1 3 5]);\nb = tf(3, [1 4]);\n[n1, d1] = tfdata(a + b, 'v');\n[n2, d2] = tfdata(a*b, 'v');\n"
         "[n3, d3] = tfdata(a - 2, 'v');\n[n4, d4] = tfdata(2*a, 'v');\n[n5, d5] = tfdata(-a, 'v');\nclear a b"),
    Caso("control: tf cociente", G, "a = tf([1 2], [1 3 5]);\nb = tf(3, [1 4]);\nx = 0.7 + 0.2i;\nc = a/b;\nd = 1/a;\n"
         "ok = abs(evalfr(c, x) - evalfr(a, x)/evalfr(b, x)) < 1e-14 && abs(evalfr(d, x)*evalfr(a, x) - 1) < 1e-14 && "
         "abs(evalfr(a^3, x) - evalfr(a, x)^3) < 1e-14 && abs(evalfr(a^-2, x)*evalfr(a, x)^2 - 1) < 1e-13 && evalfr(a^0, x) == 1;\nclear a b c d",
         **_SIN_REFERENCIA),
    Caso("control: tf variable s", G, "s = tf('s');\n[n, d] = tfdata((s + 2)/(s^2 + 3*s + 5), 'v');\nz = tf('z', 0.5);\nt = z.Ts;\nclear s z\n"
         "ok = max(abs(d/d(1) - [1 3 5])) < 1e-14 && max(abs(n/d(1) - [0 1 2])) < 1e-14 && t == 0.5;", **_SIN_REFERENCIA),
    Caso("control: propiedades", G,
         "a = tf([1 2], [1 3 5]);\nb = zpk(-1, [-2; -3], 4);\nc = ss([-1 2; 0 -3], [0; 1], [1 0], 0);\n"
         "ok = isequal(a.Numerator{1}, [0 1 2]) && isequal(a.den{1}, [1 3 5]) && a.Ts == 0 && isequal(b.P{1}, [-2; -3]) && b.K == 4 && "
         "isequal(c.A, [-1 2; 0 -3]) && c.D == 0 && strcmp(class(a), 'tf') && strcmp(class(b), 'zpk') && isa(c, 'ss') && isequal(size(c), [1 1]);\nclear a b c",
         **_SIN_REFERENCIA),
    Caso("control: propiedad inexistente", G, "a = tf(1, [1 1]);\nb = a.A;", error=("campo_inexistente", 2), octave=False),
    Caso("control: precedencia de tipos", G,
         "a = tf(1, [1 1]);\nb = zpk([], -2, 1);\nc = ss(-3, 1, 1, 0);\nok = strcmp(class(a + b), 'zpk') && strcmp(class(b*c), 'ss') && strcmp(class(a + 1), 'tf');\n"
         "clear a b c", **_SIN_REFERENCIA),
    Caso("control: presentacion tf", G, "G = tf([1 -2], [1 0 5])", salida="G =\n\n     s - 2\n  -------\n  s^2 + 5\n\nContinuous-time transfer function.\n\n",
         octave=False),
    Caso("control: zpk", G,
         "a = zpk([-1], [-2 -1+2i -1-2i], 3);\n[n, d] = tfdata(a, 'v');\nclear a"),
    Caso("control: zpk desde tf", G, "[z, p, k] = zpkdata(tf([2 4], [1 3 2 0]), 'v');\np = sort(p);"),
    Caso("control: zpk raiz sin conjugada", G, "a = zpk([], [1i -1], 1);", error=("no_admitido", 1), octave=False),
    Caso("control: ss conexiones", G,
         "a = ss([-1 2; 0 -3], [0; 1], [1 0], 0.5);\nb = ss(-2, 1, 3, 0);\nx = 0.4 + 1i;\nfa = evalfr(a, x);\nfb = evalfr(b, x);\n"
         "e = [evalfr(a + b, x) - fa - fb, evalfr(a*b, x) - fa*fb, evalfr(a - b, x) - fa + fb, evalfr(feedback(a, b), x) - fa/(1 + fa*fb), "
         "evalfr(feedback(a, b, 1), x) - fa/(1 - fa*fb), evalfr(b/a, x) - fb/fa, evalfr(a*2 + 1, x) - 2*fa - 1];\n"
         "ok = max(abs(e)) < 1e-14 && numel(pole(a*b)) == 3;\nclear a b", **_SIN_REFERENCIA),
    Caso("control: ss varias entradas", G,
         "a = ss([-1 2; 0 -3], [1 0; 0 1], [1 0; 1 1], zeros(2));\nk = [1 2; 3 4];\nx = 2i;\nh = evalfr(a, x);\nt = feedback(a, k);\n"
         "u = a(2, 1);\ng = dcgain(a);\nok = max(max(abs(evalfr(t, x) - (eye(2) + h*k)\\h))) < 1e-14 && abs(evalfr(u, x) - h(2, 1)) < 1e-15 && "
         "isequal(size(a), [2 2]) && max(max(abs(evalfr(a*k, x) - h*k))) < 1e-14 && max(max(abs(evalfr(k*a, x) - k*h))) < 1e-14;\nclear a t u", **_SIN_REFERENCIA),
    Caso("control: ss a tf", G, "a = ss([-1 2 0; 0 -3 1; 1 0 -2], [0; 0; 1], [1 0 0], 0);\n[n, d] = tfdata(tf(a), 'v');\nn = n + 0;\nclear a"),
    Caso("control: tf a ss", G, "a = ss(tf([1 2 3], [2 5 7 1e3]));\n[m, b, c, d] = ssdata(a);\nx = 3i;\n"
         "ok = abs(c*((x*eye(3) - m)\\b) + d - polyval([1 2 3], x)/polyval([2 5 7 1e3], x)) < 1e-15;\nclear a", **_SIN_REFERENCIA),
    Caso("control: tf impropia a ss", G, "a = ss(tf([1 2 3], [1 1]));", error=("no_admitido", 1), octave=False),
    Caso("control: tf de varias entradas", G, "a = tf(ss(-1, [1 1], 1, [0 0]));", error=("no_admitido", 1), octave=False),
    Caso("control: periodos distintos", G, "a = tf(1, [1 1]) + tf(1, [1 0.5], 0.1);", error=("dominio", 1), octave=False),
    Caso("control: denominador nulo", G, "a = tf(1, 0);", error=("dominio", 1), octave=False),
    Caso("control: feedback", G, "[n, d] = tfdata(feedback(tf([2 1], [1 2 3]), tf(1, [1 5])), 'v');\n[n2, d2] = tfdata(feedback(tf(4, [1 2 0]), 1), 'v');"),
    Caso("control: series y parallel", G,
         "a = tf(1, [1 1]);\nb = tf([1 0], [1 2]);\n[n, d] = tfdata(series(a, b), 'v');\n[m, e] = tfdata(parallel(a, b), 'v');\nclear a b"),
    Caso("control: pole y zero", G,
         "p = poly(pole(tf([1 2], [1 3 5 7])));\n[z, k] = zero(tf([2 6 4], [1 3 5 7]));\nz = sort(z);\nq = sort(pole(ss([0 1; -2 -3], [0; 1], [1 0], 0)));"),
    Caso("control: ceros de ss", G,
         "a = ss([-1 2 0; 0 -3 1; 1 0 -2], [1 0; 0 1; 1 1], [1 0 0; 0 1 1], zeros(2));\nz = sort(zero(a));\n"
         "b = ss([-1 2 0; 0 -3 1; 1 0 -2], [0; 0; 1], [1 0 0], 0);\nn = numel(zero(b));\nclear a b"),
    Caso("control: ceros no cuadrado", G, "a = ss(diag([-1 -2 -3]), [1 0; 0 1; 0 1], [1 1 1], [0 0]);\nn = numel(zero(a));\nclear a"),
    Caso("control: dcgain", G, "a = dcgain(tf([1 6], [1 2 3]));\nb = dcgain(tf(1, [1 -0.5], 1));\nc = dcgain(tf(1, [1 0]));"),
    Caso("control: isstable", G,
         "a = isstable(tf(1, [1 1]));\nb = isstable(tf(1, [1 -1]));\nc = isstable(tf(1, [1 0]));\nd = isstable(tf(1, [1 -0.5], 1));\ne = isstable(tf(1, [1 -2], 1));"),
    Caso("control: minreal", G,
         "[n, d] = tfdata(minreal(tf([1 1], [1 3 2])), 'v');\na = minreal(ss([-1 0; 0 -2], [1; 0], [1 1], 0));\n"
         "ok = max(abs(n/d(1) - [0 1])) < 1e-7 && max(abs(d/d(1) - [1 2])) < 1e-7 && numel(pole(a)) == 1 && abs(evalfr(a, 1) - 0.5) < 1e-15;\nclear a",
         **_SIN_REFERENCIA),
    Caso("control: step", G, "[y, t] = step(tf([1 2], [1 3 5]), 0:0.1:3);"),
    Caso("control: step de ss", G, "[y, t, x] = step(ss([-1 2; 0 -3], [0; 1], [1 0; 1 1], [0; 1]), 0:0.25:2);"),
    Caso("control: step discreto", G, "[y, t] = step(tf(0.2, [1 -0.8], 0.5), 0:0.5:5);"),
    Caso("control: step inestable e integrador", G,
         "t = 0:0.1:2;\ny = step(tf(1, [1 -1]), t);\nz = step(tf(1, [1 0 0]), t);\nok = max(abs(y - (exp(t') - 1))) < 1e-13 && max(abs(z - t'.^2/2)) < 1e-14;",
         **_SIN_REFERENCIA),
    Caso("control: step que no empieza en cero", G, "t = 2:0.5:4;\ny = step(tf(1, [1 1]), t);\nok = max(abs(y - 1 + exp(-t'))) < 1e-14;", **_SIN_REFERENCIA),
    Caso("control: step tiempo automatico", G,
         "[y, t] = step(tf(4, [1 0.4 4]));\n[z, r] = step(tf(1, [1 1]), 2);\nok = t(1) == 0 && abs(y(end) - 1) < 5e-3 && t(end) > 15 && t(end) < 60 && "
         "abs(max(y) - 1 - exp(-0.2*pi/sqrt(3.96))) < 1e-2 && abs(r(end) - 2) < 1e-14 && abs(z(end) - 1 + exp(-2)) < 1e-14;", **_SIN_REFERENCIA),
    Caso("control: step tiempos irregulares", G, "y = step(tf(1, [1 1]), [0 1 3]);", error=("dominio", 1), octave=False),
    Caso("control: step periodo distinto", G, "y = step(tf(1, [1 0.5], 0.1), 0:0.2:1);", error=("dominio", 1), octave=False),
    Caso("control: impulse", G, "[y, t] = impulse(tf([1 2], [1 3 5]), 0:0.1:3);"),
    Caso("control: impulse discreto", G, "y = impulse(tf(1, [1 -0.5], 0.1), 0:0.1:0.4);\nok = max(abs(y - [0; 10; 5; 2.5; 1.25])) < 1e-13;", **_SIN_REFERENCIA),
    Caso("control: lsim", G,
         "t = (0:0.01:2)';\ny = lsim(tf(1, [1 1]), t, t);\nz = lsim(tf(1, [1 1]), ones(size(t)), t);\nw = lsim(ss(-1, 1, 1, 0), 0*t, t, 3);\n"
         "ok = max(abs(y - (t - 1 + exp(-t)))) < 1e-13 && max(abs(z - 1 + exp(-t))) < 1e-13 && max(abs(w - 3*exp(-t))) < 1e-13;", **_SIN_REFERENCIA),
    Caso("control: lsim retencion", G,
         "t = 0:0.5:3;\nu = [0 1 1 0 0 1 1];\na = tf(2, [1 3]);\nx = lsim(a, u, t);\ny = lsim(a, u, t, [], 'zoh');\nd = lsim(c2d(a, 0.5), u, t);\nz = lsim(a, u, t, [], 'foh');\n"
         "ok = max(abs(x - y)) == 0 && max(abs(y - d)) < 1e-14 && max(abs(y - z)) > 0.01;\nclear a", **_SIN_REFERENCIA),
    Caso("control: lsim discreto", G, "y = lsim(tf(0.2, [1 -0.8], 0.5), [1 2 3 0 0]);"),
    Caso("control: lsim tamanos", G, "y = lsim(tf(1, [1 1]), 1:5, 0:3);", error=("dimensiones", 1), octave=False),
    Caso("control: stepinfo", G,
         "s = stepinfo(tf([1 5 5], [1 1.65 5 6.5 2]));\nr = [3.8456 27.9762 27.9762 2.0689 2.6873 7.4915 0 2.6873 8.0530];\nv = cell2mat(struct2cell(s))';\n"
         "ok = max(abs(v - r)./max(r, 1)) < 1e-2;\nclear s", **_SIN_REFERENCIA),
    Caso("control: stepinfo respuesta inversa", G,
         "s = stepinfo(tf([-3 1], [1 2 1]));\nok = max(abs([s.RiseTime s.TransientTime s.SettlingTime s.Overshoot s.Undershoot]./[2.9198 6.5840 7.3229 1 88.9301] - [1 1 1 0 1])) < 5e-4;\n"
         "clear s", **_SIN_REFERENCIA),
    Caso("control: stepinfo final nulo", G,
         "s = stepinfo(tf([1 0], [1 1]));\nok = s.RiseTime == 0 && abs(s.TransientTime - log(50)) < 1e-3 && isnan(s.SettlingTime) && isinf(s.Overshoot) && s.Peak == 1 && s.PeakTime == 0;\nclear s",
         **_SIN_REFERENCIA),
    Caso("control: stepinfo inestable", G, "s = stepinfo(tf(1, [1 -1]));\nok = isnan(s.RiseTime) && isinf(s.Peak) && isinf(s.PeakTime);\nclear s", **_SIN_REFERENCIA),
    Caso("control: stepinfo de datos", G,
         "t = 0:0.001:20;\ny = 2*(1 - exp(-t));\ns = stepinfo(y, t, 2, 'SettlingTimeThreshold', 0.05, 'RiseTimeLimits', [0.2 0.8]);\n"
         "ok = abs(s.RiseTime - log(4)) < 1e-6 && abs(s.SettlingTime - log(20)) < 1e-6 && s.Overshoot == 0;\nclear s", **_SIN_REFERENCIA),
    Caso("control: bode", G, "[m, p, w] = bode(tf([1 2], [1 3 5]), [0.1 1 10]);\nm = m(:);\np = p(:);\nw = w(:);"),
    Caso("control: bode ramas de fase", G,
         "w = [0.01 100];\n[m, a] = bode(tf(1, [1 0 0 0]), w);\n[m, b] = bode(tf(1, [1 -1]), w);\n[m, c] = bode(tf(1, [1 6 11 6]), w);\n[m, d] = bode(tf([1 -1], [1 1]), w);\n"
         "ok = max(abs(a + 270)) < 1e-12 && max(abs(b - [-180; -90])) < 1 && max(abs(c - [0; -270])) < 4 && max(abs(d - [180; 0])) < 2;", **_SIN_REFERENCIA),
    Caso("control: nyquist", G, "[r, i, w] = nyquist(tf([1 2], [1 3 5]), [0.1 1 10]);\nr = r(:);\ni = i(:);\nw = w(:);"),
    Caso("control: margin", G, "[g, p, wg, wp] = margin(tf(10, [1 6 11 6]));\n[h, q, vg, vp] = margin(tf(1, [1 2 1 0]));"),
    Caso("control: margin inestable", G,
         "[g, p, wg, wp] = margin(tf(2, [1 -1]));\nok = abs(g - 0.5) < 1e-14 && abs(p - 60) < 1e-10 && wg == 0 && abs(wp - sqrt(3)) < 1e-12;", **_SIN_REFERENCIA),
    Caso("control: margin discreto", G,
         "[g, p, wg, wp] = margin(tf([0.04798 0.0464], [1 -1.81 0.9048], 0.1));\nok = max(abs([g p wg wp]./[2.0519 13.5711 5.4376 4.3544] - 1)) < 2e-4;", **_SIN_REFERENCIA),
    Caso("control: margin sin amortiguar", G,
         "[g, p, wg, wp] = margin(tf(1, [1 0 1]));\nok = abs(g - 1) < 1e-12 && abs(p) < 1e-10 && abs(wp - sqrt(2)) < 1e-12;", **_SIN_REFERENCIA),
    Caso("control: margin cruce lejano", G,
         "[g, p, wg, wp] = margin(tf(1e8, [1 1]));\n[g, p, wg, vp] = margin(tf(1e-6, [1 1 0]));\nok = abs(wp/1e8 - 1) < 1e-12 && abs(vp/1e-6 - 1) < 1e-10;", **_SIN_REFERENCIA),
    Caso("control: margin lazo inestable", G, "margin(tf(100, [1 6 11 6]));", salida="Warning: The closed-loop system is unstable.\n", octave=False),
    Caso("control: traspuesta de un sistema", G, "a = tf(1, [1 1])';", error=("no_admitido", 1), octave=False),
    Caso("control: margin sin cruces", G, "[g, p, wg, wp] = margin(tf(0.5, [1 1]));\nok = isinf(g) && isinf(p) && isnan(wg) && isnan(wp);", **_SIN_REFERENCIA),
    Caso("control: rlocus", G,
         "k = [0 0.2 1 6 10];\nr = rlocus(tf(1, [1 3 2 0]), k);\n[s, q] = rlocus(tf(1, [1 3 2 0]));\ne = 0;\nfor i = 1:5\n  e = max(e, max(abs(polyval([1 3 2 k(i)], r(:, i)))));\nend\n"
         "ok = e < 1e-12 && isequal(size(r), [3 5]) && size(s, 1) == 3 && size(s, 2) == numel(q) && min(abs(q - 2/(3*sqrt(3)))) < 1e-12;", **_SIN_REFERENCIA),
    Caso("control: c2d", G,
         "a = tf([1 2], [1 3 5]);\n[n1, d1] = tfdata(c2d(a, 0.1), 'v');\n[n2, d2] = tfdata(c2d(a, 0.1, 'tustin'), 'v');\nclear a"),
    Caso("control: c2d foh", G, "[n, d, t] = tfdata(c2d(tf([1 2], [1 3 5]), 0.1, 'foh'), 'v');"),
    Caso("control: c2d impulse", G,
         "a = tf([1 2], [1 3 5]);\ny = impulse(a, 0:0.1:1);\nz = impulse(c2d(a, 0.1, 'impulse'), 0:0.1:1);\nok = max(abs(y - z)) < 1e-13;\nclear a", **_SIN_REFERENCIA),
    Caso("control: c2d de ss", G, "[a, b, c, d] = ssdata(c2d(ss([0 1; -2 -3], [0; 1], [1 0], 0), 0.2));"),
    Caso("control: c2d de discreto", G, "a = c2d(tf(1, [1 0.5], 1), 0.1);", error=("dominio", 1), octave=False),
    Caso("control: lqr", G, "[k, s, p] = lqr([0 1; 2 -1], [0; 1], diag([4 1]), 2);\np = sort(p);\nm = lqr([0 1; 2 -1], [0; 1], diag([4 1]), 2, [0.1; 0.2]);"),
    Caso("control: lqr discreto", G,
         "a = [1 0.1; 0 1];\nb = [0.005; 0.1];\n[k, s] = lqr(ss(a, b, [1 0], 0, 0.1), eye(2), 1);\nr = a'*s*a - s - a'*s*b/(1 + b'*s*b)*b'*s*a + eye(2);\n"
         "ok = max(max(abs(r))) < 1e-11 && max(abs(eig(a - b*k))) < 1;", **_SIN_REFERENCIA),
    Caso("control: lqr no estabilizable", G, "k = lqr([1 0; 0 -1], [0; 1], eye(2), 1);", error=("dominio", 1), octave=False),
    Caso("control: lqr R no definida", G, "k = lqr(-1, 1, 1, 0);", error=("dominio", 1), octave=False),
    Caso("control: place", G, "k = place([0 1; 2 -1], [0; 1], [-2 -5]);\nm = place([0 1 0; 0 0 1; -1 -2 -3], [0; 0; 1], [-4 -1+2i -1-2i]);"),
    Caso("control: place varias entradas", G,
         "a = [1 2 0; 0 1 3; 1 0 -1];\nb = [1 0; 0 1; 1 1];\nk = place(a, b, [-1 -2 -3]);\nok = max(abs(sort(eig(a - b*k)) - [-3; -2; -1])) < 1e-10;", **_SIN_REFERENCIA),
    Caso("control: place no controlable", G, "k = place([1 0; 0 2], [1; 0], [-1 -2]);", error=("dominio", 1), octave=False),
    Caso("control: raices conjugadas con redondeo", G,
         'a = zpk([], exp(1i*pi*[4 6 8]/6), 1);\nk = place([0 1; 0 0], [0; 1], 3*exp(1i*pi*[3 5]/4));\nok = numel(pole(ss(a))) == 3 && max(abs(k - [9 3*sqrt(2)])) < 1e-12;\nclear a', octave=False),
    Caso("control: memoria propia", G,
         'p = zeros(1, 2);\np(1) = -1+2i;\np(2) = -1-2i;\na = zpk([], p, 1);\nn = [1 2];\nn(1) = 3;\nb = tf(n, [1 1]);\nn(1) = 9;\np(1) = -5;\nq = b.num{1};\nq(1) = 7;\nok = isequal(pole(a), [-1+2i; -1-2i]) && isequal(b.num{1}, [3 2]);\nclear a b', octave=False),
    Caso("control: margin discreto con integrador", G,
         '[g, p] = margin(tf([0.1 0.1 0], [1 -1.6 0.6], 0.1));\n[h, q, w, v] = margin(c2d(tf(1e-6, [1 2 0]), 0.001));\nok = isinf(g) && abs(q - 90) < 0.1 && abs(v/5e-7 - 1) < 1e-5;', octave=False),
    Caso("control: respuesta con polos en cero", G,
         's = stepinfo(tf(ones(1, 31)/31, [1 zeros(1, 30)], 0.1));\ny = step(tf(1, [1 zeros(1, 30)], 0.1));\nok = abs(s.RiseTime - 2.48) < 1e-6 && abs(s.SettlingTime - 2.938) < 1e-6 && y(end) == 1;\nclear s', octave=False),
    Caso("control: stepinfo umbral pequeno", G,
         "s = stepinfo(tf(1, [1 1]), 'SettlingTimeThreshold', 1e-4);\nr = stepinfo(tf([1000 1], [1 2 1]));\nok = abs(s.SettlingTime - log(1e4)) < 1e-4 && r.SettlingTime > 13 && r.SettlingTime < 14;\nclear s r", octave=False),
    Caso("control: minreal mal escalado", G,
         'a = minreal(ss([-1e9 0; 1 -1], [1e9; 0], [0 1], 0));\nb = minreal(ss([-1 0; 0 -2], [1; 1], [1 0], 0));\nok = abs(dcgain(a) - 1) < 1e-12 && numel(pole(a)) == 2 && numel(pole(b)) == 1 && abs(dcgain(b) - 1) < 1e-14;\nclear a b', octave=False),
    Caso("control: bode discreto ramas de fase", G,
         '[m, p] = bode(c2d(tf(1, [1 0 0]), 0.1), [0.1 1]);\nok = max(abs(p + [180.2865; 182.8648])) < 1e-3;', octave=False),
    Caso("control: dcgain con integrador en un canal", G,
         'ok = isequal(dcgain(ss(diag([0 -1]), eye(2), eye(2), 0)), [Inf 0; 0 1]);', octave=False),
    Caso("control: c2d tustin impropia", G,
         "[n, d] = tfdata(c2d(tf([1 0], 1), 0.1, 'tustin'), 'v');\nok = max(abs([n d] - [20 -20 1 1])) < 1e-12;", octave=False),
    Caso("control: zpk suma y realimentacion", G,
         "a = zpk([], [-1 -1 -1], 2);\nb = zpk(-3, -4, 5);\nx = 1i;\nfa = evalfr(a, x);\nfb = evalfr(b, x);\nc = a + 1;\nd = feedback(a, b);\nok = isequal(pole(c), [-1; -1; -1]) && abs(evalfr(c, x) - fa - 1) < 1e-13 && abs(evalfr(d, x) - fa/(1 + fa*fb)) < 1e-14 && strcmp(class(d), 'zpk');\nclear a b c d", octave=False),
    Caso("control: feedback de ss con transmision directa", G,
         'a = ss([-1 2; 0 -3], [1 0; 1 1], [1 0; 1 1], [1 2; 0 1]);\nb = ss(-2, [1 1], [1; 3], [0.5 0; 1 2]);\nx = 0.3 + 2i;\nh = evalfr(a, x);\nk = evalfr(b, x);\nok = max(max(abs(evalfr(feedback(a, b), x) - (eye(2) + h*k)\\h))) < 1e-14 && max(max(abs(evalfr(feedback(a, b, 1), x) - (eye(2) - h*k)\\h))) < 1e-13;\nclear a b', octave=False),
    Caso("control: lqr discreto con N", G,
         "a = [1 0.1; 0 1];\nb = [0.005; 0.1];\nn = [0.1; 0.2];\nk = lqr(ss(a, b, [1 0], 0, 0.1), eye(2), 1, n);\ns = eye(2);\nfor i = 1:3000\n  s = a'*s*a - (a'*s*b + n)/(1 + b'*s*b)*(b'*s*a + n') + eye(2);\nend\nok = max(abs(k - (1 + b'*s*b)\\(b'*s*a + n'))) < 1e-10;", octave=False),
    Caso("control: lqr Q con redondeo", G,
         'ok = max(max(abs(lqr(-eye(2), eye(2), [1 1e-17; 0 1], eye(2)) - (sqrt(2) - 1)*eye(2)))) < 1e-14;', octave=False),
    Caso("control: tf z sin periodo", G,
         "z = tf('z');\nok = z.Ts == -1;\nclear z", octave=False),
    Caso("control: c2d muy rapido de ss", G,
         'a = ss(tf(1, poly(-(1:8))));\nt = 0:1e-3:0.2;\ny = step(a, t);\nz = step(c2d(a, 1e-3), t);\nok = max(abs(y - z)) < 1e-9*max(abs(y));\nclear a', octave=False),
    Caso("control: c2d demasiado rapido de tf", G,
         'a = c2d(tf(1, poly(-(1:8))), 1e-3);', octave=False, error=('dominio', 1)),
    Caso("control: ctrb y obsv", G,
         "a = ctrb([0 1; 2 -1], [0; 1]);\nb = obsv([0 1; 2 -1], [1 0]);\nc = ctrb(ss([0 1; 2 -1], [0; 1], [1 0], 0));"),
    Caso("control: minreal y place con polos repartidos", G,
         "a = ss(zpk([], [-500 -1000 -5000], 1));\nh = minreal(a + 0.5*a);\n"
         "k = place([-100 0 0; 0.01 -500 0; 0 0.001 -1000], [1; 0; 0], [-0.5 -10 -200]);\n"
         "ok = max(abs(sort(pole(h))./[-5000; -1000; -500] - 1)) < 1e-9 && abs(evalfr(h, 500i)/evalfr(a, 500i) - 1.5) < 1e-9"
         " && max(abs(k./[-1389.5 143635500 -79160400000000] - 1)) < 1e-9;\nclear a h", octave=False),
    Caso("control: margin discreto hasta Nyquist", G,
         "[g, p, wg, wp] = margin(tf(0.5, [1 -1], 0.001));\n[h, q, vg, vp] = margin(c2d(tf(2e5, [1 1 0]), 1e-3));\n"
         "a = [p wp q vp];\nclear g p wg wp h q vg vp"),
    Caso("control: step discreto hasta el final pedido", G,
         "[y, t] = step(c2d(tf(1, [1 1]), 1e-4), 5);\na = t(end);\nb = y(end);\nn = numel(t);\nclear y t"),
    Caso("control: stepinfo discreto lento", G,
         "s = stepinfo(c2d(tf(1, [1 1]), 1e-4));\nok = abs(s.RiseTime - log(9)) < 1e-3 && abs(s.SettlingTime - log(50)) < 1e-3;\nclear s",
         octave=False),
    Caso("control: margin integrador discreto en tf", G,
         "[g, p, wg, wp] = margin(c2d(tf([1 0.5], [1 2 0]), 0.01, 'foh'));\na = [g round(1e3*p) round(1e4*wp)];\nclear g p wg wp"),
    Caso("control: margin en cero con polos agrupados", G,
         "[g, p, wg] = margin(zpk([], [1 -2 -3 -4 -1e4], 60e4));\n[h, q, vg] = margin(c2d(zpk([], [1 -2 -3 -4], 60), 1e-4));\n"
         "ok = max(abs([g h] - 0.4)) < 1e-9 && wg == 0 && vg == 0;", octave=False),
    Caso("control: minreal de polo doble", G,
         "[n, d] = tfdata(minreal(tf([1 3], [1 6 9])), 'v');\nG = tf(1, [1 3]);\nH = G*G;\n[m, e] = tfdata(minreal(H/G), 'v');\nclear G H"),
    Caso("control: stepinfo subida rapida y poco amortiguado", G,
         "R = 1e5;\ns = stepinfo(tf(0.95*R*[1 1] + 0.05*[1 R], conv([1 1], [1 R])));\nr = stepinfo(tf(1, [1 2e-3 1]));\n"
         "z = 1e-3;\nok = abs(s.RiseTime/2.8331839662523762e-05 - 1) < 1e-3 && abs(r.Overshoot - 100*exp(-pi*z/sqrt(1 - z^2))) < 0.01"
         " && abs(r.PeakTime/(pi/sqrt(1 - z^2)) - 1) < 2e-3;\nclear s r", octave=False),
    Caso("control: stepinfo polos muy separados", G,
         "s = stepinfo(tf(1e4, conv([1 1e-4], [1 1e6])));\nok = abs(s.RiseTime/(log(9)*1e4) - 1) < 1e-3 && abs(s.SettlingTime/(log(50)*1e4) - 1) < 1e-3;\nclear s",
         octave=False),
    Caso("control: c2d de tf que pierde precision", G, "a = c2d(tf(1, poly(-(1:4))), 1e-4);",
         salida="Warning: The discrete tf model is inaccurate at this sample time. Convert the model to ss or zpk first.\n", octave=False),
    Caso("control: margin con integradores multiples", G,
         "[g, p, wg] = margin(c2d(tf([1 1], [1 10 0 0]), 0.01, 'tustin'));\n[h, q, vg] = margin(c2d(tf(-1, [1 3 0 0]), 0.01, 'foh'));\n"
         "ok = g > 1e-6 && h > 1e-6 && wg ~= 0 && vg ~= 0;", octave=False),
    Caso("control: minreal de cero doble", G, "[n, d] = tfdata(minreal(tf([1 6 9], conv([1 3], [1 5]))), 'v');"),
    Caso("control: margin ganancia estatica apenas mayor que uno", G, "[g, p, wg, wp] = margin(tf(1.004, [1 1]));\nclear g wg"),
    Caso("control: stepinfo umbral fino y polos repetidos", G,
         "s = stepinfo(tf([1 0], [1 1]), 'SettlingTimeThreshold', 1e-4);\nr = stepinfo(zpk([], -ones(1, 20), 1));\n"
         "ok = abs(s.TransientTime - log(1e4)) < 1e-3 && abs(r.SettlingTime - 30.218066780318587) < 0.01 && abs(r.RiseTime - 11.377) < 0.01;\nclear s r",
         octave=False),
    Caso("control: step con integrador que el redondeo deja estable", G,
         "[y, t] = step(tf(0.1, conv([1 -1], [1 -0.9]), 0.1));\n[z, u] = step(c2d(tf(1, [1 1 0]), 1e-4));\n"
         "A = [0 1 0; 0 -2 1; 0 0 -5]; T = [1 2 0; 3 5 1; 0 1 2];\n[w, v] = step(ss(T\\A*T, T\\[0; 0; 1], [1 0 0]*T, 0));\n"
         "T = [-6 -4 -8; 6 -2 0; -5 -5 -9];\n[w, x] = step(ss(T\\(A*T), T\\[0; 0; 1], [1 0 0]*T, 0));\n"
         "ok = abs(t(end) - 69.7) < 0.5 && abs(u(end) - 72) < 0.5 && abs(v(end) - 36) < 0.5 && abs(x(end) - 36) < 0.5;\n"
         "clear y t z u w v x A T", octave=False),
    Caso("control: step con integradores que el redondeo dispersa", G,
         "m = 5; n = 0.25; k = 1; c = 0.2;\ns = ss([0 0 1 0; 0 0 0 1; -k/m k/m -c/m c/m; k/n -k/n c/n -c/n], [0; 0; 1/m; 0], [0 1 0 0], 0);\n"
         "[y, t] = step(s);\n[z, u] = impulse(s);\n[w, v] = step(c2d(tf([1 1], [1 10 0 0]), 0.1));\n[w, x] = step(tf(1, [1 -3 3 -1], 0.1));\n"
         "ok = abs(t(end) - 57.14) < 0.1 && abs(u(end) - 57.14) < 0.1 && v(end) < 10 && x(end) < 3;\nclear m n k c s y t z u w v x",
         octave=False),
    Caso("control: step con polos lentos muy separados del rápido", G,
         "[y, t] = step(zpk([], [-1e-6 -1e5], 1));\n[z, u] = step(zpk([], [-1 -1 -1 -1e6], 1));\n[w, v] = step(ss([-1 1; 0 -1], [0; 1], [1 0], 0));\n"
         "ok = abs(y(end) - 10) < 0.01 && u(end) > 5 && u(end) < 30 && v(end) > 5 && v(end) < 30;\nclear y t z u w v", octave=False),
    Caso("control: respuesta de una cascada lenta con un filtro rápido", G,
         "w = 2*pi*1e4;\nF = ss(tf(w^3, [1 2*w 2*w^2 w^3]));\ns = stepinfo(ss(tf(1, [1 1]))*F);\nr = stepinfo(ss([-1e3 1e9; 0 -10], [0; 10], [1 0], 0));\n"
         "d = stepinfo(c2d(ss([-1.4 1.4e12; 0 -200], [0; 200], [1 0], 0), 1e-3));\n[y, t] = step(ss(tf(1, [1 -1]))*F);\n"
         "ok = abs(s.RiseTime - 2.197) < 0.01 && abs(r.SettlingTime - 0.3922) < 0.002 && abs(d.SettlingTime - 2.799) < 0.02 && y(end) > 100;\n"
         "clear w F s r d y t", octave=False),
    Caso("control: step de un tf discreto con integradores que los coeficientes desplazan", G,
         "[y, t] = step(c2d(tf(1, conv([1 0 0], conv([1 4], conv([1 2], [1 6.9])))), 0.002));\n"
         "[z, u] = step(c2d(tf(1, conv([1 0 0], conv([1 2.1], conv([1 28.2], [1 3])))), 0.005));\n"
         "ok = abs(t(end) - 36) < 4 && abs(u(end) - 34.4) < 4;\nclear y t z u", octave=False),
    Caso("control: step de una cadena de integradores discretizada", G,
         "[y, t] = step(c2d(ss([0 0 0; 1e3 0 0; 0 1e3 0], [1; 0; 0], [0 0 1], 0), 0.1));\nI = ss(0, 1, 1, 0);\nR = ss(tf(1, [1 0.2 1]));\n"
         "[z, u] = step(c2d(I*R*100*I*100*I, 0.5));\nok = t(end) < 5 && u(end) < 500;\nclear y t z u I R", octave=False),
    Caso("control: step de un tf discreto con dos polos lentos", G,
         # El redondeo de los coeficientes solo deja fijo el orden de magnitud de la respuesta.
         "[y, t] = step(c2d(tf(50, poly([-0.2 -0.5 -10 -50])), 1e-4));\nok = t(end) > 12 && t(end) < 500;\nclear y t", octave=False),
    Caso("control: step que no se asienta con un muestreo rápido", G,
         "[y, t] = step(c2d(tf([1 3 2], conv([1 0 0], conv([1 4 13], conv([1 7], [1 9])))), 0.01));\nok = numel(t) < 1.3e6;\nclear y t",
         octave=False),
    Caso("control: c2d de Tustin con integrador no avisa", G,
         "for h = [0.09 0.18 0.19 0.36 0.38 0.72 0.76 0.79]\n  a = c2d(tf(1, [1 1 0]), h, 'tustin');\nend\nclear a h", salida="", octave=False),
    Caso("control: step de un canal desacoplado", G,
         "T = [4 -3; 5 -3];\nH = ss(T\\[-1 0; 0 -1]*T, T\\eye(2), T, 0);\n[y, t] = step(H(:, 1));\nok = t(end) < 30;\nclear T H y t",
         octave=False),
    Caso("control: c2d con polos imaginarios no avisa", G,
         "a = c2d(tf(1, [1 0 1]), 0.1);\nb = c2d(zpk([], [2i -2i], 1), 0.1);\nclear a b", salida="", octave=False),
    Caso("control: margin de un ss denso con un cero espurio", G,
         "A = [0 1 0 0; 0 -3 1 0; 0 0 -13 1; 0 0 0 -28]; ok = true;\n"
         "for c = {[3 -1 2 1; 2 1 -2 1; -1 0 0 -1; 0 0 -2 3], [1 1 2 0; 0 2 1 -2; 3 3 0 0; 1 2 2 2], [2 -1 -1 -3; 2 -3 -3 2; -2 -3 -1 -3; 3 3 3 2]}\n"
         "  T = c{1};\n  [g, p] = margin(ss(T\\(A*T), T\\[0; 0; 0; 0.14], [1 0 0 0]*T, 0));\n"
         "  ok = ok && abs(g - 81932.2) < 1 && abs(p - 89.99672) < 1e-4;\nend\nclear A T c g p", octave=False),
    Caso("control: margin con un cero muy lejano de los polos", G,
         "[g, p] = margin(ss(-1e-9, 1, 1, 0.5));\n[h, q] = margin(ss(-1e-6, 1e3, 1, 1e-3));\n"
         "ok = abs(p - 120) < 1e-3 && abs(q - 90.057) < 0.01;\nclear g p h q", octave=False),
    Caso("control: margin de un ss denso con ceros en el infinito", G,
         "T = [0 1 1 0; 0 1 1 1; 2 0 0 1; 2 0 1 1];\nA = T*(diag([0 -1 -2 -3]) + diag(ones(1, 3), 1))/T;\ne = eye(4);\n"
         "[g, p] = margin(ss(A, T*(-100*e(:, 4)), e(1, :)/T, 0));\nok = isinf(g) && abs(p - 106.2) < 0.1;\nclear T A e g p", octave=False),
    Caso("control: margin integrador discreto en zpk", G,
         "[g, p, wg, wp] = margin(zpk(c2d(tf([1 0.5], [1 1 0]), 0.1, 'tustin')));\na = [g round(1e3*p) round(1e4*wp)];\nclear g p wg wp"),
    Caso("control: margin integrador doble discreto en zpk", G,
         "[g, p, wg, wp] = margin(zpk(c2d(tf([1 1], [1 3 0 0]), 0.01, 'tustin')));\n"
         "ok = wg ~= 0 && abs(p - 20.1155) < 1e-3 && abs(wp - 0.61971) < 1e-4;\nclear g p wg wp", octave=False),
    Caso("control: margin integrador doble con ganancia baja", G,
         "[g, p, wg] = margin(c2d(tf(1e-6*[1 1], [1 3 0 0]), 0.1));\nok = abs(g/4.0151603e7 - 1) < 1e-3 && abs(wg - 5.986) < 1e-3;\nclear g p wg",
         octave=False),
    Caso("control: place mal condicionado", G,
         "A = [-3 0 0 0; 3 -500 0 0; 0 2 -200 0; 0 0 100 -1000];\nk = place(A, [1; 0; 0; 0], [-0.5 -2 -5 -50]);\n"
         "ok = max(abs(k./[-1645.5 664212.8333333333 -196194253.33333334 1571479700.4166667] - 1)) < 1e-9;", octave=False),
]
