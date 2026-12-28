"""Casos MATLAB de la familia sistema: avisos, comprobación de argumentos, guardado y carga de variables."""
from heliora.validacion.matlab_casos import Caso

_GRUPO = "sistema"
_ARCHIVO = "f = [tempname '.mat'];\n"
_BORRAR = "delete(f);\nclear f\n"


def _caso(nombre, codigo, **opciones):
    """Crea un caso del grupo con el prefijo común en el nombre."""
    return Caso(f"sistema: {nombre}", _GRUPO, codigo, **opciones)


CASOS = [
    _caso("warning simple", "warning('Cuidado');", salida="Warning: Cuidado", octave=False),
    _caso("warning con formato", "warning('valor %d fuera de %s', 3, 'rango');",
          salida="Warning: valor 3 fuera de rango", octave=False),
    _caso("warning con identificador", "warning('a:b', 'valor %d', 3);", salida="Warning: valor 3", octave=False),
    _caso("warning off de un identificador",
          "warning('off', 'a:b');\nwarning('a:b', 'no');\nwarning('on', 'a:b');\nwarning('a:b', 'si');",
          salida="Warning: si", octave=False),
    _caso("warning off all", "warning('off', 'all');\nwarning('x');\nwarning('on', 'all');\nwarning('y');",
          salida="Warning: y", octave=False),
    _caso("warning on de un identificador tras off all",
          "warning('off', 'all');\nwarning('on', 'a:b');\nwarning('a:b', 's');\nwarning('z');\nwarning('on', 'all');",
          salida="Warning: s", octave=False),
    _caso("warning sin argumentos", "warning();", error=("faltan_argumentos", 1), octave=False),
    _caso("lastwarn tras warning",
          "warning('on', 'all');\nwarning('a:b', 'texto %d', 1);\n[m, i] = lastwarn();\nm1 = lastwarn;",
          salida="Warning: texto 1"),
    _caso("lastwarn con warning desactivado",
          "warning('off', 'a:b');\nwarning('a:b', 'oculto');\n[m, i] = lastwarn();\nwarning('on', 'a:b');",
          salida=""),
    _caso("lastwarn asigna", "lastwarn('mi aviso', 'x:y');\n[m, i] = lastwarn();\nlastwarn('otro');\n[m2, i2] = lastwarn();"),
    _caso("lastwarn inicial vacio", "lastwarn('');\nm = lastwarn;\nn = isempty(m);\nclear m"),
    _caso("narginchk dentro de rango",
          "a = f(1, 2);\nb = f(1, 2, 3);\nfunction r = f(x, y, z)\n  narginchk(2, 3);\n  r = nargin;\nend"),
    _caso("narginchk sin maximo",
          "a = f(1, 2, 3, 4);\nfunction r = f(varargin)\n  narginchk(1, Inf);\n  r = nargin;\nend"),
    _caso("narginchk con pocos argumentos", "a = f(1);\nfunction r = f(x, y)\n  narginchk(2, 2);\n  r = 1;\nend",
          error=("faltan_argumentos", 3)),
    _caso("narginchk con demasiados argumentos", "a = f(1, 2, 3);\nfunction r = f(x, y, z)\n  narginchk(1, 2);\n  r = 1;\nend",
          error=("demasiados_argumentos", 3)),
    _caso("narginchk fuera de una funcion", "narginchk(1, 2);", error=("no_definido", 1), octave=False),
    _caso("nargoutchk dentro de rango",
          "[a, b] = f();\nc = f();\nfunction [p, q] = f()\n  nargoutchk(0, 2);\n  p = 1;\n  q = 2;\nend"),
    _caso("nargoutchk con demasiadas salidas",
          "[a, b] = f();\nfunction [p, q] = f()\n  nargoutchk(0, 1);\n  p = 1;\n  q = 2;\nend",
          error=("demasiadas_salidas", 3)),
    _caso("nargoutchk con pocas salidas", "a = f();\nfunction [p, q] = f()\n  nargoutchk(2, 2);\n  p = 1;\n  q = 2;\nend",
          error=("faltan_argumentos", 3)),
    _caso("isfloat",
          "a = [isfloat(1), isfloat(1+2i), isfloat('a'), isfloat(true), isfloat({}), isfloat(struct())];"),
    _caso("isinteger", "a = [isinteger(1), isinteger(true), isinteger('a'), isinteger({})];"),
    _caso("isobject", "a = [isobject(1), isobject(struct()), isobject({}), isobject('a')];"),
    _caso("pause breve", "tic;\npause(0.05);\nt = toc;\nok = t >= 0.04 && t < 5;\npause(0);\nclear t"),
    _caso("pause sin argumentos", "pause;", error=("no_admitido", 1), octave=False),
    _caso("pause negativo", "pause(-1);", error=("dominio", 1), octave=False),
    _caso("pause no escalar", "pause([1 2]);", error=("tipo", 1), octave=False),
    _caso("pause infinito", "pause(Inf);", error=("no_admitido", 1), octave=False),
    _caso("pause de texto", "pause('a');", error=("tipo", 1), octave=False),
    _caso("enteros y single no admitidos",
          "n = {'int8', 'int16', 'int32', 'int64', 'uint8', 'uint16', 'uint32', 'uint64', 'single'};\n"
          "r = zeros(1, 9);\nfor k = 1:9\n  try\n    feval(n{k}, 1);\n  catch e\n"
          "    r(k) = strcmp(e.identifier, 'no_admitido');\n  end\nend\ndisp(all(r))\nclear e",
          salida="1", octave=False),
    _caso("int32 no admitido", "x = int32(5);", error=("no_admitido", 1), octave=False),
    _caso("save y load de escalares y matrices",
          _ARCHIVO + "a = 3.5; M = [1 2; 3 4]; t = 'hola'; l = true; z = 1+2i; v = [1.5 NaN Inf];\n"
          "save(f, 'a', 'M', 't', 'l', 'z', 'v');\nclear a M t l z v\nload(f);\n" + _BORRAR),
    _caso("save y load de vacios", _ARCHIVO + "e = []; z = zeros(0, 3); t = ''; c = {};\n"
          "save(f, 'e', 'z', 't', 'c');\nclear e z t c\nload(f);\n" + _BORRAR),
    _caso("save y load de celdas",
          _ARCHIVO + "c = {1, 'dos', [3 4]; {5}, true, []};\nsave(f, 'c');\nclear c\nload(f);\n" + _BORRAR),
    _caso("save y load de estructuras",
          _ARCHIVO + "s.a = 1; s.b = 'x'; s.c = {1, 2}; s.d.e = [1 2 3];\n"
          "e = struct('p', {1, 2, 3});\nsave(f, 's', 'e');\nclear s e\nload(f);\n" + _BORRAR),
    _caso("save y load conservan logicos y complejos anidados",
          _ARCHIVO + "c = {true, 1+2i, {false}};\nsave(f, 'c');\nclear c\nS = load(f);\n"
          "r = [islogical(S.c{1}), islogical(S.c{3}{1}), imag(S.c{2})];\n" + _BORRAR),
    _caso("save de una estructura sin campos no admitida", _ARCHIVO + "s = struct();\nsave(f, 's');",
          error=("no_admitido", 3), octave=False),
    _caso("save sin lista guarda todo",
          _ARCHIVO + "x = 1; y = 'abc';\nsave(f);\nclear x y\nload(f);\n" + _BORRAR),
    _caso("save con comodin",
          _ARCHIVO + "ab = 1; ac = 2; b = 3;\nsave(f, 'a*');\nclear ab ac b\nload(f);\nn = exist('b');\n" + _BORRAR),
    _caso("load con estructura de salida",
          _ARCHIVO + "a = 1; M = [1 2];\nsave(f, 'a', 'M');\nclear a M\nS = load(f);\nn = exist('a');\n" + _BORRAR),
    _caso("load de una variable",
          _ARCHIVO + "a = 1; b = 2;\nsave(f, 'a', 'b');\nclear a b\nload(f, 'a');\nn = exist('b');\n" + _BORRAR),
    _caso("save y load con sintaxis de orden",
          _ARCHIVO + "a = 7; b = 'dos';\neval(['save ' f ' a b']);\nclear a b\neval(['load ' f]);\n" + _BORRAR),
    _caso("save sin extension anade mat",
          "f = tempname;\na = 4;\nsave(f, 'a');\nclear a\nload([f '.mat']);\nok = exist([f '.mat']) == 2;\n"
          "delete([f '.mat']);\nclear f",
          octave=False),
    _caso("save de una variable inexistente avisa",
          _ARCHIVO + "a = 1;\nsave(f, 'a', 'nada');\nclear a\nload(f);\n" + _BORRAR,
          salida="Warning: Variable 'nada' not found."),
    _caso("load de un archivo inexistente", "load('no_existe_hx.mat');", error=("no_definido", 1)),
    _caso("load de una variable inexistente",
          _ARCHIVO + "a = 1;\nsave(f, 'a');\ntry\n  load(f, 'zz');\ncatch e\n  delete(f);\n  rethrow(e);\nend",
          error=("no_definido", 5)),
    _caso("save de un manejador no admitido",
          _ARCHIVO + "h = @sin;\ntry\n  save(f, 'h');\ncatch e\n  rethrow(e);\nend",
          error=("no_admitido", 4), octave=False),
    _caso("save con opcion v7.3 no admitida", _ARCHIVO + "a = 1;\nsave(f, 'a', '-v7.3');", error=("no_admitido", 3),
          octave=False),
    _caso("save de un archivo ya existente lo sobrescribe",
          _ARCHIVO + "a = 1;\nsave(f, 'a');\na = 2;\nsave(f, 'a');\nclear a\nload(f);\n" + _BORRAR),
    _caso("delete de un archivo inexistente avisa", "delete('no_existe_hx.mat');",
          salida="Warning: File 'no_existe_hx.mat' not found.", octave=False),
    _caso("tempname distintos", "a = tempname;\nb = tempname;\nok = ~strcmp(a, b) && ischar(a);\nclear a b"),
    _caso("rethrow usa el campo stack",
          "st = struct('file', {'a.m', 'b.m'}, 'name', {'a', 'b'}, 'line', {10, 20});\n"
          "s = struct('message', 'm', 'identifier', 'c:d', 'stack', st(:));\n"
          "try\n  rethrow(s);\ncatch e\nend\nn = numel(e.stack);\nl = e.stack(1).line;\nid = e.identifier;\n"
          "ok = l == 10 && strcmp(id, 'c:d');\nclear e st s",
          octave=False),
    _caso("rethrow sin stack", "s = struct('message', 'm', 'identifier', 'c:d');\n"
          "try\n  rethrow(s);\ncatch e\nend\nid = e.identifier;\nclear e s"),
    Caso("sistema: fullfile con separadores", "sistema",
         "a = strcmp(fullfile('a', '/b'), fullfile('a', 'b'));\nb = fullfile('a', '', 'b');\nb = numel(b);"),
    Caso("sistema: save y load relativos a pwd", "sistema",
         "p = pwd;\ncd(tempdir);\nx = 7;\nsave heliora_pwd x\nclear x\ncd(p);\nk = exist(fullfile(tempdir, 'heliora_pwd.mat'), 'file');\n"
         "cd(tempdir);\nload heliora_pwd\ndelete heliora_pwd.mat\ncd(p);\ndisp([k x])\nclear p k x", salida="2 7",
         octave=False),
]
