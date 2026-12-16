//! Resaltado de sintaxis MATLAB y utilidades de edición de texto del editor de guiones.

use crate::tema;
use egui::text::{LayoutJob, TextFormat};
use egui::FontId;
use std::ops::Range;

const CLAVES: [&str; 25] = [
    "if", "elseif", "else", "end", "for", "parfor", "while", "switch", "case", "otherwise", "try", "catch", "function", "return", "break", "continue", "global", "persistent", "classdef", "properties",
    "methods", "events", "enumeration", "spmd", "arguments",
];

/// Indica si la línea, sin espacios en los extremos, es exactamente `marca`.
fn es_marca(linea: &[(usize, char)], marca: &str) -> bool {
    let s: String = linea.iter().map(|(_, c)| *c).collect();
    s.trim() == marca
}

/// Resalta código MATLAB con la misma paleta y fuente que el resaltado de Python.
pub fn resaltar_matlab(texto: &str) -> LayoutJob {
    let f = FontId::monospace(13.5);
    let formato = |color| TextFormat { font_id: f.clone(), color, ..Default::default() };
    let normal = formato(tema::p().texto);
    let clave = formato(tema::p().series[2]);
    let cadena = formato(tema::p().series[2]);
    let coment = formato(tema::p().texto_3);
    let numero = formato(tema::p().series[1]);
    let func = formato(tema::p().acento_2);
    let mut j = LayoutJob::default();
    let c: Vec<(usize, char)> = texto.char_indices().collect();
    let fin_de = |k: usize| if k < c.len() { c[k].0 } else { texto.len() };
    let hasta_fin_de_linea = |mut k: usize| {
        while k < c.len() && c[k].1 != '\n' {
            k += 1;
        }
        k
    };
    // Verdadero si el último carácter emitido admite una comilla de traspuesta justo detrás.
    let mut traspuesta_ok = false;
    let mut i = 0;
    while i < c.len() {
        let ch = c[i].1;
        let ini = c[i].0;
        let inicio_de_linea = i == 0 || c[i - 1].1 == '\n';
        let sig = |d: usize| c.get(i + d).map(|x| x.1);
        if inicio_de_linea && es_marca(&c[i..hasta_fin_de_linea(i)], "%{") {
            let mut k = hasta_fin_de_linea(i);
            loop {
                if k >= c.len() {
                    break;
                }
                let ini_l = k + 1;
                let fin_l = hasta_fin_de_linea(ini_l);
                k = fin_l;
                if es_marca(&c[ini_l.min(c.len())..fin_l], "%}") {
                    break;
                }
            }
            j.append(&texto[ini..fin_de(k)], 0.0, coment.clone());
            i = k;
            traspuesta_ok = false;
        } else if ch == '%' || (ch == '.' && sig(1) == Some('.') && sig(2) == Some('.')) {
            let k = hasta_fin_de_linea(i);
            j.append(&texto[ini..fin_de(k)], 0.0, coment.clone());
            i = k;
            traspuesta_ok = false;
        } else if ch == '"' || (ch == '\'' && !traspuesta_ok) {
            let mut k = i + 1;
            while k < c.len() && c[k].1 != '\n' {
                if c[k].1 == ch {
                    if k + 1 < c.len() && c[k + 1].1 == ch {
                        k += 2;
                        continue;
                    }
                    k += 1;
                    break;
                }
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, cadena.clone());
            i = k;
            traspuesta_ok = false;
        } else if ch == '\'' {
            j.append("'", 0.0, normal.clone());
            i += 1;
        } else if ch.is_ascii_digit() || (ch == '.' && sig(1).is_some_and(|d| d.is_ascii_digit())) {
            let mut k = i;
            let digitos = |mut k: usize| {
                while k < c.len() && c[k].1.is_ascii_digit() {
                    k += 1;
                }
                k
            };
            k = digitos(k);
            // `1.*x` y `1.'` son operadores elementales, no parte del número.
            if k < c.len() && c[k].1 == '.' && !matches!(c.get(k + 1).map(|x| x.1), Some('*' | '/' | '\\' | '^' | '\'' | '.')) {
                k = digitos(k + 1);
            }
            if k < c.len() && matches!(c[k].1, 'e' | 'E') {
                let m = if k + 1 < c.len() && matches!(c[k + 1].1, '+' | '-') { k + 2 } else { k + 1 };
                if m < c.len() && c[m].1.is_ascii_digit() {
                    k = digitos(m);
                }
            }
            if k < c.len() && matches!(c[k].1, 'i' | 'j') && !c.get(k + 1).is_some_and(|x| x.1.is_alphanumeric() || x.1 == '_') {
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, numero.clone());
            i = k;
            traspuesta_ok = true;
        } else if ch.is_alphabetic() || ch == '_' {
            let mut k = i;
            while k < c.len() && (c[k].1.is_alphanumeric() || c[k].1 == '_') {
                k += 1;
            }
            let pal = &texto[ini..fin_de(k)];
            let fmt = if CLAVES.contains(&pal) {
                clave.clone()
            } else if k < c.len() && c[k].1 == '(' {
                func.clone()
            } else {
                normal.clone()
            };
            j.append(pal, 0.0, fmt);
            i = k;
            traspuesta_ok = true;
        } else {
            // Un salto de línea cierra el tramo para que la detección de bloques vea el inicio de línea.
            let mut k = i + 1;
            while k < c.len() && c[k - 1].1 != '\n' && !(c[k].1.is_alphanumeric() || matches!(c[k].1, '_' | '%' | '.' | '"' | '\'')) {
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, normal.clone());
            traspuesta_ok = matches!(c[k - 1].1, ')' | ']' | '}' | '.');
            i = k;
        }
    }
    j
}

