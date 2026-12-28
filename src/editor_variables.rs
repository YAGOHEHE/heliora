//! Editor de variables: ventana con una pestaña por variable abierta y una rejilla de celdas
//! con desplazamiento en ambos ejes. Dibuja solo las celdas visibles, de modo que una matriz de
//! 1000×1000 cuesta lo mismo que una pequeña.

use crate::tema;
use egui::{Align2, FontId, Key, Modifiers, Pos2, Rect, Sense, Stroke, Vec2};
use serde_json::Value;

const ANCHO_CELDA: f32 = 100.0;
const ANCHO_NUMERO: f32 = 48.0;

/// Contenido de una variable tal como lo devuelve `ver_variable`.
#[derive(Clone, Debug, PartialEq)]
pub struct Vista {
    /// Ruta MATLAB de la variable o del elemento (`s.a`, `c{2}`).
    pub ruta: String,
    pub clase: String,
    pub columnas: Vec<String>,
    pub filas: Vec<Vec<String>>,
    /// Ruta de cada elemento, con la misma forma que `filas`; vacía si el elemento no se abre.
    pub rutas: Option<Vec<Vec<String>>>,
    pub editable: bool,
    /// Los valores pueden no ser los actuales.
    caducada: bool,
    /// Número total de filas de la variable (puede superar las enviadas).
    pub total: usize,
}

/// Convierte un valor JSON escalar en texto; `null` queda vacío.
fn texto(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        otro => otro.to_string(),
    }
}

fn rejilla_de(v: &Value) -> Option<Vec<Vec<String>>> {
    let filas = v.as_array()?;
    Some(filas.iter().map(|f| f.as_array().map(|c| c.iter().map(texto).collect()).unwrap_or_default()).collect())
}

impl Vista {
    /// Construye la vista desde la respuesta del motor; los campos ausentes toman su valor por
    /// defecto, de modo que también sirve con la respuesta de DataFrame y Series.
    pub fn desde_json(ruta: &str, v: &Value) -> Vista {
        let columnas = v["columnas"].as_array().map(|c| c.iter().map(texto).collect()).unwrap_or_default();
        let filas = rejilla_de(&v["filas"]).unwrap_or_default();
        let total = v["total"].as_u64().map_or(filas.len(), |t| t as usize);
        Vista {
            ruta: ruta.to_string(),
            clase: v["clase"].as_str().unwrap_or("").to_string(),
            columnas,
            rutas: rejilla_de(&v["rutas"]),
            editable: v["editable"].as_bool().unwrap_or(false),
            caducada: false,
            filas,
            total,
        }
    }

    fn caducar(&mut self) {
        (self.editable, self.caducada) = (false, true);
    }

    /// Número de columnas dibujables: el mayor entre la cabecera y las filas.
    fn n_columnas(&self) -> usize {
        self.filas.iter().map(Vec::len).max().unwrap_or(0).max(self.columnas.len())
    }

    /// Texto de la celda (fila y columna desde 1); vacío fuera de la rejilla.
    fn valor(&self, fila: usize, columna: usize) -> &str {
        let celda = fila.checked_sub(1).zip(columna.checked_sub(1));
        celda.and_then(|(f, c)| self.filas.get(f)?.get(c)).map_or("", String::as_str)
    }

    fn ruta_de(&self, fila: usize, columna: usize) -> Option<&str> {
        let r = self.rutas.as_ref()?.get(fila)?.get(columna)?;
        (!r.is_empty()).then_some(r.as_str())
    }
}

/// Petición que la ventana traslada al motor.
#[derive(Clone, Debug, PartialEq)]
pub enum AccionVariable {
    /// Escribe `valor` en la celda (fila y columna desde 1) de la variable `nombre`.
    Asignar { nombre: String, fila: usize, columna: usize, valor: String },
    /// Abre la ruta de un elemento de una celda o estructura.
    Abrir(String),
}

/// Celda en edición: fila y columna desde 1 y el texto escrito.
type Edicion = (usize, usize, String);

#[derive(Clone, Copy, Debug, PartialEq)]
enum Fin {
    Intro,
    Escape,
    Tab,
}

fn abrir_edicion(vista: &Vista, fila: usize, columna: usize) -> Edicion {
    (fila, columna, vista.valor(fila, columna).to_string())
}

