//! Ventana del perfilador: funciones de más a menos tiempo y, al elegir una, el de cada una de sus líneas.
use crate::tema;
use eframe::egui::{self, Align2, FontId, Pos2, Rect, Sense, Vec2};
use serde_json::Value;

struct LineaMedida {
    linea: usize,
    pasadas: u64,
    tiempo: f64,
    texto: String,
}

struct Funcion {
    nombre: String,
    ruta: Option<String>,
    llamadas: u64,
    total: f64,
    propio: f64,
    lineas: Vec<LineaMedida>,
}

/// Resultado de `profile viewer` o de «Perfilar».
#[derive(Default)]
pub struct Perfil {
    funciones: Vec<Funcion>,
    total: f64,
    elegida: usize,
    abierto: bool,
}

/// Tiempo con la unidad que deja entre una y tres cifras enteras.
fn duracion(segundos: f64) -> String {
    match segundos {
        s if s >= 1.0 => format!("{s:.3} s"),
        s if s >= 1e-3 => format!("{:.2} ms", s * 1e3),
        s => format!("{:.1} µs", s * 1e6),
    }
}

/// Parte del total, entre 0 y 1; sin tiempo medido, 0.
fn fraccion(tiempo: f64, total: f64) -> f64 {
    if total > 0.0 {
        (tiempo / total).clamp(0.0, 1.0)
    } else {
        0.0
    }
}

impl Perfil {
    /// Muestra el informe del motor con la función más lenta elegida.
    pub fn abrir(&mut self, v: &Value) {
        let lista = |v: &Value| v.as_array().cloned().unwrap_or_default();
        let texto = |v: &Value| v.as_str().unwrap_or("").to_string();
        self.funciones = lista(&v["funciones"])
            .iter()
            .map(|f| Funcion {
                nombre: texto(&f["nombre"]),
                ruta: f["ruta"].as_str().map(String::from),
                llamadas: f["llamadas"].as_u64().unwrap_or(0),
                total: f["total"].as_f64().unwrap_or(0.0),
                propio: f["propio"].as_f64().unwrap_or(0.0),
                lineas: lista(&f["lineas"])
                    .iter()
                    .map(|l| LineaMedida { linea: l["linea"].as_u64().unwrap_or(1) as usize, pasadas: l["pasadas"].as_u64().unwrap_or(0), tiempo: l["tiempo"].as_f64().unwrap_or(0.0), texto: texto(&l["texto"]) })
                    .collect(),
            })
            .collect();
        self.total = v["total"].as_f64().unwrap_or(0.0);
        self.elegida = 0;
        self.abierto = true;
    }

    /// Dibuja la ventana; devuelve la ruta y la línea que se pide abrir en el editor.
    pub fn ui(&mut self, ctx: &egui::Context) -> Option<(String, usize)> {
        let mut abierto = self.abierto;
        let mut pedido = None;
        egui::Window::new("Perfil").id(egui::Id::new("perfil")).open(&mut abierto).default_size([720.0, 460.0]).show(ctx, |ui| {
            pedido = self.contenido(ui);
        });
        self.abierto = abierto;
        pedido
    }

    fn contenido(&mut self, ui: &mut egui::Ui) -> Option<(String, usize)> {
        let pal = tema::p();
        if self.funciones.is_empty() {
            ui.label("No hay medidas. Usa «Perfilar» o escribe «profile on» en una línea anterior a lo que quieras medir.");
            return None;
        }
        ui.label(egui::RichText::new(format!("Tiempo total: {}", duracion(self.total))).color(pal.texto_2));
        let filas: Vec<[String; 5]> = self.funciones.iter().map(|f| [f.nombre.clone(), f.llamadas.to_string(), duracion(f.total), duracion(f.propio), String::new()]).collect();
        let partes: Vec<f64> = self.funciones.iter().map(|f| fraccion(f.propio, self.total)).collect();
        let alto = ui.available_height() * 0.4;
        if let Some(i) = tabla(ui, "perfil_funciones", alto, &["Función", "Llamadas", "Total", "Propio", ""], &filas, &partes, Some(self.elegida)) {
            self.elegida = i;
        }
        ui.separator();
        let f = &self.funciones[self.elegida.min(self.funciones.len() - 1)];
        ui.label(egui::RichText::new(format!("{} · {}", f.nombre, f.ruta.as_deref().unwrap_or("sin archivo"))).color(pal.texto_2));
        let filas: Vec<[String; 5]> = f.lineas.iter().map(|l| [l.linea.to_string(), l.pasadas.to_string(), duracion(l.tiempo), format!("{:.1} %", 100.0 * fraccion(l.tiempo, f.total)), l.texto.clone()]).collect();
        let partes: Vec<f64> = f.lineas.iter().map(|l| fraccion(l.tiempo, f.total)).collect();
        let i = tabla(ui, "perfil_lineas", ui.available_height(), &["Línea", "Pasadas", "Tiempo", "%", "Código"], &filas, &partes, None)?;
        f.ruta.clone().map(|r| (r, f.lineas[i].linea))
    }
}