/// Indica si la línea inicia una sección de celda (`%%` tras espacios).
fn es_inicio_de_seccion(linea: &str) -> bool {
    linea.trim_start().starts_with("%%")
}

/// Posiciones de byte de inicio de cada línea, con su texto.
fn lineas(texto: &str) -> impl Iterator<Item = (usize, &str)> {
    texto.split_inclusive('\n').scan(0, |pos, l| {
        let ini = *pos;
        *pos += l.len();
        Some((ini, l))
    })
}

/// Rangos de bytes de las secciones delimitadas por líneas `%%`; la primera va del inicio a la primera `%%`.
pub fn secciones(texto: &str) -> Vec<Range<usize>> {
    let mut inicios: Vec<usize> = lineas(texto).filter(|(_, l)| es_inicio_de_seccion(l)).map(|(p, _)| p).collect();
    if inicios.first() != Some(&0) && !texto.is_empty() {
        inicios.insert(0, 0);
    }
    let mut fines: Vec<usize> = inicios.iter().skip(1).copied().collect();
    fines.push(texto.len());
    inicios.into_iter().zip(fines).map(|(a, b)| a..b).collect()
}

/// Sección que contiene el byte indicado; el límite entre dos secciones pertenece a la segunda.
pub fn seccion_en(texto: &str, byte: usize) -> Range<usize> {
    let byte = byte.min(texto.len());
    let todas = secciones(texto);
    todas
        .iter()
        .find(|r| r.contains(&byte))
        .or(todas.last())
        .cloned()
        .unwrap_or(0..texto.len())
}

/// Números de línea (desde 0) de las líneas `%%`.
pub fn lineas_de_seccion(texto: &str) -> Vec<usize> {
    lineas(texto).enumerate().filter(|(_, (_, l))| es_inicio_de_seccion(l)).map(|(n, _)| n).collect()
}

/// Comenta o descomenta las líneas tocadas por `rango`; devuelve el texto nuevo y el rango que cubre esas líneas.
///
/// Un rango que termina justo tras un salto de línea no toca la línea siguiente. Las líneas en blanco no se comentan.
pub fn alternar_comentario(texto: &str, rango: Range<usize>, comentar: bool, prefijo: &str) -> (String, Range<usize>) {
    let fin = rango.end.min(texto.len());
    let ini = rango.start.min(fin);
    let ini_l = texto[..ini].rfind('\n').map_or(0, |p| p + 1);
    let ultimo = if fin > ini && texto.as_bytes()[fin - 1] == b'\n' { fin - 1 } else { fin };
    let fin_l = texto[ultimo..].find('\n').map_or(texto.len(), |p| ultimo + p);
    let marca = prefijo.trim_end();
    let bloque: Vec<String> = texto[ini_l..fin_l]
        .split('\n')
        .map(|l| {
            if l.trim().is_empty() {
                l.to_string()
            } else if comentar {
                format!("{prefijo}{l}")
            } else {
                let sin_sangria = l.trim_start();
                match sin_sangria.strip_prefix(marca) {
                    Some(resto) => format!("{}{}", &l[..l.len() - sin_sangria.len()], resto.strip_prefix(' ').unwrap_or(resto)),
                    None => l.to_string(),
                }
            }
        })
        .collect();
    let bloque = bloque.join("\n");
    let nuevo = format!("{}{}{}", &texto[..ini_l], bloque, &texto[fin_l..]);
    (nuevo, ini_l..ini_l + bloque.len())
}