/// Cierra la edición según la tecla pulsada. Devuelve la asignación solo si el texto cambió
/// respecto al valor de la celda; Tab deja abierta la celda de la derecha.
fn cerrar_edicion(edicion: &mut Option<Edicion>, fin: Fin, vista: &Vista) -> Option<AccionVariable> {
    let (fila, columna, valor) = edicion.take()?;
    if fin == Fin::Escape {
        return None;
    }
    if fin == Fin::Tab {
        *edicion = Some(abrir_edicion(vista, fila, columna + 1));
    }
    (valor != vista.valor(fila, columna)).then(|| AccionVariable::Asignar { nombre: vista.ruta.clone(), fila, columna, valor })
}

/// Ventana «Variables» con una pestaña por variable abierta.
#[derive(Default)]
pub struct EditorVariables {
    vistas: Vec<Vista>,
    activa: usize,
    edicion: Option<Edicion>,
    error: Option<String>,
    enfocar: bool,
}

impl EditorVariables {
    /// Abre la variable en una pestaña; si ya hay una con la misma ruta la sustituye. La activa.
    pub fn abrir(&mut self, vista: Vista) {
        match self.vistas.iter().position(|v| v.ruta == vista.ruta) {
            Some(i) => {
                self.vistas[i] = vista;
                self.activa = i;
            }
            None => {
                self.vistas.push(vista);
                self.activa = self.vistas.len() - 1;
            }
        }
        self.edicion = None;
        self.error = None;
    }

    /// Refresca una pestaña ya abierta tras una asignación, sin cambiar la activa ni la edición
    /// en curso; la conserva el desplazamiento porque la identidad de la rejilla es la ruta.
    pub fn actualizar(&mut self, vista: Vista) {
        if let Some(v) = self.vistas.iter_mut().find(|v| v.ruta == vista.ruta && !v.caducada) {
            *v = vista;
            self.error = None;
        }
    }

    /// Deja las pestañas de solo lectura cuando sus valores pueden haber cambiado: se escribiría sobre datos que no se
    /// ven o en la variable del mismo nombre de otra función. Volver a abrir la variable las actualiza.
    pub fn caducar(&mut self) {
        // La celda no se puede enviar: caería sobre los valores nuevos
        if self.confirmar().is_some() {
            self.error = Some("La celda que se estaba escribiendo no se ha enviado.".into());
        }
        self.vistas.iter_mut().for_each(Vista::caducar);
        self.edicion = None;
    }

    /// Caduca las pestañas de las variables que ya no existen.
    pub fn caducar_ausentes(&mut self, existe: impl Fn(&str) -> bool) {
        for (i, v) in self.vistas.iter_mut().enumerate() {
            if !v.caducada && !existe(v.ruta.split(['.', '{', '(']).next().unwrap_or_default()) {
                v.caducar();
                if i == self.activa {
                    self.edicion = None;
                }
            }
        }
    }

    /// Cierra la celda en edición como si se pulsara Intro y devuelve la asignación pendiente.
    pub fn confirmar(&mut self) -> Option<AccionVariable> {
        cerrar_edicion(&mut self.edicion, Fin::Intro, self.vistas.get(self.activa)?)
    }

    pub fn fijar_error(&mut self, error: Option<String>) {
        self.error = error;
    }

    pub fn abierto(&self) -> bool {
        !self.vistas.is_empty()
    }

    /// Dibuja la ventana y devuelve, como mucho, una acción por fotograma.
    pub fn ui(&mut self, ctx: &egui::Context) -> Option<AccionVariable> {
        if self.vistas.is_empty() {
            return None;
        }
        let mut abierta = true;
        let mut accion = None;
        egui::Window::new("Variables").id(egui::Id::new("editor_variables")).open(&mut abierta).default_size([640.0, 420.0]).show(ctx, |ui| {
            accion = self.contenido(ui);
        });
        if !abierta {
            self.vistas.clear();
            self.activa = 0;
            self.edicion = None;
            self.error = None;
        }
        accion
    }

