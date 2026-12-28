"""Casos MATLAB de la familia señal: Fourier, filtros, ventanas, espectros, picos, correlación y remuestreo.

Donde el paquete `signal` de Octave se aparta de MATLAB (`fir1`, `pwelch`, `spectrogram`, `findpeaks`, `resample`),
el caso comprueba el resultado contra la definición o contra propiedades exactas.
"""
from heliora.validacion.matlab_casos import Caso

G = "senal"
PAQUETES = ("signal",)

CASOS = [
    # Fourier
    Caso("senal: fft", G, "x = [1 2 3 4 5];\na = fft(x);\nb = fft(x');\nc = fft(x, 8);\nd = fft(x, 3);\ne = fft([1 2; 3 4; 5 6]);\nf = fft([1 2; 3 4; 5 6], [], 2);\ng = fft([1 2 3; 4 5 6], 4, 1);"),
    Caso("senal: ifft", G, "x = [1 -2 3 0.5];\na = ifft(fft(x));\nr = isreal(a);\nb = ifft([1 2i 3]);\nc = ifft([10 1+i 2 1-i], 6);\nd = ifft([1 2; 3 4], [], 2);"),
    Caso("senal: ifft simetrica", G, "a = ifft([4 1+2i 0 5], 'symmetric');\nb = ifft([0 4 0 0], 'symmetric');\nc = ifft([1 2i 7], 'symmetric');\n"
         "ok = isreal(a) && max(abs(a - ifft([4 1+2i 0 1-2i]))) < 1e-15 && max(abs(b - [2 0 -2 0])) < 1e-15 && max(abs(c - ifft([1 2i -2i]))) < 1e-15;", octave=False),
    Caso("senal: fft compleja y vacia", G, "a = fft([1+2i, 3-1i, 2]);\nb = fft([]);\nn = size(fft(zeros(0, 3)));"),
    Caso("senal: ifft de fft real", G,
         "ok = true;\nfor n = [1 2 6 7 100 128 1000]\n  x = sin((1:n).^2);\n  y = ifft(fft(x));\n"
         "  ok = ok && isreal(y) && max(abs(y - x)) < 1e-14 && isreal(ifft(fft(x).*fft(x)));\nend", octave=False),
    Caso("senal: fftshift", G, "a = fftshift(1:5);\nb = fftshift(1:4);\nc = ifftshift(1:5);\nd = fftshift([1 2 3; 4 5 6; 7 8 9]);\ne = fftshift([1 2 3; 4 5 6], 2);\nf = ifftshift(fftshift((1:7)'));"),
    Caso("senal: nextpow2", G, "a = nextpow2([1 2 3 4 5 1000 1024 0.3 0 -9]);\nb = nextpow2(1025);"),
    Caso("senal: espectro de amplitud", G,
         "fs = 1000;\nt = (0:999)/fs;\nx = 0.7*sin(2*pi*50*t) + sin(2*pi*120*t);\nX = abs(fft(x))/1000;\nP = X(1:501);\nP(2:end-1) = 2*P(2:end-1);\n"
         "[m, k] = max(P);\nr = [k - 1, round(m*1e9)/1e9, round(P(51)*1e9)/1e9];\nclear X P t x m"),
    Caso("senal: fft dimension", G, "a = fft([1 2 3], [], 0);", error=("dominio", 1), octave=False),
    Caso("senal: dimension fraccionaria", G, "a = filter(1, [1 1], [1 2; 3 4], [], 1.5);", error=("dominio", 1), octave=False),
    Caso("senal: vacios", G, "a = size(fft([1 2 3], 0));\nb = size(fft([1; 2; 3], 0));\nc = size(filter(1, [1 -0.5], zeros(1, 0)));\nd = size(fft(zeros(1, 0), 4));"),
    Caso("senal: vacios sin Octave", G, "ok = isequal(size(detrend(zeros(1, 0))), [1 0]) && isequal(size(ifft([1 2], 0)), [1 0]) && isequal(fftshift([1 2 3], 3), [1 2 3]);", octave=False),
    # Ventanas
    Caso("senal: ventanas", G, "a = hann(5);\nb = hamming(6);\nc = blackman(7);\nd = kaiser(6, 3);\ne = rectwin(3);\nf = bartlett(6);\ng = triang(5);\nh = triang(6);"),
    Caso("senal: hanning", G, "k = hanning(4);\nok = max(abs(k - 0.5*(1 - cos(2*pi*(1:4)'/5)))) < 1e-15;", octave=False),
    Caso("senal: ventanas periodicas", G, "a = hann(6, 'periodic');\nb = hamming(5, 'periodic');\nc = blackman(4, 'symmetric');"),
    Caso("senal: ventana de un punto", G, "a = [hann(1) hamming(1) blackman(1) kaiser(1) bartlett(1) triang(1)];"),
    Caso("senal: ventana opcion", G, "a = hann(5, 'otra');", error=("no_admitido", 1), octave=False),
    # Filtros
    Caso("senal: filter", G,
         "x = [1 2 3 4 5 4 3];\na = filter(1, [1 -0.5], x);\nb = filter([1 1 1]/3, 1, x');\n[c, z] = filter([1 2], [2 0.5 0.1], x);\nd = filter([1 2], [2 0.5 0.1], x, [0.3; -0.2]);\n"
         "e = filter([1 1], 1, [1 2; 3 4; 5 6]);\nf = filter([1 1], 1, [1 2 3; 4 5 6], [], 2);"),
    Caso("senal: filter por bloques", G,
         "x = sin(1:20);\nb = [0.2 0.3];\na = [1 -0.7 0.1];\ny = filter(b, a, x);\n[p, z] = filter(b, a, x(1:8));\nq = filter(b, a, x(9:20), z);\nok = max(abs([p q] - y)) < 1e-14;\nclear x y p q z"),
    Caso("senal: filter a cero", G, "y = filter(1, [0 1], 1:3);", error=("dominio", 1)),
    Caso("senal: filter estado", G, "x = 1;\ny = filter(1, [1 2 3], 1:3, 5);", error=("dimensiones", 2)),
    Caso("senal: filter estado de varias columnas", G,
         "x = [1 2; 3 4; 5 6];\ny = filter([1 1], 1, x, 5);\nz = filter([1 1], 1, x, [5 7]);\nok = isequal(y, [6 7; 4 6; 8 10]) && isequal(z, [6 9; 4 6; 8 10]);", octave=False),
    Caso("senal: filter estado traspuesto", G, "y = filter(1, [1 0 0 0.5], ones(5, 2), ones(2, 3));", error=("dimensiones", 1)),
    Caso("senal: filtfilt", G,
         "x = sin((1:40)/3) + (1:40)/10;\n[b, a] = butter(2, 0.3);\ny = filtfilt(b, a, x);\nz = filtfilt([1 1 1]/3, 1, x');\nw = filtfilt(b, a, [x' 2*x']);\nclear x a b"),
    Caso("senal: filtfilt corta", G, "y = filtfilt([1 1 1], 1, 1:6);", error=("dimensiones", 1), octave=False),
    Caso("senal: butter", G,
         "[b, a] = butter(3, 0.2);\n[c, d] = butter(2, 0.6, 'high');\n[e, f] = butter(2, [0.2 0.5]);\n[g, h] = butter(1, [0.2 0.5], 'stop');\nm = butter(2, 0.3);"),
    Caso("senal: filtros analogicos", G,
         "[b, a] = butter(3, 1, 's');\nok = isequal(size(b), [1 4]) && isequal(b(1:3), [0 0 0]) && abs(b(4) - 1) < 1e-12;\n"
         "[b, a] = butter(2, [1 4], 's');\nok = ok && isequal(size([b; a]), [2 5]) && abs(b(3) - 9) < 1e-12 && isequal(b([1 2 4 5]), [0 0 0 0]);\n"
         "[b, a] = cheby1(3, 1, 2, 's');\nok = ok && isequal(size(b), size(a)) && abs(polyval(b, 0)/polyval(a, 0) - 1) < 1e-12;\n"
         "[b, a] = butter(2, 10, 's');\nok = ok && abs(abs(polyval(b, 10i)/polyval(a, 10i)) - 1/sqrt(2)) < 1e-12;", octave=False),
    Caso("senal: butter ceros y polos", G,
         "[z, p, k] = butter(3, 0.25);\nz = sort(real(z));\nr = sort(abs(p));\nn = [size(z) size(p)];\nz = round(z*1e4)/1e4;\nclear p"),
    Caso("senal: cheby1", G, "[b, a] = cheby1(4, 0.5, 0.3);\n[c, d] = cheby1(3, 1, 0.4, 'high');\n[e, f] = cheby1(2, 1, [0.3 0.6]);"),
    Caso("senal: butter frecuencia", G, "[b, a] = butter(2, 1.5);", error=("dominio", 1), octave=False),
    Caso("senal: butter tipo", G, "[b, a] = butter(2, 0.5, 'stop');", error=("dimensiones", 1), octave=False),
    Caso("senal: fir1", G,
         "b = fir1(20, 0.3);\nk = (-10:10);\ns = 0.3*ones(1, 21);\ns(k ~= 0) = sin(0.3*pi*k(k ~= 0))./(pi*k(k ~= 0));\nw = 0.54 - 0.46*cos(2*pi*(0:20)/20);\n"
         "s = s.*w;\ns = s/sum(s);\nok = max(abs(b - s)) < 1e-14 && abs(sum(b) - 1) < 1e-14;", octave=False),
    Caso("senal: fir1 tipos", G,
         "alto = fir1(30, 0.4, 'high');\nbanda = fir1(30, [0.3 0.6]);\npara = fir1(30, [0.3 0.6], 'stop');\nmulti = fir1(40, [0.2 0.4 0.6]);\notra = fir1(40, [0.2 0.4 0.6], 'DC-1');\n"
         "g = @(b, w) abs(sum(b.*exp(-1i*pi*w*(0:numel(b) - 1))));\n"
         "ok = abs(g(alto, 1) - 1) < 1e-12 && g(alto, 0) < 0.01 && abs(g(banda, 0.45) - 1) < 1e-12 && g(banda, 0) < 0.01 && abs(g(para, 0) - 1) < 1e-12 && g(para, 0.45) < 0.01 ...\n"
         "  && abs(g(multi, 0.3) - 1) < 1e-12 && g(multi, 0) < 0.01 && g(multi, 0.5) < 0.1 && g(multi, 0.9) > 0.9 ...\n  && abs(g(otra, 0) - 1) < 1e-12 && g(otra, 0.3) < 0.1 && g(otra, 0.5) > 0.9 && g(otra, 0.9) < 0.1;\nclear g", octave=False),
    Caso("senal: fir1 orden impar", G, "b = fir1(5, 0.5, 'high');\nw = lastwarn;\nn = numel(b);\nok = n == 7 && contains(w, 'Odd order');", octave=False),
    Caso("senal: fir1 ventana", G, "b = fir1(4, 0.5, rectwin(5), 'noscale');\nok = max(abs(b - [0 1/pi 0.5 1/pi 0])) < 1e-14;", octave=False),
    Caso("senal: freqz", G,
         "[h, w] = freqz([1 2 1], [4 -1 0.5], 8);\n[g, v] = freqz([1 1], 1, 4, 'whole');\n[k, f] = freqz([1 1], [1 0.5], 5, 100);\n[m, u] = freqz([1 0 -1], 1, [0.1 0.5 1]);\nn = size(freqz(1, [1 0.5]));"),
    # Correlación y tendencia
    Caso("senal: xcorr", G,
         "x = [1 2 3 4];\ny = [2 0 1 1];\n[a, l] = xcorr(x, y);\nb = xcorr(x);\n[c, k] = xcorr(x, y, 2);\nd = xcorr(x, y, 'biased');\ne = xcorr(x, y, 'unbiased');\nf = xcorr(x, 'coeff');\ng = xcorr(x', y', 1);\nh = xcorr([1 2 3 4 5], [1 2]);"),
    Caso("senal: xcorr compleja", G, "a = xcorr([1+1i 2 3i], [1 1i 2]);"),
    Caso("senal: xcorr retardo", G,
         "x = [0 0 1 2 1 0 0 0];\ny = [0 0 0 0 1 2 1 0];\n[r, l] = xcorr(y, x);\n[m, k] = max(r);\nok = l(k) == 2 && isequal(size(l), [1 15]);\ns = xcorr(x, 20);\nok = ok && numel(s) == 41 && s(1) == 0;", octave=False),
    Caso("senal: xcorr escala", G, "r = xcorr([1 2 3], [1 2], 'coeff');", error=("dimensiones", 1), octave=False),
    Caso("senal: detrend", G, "x = [1 3 2 5 4 8];\na = detrend(x);\nb = detrend(x', 0);\nc = detrend(x, 'constant');\nd = detrend(x, 2);\ne = detrend([x' 2*x'], 'linear');"),
    Caso("senal: detrend con opcion de NaN", G, "a = detrend((1:200).^2, 1, 'omitnan');", error=("no_admitido", 1), octave=False),
    Caso("senal: detrend con cortes", G,
         "t = (1:20)';\nx = 2*t - 3*max(t - 8, 0) + 5;\ny = detrend(x, 1, 8);\nok = max(abs(y)) < 1e-12 && max(abs(detrend(x))) > 1 && isequal(y, detrend(x, 1, t == 8));\nclear y", octave=False),
    # Espectros
    Caso("senal: periodogram", G,
         "x = [1 2 0 -1 3 1 2];\nw = hamming(7);\n[p, f] = periodogram(x, w, 16, 100);\nX = abs(fft(x'.*w, 16)).^2/(100*sum(w.^2));\nX = X(1:9);\nX(2:8) = 2*X(2:8);\n"
         "[q, g] = periodogram(x, [], 7);\nY = abs(fft(x')).^2/(2*pi*7);\nY = [Y(1); 2*Y(2:4)];\n"
         "ok = max(abs(p - X)) < 1e-14 && max(abs(f - (0:8)'*100/16)) < 1e-12 && max(abs(q - Y)) < 1e-14 && max(abs(g - 2*pi*(0:3)'/7)) < 1e-14;\n"
         "[r, h] = periodogram(x);\nok = ok && numel(r) == 129;", octave=False),
    Caso("senal: periodogram potencia", G,
         "n = 200;\nx = 3*cos(2*pi*20*(0:n - 1)/n) + 1;\n[p, f] = periodogram(x, [], n, n, 'power');\n[d, f] = periodogram(x, [], n, n);\n[c, g] = periodogram(x, [], n, n, 'centered');\n[t, h] = periodogram(x, [], n, n, 'twosided');\n"
         "ok = abs(p(21) - 4.5) < 1e-10 && abs(p(1) - 1) < 1e-10 && abs(sum(d) - mean(x.^2)) < 1e-10 && abs(sum(c) - sum(d)) < 1e-10 && abs(sum(t) - sum(d)) < 1e-10 ...\n"
         "  && g(1) == -99 && g(end) == 100 && h(end) == 199;", octave=False),
    Caso("senal: periodogram plegado", G,
         "x = [1 2 3 4 5 6 7];\np = periodogram(x, [], 4, 1, 'twosided');\nok = max(abs(p - abs(fft([1+5; 2+6; 3+7; 4])).^2/7)) < 1e-12;", octave=False),
    Caso("senal: pwelch", G,
         "x = sin(0.7*(1:100)) + cos((1:100).^2);\nw = hamming(32);\n[p, f] = pwelch(x, 32, 16, 64, 10);\ns = zeros(64, 1);\nfor k = 0:4\n  s = s + abs(fft(x(k*16 + (1:32))'.*w, 64)).^2;\nend\n"
         "s = s/5/(10*sum(w.^2));\ns = s(1:33);\ns(2:32) = 2*s(2:32);\nok = max(abs(p - s)) < 1e-13 && abs(f(end) - 5) < 1e-14;\n"
         "a = pwelch(x);\nb = pwelch(x, hamming(22), 11, 256);\nok = ok && isequal(a, b) && numel(a) == 129;", octave=False),
    Caso("senal: pwelch columnas", G, "x = [sin(1:50)' cos(1:50)'];\na = pwelch(x, 20);\nok = isequal(size(a), [129 2]) && max(abs(a(:, 2) - pwelch(x(:, 2), 20))) < 1e-15;", octave=False),
    Caso("senal: pwelch solape", G, "a = pwelch(1:50, 10, 10);", error=("dominio", 1), octave=False),
    Caso("senal: spectrogram", G,
         "x = cos(0.3*(1:100));\nw = hamming(20);\n[s, f, t, p] = spectrogram(x, w, 10, 32, 50);\n"
         "ok = isequal(size(s), [17 9]) && isequal(size(p), [17 9]) && max(abs(t - (10:10:90)/50)) < 1e-14 && abs(f(end) - 25) < 1e-12;\n"
         "X = fft(x(31:50)'.*w, 32);\nok = ok && max(abs(s(:, 4) - X(1:17))) < 1e-13;\nd = abs(s(:, 4)).^2/(50*sum(w.^2));\nd(2:16) = 2*d(2:16);\nok = ok && max(abs(p(:, 4) - d)) < 1e-14;\n"
         "[s, f, t] = spectrogram(x, 20);\nok = ok && abs(t(1) - 10/(2*pi)) < 1e-14 && abs(f(end) - pi) < 1e-14;", octave=False),
    # Picos
    Caso("senal: findpeaks", G,
         "y = [0 2 1 3 0 5 4 5 0];\n[p, k] = findpeaks(y);\nok = isequal(p, [2 3 5 5]) && isequal(k, [2 4 6 8]);\n[q, m] = findpeaks(y');\nok = ok && isequal(q, p') && isequal(m, k');\n"
         "[r, l] = findpeaks([1 3 3 3 1 2 2]);\nok = ok && r == 3 && l == 2;\nok = ok && isempty(findpeaks([3 2 1])) && isempty(findpeaks([1 1 1]));", octave=False),
    Caso("senal: findpeaks opciones", G,
         "y = [0 2 1 3 0 5 4 6 0];\n[p, a] = findpeaks(y, 'MinPeakHeight', 2);\n[p, b] = findpeaks(y, 'MinPeakProminence', 1.5);\n[p, c] = findpeaks(y, 'MinPeakDistance', 2);\n[p, d] = findpeaks(y, 'Threshold', 2);\n"
         "[p, e] = findpeaks(y, 'SortStr', 'descend', 'NPeaks', 2);\n[p, f] = findpeaks(y, 10, 'MinPeakDistance', 0.15);\n"
         "ok = isequal(a, [4 6 8]) && isequal(b, [4 8]) && isequal(c, [4 8]) && isequal(d, [4 8]) && isequal(e, [8 6]) && max(abs(f - [0.1 0.3 0.5 0.7])) < 1e-15;", octave=False),
    Caso("senal: findpeaks ancho y prominencia", G,
         "y = [0 1 2 3 4 3 2 1 0 2 0];\n[p, k, w, r] = findpeaks(y);\nok = isequal(p, [4 2]) && isequal(k, [5 10]) && isequal(w, [4 1]) && isequal(r, [4 2]);\n"
         "x = [0 1 2 3 4 6 8 10 12 13 14];\n[p, k, w] = findpeaks(y, x);\nok = ok && isequal(k, [4 13]) && isequal(w, [6 1]);\n[p, k] = findpeaks(y, 'MinPeakWidth', 2);\nok = ok && k == 5;", octave=False),
    Caso("senal: findpeaks orientacion de x", G, "[p, k, w, r] = findpeaks([0; 2; 0; 3; 0], 0:4);\nok = isequal(size(p), [2 1]) && isequal(k, [1 3]) && isequal(size(w), [1 2]) && isequal(size(r), [2 1]);", octave=False),
    Caso("senal: findpeaks numero de picos", G, "p = findpeaks([0 1 0 2 0], 'NPeaks', -1);", error=("dominio", 1), octave=False),
    Caso("senal: findpeaks con NaN", G, "[p, k] = findpeaks([0 2 0 NaN 5 4 0 3 0]);\nok = isequal(k, [2 8]);", octave=False),
    Caso("senal: findpeaks con infinitos", G,
         "[p, k, w, r] = findpeaks([Inf 1 3 1 Inf]);\nok = isequal(p, [Inf 3 Inf]) && isequal(k, [1 3 5]) && isequal(r, [Inf 2 Inf]);\n"
         "[p, k] = findpeaks([0 Inf Inf 0 1 0]);\nok = ok && isequal(k, [2 3 5]);", octave=False),
    Caso("senal: findpeaks corto", G, "p = findpeaks([1 2]);", error=("dimensiones", 1), octave=False),
    # Remuestreo
    Caso("senal: resample", G,
         "t = (0:199)/100;\nx = sin(2*pi*3*t);\ny = resample(x, 3, 2);\nu = (0:299)/150;\nok = isequal(size(y), [1 300]) && max(abs(y(50:250) - sin(2*pi*3*u(50:250)))) < 1e-2;\n"
         "z = resample(x', 1, 4);\nok = ok && isequal(size(z), [50 1]);\n[w, b] = resample(1:7, 2, 1);\nok = ok && numel(w) == 14 && numel(b) == 41 && abs(sum(b) - 2) < 1e-12 && max(abs(b - fliplr(b))) < 1e-14 ...\n"
         "  && isequal(resample([1 2 3], 4, 4), [1 2 3]) && max(abs(resample(x, 6, 4) - y)) < 1e-14;", octave=False),
    Caso("senal: resample definicion", G,
         "x = [1 -2 3 0.5 2 1 -1 4];\np = 3;\nq = 2;\n[y, b] = resample(x, p, q);\ns = zeros(1, numel(x)*p);\ns(1:p:end) = x;\ns = conv(s, b);\ns = s((numel(b) - 1)/2 + 1:end);\ns = s(1:q:q*(numel(y) - 1) + 1);\nok = max(abs(y - s)) < 1e-13;", octave=False),
    Caso("senal: resample cero", G, "y = resample(1:5, 0, 2);", error=("dominio", 1), octave=False),
]
