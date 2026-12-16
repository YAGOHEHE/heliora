"""Casos MATLAB de la familia texto."""
from heliora.validacion.matlab_casos import Caso


def _c(nombre, codigo, **kw):
    """Caso del grupo texto con el prefijo del nombre."""
    return Caso(f"texto: {nombre}", "texto", codigo, **kw)


CASOS = [
    _c("regexp inicio por defecto", "i = regexp('hola mundo', 'o');\nj = regexp('abc', 'x');"),
    _c("regexp orden por defecto de salidas",
       "[s, e, te, m, t, nm, sp] = regexp('ab12cd345', '(\\d)(\\d+)');"),
    _c("regexp match y tokens", "m = regexp('ab12cd345', '\\d+', 'match');\n"
       "t = regexp('k=v; a=b', '(\\w)=(\\w)', 'tokens');"),
    _c("regexp tokens sin grupos", "t = regexp('ab12', '\\d+', 'tokens');\ndisp(t{1}{1});", salida="12", octave=False),
    _c("regexp names", "n = regexp('2024-05', '(?<anio>\\d+)-(?<mes>\\d+)', 'names');"),
    _c("regexp names varias coincidencias", "n = regexp('a1b22', '(?<l>[a-z])(?<d>\\d+)', 'names');"),
    _c("regexp start end", "[s, e] = regexp('xaxbx', 'x', 'start', 'end');"),
    _c("regexp split", "p = regexp('a,b;;c', '[,;]', 'split');\nq = regexp('abc', 'x', 'split');"),
    _c("regexp split de vacio", "p = regexp('', 'a', 'split');\nm = regexp('', 'a', 'match');"),
    _c("regexp orden pedido y resto", "[t, m] = regexp('a1b2', '([a-z])\\d', 'tokens', 'match');\n"
       "[m2, s2, e2] = regexp('a1b2', '\\d', 'match', 'start');"),
    _c("regexp once", "m = regexp('ab12cd345', '\\d+', 'match', 'once');\n"
       "s = regexp('ab12', '\\d', 'once');"),
    _c("regexp tokens once es fila", "t = regexp('k=v; a=b', '(\\w)=(\\w)', 'tokens', 'once');\n"
       "disp(size(t));\ndisp(t{2});", salida="1 2 v", octave=False),
    _c("regexp once sin coincidencia", "m = regexp('abc', '\\d', 'match', 'once');\n"
       "t = regexp('abc', '(\\d)', 'tokens', 'once');\ns = regexp('abc', '\\d', 'start', 'once');"),
    _c("regexp texto vacio", "s = regexp('', 'a');\nm = regexp('abc', '', 'match');"),
    _c("regexp celda de textos", "m = regexp({'a1', 'b22', 'c'}, '\\d+', 'match');\n"
       "s = regexp({'a1'; 'b22'}, '\\d');"),
    _c("regexp ignorecase", "m = regexp('aAbB', 'a', 'match', 'ignorecase');\nn = regexp('aAbB', 'a', 'match');"),
    _c("regexp lineanchors", "m = regexp(sprintf('ab\\ncd'), '^\\w', 'match', 'lineanchors');\n"
       "n = regexp(sprintf('ab\\ncd'), '^\\w', 'match');"),
    _c("regexp limites de palabra", "m = regexp('the cat sat', '\\<\\w', 'match');\n"
       "n = regexp('the cat sat', '\\w\\>', 'match');"),
    _c("regexpi", "m = regexpi('aAbB', 'a', 'match');\ns = regexpi('xyZ', 'z');"),
    _c("regexp tokenExtents", "te = regexp('ab12', '([a-z])(\\d)', 'tokenExtents');"),
    _c("regexp patron invalido", "x = regexp('a', '(');", error=("dominio", 1)),
    _c("regexp opcion desconocida", "x = regexp('a', 'a', 'foo');", error=("dominio", 1)),
    _c("regexp argumento no texto", "x = regexp(1, 'a');", error=("tipo", 1)),
    _c("regexp faltan argumentos", "x = regexp('a');", error=("faltan_argumentos", 1)),
    _c("regexprep grupos", "r = regexprep('hello world', '(\\w+) (\\w+)', '$2 $1');"),
    _c("regexprep ignorecase y once", "a = regexprep('aAaA', 'a', 'x', 'ignorecase');\n"
       "b = regexprep('aaaa', 'a', 'x', 'once');\nc = regexprep('aAaA', 'a', 'x');"),
    _c("regexprep sin coincidencia y vacio", "a = regexprep('abc', 'x', 'y');\nb = regexprep('', 'a', 'b');\n"
       "c = regexprep('abc', 'b', '');"),
    _c("regexprep cero y dolar literal", "a = regexprep('abc', 'b', '[$0]');\nb = regexprep('abc', 'b', '\\$');"),
    _c("regexprep celda de textos", "a = regexprep({'ab', 'cb'}, 'b', 'X');"),
    _c("regexprep celda de patrones", "a = regexprep('abc', {'a', 'b'}, {'1', '2'});\n"
       "b = regexprep('abc', {'a', 'b'}, 'z');"),
    _c("regexprep escape en reemplazo", "a = double(regexprep('a b', ' ', '\\n'));"),
    _c("regexprep argumento no texto", "x = regexprep(1, 'a', 'b');", error=("tipo", 1)),
    _c("contains basico", "a = contains('hello world', 'lo w');\nb = contains('hello', 'x');\ndisp([a b]);",
       salida="1 0", octave=False),
    _c("contains celda de textos", "a = contains({'abc', 'xyz', 'bcd'}, 'bc');\n"
       "b = contains({'abc'; 'xyz'}, 'z');\ndisp(a);\ndisp(b);", salida="1 0 1 0 1", octave=False),
    _c("contains patron en celda", "a = contains('hello', {'x', 'ell'});\nb = contains('hello', {'x', 'y'});\n"
       "c = contains({'ab', 'cd'}, {'a', 'd'});\ndisp([a b]);\ndisp(c);", salida="1 0 1 1", octave=False),
    _c("contains IgnoreCase", "a = contains('Hello', 'hello', 'IgnoreCase', true);\n"
       "b = contains('Hello', 'hello');\nc = contains('Hello', 'hello', 'IgnoreCase', false);\ndisp([a b c]);",
       salida="1 0 0", octave=False),
    _c("contains argumento no texto", "x = contains(1, 'a');", error=("tipo", 1)),
    _c("startsWith", "a = startsWith('hello', 'he');\nb = startsWith('hello', 'lo');\n"
       "c = startsWith({'ab', 'ba', 'cc'}, 'a');\nd = startsWith('hello', {'x', 'h'});"),
    _c("startsWith IgnoreCase y vacio", "a = startsWith('Hello', 'he', 'IgnoreCase', true);\n"
       "b = startsWith('Hello', 'he');\nc = startsWith('abc', '');\nd = startsWith('', 'a');"),
    _c("endsWith", "a = endsWith('hello', 'lo');\nb = endsWith('hello', 'he');\n"
       "c = endsWith({'ab', 'ba', 'cc'}, 'a');\nd = endsWith('hello', {'x', 'o'});"),
    _c("endsWith IgnoreCase y vacio", "a = endsWith('Hello', 'LO', 'IgnoreCase', true);\n"
       "b = endsWith('Hello', 'LO');\nc = endsWith('abc', '');\nd = endsWith('', 'a');"),
    _c("endsWith argumento no texto", "x = endsWith('a', 1);", error=("tipo", 1)),
    _c("blanks", "a = blanks(3);\nb = ['[' blanks(2) ']'];\nn = length(blanks(0));"),
    _c("blanks negativo", "x = blanks(-1);", error=("tipo", 1)),
    _c("deblank", "a = deblank('ab   ');\nb = deblank('   ');\nc = deblank('  ab');\nd = deblank('');\n"
       "e = deblank(sprintf('ab\\t\\n '));"),
    _c("deblank celda", "a = deblank({'a  ', ' b '});"),
    _c("dec2bin", "a = dec2bin(5);\nb = dec2bin(0);\nc = dec2bin(5, 8);\nd = dec2bin(255);\ne = dec2bin(1, 1);"),
    _c("dec2bin negativo", "a = dec2bin(-1);\nb = dec2bin(-3);\nc = dec2bin(-129);"),
    _c("dec2bin no entero", "x = dec2bin(1.5);", error=("tipo", 1)),
    _c("bin2dec", "a = bin2dec('101');\nb = bin2dec('0');\nc = bin2dec('11111111');\nd = bin2dec('1 0 1');\n"
       "e = bin2dec('12');"),
    _c("bin2dec celda", "a = bin2dec({'1', '10', '11'});"),
    _c("dec2hex", "a = dec2hex(255);\nb = dec2hex(0);\nc = dec2hex(255, 4);\nd = dec2hex(4096);"),
    _c("hex2dec", "a = hex2dec('FF');\nb = hex2dec('ff');\nc = hex2dec('0');\nd = hex2dec('1G');\n"
       "e = hex2dec({'A', '10'});"),
    _c("num2str con formato", "a = num2str(pi, '%10.5f');\nb = num2str(42, '%d');\nc = num2str([1 2 3], '%d');\n"
       "d = num2str([1 2 3], '%d,');\ne = num2str(3, '%05.1f');"),
    _c("num2str con precision", "a = num2str(pi, 8);\nb = num2str(1234.5678, 3);\nc = num2str(0.5, 4);"),
    _c("num2str basico", "a = num2str(1234567);\nb = num2str(-0.5);\nc = num2str(true);\nd = num2str([1 2 3]);\n"
       "e = num2str(3.14159265);\nf = strcmp(num2str(NaN), 'NaN');\ng = strcmp(num2str(-Inf), '-Inf');"),
    _c("num2str de matriz", "x = num2str([1 2; 3 4]);", error=("no_admitido", 1)),
    _c("sprintf con vectores", "a = sprintf('%d,', [1 2 3]);\nb = sprintf('%d-%d;', [1 2; 3 4]);\n"
       "c = sprintf('%s=%d ', 'ab', 5);\nd = sprintf('%d', []);\ne = sprintf('%d and %d', 1);"),
    _c("sprintf con celda", "x = sprintf('%d', {1});", error=("tipo", 1)),
    _c("fliplr de texto", "a = fliplr('abc');\nb = fliplr('');\nc = fliplr('a');"),
]