/// Compara dos caracteres, opcionalmente sin distinguir mayúsculas.
fn iguales(a: char, b: char, distinguir: bool) -> bool {
    a == b || (!distinguir && a.to_lowercase().eq(b.to_lowercase()))
}

/// Rangos de bytes de las apariciones de `patron`, sin solapamientos y en límites de carácter.
pub fn buscar(texto: &str, patron: &str, distinguir_mayusculas: bool) -> Vec<Range<usize>> {
    let pat: Vec<char> = patron.chars().collect();
    if pat.is_empty() {
        return Vec::new();
    }
    let c: Vec<(usize, char)> = texto.char_indices().collect();
    let mut res = Vec::new();
    let mut i = 0;
    while i + pat.len() <= c.len() {
        if pat.iter().enumerate().all(|(d, p)| iguales(c[i + d].1, *p, distinguir_mayusculas)) {
            let fin = c.get(i + pat.len()).map_or(texto.len(), |x| x.0);
            res.push(c[i].0..fin);
            i += pat.len();
        } else {
            i += 1;
        }
    }
    res
}

/// Sustituye todas las apariciones de `patron` por `por`; devuelve el texto y el número de sustituciones.
pub fn reemplazar_todo(texto: &str, patron: &str, por: &str, distinguir_mayusculas: bool) -> (String, usize) {
    let coincidencias = buscar(texto, patron, distinguir_mayusculas);
    let mut salida = String::with_capacity(texto.len());
    let mut desde = 0;
    for r in &coincidencias {
        salida.push_str(&texto[desde..r.start]);
        salida.push_str(por);
        desde = r.end;
    }
    salida.push_str(&texto[desde..]);
    (salida, coincidencias.len())
}

/// Byte donde empieza el carácter `i`; si `i` excede el texto, su longitud.
pub fn byte_de_caracter(texto: &str, i: usize) -> usize {
    texto.char_indices().nth(i).map_or(texto.len(), |(b, _)| b)
}