    fn contenido(&mut self, ui: &mut egui::Ui) -> Option<AccionVariable> {
        let mut cerrar = None;
        ui.horizontal_wrapped(|ui| {
            for (i, v) in self.vistas.iter().enumerate() {
                if ui.selectable_label(i == self.activa, &v.ruta).clicked() && i != self.activa {
                    self.activa = i;
                    self.edicion = None;
                }
                if ui.small_button("x").clicked() {
                    cerrar = Some(i);
                }
            }
        });
        if let Some(i) = cerrar {
            self.vistas.remove(i);
            self.activa = self.activa.saturating_sub((i <= self.activa) as usize).min(self.vistas.len().saturating_sub(1));
            self.edicion = None;
            if self.vistas.is_empty() {
                return None;
            }
        }
        let vista = &self.vistas[self.activa];
        let mut estado = format!("{}  {}×{}", vista.clase, vista.filas.len(), vista.n_columnas());
        if vista.total > vista.filas.len() {
            estado += &format!(" (total {} filas)", vista.total);
        }
        ui.horizontal(|ui| {
            ui.label(egui::RichText::new(estado).color(tema::p().texto_2));
            if vista.caducada {
                ui.label(egui::RichText::new("Valores anteriores: vuelve a abrir la variable para actualizarla.").color(tema::p().texto_2));
            }
            if let Some(e) = &self.error {
                ui.label(egui::RichText::new(e).color(tema::p().falla));
            }
        });
        ui.separator();
        self.rejilla(ui)
    }

    fn rejilla(&mut self, ui: &mut egui::Ui) -> Option<AccionVariable> {
        let Self { vistas, activa, edicion, enfocar, .. } = self;
        let vista = &vistas[*activa];
        let extra = vista.editable as usize;
        let (n_filas, n_cols) = (vista.filas.len() + extra, vista.n_columnas() + extra);
        let alto = ui.text_style_height(&egui::TextStyle::Monospace) + 6.0;
        let fuente = FontId::monospace(13.0);
        let pal = tema::p();

        egui::ScrollArea::both().id_salt(("rejilla", &vista.ruta)).auto_shrink([false, false]).show_viewport(ui, |ui, vp| {
            let mut accion = None;
            let tam = Vec2::new(ANCHO_NUMERO + n_cols as f32 * ANCHO_CELDA, (n_filas + 1) as f32 * alto);
            let (rect, _) = ui.allocate_exact_size(tam, Sense::hover());
            let resp = ui.interact(rect, ui.id().with("celdas"), Sense::click());
            let pintor = ui.painter_at(ui.clip_rect());
            let celda = |f: usize, c: usize| Rect::from_min_size(rect.min + Vec2::new(ANCHO_NUMERO + c as f32 * ANCHO_CELDA, (f + 1) as f32 * alto), Vec2::new(ANCHO_CELDA, alto));
            let primera_f = ((vp.min.y / alto) as usize).saturating_sub(1);
            let ultima_f = ((vp.max.y / alto).ceil() as usize).min(n_filas);
            let primera_c = (vp.min.x / ANCHO_CELDA) as usize;
            let ultima_c = (((vp.max.x - ANCHO_NUMERO) / ANCHO_CELDA).ceil().max(0.0) as usize).min(n_cols);
            let escribir = |r: Rect, t: &str, color, alinea: Align2| {
                let p = if alinea == Align2::CENTER_CENTER { r.center() } else { Pos2::new(r.min.x + 4.0, r.center().y) };
                pintor.with_clip_rect(r.intersect(ui.clip_rect())).text(p, alinea, t, fuente.clone(), color);
            };

            for f in primera_f..ultima_f {
                for c in primera_c..ultima_c.max(primera_c) {
                    let r = celda(f, c);
                    pintor.rect_stroke(r, 0.0, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
                    escribir(r, vista.valor(f + 1, c + 1), pal.texto, Align2::LEFT_CENTER);
                }
            }

            // Cabecera y numeración fijas: se pintan al final, desplazadas con la vista.
            let origen = rect.min + vp.min.to_vec2();
            let franja = Rect::from_min_size(origen, Vec2::new(vp.width() + ANCHO_NUMERO, alto));
            pintor.rect_filled(franja, 0.0, pal.panel);
            let columna_num = Rect::from_min_size(origen, Vec2::new(ANCHO_NUMERO, vp.height() + alto));
            pintor.rect_filled(columna_num, 0.0, pal.panel);
            for c in primera_c..ultima_c.max(primera_c) {
                let r = Rect::from_min_size(Pos2::new(rect.min.x + ANCHO_NUMERO + c as f32 * ANCHO_CELDA, origen.y), Vec2::new(ANCHO_CELDA, alto));
                let nombre = vista.columnas.get(c).cloned().unwrap_or_else(|| (c + 1).to_string());
                pintor.rect_stroke(r, 0.0, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
                escribir(r, &nombre, pal.texto_2, Align2::CENTER_CENTER);
            }
            for f in primera_f..ultima_f {
                let r = Rect::from_min_size(Pos2::new(origen.x, rect.min.y + (f + 1) as f32 * alto), Vec2::new(ANCHO_NUMERO, alto));
                pintor.rect_stroke(r, 0.0, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
                escribir(r, &(f + 1).to_string(), pal.texto_2, Align2::CENTER_CENTER);
            }

            let bajo_puntero = resp.interact_pointer_pos().and_then(|p| {
                let (x, y) = (p.x - rect.min.x - vp.min.x - ANCHO_NUMERO, p.y - rect.min.y - vp.min.y - alto);
                (x >= 0.0 && y >= 0.0).then_some((((y + vp.min.y) / alto) as usize, ((x + vp.min.x) / ANCHO_CELDA) as usize))
            });
            let clic = bajo_puntero.filter(|&(f, c)| f < n_filas && c < n_cols);

            if let Some((f, c, buf)) = edicion.as_mut() {
                let id = ui.id().with(("edicion", *f, *c));
                let con_foco = ui.memory(|m| m.has_focus(id));
                let tecla = if !con_foco {
                    None
                } else if ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Escape)) {
                    Some(Fin::Escape)
                } else if ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Enter)) {
                    Some(Fin::Intro)
                } else if ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Tab)) {
                    Some(Fin::Tab)
                } else {
                    None
                };
                let r = celda(*f - 1, *c - 1);
                let editor = egui::TextEdit::singleline(buf).id(id).font(fuente.clone()).margin(egui::Margin::symmetric(3, 2));
                let respuesta = ui.put(r, editor);
                pintor.rect_stroke(r, 0.0, Stroke::new(2.0_f32, pal.acento), egui::StrokeKind::Inside);
                if *enfocar {
                    respuesta.request_focus();
                    *enfocar = false;
                }
                let fin = tecla.or_else(|| respuesta.lost_focus().then_some(Fin::Intro));
                if let Some(fin) = fin {
                    accion = cerrar_edicion(edicion, fin, vista);
                    *enfocar = edicion.is_some();
                }
            }

