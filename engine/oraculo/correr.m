function correr(carpeta, salida)
  % Ejecuta cada caso_*.m de la carpeta en un espacio limpio y escribe sus resultados como líneas JSON.
  archivos = dir(fullfile(carpeta, 'caso_*.m'));
  fid = fopen(salida, 'w');
  for k = 1:numel(archivos)
    [~, base] = fileparts(archivos(k).name);
    fprintf(fid, '{"caso":"%s",%s}\n', base, uno(['source(''' fullfile(carpeta, archivos(k).name) ''');']));
  end
  fclose(fid);
end

function oraculo__json = uno(oraculo__orden)
  % Ejecuta un caso y devuelve los campos JSON de sus variables finales, su salida de texto y su error.
  % Un caso puede ejecutar `clear`, así que tras él no se usa ninguna variable definida antes.
  try
    oraculo__texto = evalc(oraculo__orden);
  catch oraculo__e
    oraculo__error = oraculo__e.message;
    oraculo__id = oraculo__e.identifier;
  end
  if ~exist('oraculo__texto', 'var'), oraculo__texto = ''; end
  if ~exist('oraculo__error', 'var'), oraculo__error = ''; oraculo__id = ''; end
  oraculo__nombres = who();
  oraculo__pares = {};
  for oraculo__k = 1:numel(oraculo__nombres)
    oraculo__n = oraculo__nombres{oraculo__k};
    if strncmp(oraculo__n, 'oraculo__', 9)
      continue
    end
    oraculo__pares{end+1} = ['"' oraculo__n '":' volcar(eval(oraculo__n))];
  end
  oraculo__json = ['"variables":{' strjoin(oraculo__pares, ',') '},"salida":' volcar(oraculo__texto) ...
                   ',"error":' volcar(oraculo__error) ',"id":' volcar(oraculo__id)];
end