/// Índice de carácter correspondiente al byte `b`; un byte interior a un carácter cuenta como su inicio.
pub fn caracter_de_byte(texto: &str, b: usize) -> usize {
    texto.char_indices().take_while(|(p, _)| *p < b).count()
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use egui::Color32;

    /// Tramos (texto, color) del resaltado, sin los de espacios y signos en color normal.
    fn tramos(texto: &str) -> Vec<(String, Color32)> {
        let j = resaltar_matlab(texto);
        j.sections.iter().map(|s| (texto[s.byte_range.clone()].to_string(), s.format.color)).collect()
    }

    fn con_color(texto: &str, color: Color32) -> Vec<String> {
        tramos(texto).into_iter().filter(|(_, c)| *c == color).map(|(t, _)| t).collect()
    }

    fn textos(texto: &str) -> Vec<String> {
        con_color(texto, tema::p().series[2])
    }

    #[test]
    fn los_tramos_cubren_el_texto_completo() {
        let t = "%{\nbloque\n%}\nx = [1 2]'; % á\ndisp('it''s') ...\n  y\n";
        let j = resaltar_matlab(t);
        let unido: String = j.sections.iter().map(|s| &t[s.byte_range.clone()]).collect();
        assert_eq!(unido, t);
    }

    #[test]
    fn comilla_traspuesta_tras_identificador() {
        assert!(textos("a'").is_empty());
        assert!(textos("a.'").is_empty());
        assert!(textos("b = a';").is_empty());
        assert!(textos("[1 2]'").is_empty());
        assert!(textos("x(2)'").is_empty());
        assert!(textos("a''").is_empty());
    }

    #[test]
    fn comilla_abre_texto() {
        assert_eq!(textos("x = 'hola'"), vec!["'hola'"]);
        assert_eq!(textos("disp('it''s')"), vec!["'it''s'"]);
        assert_eq!(textos("[a 'b']"), vec!["'b'"]);
        assert_eq!(textos("a = 'x' + 'y';"), vec!["'x'", "'y'"]);
    }

    #[test]
    fn traspuesta_de_celda_y_texto_posterior() {
        assert!(textos("c = {1}'").is_empty());
        assert_eq!(textos("c = {'x'}'"), vec!["'x'"]);
        assert_eq!(textos("a', 'b'"), vec!["'b'"]);
    }

    #[test]
    fn texto_con_comillas_dobles() {
        assert_eq!(textos("s = \"a\"\"b\" + \"c\""), vec!["\"a\"\"b\"", "\"c\""]);
        assert_eq!(textos("\"it's\""), vec!["\"it's\""]);
    }

    #[test]
    fn texto_sin_cerrar_acaba_en_la_linea() {
        let t = "x = 'abc\ny = 1";
        assert_eq!(textos(t), vec!["'abc"]);
        assert!(con_color(t, tema::p().series[1]).contains(&"1".to_string()));
    }

    #[test]
    fn comentarios_de_linea_y_continuacion() {
        let c = tema::p().texto_3;
        assert_eq!(con_color("x = 1 % nota 'a'\ny", c), vec!["% nota 'a'"]);
        assert_eq!(con_color("x = [1 ... resto\n 2]", c), vec!["... resto"]);
        assert_eq!(con_color("a = 'x%y'", c), Vec::<String>::new());
    }

    #[test]
    fn comentario_de_bloque() {
        let c = tema::p().texto_3;
        let t = "a = 1\n  %{\nif x 'y\n%}\nb = 2";
        assert_eq!(con_color(t, c), vec!["  %{\nif x 'y\n%}"]);
        assert!(con_color(t, tema::p().series[1]).contains(&"2".to_string()));
        assert!(con_color(t, tema::p().series[2]).is_empty());
    }

    #[test]
    fn bloque_sin_cerrar_llega_al_final() {
        let c = tema::p().texto_3;
        assert_eq!(con_color("%{\nuno\ndos", c), vec!["%{\nuno\ndos"]);
    }

    #[test]
    fn marcador_de_bloque_con_texto_es_comentario_de_linea() {
        let c = tema::p().texto_3;
        assert_eq!(con_color("%{ no es bloque\nx", c), vec!["%{ no es bloque"]);
    }

    #[test]
    fn numeros_incluidos_complejos() {
        let n = tema::p().series[1];
        assert_eq!(con_color("1e-3 + 2i - .5 + 3.25e+2j", n), vec!["1e-3", "2i", ".5", "3.25e+2j"]);
        assert_eq!(con_color("x = 2*3.", n), vec!["2", "3."]);
        assert_eq!(con_color("1.*x", n), vec!["1"]);
        assert_eq!(con_color("2in", n), vec!["2"]);
    }

    #[test]
    fn traspuesta_tras_numero_y_complejo() {
        assert!(textos("3'").is_empty());
        assert!(textos("2i'").is_empty());
    }

    #[test]
    fn palabras_clave_y_funciones() {
        let k = tema::p().series[2];
        assert_eq!(con_color("for i = 1:3\n x(end) = 1;\nend", k), vec!["for", "end", "end"]);
        // En el tema actual `acento_2` coincide con el color normal; solo se comprueba que el nombre queda en un tramo propio.
        assert_eq!(tramos("zeros(2)")[0], ("zeros".to_string(), tema::p().acento_2));
        assert!(con_color("endx = 1", k).is_empty());
    }

    #[test]
    fn fuente_y_color_normal() {
        let j = resaltar_matlab("x");
        assert_eq!(j.sections[0].format.color, tema::p().texto);
        assert_eq!(j.sections[0].format.font_id, FontId::monospace(13.5));
    }

    #[test]
    fn utf8_no_rompe_los_tramos() {
        let t = "% áñµ\nx = 'ñ'; µ = 2";
        let j = resaltar_matlab(t);
        let unido: String = j.sections.iter().map(|s| &t[s.byte_range.clone()]).collect();
        assert_eq!(unido, t);
    }

    #[test]
    fn secciones_sin_marcas() {
        assert_eq!(secciones("a\nb"), vec![0..3]);
        assert!(secciones("").is_empty());
    }

    #[test]
    fn secciones_con_marca_al_principio() {
        let t = "%% uno\na\n%% dos\nb";
        assert_eq!(secciones(t), vec![0..9, 9..t.len()]);
        assert_eq!(lineas_de_seccion(t), vec![0, 2]);
    }

    #[test]
    fn secciones_con_cabecera_y_sangria() {
        let t = "x = 1\n  %%\ny\n%%texto\nz\n";
        assert_eq!(secciones(t), vec![0..6, 6..13, 13..t.len()]);
        assert_eq!(lineas_de_seccion(t), vec![1, 3]);
    }

    #[test]
    fn seccion_en_los_bordes() {
        let t = "x\n%% a\ny\n%% b\nz";
        let s = secciones(t);
        assert_eq!(s, vec![0..2, 2..9, 9..t.len()]);
        assert_eq!(seccion_en(t, 0), 0..2);
        assert_eq!(seccion_en(t, 1), 0..2);
        assert_eq!(seccion_en(t, 2), 2..9);
        assert_eq!(seccion_en(t, 8), 2..9);
        assert_eq!(seccion_en(t, 9), 9..t.len());
        assert_eq!(seccion_en(t, t.len()), 9..t.len());
        assert_eq!(seccion_en(t, 999), 9..t.len());
        assert_eq!(seccion_en("", 0), 0..0);
    }

    #[test]
    fn comentar_y_descomentar_ida_y_vuelta() {
        let t = "a = 1\n  b = 2\n\nc = 3\nd";
        let (c, r) = alternar_comentario(t, 2..12, true, "% ");
        assert_eq!(c, "% a = 1\n%   b = 2\n\nc = 3\nd");
        assert_eq!(&c[r.clone()], "% a = 1\n%   b = 2");
        let (d, r2) = alternar_comentario(&c, r, false, "% ");
        assert_eq!(d, t);
        assert_eq!(&d[r2], "a = 1\n  b = 2");
    }

    #[test]
    fn comentar_con_no_ascii() {
        let t = "á = 1\nñ = µ\nz";
        let (c, r) = alternar_comentario(t, 0..t.len(), true, "# ");
        assert_eq!(c, "# á = 1\n# ñ = µ\n# z");
        assert_eq!(r, 0..c.len());
        let (d, _) = alternar_comentario(&c, r, false, "# ");
        assert_eq!(d, t);
    }

    #[test]
    fn descomentar_con_y_sin_espacio_y_con_sangria() {
        let t = "%a\n% b\n  %  c\nd";
        let (d, _) = alternar_comentario(t, 0..t.len(), false, "% ");
        assert_eq!(d, "a\nb\n   c\nd");
    }

    #[test]
    fn rango_que_acaba_tras_salto_no_toca_la_siguiente() {
        let t = "a\nb\nc";
        let (c, r) = alternar_comentario(t, 0..4, true, "% ");
        assert_eq!(c, "% a\n% b\nc");
        assert_eq!(&c[r], "% a\n% b");
    }

    #[test]
    fn cursor_sin_seleccion_toca_su_linea() {
        let t = "a\nbb\nc";
        let (c, _) = alternar_comentario(t, 3..3, true, "% ");
        assert_eq!(c, "a\n% bb\nc");
    }

    #[test]
    fn buscar_con_no_ascii_y_mayusculas() {
        let t = "Ñandú ñandú ÑANDÚ";
        assert_eq!(buscar(t, "ñandú", true), vec![8..15]);
        let r = buscar(t, "ñandú", false);
        assert_eq!(r.len(), 3);
        for x in &r {
            assert!(t.is_char_boundary(x.start) && t.is_char_boundary(x.end));
        }
        assert_eq!(&t[r[2].clone()], "ÑANDÚ");
    }

    #[test]
    fn buscar_sin_solapamientos_y_patron_vacio() {
        assert_eq!(buscar("aaaa", "aa", true), vec![0..2, 2..4]);
        assert!(buscar("abc", "", true).is_empty());
        assert!(buscar("ab", "abc", true).is_empty());
    }

    #[test]
    fn reemplazar_todo_cuenta_y_sustituye() {
        assert_eq!(reemplazar_todo("µx µX x", "µx", "é", false), ("é é x".to_string(), 2));
        assert_eq!(reemplazar_todo("µx µX x", "µx", "é", true), ("é µX x".to_string(), 1));
        assert_eq!(reemplazar_todo("abc", "z", "q", true), ("abc".to_string(), 0));
    }

    #[test]
    fn conversion_caracter_byte() {
        let t = "aµñb";
        assert_eq!(byte_de_caracter(t, 0), 0);
        assert_eq!(byte_de_caracter(t, 2), 3);
        assert_eq!(byte_de_caracter(t, 4), 6);
        assert_eq!(byte_de_caracter(t, 99), 6);
        assert_eq!(caracter_de_byte(t, 3), 2);
        assert_eq!(caracter_de_byte(t, 6), 4);
        assert_eq!(caracter_de_byte(t, 99), 4);
        for i in 0..=4 {
            assert_eq!(caracter_de_byte(t, byte_de_caracter(t, i)), i);
        }
    }
}