/// Tabla de cinco columnas con una barra de fondo proporcional a `partes`; devuelve la fila pulsada. Solo pinta las
/// filas visibles.
fn tabla(ui: &mut egui::Ui, id: &str, alto: f32, cabecera: &[&str; 5], filas: &[[String; 5]], partes: &[f64], elegida: Option<usize>) -> Option<usize> {
    let pal = tema::p();
    let fuente = FontId::monospace(12.5);
    let fila = ui.text_style_height(&egui::TextStyle::Monospace) + 6.0;
    // Con código, la última columna ocupa lo que queda; sin él, lo ocupa el nombre de la función.
    let anchos = if cabecera[4].is_empty() { [ui.available_width() - 290.0, 90.0, 100.0, 100.0, 0.0] } else { [60.0, 90.0, 100.0, 70.0, 0.0] };
    let pintar = |ui: &egui::Ui, r: Rect, celdas: [&str; 5], color| {
        let mut x = r.left() + 6.0;
        for (texto, ancho) in celdas.into_iter().zip(anchos) {
            let celda = Rect::from_min_max(Pos2::new(x, r.top()), Pos2::new(if ancho > 0.0 { x + ancho - 6.0 } else { r.right() }, r.bottom()));
            ui.painter().with_clip_rect(celda.intersect(ui.clip_rect())).text(celda.left_center(), Align2::LEFT_CENTER, texto, fuente.clone(), color);
            x += ancho;
        }
    };
    let (r, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), fila), Sense::hover());
    pintar(ui, r, *cabecera, pal.texto_2);
    let mut pulsada = None;
    // `show_rows` cuenta con el espaciado que haya al llamarla.
    let separacion = std::mem::take(&mut ui.spacing_mut().item_spacing.y);
    egui::ScrollArea::vertical().id_salt(id).max_height((alto - fila).max(fila)).auto_shrink([false, false]).show_rows(ui, fila, filas.len(), |ui, visibles| {
        for i in visibles {
            let (r, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), fila), Sense::click());
            if elegida == Some(i) || resp.hovered() {
                ui.painter().rect_filled(r, 0.0, pal.realce);
            }
            let barra = Rect::from_min_size(r.min, Vec2::new(r.width() * partes[i] as f32, fila)).shrink2(Vec2::new(0.0, 2.0));
            ui.painter().rect_filled(barra, 0.0, pal.alerta.gamma_multiply(0.22));
            pintar(ui, r, std::array::from_fn(|c| filas[i][c].as_str()), pal.texto);
            if resp.clicked() {
                pulsada = Some(i);
            }
        }
    });
    ui.spacing_mut().item_spacing.y = separacion;
    pulsada
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use serde_json::json;

    #[test]
    fn las_duraciones_llevan_la_unidad_adecuada() {
        assert_eq!([2.5, 0.0123, 4.2e-6, 0.0].map(duracion), ["2.500 s", "12.30 ms", "4.2 µs", "0.0 µs"]);
        assert_eq!([fraccion(1.0, 4.0), fraccion(5.0, 4.0), fraccion(1.0, 0.0)], [0.25, 1.0, 0.0]);
    }

    #[test]
    fn un_clic_elige_la_funcion_y_otro_pide_abrir_su_linea() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let funcion = |nombre: &str, linea: usize| json!({"nombre": nombre, "ruta": format!("/t/{nombre}.m"), "llamadas": 1, "total": 0.5, "propio": 0.5, "lineas": [{"linea": linea, "pasadas": 1, "tiempo": 0.5, "texto": format!("{nombre} = 1;")}]});
        let mut p = Perfil::default();
        p.abrir(&json!({"total": 1.0, "funciones": [funcion("una", 3), funcion("dos", 7)]}));
        // Dibuja un cuadro; devuelve lo que se pide abrir y la posición del texto `buscado`.
        let mut cuadro = |events: Vec<egui::Event>, buscado: &str| {
            let mut pedido = None;
            let entrada = egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), events, ..Default::default() };
            let r = ctx.run(entrada, |ctx| pedido = p.ui(ctx));
            let pos = r.shapes.iter().find_map(|f| match &f.shape {
                egui::Shape::Text(t) if t.galley.text() == buscado => Some(t.pos + Vec2::new(4.0, 6.0)),
                _ => None,
            });
            (pedido, pos)
        };
        let mut pulsar = |buscado: &str| {
            let pos = (0..3).filter_map(|_| cuadro(vec![], buscado).1).last().unwrap_or_else(|| panic!("no se dibuja «{buscado}»"));
            let boton = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
            [vec![egui::Event::PointerMoved(pos)], vec![boton(true)], vec![boton(false)]].into_iter().find_map(|e| cuadro(e, "").0)
        };
        assert_eq!(pulsar("dos"), None);
        assert_eq!(pulsar("dos = 1;"), Some(("/t/dos.m".to_string(), 7)));
    }

    #[test]
    fn el_informe_del_motor_se_abre_con_la_primera_funcion() {
        let mut p = Perfil { elegida: 3, ..Default::default() };
        p.abrir(&json!({"total": 0.5, "funciones": [{"nombre": "f", "ruta": "/t/f.m", "llamadas": 2, "total": 0.5, "propio": 0.4, "lineas": [{"linea": 3, "pasadas": 2, "tiempo": 0.4, "texto": "x = 1;"}]}]}));
        assert!(p.abierto && p.elegida == 0);
        assert_eq!((p.funciones[0].lineas[0].linea, p.funciones[0].lineas[0].pasadas), (3, 2));
        p.abrir(&json!({"total": 0.0, "funciones": []}));
        assert!(p.abierto && p.funciones.is_empty());
    }
}
