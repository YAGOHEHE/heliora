function texto = volcar(valor)
  % Serializa un valor de Octave como JSON con su clase, su tamaño y sus datos en orden por columnas.
  tam = sprintf('%d,', size(valor));
  cabecera = sprintf('{"clase":"%s","tam":[%s]', class(valor), tam(1:end-1));
  if ischar(valor)
    texto = [cabecera ',"texto":' cadena(valor) '}'];
  elseif isnumeric(valor) || islogical(valor)
    texto = [cabecera ',"real":' numeros(real(double(valor(:))))];
    if ~isreal(valor)
      texto = [texto ',"imag":' numeros(imag(double(valor(:))))];
    end
    texto = [texto '}'];
  elseif iscell(valor)
    texto = [cabecera ',"elementos":' lista(valor(:)) '}'];
  elseif isstruct(valor)
    campos = fieldnames(valor);
    elementos = cell(numel(valor), 1);
    for k = 1:numel(valor)
      pares = cell(numel(campos), 1);
      for c = 1:numel(campos)
        pares{c} = [cadena(campos{c}) ':' volcar(valor(k).(campos{c}))];
      end
      elementos{k} = ['{' unir(pares) '}'];
    end
    texto = [cabecera ',"campos":' lista(campos, true) ',"elementos":[' unir(elementos) ']}'];
  elseif is_function_handle(valor)
    texto = [cabecera ',"texto":' cadena(func2str(valor)) '}'];
  else
    texto = [cabecera '}'];
  end
end

function texto = numeros(v)
  % Escribe un vector de doubles con 17 cifras; los no finitos van como cadenas.
  partes = cell(numel(v), 1);
  for k = 1:numel(v)
    if isfinite(v(k))
      partes{k} = sprintf('%.17g', v(k));
    elseif isnan(v(k))
      % El NA de Octave (dato ausente) es un NaN para MATLAB; num2str lo escribiría como 'NA'.
      partes{k} = '"NaN"';
    else
      partes{k} = ['"' num2str(v(k)) '"'];
    end
  end
  texto = ['[' unir(partes) ']'];
end

function texto = lista(celda, comoCadenas)
  % Serializa cada elemento de una celda columna.
  partes = cell(numel(celda), 1);
  for k = 1:numel(celda)
    if nargin > 1 && comoCadenas
      partes{k} = cadena(celda{k});
    else
      partes{k} = volcar(celda{k});
    end
  end
  texto = ['[' unir(partes) ']'];
end

function texto = unir(partes)
  % Une cadenas con comas.
  texto = '';
  if ~isempty(partes)
    texto = strjoin(partes(:)', ',');
  end
end

function texto = cadena(c)
  % Escribe una matriz de caracteres como cadena JSON, fila a fila, con escape de sus códigos.
  if size(c, 1) > 1
    filas = cell(size(c, 1), 1);
    for k = 1:size(c, 1)
      filas{k} = cadena(c(k, :));
    end
    texto = ['[' unir(filas) ']'];
    return
  end
  % sprintf repite el formato una vez aunque no reciba datos.
  if isempty(c)
    texto = '""';
    return
  end
  texto = ['"' sprintf('\\u%04x', double(c(:)')) '"'];
end