            if let Some((f, c)) = clic {
                if vista.editable && resp.clicked() && edicion.as_ref().is_none_or(|e| (e.0, e.1) != (f + 1, c + 1)) {
                    accion = accion.or(cerrar_edicion(edicion, Fin::Intro, vista));
                    *edicion = Some(abrir_edicion(vista, f + 1, c + 1));
                    *enfocar = true;
                } else if !vista.editable && resp.double_clicked() {
                    accion = vista.ruta_de(f, c).map(|r| AccionVariable::Abrir(r.to_string()));
                }
            }
            accion
        })
        .inner
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn matriz(ruta: &str, filas: usize, cols: usize) -> Vista {
        Vista {
            ruta: ruta.into(),
            clase: "double".into(),
            columnas: (1..=cols).map(|c| c.to_string()).collect(),
            filas: (0..filas).map(|f| (0..cols).map(|c| (f * cols + c).to_string()).collect()).collect(),
            rutas: None,
            editable: true,
            caducada: false,
            total: filas,
        }
    }

    #[test]
    fn desde_json_completa() {
        let v = Vista::desde_json("A", &json!({"clase": "double", "columnas": ["1", "2"], "filas": [["1", "2"], ["3", "4"]], "editable": true, "total": 2}));
        assert_eq!((v.clase.as_str(), v.editable, v.total, v.n_columnas()), ("double", true, 2, 2));
        assert_eq!(v.filas[1], ["3", "4"]);
        assert_eq!(v.rutas, None);
    }

    #[test]
    fn desde_json_respuesta_antigua_toma_valores_por_defecto() {
        let v = Vista::desde_json("df", &json!({"columnas": ["a", "b"], "filas": [["1", null], ["3", "4"]]}));
        assert_eq!((v.clase.as_str(), v.editable, v.total), ("", false, 2));
        assert_eq!(v.filas[0], ["1", ""]);
        let vacia = Vista::desde_json("x", &json!({}));
        assert_eq!((vacia.filas.len(), vacia.n_columnas(), vacia.total), (0, 0, 0));
    }

    #[test]
    fn desde_json_con_rutas() {
        let v = Vista::desde_json("c", &json!({"clase": "cell", "columnas": ["1"], "filas": [["[3×3 double]"], ["'a'"]], "rutas": [["c{1,1}"], [""]]}));
        assert_eq!(v.ruta_de(0, 0), Some("c{1,1}"));
        assert_eq!(v.ruta_de(1, 0), None);
        assert_eq!(v.ruta_de(5, 0), None);
    }

    #[test]
    fn abrir_sustituye_por_ruta_y_activa() {
        let mut e = EditorVariables::default();
        assert!(!e.abierto());
        e.abrir(matriz("A", 1, 1));
        e.abrir(matriz("B", 1, 1));
        e.activa = 0;
        e.abrir(matriz("B", 2, 2));
        assert_eq!((e.vistas.len(), e.activa, e.vistas[1].filas.len()), (2, 1, 2));
        assert!(e.abierto());
    }

    #[test]
    fn actualizar_no_cambia_la_activa_ni_abre_nuevas() {
        let mut e = EditorVariables::default();
        e.abrir(matriz("A", 1, 1));
        e.abrir(matriz("B", 1, 1));
        e.activa = 0;
        e.fijar_error(Some("mal".into()));
        e.actualizar(matriz("B", 3, 3));
        assert_eq!((e.activa, e.vistas[1].filas.len(), e.error.clone()), (0, 3, None));
        e.actualizar(matriz("Z", 3, 3));
        assert_eq!(e.vistas.len(), 2);
    }

    #[test]
    fn intro_confirma_solo_si_cambia() {
        let v = matriz("A", 2, 2);
        let mut ed = Some((2, 1, "9".to_string()));
        let a = cerrar_edicion(&mut ed, Fin::Intro, &v);
        assert_eq!(a, Some(AccionVariable::Asignar { nombre: "A".into(), fila: 2, columna: 1, valor: "9".into() }));
        assert_eq!(ed, None);
        let mut igual = Some(abrir_edicion(&v, 1, 1));
        assert_eq!(cerrar_edicion(&mut igual, Fin::Intro, &v), None);
        assert_eq!(igual, None);
    }

    #[test]
    fn escape_cancela() {
        let v = matriz("A", 1, 1);
        let mut ed = Some((1, 1, "9".to_string()));
        assert_eq!(cerrar_edicion(&mut ed, Fin::Escape, &v), None);
        assert_eq!(ed, None);
    }

    #[test]
    fn tab_confirma_y_avanza_a_la_derecha_incluida_la_columna_nueva() {
        let v = matriz("A", 1, 2);
        let mut ed = Some((1, 1, "7".to_string()));
        assert!(matches!(cerrar_edicion(&mut ed, Fin::Tab, &v), Some(AccionVariable::Asignar { columna: 1, .. })));
        assert_eq!(ed, Some((1, 2, "1".to_string())));
        let mut ed = Some((1, 2, "5".to_string()));
        cerrar_edicion(&mut ed, Fin::Tab, &v);
        assert_eq!(ed, Some((1, 3, String::new())));
    }

    #[test]
    fn celda_nueva_vacia_no_asigna() {
        let v = matriz("A", 1, 1);
        let mut ed = Some(abrir_edicion(&v, 2, 1));
        assert_eq!(cerrar_edicion(&mut ed, Fin::Intro, &v), None);
        let mut ed = Some((2, 1, "4".to_string()));
        assert!(cerrar_edicion(&mut ed, Fin::Intro, &v).is_some());
    }

    fn fotograma(ctx: &egui::Context, e: &mut EditorVariables) -> Option<AccionVariable> {
        let mut accion = None;
        let _ = ctx.run(egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), ..Default::default() }, |ctx| {
            accion = e.ui(ctx);
        });
        accion
    }

    #[test]
    fn la_rejilla_de_1000x1000_se_dibuja_sin_errores_y_rapido() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let mut e = EditorVariables::default();
        e.abrir(matriz("A", 1000, 1000));
        assert_eq!(fotograma(&ctx, &mut e), None);
        fotograma(&ctx, &mut e);
        let t = std::time::Instant::now();
        let salida = ctx.run(egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), ..Default::default() }, |ctx| {
            e.ui(ctx);
        });
        let dt = t.elapsed();
        let formas = salida.shapes.len();
        eprintln!("fotograma 1000x1000: {dt:?}, {formas} formas");
        assert!(formas > 50, "la ventana no se dibujó: {formas} formas");
        assert!(formas < 20_000, "se dibujan demasiadas formas: {formas}");
        assert!(dt.as_millis() < 500, "{dt:?}");
    }

    #[test]
    fn la_ventana_dibuja_celdas_y_estructuras_no_editables() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Oscuro);
        let mut e = EditorVariables::default();
        let mut v = matriz("c", 3, 3);
        v.editable = false;
        v.rutas = Some(vec![vec!["c{1}".into(); 3]; 3]);
        e.abrir(v);
        e.fijar_error(Some("error".into()));
        assert_eq!(fotograma(&ctx, &mut e), None);
    }
}
