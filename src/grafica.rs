//! Gráficas 2D y 3D interactivas, dibujadas por la propia aplicación, con exportación PNG y SVG.
use crate::tema;
use egui::{Align2, Color32, FontId, Pos2, Rect, Sense, Shape, Stroke, Vec2};
use serde_json::Value;

#[derive(Clone, PartialEq, Debug)]
pub enum TipoSerie {
    Linea,
    Puntos,
    Barras,
    /// Línea discontinua (curvas de comparación).
    Discontinua,
}

/// Marca vertical en una gráfica 2D: línea discontinua en `x` (coordenadas de datos) con su etiqueta.
#[derive(Clone)]
pub struct MarcaV {
    pub x: f64,
    pub etiqueta: String,
    /// `None` usa el color de los ejes.
    pub color: Option<Color32>,
}

/// Franja sombreada entre dos valores de x.
#[derive(Clone)]
pub struct Franja {
    pub x0: f64,
    pub x1: f64,
}

/// Elementos que se dibujan sobre una gráfica 2D sin formar parte de sus series.
#[derive(Clone, Default)]
pub struct Decoracion {
    pub marcas: Vec<MarcaV>,
    pub franjas: Vec<Franja>,
}

/// Patrón de la línea de una serie.
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Trazo {
    Continuo,
    Guiones,
    Punteado,
    GuionPunto,
    /// Sin línea: la serie solo muestra sus marcadores.
    Ninguno,
}

impl Trazo {
    fn desde_estilo(estilo: &str) -> Trazo {
        match estilo {
            "--" => Trazo::Guiones,
            ":" => Trazo::Punteado,
            "-." => Trazo::GuionPunto,
            "" => Trazo::Ninguno,
            _ => Trazo::Continuo,
        }
    }

    /// Longitudes alternas de trazo y de hueco, en puntos; `None` si la línea es continua o no existe.
    fn patron(self) -> Option<(&'static [f32], &'static [f32])> {
        match self {
            Trazo::Guiones => Some((&[5.0], &[3.0])),
            Trazo::Punteado => Some((&[1.5], &[3.0])),
            Trazo::GuionPunto => Some((&[5.0, 1.5], &[3.0, 3.0])),
            Trazo::Continuo | Trazo::Ninguno => None,
        }
    }
}

/// Marcadores de MATLAB admitidos en una serie.
const MARCADORES: &str = "ox+*sd^v><.ph";

#[derive(Clone)]
pub struct Serie {
    pub x: Vec<f64>,
    pub y: Vec<f64>,
    pub nombre: String,
    pub tipo: TipoSerie,
    pub color: Option<Color32>,
    pub visible: bool,
    pub trazo: Trazo,
    pub marcador: Option<char>,
    /// Grosor de la línea en puntos.
    pub ancho: f32,
}

impl Default for Serie {
    fn default() -> Self {
        Serie { x: vec![], y: vec![], nombre: String::new(), tipo: TipoSerie::Linea, color: None, visible: true, trazo: Trazo::Continuo, marcador: None, ancho: 2.0 }
    }
}

#[derive(Clone)]
pub struct Fig2D {
    pub titulo: String,
    pub xlabel: String,
    pub ylabel: String,
    pub series: Vec<Serie>,
    pub lineas_h: Vec<f64>,
    pub log_x: bool,
    pub log_y: bool,
    pub vista: Option<[f64; 4]>,
    /// Texto sobre el área de la gráfica; explica, por ejemplo, por qué faltan series
    pub nota: String,
    /// Número de figura de MATLAB; `None` en las figuras que no la llevan.
    pub id: Option<u32>,
    /// Límites fijos `[x0, x1, y0, y1]` en unidades de datos; `None` deja el eje automático.
    pub limites: [Option<f64>; 4],
    /// Dibuja la rejilla de fondo.
    pub rejilla: bool,
    /// `None` aplica la regla por defecto: leyenda con más de una serie o con nombres.
    pub leyenda: Option<bool>,
}

impl Default for Fig2D {
    fn default() -> Self {
        Fig2D {
            titulo: String::new(),
            xlabel: String::new(),
            ylabel: String::new(),
            series: vec![],
            lineas_h: vec![],
            log_x: false,
            log_y: false,
            vista: None,
            nota: String::new(),
            id: None,
            limites: [None; 4],
            rejilla: true,
            leyenda: None,
        }
    }
}

#[derive(Clone)]
pub struct Fig3D {
    pub titulo: String,
    pub xlabel: String,
    pub ylabel: String,
    pub zlabel: String,
    pub linea: bool,
    pub x: Vec<Vec<f64>>,
    pub y: Vec<Vec<f64>>,
    pub z: Vec<Vec<f64>>,
    pub az: f32,
    pub el: f32,
    pub escala: f32,
    pub id: Option<u32>,
}

/// Unos ejes colocados en una celda (o varias contiguas) de una rejilla de `subplot`.
#[derive(Clone)]
pub struct Ejes {
    pub fila: usize,
    pub columna: usize,
    /// Celdas que ocupa en vertical.
    pub alto: usize,
    /// Celdas que ocupa en horizontal.
    pub ancho: usize,
    pub figura: Figura,
}

/// Figura de MATLAB con varios ejes repartidos en una rejilla de `filas` por `columnas` celdas.
#[derive(Clone)]
pub struct Rejilla {
    pub id: Option<u32>,
    pub filas: usize,
    pub columnas: usize,
    pub ejes: Vec<Ejes>,
}

#[derive(Clone)]
pub enum Figura {
    D2(Fig2D),
    D3(Fig3D),
    Rejilla(Rejilla),
}

/// Lo que pide el usuario desde la barra de una gráfica.
pub enum Accion {
    Png(Rect),
    Svg,
    Csv,
}

fn vec_f64(v: &Value) -> Vec<f64> {
    v.as_array()
        .map(|a| a.iter().map(|x| x.as_f64().unwrap_or(f64::NAN)).collect())
        .unwrap_or_default()
}

fn texto(v: &Value, k: &str) -> String {
    v.get(k).and_then(|t| t.as_str()).unwrap_or("").to_string()
}

/// Figura de unos ejes de una rejilla; hereda el `id` de la rejilla, que la marca como figura MATLAB.
fn ejes_de_rejilla(v: &Value, id: Option<u32>) -> Figura {
    let mut f = Figura::desde_json(v);
    match &mut f {
        Figura::D2(g) => g.id = g.id.or(id),
        Figura::D3(g) => g.id = g.id.or(id),
        Figura::Rejilla(_) => {}
    }
    f
}

/// Indica si la serie tiene entrada en la leyenda. En una figura MATLAB (con `id`), una serie sin nombre es
/// parte auxiliar de otro objeto gráfico (los tallos de `stem`) y no la tiene.
fn en_leyenda(id: Option<u32>, s: &Serie) -> bool {
    id.is_none() || !s.nombre.is_empty()
}

fn color_hex(s: &str) -> Option<Color32> {
    tema::color_hex(s)
}

/// Botón «Ampliar» en la esquina superior derecha de `zona` y, si está activo, ventana grande con
/// la misma gráfica dibujada por `dibujar`. Se cierra con «Cerrar», Esc o un clic fuera.
///
/// Returns:
///     La acción pedida desde la ventana grande (exportar), si la hay.
fn ampliar(ui: &mut egui::Ui, zona: Rect, titulo: &str, mut dibujar: impl FnMut(&mut egui::Ui, f32) -> Option<Accion>) -> Option<Accion> {
    let pal = tema::p();
    let id = ui.id().with(("ampliar_grafica", titulo, zona.min.x as i32, zona.min.y as i32));
    let boton = Rect::from_min_size(Pos2::new(zona.right() - 26.0, zona.top() + 4.0), Vec2::splat(22.0));
    if zona.width() > 80.0 && zona.height() > 30.0 {
        let r = ui.interact(boton, id.with("boton"), Sense::click()).on_hover_text("Ampliar la gráfica");
        // Fondo y borde propios: sobre series densas el icono solo no se distinguiría
        ui.painter().rect(boton, 0.0, if r.hovered() { pal.realce } else { pal.panel }, Stroke::new(1.0_f32, pal.borde), egui::StrokeKind::Inside);
        crate::iconos::dibujar(ui.painter(), boton.shrink(4.0), crate::iconos::Icono::Encuadrar, pal.texto);
        if r.clicked() {
            ui.ctx().data_mut(|d| d.insert_temp(id, true));
        }
    }
    if !ui.ctx().data(|d| d.get_temp::<bool>(id)).unwrap_or(false) {
        return None;
    }
    let pantalla = ui.ctx().content_rect();
    let tam = Vec2::new(pantalla.width() * 0.88, pantalla.height() * 0.84);
    let mut accion = None;
    let mut cerrar = false;
    let modal = egui::Modal::new(id.with("ventana")).show(ui.ctx(), |ui| {
        ui.set_width(tam.x);
        ui.horizontal(|ui| {
            ui.label(egui::RichText::new(if titulo.is_empty() { "Gráfica" } else { titulo }).family(tema::semi()).size(15.0).color(pal.texto));
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                cerrar = crate::ui::boton(ui, crate::ui::EstiloBoton::Secundario, Some(crate::iconos::Icono::Cerrar), "Cerrar", "Esc", true).clicked();
            });
        });
        ui.add_space(8.0);
        accion = dibujar(ui, (tam.y - 60.0).max(200.0));
    });
    if cerrar || modal.should_close() {
        ui.ctx().data_mut(|d| d.remove::<bool>(id));
    }
    accion
}

/// Dibuja un marcador de MATLAB centrado en `c`, de unos 8 puntos de lado.
fn dibujar_marcador(p: &egui::Painter, m: char, c: Pos2, color: Color32) {
    let r = 4.0_f32;
    let trazo = Stroke::new(1.5_f32, color);
    let poligono = |pts: Vec<Pos2>| p.add(Shape::convex_polygon(pts, Color32::TRANSPARENT, trazo));
    let en = |dx: f32, dy: f32| Pos2::new(c.x + dx * r, c.y + dy * r);
    match m {
        'o' => {
            p.circle_stroke(c, r, trazo);
        }
        '.' => {
            p.circle_filled(c, 2.0, color);
        }
        'x' => {
            p.line_segment([en(-1.0, -1.0), en(1.0, 1.0)], trazo);
            p.line_segment([en(-1.0, 1.0), en(1.0, -1.0)], trazo);
        }
        '+' => {
            p.line_segment([en(-1.0, 0.0), en(1.0, 0.0)], trazo);
            p.line_segment([en(0.0, -1.0), en(0.0, 1.0)], trazo);
        }
        '*' => {
            for (a, b) in [(-1.0, 0.0), (0.0, -1.0), (-0.7, -0.7), (-0.7, 0.7)] {
                p.line_segment([en(a, b), en(-a, -b)], trazo);
            }
        }
        's' => {
            p.rect_stroke(Rect::from_center_size(c, Vec2::splat(2.0 * r)), 0.0, trazo, egui::StrokeKind::Middle);
        }
        'd' => {
            poligono(vec![en(0.0, -1.2), en(0.9, 0.0), en(0.0, 1.2), en(-0.9, 0.0)]);
        }
        '^' => {
            poligono(vec![en(0.0, -1.0), en(1.0, 0.9), en(-1.0, 0.9)]);
        }
        'v' => {
            poligono(vec![en(0.0, 1.0), en(1.0, -0.9), en(-1.0, -0.9)]);
        }
        '>' => {
            poligono(vec![en(1.0, 0.0), en(-0.9, 1.0), en(-0.9, -1.0)]);
        }
        '<' => {
            poligono(vec![en(-1.0, 0.0), en(0.9, 1.0), en(0.9, -1.0)]);
        }
        'p' | 'h' => {
            let n = if m == 'p' { 5 } else { 6 };
            let pts = (0..n)
                .map(|k| {
                    let a = std::f32::consts::TAU * k as f32 / n as f32 - std::f32::consts::FRAC_PI_2;
                    en(a.cos() * 1.1, a.sin() * 1.1)
                })
                .collect();
            poligono(pts);
        }
        _ => {}
    }
}

/// Interpreta una serie del motor. Con `estilo` o `marcador` la serie es una línea con ese aspecto y
/// el `tipo` heredado se ignora.
fn serie_desde_json(a: &Value) -> Serie {
    let estilo = a.get("estilo").and_then(|t| t.as_str());
    let marcador = a.get("marcador").and_then(|t| t.as_str());
    let tipo = if estilo.is_some() || marcador.is_some() {
        TipoSerie::Linea
    } else {
        match a.get("tipo").and_then(|t| t.as_str()) {
            Some("puntos") => TipoSerie::Puntos,
            Some("barras") => TipoSerie::Barras,
            _ => TipoSerie::Linea,
        }
    };
    Serie {
        x: vec_f64(&a["x"]),
        y: vec_f64(&a["y"]),
        nombre: texto(a, "nombre"),
        tipo,
        color: a.get("color").and_then(|c| c.as_str()).and_then(color_hex),
        trazo: estilo.map_or(Trazo::Continuo, Trazo::desde_estilo),
        marcador: marcador.and_then(|m| m.chars().next()).filter(|m| MARCADORES.contains(*m)),
        // `ancho` llega en puntos de MATLAB (0,5 por defecto), que se dibujan a 4 píxeles por punto: el valor por
        // defecto coincide con el trazo de 2 píxeles del resto de gráficas.
        ancho: a.get("ancho").and_then(|w| w.as_f64()).filter(|w| *w > 0.0).map_or(2.0, |w| (4.0 * w) as f32),
        ..Serie::default()
    }
}

impl Figura {
    /// Construye la figura a partir del JSON del motor.
    pub fn desde_json(v: &Value) -> Figura {
        let id = v.get("id").and_then(|n| n.as_u64()).map(|n| n as u32);
        match v.get("clase").and_then(|c| c.as_str()) {
            Some("rejilla") => {
                let entero = |e: &Value, k: &str| e.get(k).and_then(|n| n.as_u64()).unwrap_or(0) as usize;
                let ejes = v["ejes"]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .map(|e| Ejes {
                                fila: entero(e, "fila"),
                                columna: entero(e, "columna"),
                                alto: entero(e, "alto").max(1),
                                ancho: entero(e, "ancho").max(1),
                                figura: ejes_de_rejilla(&e["figura"], id),
                            })
                            .collect()
                    })
                    .unwrap_or_default();
                Figura::Rejilla(Rejilla { id, filas: entero(v, "filas").max(1), columnas: entero(v, "columnas").max(1), ejes })
            }
            Some("3d") => Figura::D3(Self::fig3d_desde_json(v, id)),
            _ => Figura::D2(Self::fig2d_desde_json(v, id)),
        }
    }

    fn fig3d_desde_json(v: &Value, id: Option<u32>) -> Fig3D {
        let linea = v.get("tipo").and_then(|t| t.as_str()) == Some("linea3d");
        let matriz = |k: &str| -> Vec<Vec<f64>> {
            if linea {
                vec![vec_f64(&v[k])]
            } else {
                v[k].as_array().map(|f| f.iter().map(vec_f64).collect()).unwrap_or_default()
            }
        };
        Fig3D {
            titulo: texto(v, "titulo"),
            xlabel: texto(v, "xlabel"),
            ylabel: texto(v, "ylabel"),
            zlabel: texto(v, "zlabel"),
            linea,
            x: matriz("x"),
            y: matriz("y"),
            z: matriz("z"),
            az: -0.7,
            el: 0.55,
            escala: 1.0,
            id,
        }
    }

    fn fig2d_desde_json(v: &Value, id: Option<u32>) -> Fig2D {
        let series = v["series"].as_array().map(|s| s.iter().map(serie_desde_json).collect()).unwrap_or_default();
        let mut limites = [None; 4];
        if let Some([a, b, c, d]) = v["limites"].as_array().map(Vec::as_slice) {
            limites = [a.as_f64(), b.as_f64(), c.as_f64(), d.as_f64()];
        }
        Fig2D {
            titulo: texto(v, "titulo"),
            xlabel: texto(v, "xlabel"),
            ylabel: texto(v, "ylabel"),
            series,
            lineas_h: vec_f64(&v["lineas_h"]),
            log_x: v["log_x"].as_bool().unwrap_or(false),
            log_y: v["log_y"].as_bool().unwrap_or(false),
            vista: None,
            nota: texto(v, "nota"),
            id,
            limites,
            rejilla: v["rejilla"].as_bool().unwrap_or(true),
            leyenda: v["leyenda"].as_bool(),
        }
    }

    /// Número de figura de MATLAB, si la figura lo lleva.
    pub fn id(&self) -> Option<u32> {
        match self {
            Figura::D2(f) => f.id,
            Figura::D3(f) => f.id,
            Figura::Rejilla(f) => f.id,
        }
    }

    pub fn titulo(&self) -> &str {
        match self {
            Figura::D2(f) => &f.titulo,
            Figura::D3(f) => &f.titulo,
            Figura::Rejilla(_) => "",
        }
    }

    pub fn a_svg(&self) -> String {
        match self {
            Figura::D2(f) => f.a_svg(),
            Figura::D3(f) => f.a_svg(),
            Figura::Rejilla(f) => f.a_svg(),
        }
    }
}

// ---------------------------------------------------------------- utilidades de ejes

fn ticks(a: f64, b: f64, n: usize) -> Vec<f64> {
    if !a.is_finite() || !b.is_finite() || b <= a {
        return vec![];
    }
    let bruto = (b - a) / n as f64;
    let e = bruto.log10().floor();
    let base = 10f64.powf(e);
    let f = bruto / base;
    let paso = if f < 1.5 {
        base
    } else if f < 3.0 {
        2.0 * base
    } else if f < 7.0 {
        5.0 * base
    } else {
        10.0 * base
    };
    let mut v = vec![];
    let mut x = (a / paso).ceil() * paso;
    while x <= b + paso * 1e-6 {
        v.push(if x.abs() < paso * 1e-9 { 0.0 } else { x });
        x += paso;
    }
    v
}

/// Marcas de un eje logarítmico (en log10): una por década entera, o las habituales si no hay dos.
fn ticks_log(a: f64, b: f64) -> Vec<f64> {
    let (i0, i1) = (a.ceil() as i64, b.floor() as i64);
    if i1 - i0 < 1 {
        return ticks(a, b, 5);
    }
    let paso = ((i1 - i0) / 7 + 1) as usize;
    (i0..=i1).step_by(paso).map(|i| i as f64).collect()
}

/// Etiqueta de una década: 10, 100, 1k, 10k, 1M.
fn etiqueta_log(v: f64) -> String {
    if v >= 1e6 {
        format!("{}M", numero(v / 1e6))
    } else if v >= 1e3 {
        format!("{}k", numero(v / 1e3))
    } else {
        numero(v)
    }
}

/// Número legible con coma decimal: 0,025 · 3,14 · 230 · 1,20e6.
pub fn numero(x: f64) -> String {
    let a = x.abs();
    let s = if x == 0.0 {
        "0".into()
    } else if !x.is_finite() {
        return if x.is_nan() { "—".into() } else if x > 0.0 { "∞".into() } else { "-∞".into() };
    } else if a >= 1e5 || a < 1e-3 {
        format!("{x:.2e}")
    } else if a >= 100.0 {
        format!("{x:.0}")
    } else if a >= 1.0 {
        let s = format!("{x:.2}");
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        let s = format!("{x:.4}");
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    };
    s.replace('.', ",")
}

/// Entero con separador de miles: 20 000.
pub fn miles(x: f64) -> String {
    let n = x.round() as i64;
    let t = n.abs().to_string();
    let mut o = String::new();
    for (i, ch) in t.chars().enumerate() {
        if i > 0 && (t.len() - i).is_multiple_of(3) {
            o.push('\u{202f}');
        }
        o.push(ch);
    }
    if n < 0 {
        format!("-{o}")
    } else {
        o
    }
}

/// Número con n decimales y coma decimal.
pub fn decimal(x: f64, n: usize) -> String {
    format!("{x:.n$}").replace('.', ",")
}

/// Prefijo SI que deja los valores de un eje entre 1 y 1000: (factor, prefijo).
fn prefijo_si(max_abs: f64) -> (f64, &'static str) {
    if !max_abs.is_finite() || max_abs == 0.0 {
        return (1.0, "");
    }
    for (f, p) in [(1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")] {
        if max_abs >= f * 0.9999 {
            return (f, p);
        }
    }
    (1e-9, "n")
}

/// Etiqueta de eje con la unidad entre corchetes: «Potencia [W]» con prefijo k → «Potencia [kW]».
/// Sin unidad, el prefijo va como factor: «Potencia (×10³)».
fn etiqueta_con_prefijo(etiqueta: &str, f: f64, p: &str) -> String {
    if p.is_empty() {
        return etiqueta.to_string();
    }
    if let (Some(a), Some(b)) = (etiqueta.rfind('['), etiqueta.rfind(']')) {
        if a < b {
            let unidad = &etiqueta[a + 1..b];
            // Una unidad que ya lleva prefijo o es compuesta se deja con factor
            if !unidad.is_empty() && !unidad.contains('/') && !unidad.contains('%') && unidad != "pu" {
                return format!("{}[{}{}]{}", &etiqueta[..a], p, unidad, &etiqueta[b + 1..]);
            }
        }
    }
    let exp = f.log10().round() as i32;
    let sup: String = exp.to_string().chars().map(|ch| match ch {
        '-' => '⁻', '0' => '⁰', '1' => '¹', '2' => '²', '3' => '³', '4' => '⁴', '5' => '⁵', '6' => '⁶', '7' => '⁷', '8' => '⁸', _ => '⁹',
    }).collect();
    if etiqueta.is_empty() {
        format!("×10{sup}")
    } else {
        format!("{etiqueta} (×10{sup})")
    }
}

/// Valor de una serie en x, interpolando entre sus puntos (x creciente).
fn valor_en(s: &Serie, x: f64) -> Option<f64> {
    if s.x.len() < 2 {
        return s.y.first().copied();
    }
    let i = s.x.partition_point(|&v| v < x);
    if i == 0 || i >= s.x.len() {
        return None;
    }
    let (x0, x1, y0, y1) = (s.x[i - 1], s.x[i], s.y[i - 1], s.y[i]);
    if !(y0.is_finite() && y1.is_finite()) {
        return None;
    }
    Some(if x1 > x0 { y0 + (y1 - y0) * (x - x0) / (x1 - x0) } else { y1 })
}

impl Fig2D {
    fn tx(&self, x: f64) -> f64 {
        if self.log_x {
            x.max(1e-300).log10()
        } else {
            x
        }
    }
    fn ty(&self, y: f64) -> f64 {
        if self.log_y {
            y.max(1e-300).log10()
        } else {
            y
        }
    }

    fn encuadre(&self) -> [f64; 4] {
        let (mut x0, mut x1, mut y0, mut y1) = (f64::INFINITY, f64::NEG_INFINITY, f64::INFINITY, f64::NEG_INFINITY);
        for s in self.series.iter().filter(|s| s.visible) {
            for (&a, &b) in s.x.iter().zip(s.y.iter()) {
                if a.is_finite() && b.is_finite() {
                    let (a, b) = (self.tx(a), self.ty(b));
                    x0 = x0.min(a);
                    x1 = x1.max(a);
                    y0 = y0.min(b);
                    y1 = y1.max(b);
                }
            }
            if s.tipo == TipoSerie::Barras {
                y0 = y0.min(0.0);
                y1 = y1.max(0.0);
            }
        }
        for &h in &self.lineas_h {
            if h.is_finite() {
                y0 = y0.min(h);
                y1 = y1.max(h);
            }
        }
        if !x0.is_finite() {
            return [0.0, 1.0, 0.0, 1.0];
        }
        if x1 <= x0 {
            x0 -= 0.5;
            x1 += 0.5;
        }
        if y1 <= y0 {
            let d = if y0 == 0.0 { 0.5 } else { y0.abs() * 0.1 };
            y0 -= d;
            y1 += d;
        }
        let m = (y1 - y0) * 0.06;
        let mut v = [x0, x1, y0 - m, y1 + m];
        for (i, l) in self.limites.iter().enumerate() {
            if let Some(l) = l {
                v[i] = if i < 2 { self.tx(*l) } else { self.ty(*l) };
            }
        }
        if v[1] <= v[0] || v[3] <= v[2] {
            return [x0, x1, y0 - m, y1 + m];
        }
        v
    }

    pub fn mostrar(&mut self, ui: &mut egui::Ui, id: egui::Id, alto: f32) -> Option<Accion> {
        let _ = id;
        self.mostrar_con(ui, alto, true, true)
    }

    /// Dibuja la gráfica. Sin `cabecera` no hay título ni botones; sin `leyenda`, la leyenda queda
    /// fuera (la dibuja quien llama).
    pub fn mostrar_con(&mut self, ui: &mut egui::Ui, alto: f32, cabecera: bool, leyenda: bool) -> Option<Accion> {
        self.mostrar_decorada(ui, alto, cabecera, leyenda, &Decoracion::default())
    }

    /// Como `mostrar_con`, con franjas sombreadas bajo las series y marcas verticales sobre ellas.
    /// Lleva un botón «Ampliar» que abre la misma gráfica en una ventana grande.
    pub fn mostrar_decorada(&mut self, ui: &mut egui::Ui, alto: f32, cabecera: bool, leyenda: bool, deco: &Decoracion) -> Option<Accion> {
        let (mut accion, rect) = self.dibujar_decorada(ui, alto, cabecera, leyenda, deco);
        let titulo = self.titulo.clone();
        if let Some(a) = ampliar(ui, rect, &titulo, |ui, alto| self.dibujar_decorada(ui, alto, true, true, deco).0) {
            accion = Some(a);
        }
        accion
    }

    /// Dibuja la gráfica y devuelve la acción pedida y el rectángulo de la zona de trazado.
    fn dibujar_decorada(&mut self, ui: &mut egui::Ui, alto: f32, cabecera: bool, leyenda: bool, deco: &Decoracion) -> (Option<Accion>, Rect) {
        let mut accion = None;
        if cabecera {
            self.cabecera(ui, &mut accion);
        }
        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width().max(100.0), alto), Sense::click_and_drag());
        let resp = resp.on_hover_cursor(egui::CursorIcon::Crosshair);
        let pal = tema::p();
        let p = ui.painter_at(rect);
        let hay_leyenda = leyenda && self.leyenda.unwrap_or(self.series.len() > 1 || self.series.iter().any(|s| !s.nombre.is_empty()));
        let area = Rect::from_min_max(
            Pos2::new(rect.left() + 58.0, rect.top() + 12.0),
            Pos2::new(rect.right() - 14.0, rect.bottom() - if self.xlabel.is_empty() { 26.0 } else { 40.0 }),
        );
        let area = if area.width() < 10.0 || area.height() < 10.0 { rect } else { area };
        let vista = self.vista.unwrap_or_else(|| self.encuadre());
        let [x0, x1, y0, y1] = vista;
        let px = |x: f64| area.left() + ((x - x0) / (x1 - x0)) as f32 * area.width();
        let py = |y: f64| area.bottom() - ((y - y0) / (y1 - y0)) as f32 * area.height();
        let rejilla = Stroke::new(1.0_f32, pal.rejilla);
        let eje = Stroke::new(1.0_f32, pal.acento);
        let fuente = tema::fuente_mono(10.0);
        // El número de marcas depende del espacio disponible
        let marcas_x = ((area.width() / 90.0) as usize).clamp(3, 10);
        let marcas_y = ((area.height() / 36.0) as usize).clamp(2, 7);
        let tx = if self.log_x { ticks_log(x0, x1) } else { ticks(x0, x1, marcas_x) };
        let ty = if self.log_y { ticks_log(y0, y1) } else { ticks(y0, y1, marcas_y) };
        // Prefijo SI en los ejes lineales: 70 kW en lugar de 70000
        let (fx, prx) = if self.log_x { (1.0, "") } else { prefijo_si(tx.iter().fold(0.0f64, |m, v| m.max(v.abs()))) };
        let (fy, pry) = if self.log_y { (1.0, "") } else { prefijo_si(ty.iter().fold(0.0f64, |m, v| m.max(v.abs()))) };
        for t in tx {
            let x = px(t);
            if self.rejilla {
                p.line_segment([Pos2::new(x, area.top()), Pos2::new(x, area.bottom())], rejilla);
            }
            let e = if self.log_x { 10f64.powf(t) } else { t / fx };
            p.text(Pos2::new(x, area.bottom() + 4.0), Align2::CENTER_TOP, if self.log_x { etiqueta_log(e) } else { numero(e) }, fuente.clone(), pal.texto_3);
        }
        for t in ty {
            let y = py(t);
            if self.rejilla {
                p.line_segment([Pos2::new(area.left(), y), Pos2::new(area.right(), y)], rejilla);
            }
            let e = if self.log_y { 10f64.powf(t) } else { t / fy };
            p.text(Pos2::new(area.left() - 5.0, y), Align2::RIGHT_CENTER, if self.log_y { etiqueta_log(e) } else { numero(e) }, fuente.clone(), pal.texto_3);
        }
        p.line_segment([area.left_bottom(), area.right_bottom()], eje);
        p.line_segment([area.left_top(), area.left_bottom()], eje);
        let xlabel = etiqueta_con_prefijo(&self.xlabel, fx, prx);
        let ylabel = etiqueta_con_prefijo(&self.ylabel, fy, pry);
        if !xlabel.is_empty() {
            p.text(Pos2::new(area.center().x, rect.bottom() - 4.0), Align2::CENTER_BOTTOM, &xlabel, tema::fuente_mono(10.0), pal.texto_3);
        }
        if !ylabel.is_empty() {
            let g = ui.fonts_mut(|f| f.layout_no_wrap(ylabel.clone(), tema::fuente_mono(10.0), pal.texto_3));
            let pos = Pos2::new(rect.left() + 3.0, area.center().y + g.size().x / 2.0);
            p.add(egui::epaint::TextShape::new(pos, g, pal.texto_3).with_angle(-std::f32::consts::FRAC_PI_2));
        }
        let pa = p.with_clip_rect(area);
        for f in &deco.franjas {
            let (a, b) = (px(self.tx(f.x0)).clamp(area.left(), area.right()), px(self.tx(f.x1)).clamp(area.left(), area.right()));
            let banda = Rect::from_min_max(Pos2::new(a.min(b), area.top()), Pos2::new(a.max(b), area.bottom()));
            pa.rect_filled(banda, 0.0, pal.campo);
            let rayas = pa.with_clip_rect(banda.intersect(area));
            let mut x = banda.left() - banda.height();
            while x < banda.right() {
                rayas.line_segment([Pos2::new(x, banda.bottom()), Pos2::new(x + banda.height(), banda.top())], Stroke::new(1.0_f32, pal.rejilla));
                x += 8.0;
            }
        }
        // Líneas de referencia: discontinuas en TEXTO_3 (los colores de estado no se usan aquí)
        for &h in &self.lineas_h {
            let y = py(self.ty(h));
            pa.extend(Shape::dashed_line(&[Pos2::new(area.left(), y), Pos2::new(area.right(), y)], Stroke::new(1.0_f32, pal.texto_3), 6.0, 4.0));
        }
        for (i, s) in self.series.iter().enumerate() {
            if !s.visible {
                continue;
            }
            let c = s.color.unwrap_or(tema::p().series[i % tema::p().series.len()]);
            match s.tipo {
                TipoSerie::Linea | TipoSerie::Discontinua => {
                    let patron = if s.tipo == TipoSerie::Discontinua { Trazo::Guiones } else { s.trazo };
                    let linea = Stroke::new(s.ancho, c);
                    let trazo = |pts: Vec<Pos2>| -> Vec<Shape> {
                        match patron.patron() {
                            Some((trazos, huecos)) => Shape::dashed_line_with_offset(&pts, linea, trazos, huecos, 0.0),
                            None => vec![Shape::line(pts, linea)],
                        }
                    };
                    let mut tramo: Vec<Pos2> = Vec::with_capacity(s.x.len());
                    for (&a, &b) in s.x.iter().zip(s.y.iter()) {
                        if a.is_finite() && b.is_finite() {
                            let pt = Pos2::new(px(self.tx(a)), py(self.ty(b)));
                            tramo.push(pt);
                            if let Some(m) = s.marcador {
                                dibujar_marcador(&pa, m, pt, c);
                            }
                        } else if !tramo.is_empty() {
                            let t = std::mem::take(&mut tramo);
                            if patron != Trazo::Ninguno {
                                pa.extend(trazo(t));
                            }
                        }
                    }
                    if tramo.len() > 1 && patron != Trazo::Ninguno {
                        pa.extend(trazo(tramo));
                    }
                }
                TipoSerie::Puntos => {
                    for (&a, &b) in s.x.iter().zip(s.y.iter()) {
                        if a.is_finite() && b.is_finite() {
                            pa.circle_filled(Pos2::new(px(self.tx(a)), py(self.ty(b))), 2.4, c);
                        }
                    }
                }
                TipoSerie::Barras => {
                    let ancho = if s.x.len() > 1 {
                        ((px(self.tx(s.x[1])) - px(self.tx(s.x[0]))).abs() * 0.85).max(1.0)
                    } else {
                        10.0
                    };
                    let base = py(0f64.max(y0).min(y1));
                    for (&a, &b) in s.x.iter().zip(s.y.iter()) {
                        if a.is_finite() && b.is_finite() {
                            let x = px(self.tx(a));
                            let y = py(self.ty(b));
                            pa.rect_filled(Rect::from_min_max(Pos2::new(x - ancho / 2.0, y.min(base)), Pos2::new(x + ancho / 2.0, y.max(base))), 0.0, c.gamma_multiply(0.85));
                        }
                    }
                }
            }
        }
        if !self.nota.is_empty() {
            let g = ui.fonts_mut(|f| f.layout(self.nota.clone(), FontId::proportional(12.5), pal.texto_2, (area.width() * 0.8).max(120.0)));
            let caja = Rect::from_center_size(area.center(), g.size() + Vec2::new(24.0, 16.0));
            pa.rect(caja, tema::radio() as f32, pal.campo, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
            pa.galley(caja.min + Vec2::new(12.0, 8.0), g, pal.texto_2);
        }
        for m in &deco.marcas {
            let x = px(self.tx(m.x));
            if x < area.left() || x > area.right() {
                continue;
            }
            let color = m.color.unwrap_or(pal.acento);
            pa.extend(Shape::dashed_line(&[Pos2::new(x, area.top()), Pos2::new(x, area.bottom())], Stroke::new(1.0_f32, color), 5.0, 4.0));
            pa.text(Pos2::new(x + 5.0, area.top() + 4.0), Align2::LEFT_TOP, &m.etiqueta, tema::fuente_mono(10.0), color);
        }
        // Leyenda que además oculta y muestra series
        let mut clic_leyenda = None;
        if hay_leyenda {
            let entradas: Vec<(usize, &Serie)> = self.series.iter().enumerate().filter(|(_, s)| en_leyenda(self.id, s)).take(12).collect();
            let mut y = area.top() + 6.0;
            let ancho_max = entradas.iter().map(|(_, s)| s.nombre.chars().count()).max().unwrap_or(5) as f32 * 6.6 + 22.0;
            let fondo = Rect::from_min_size(Pos2::new(area.right() - ancho_max - 6.0, y - 2.0), Vec2::new(ancho_max, entradas.len() as f32 * 15.0 + 4.0));
            p.rect(fondo, tema::radio() as f32, pal.campo, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
            for (i, s) in entradas {
                let c = s.color.unwrap_or(tema::p().series[i % tema::p().series.len()]);
                let c = if s.visible { c } else { tema::p().linea };
                let fila = Rect::from_min_size(Pos2::new(fondo.left(), y), Vec2::new(ancho_max, 15.0));
                p.line_segment([Pos2::new(fondo.left() + 4.0, y + 7.0), Pos2::new(fondo.left() + 18.0, y + 7.0)], Stroke::new(2.0_f32, c));
                let nombre = if s.nombre.is_empty() { format!("serie {}", i + 1) } else { s.nombre.clone() };
                p.text(Pos2::new(fondo.left() + 22.0, y + 7.0), Align2::LEFT_CENTER, nombre, FontId::proportional(11.0), if s.visible { tema::p().texto } else { tema::p().texto_2 });
                if resp.clicked() {
                    if let Some(pp) = resp.interact_pointer_pos() {
                        if fila.contains(pp) {
                            clic_leyenda = Some(i);
                        }
                    }
                }
                y += 15.0;
            }
        }
        if let Some(i) = clic_leyenda {
            self.series[i].visible = !self.series[i].visible;
        }
        // Lectura bajo el cursor
        if let Some(pp) = resp.hover_pos() {
            if area.contains(pp) {
                let xv = x0 + ((pp.x - area.left()) / area.width()) as f64 * (x1 - x0);
                let yv = y1 - ((pp.y - area.top()) / area.height()) as f64 * (y1 - y0);
                let dx = if self.log_x { 10f64.powf(xv) } else { xv };
                let dy = if self.log_y { 10f64.powf(yv) } else { yv };
                p.line_segment([Pos2::new(pp.x, area.top()), Pos2::new(pp.x, area.bottom())], Stroke::new(1.0_f32, pal.linea_fuerte));
                // Lectura en un recuadro CAMPO: el tiempo (x) y el valor de cada serie visible en ese x
                let mut lineas = vec![(format!("{} = {}", if self.xlabel.to_lowercase().starts_with("tiempo") { "t" } else { "x" }, numero(dx)), pal.texto)];
                let mut con_serie = false;
                for (i, s) in self.series.iter().enumerate().filter(|(_, s)| s.visible && matches!(s.tipo, TipoSerie::Linea | TipoSerie::Discontinua)).take(4) {
                    if let Some(v) = valor_en(s, dx) {
                        let c = s.color.unwrap_or(pal.series[i % pal.series.len()]);
                        let n = if s.nombre.is_empty() { format!("serie {}", i + 1) } else { s.nombre.clone() };
                        lineas.push((format!("{n}: {}", numero(v)), c));
                        con_serie = true;
                    }
                }
                if !con_serie {
                    lineas.push((format!("y = {}", numero(dy)), pal.texto));
                }
                let f = tema::fuente_mono(11.0);
                let ancho = lineas.iter().map(|(t, _)| ui.fonts_mut(|fo| fo.layout_no_wrap(t.clone(), f.clone(), pal.texto).size().x)).fold(0.0f32, f32::max);
                let caja = Rect::from_min_size(area.left_top() + Vec2::new(6.0, 6.0), Vec2::new(ancho + 14.0, lineas.len() as f32 * 15.0 + 8.0));
                p.rect(caja, tema::radio() as f32, pal.campo, Stroke::new(1.0_f32, pal.linea), egui::StrokeKind::Inside);
                for (k, (t, c)) in lineas.into_iter().enumerate() {
                    p.text(caja.left_top() + Vec2::new(7.0, 4.0 + k as f32 * 15.0), Align2::LEFT_TOP, t, f.clone(), c);
                }
                let scroll = ui.input(|i| i.smooth_scroll_delta.y);
                if scroll != 0.0 {
                    crate::ui::consumir_rueda(ui);
                    let k = (-scroll as f64 * 0.003).exp();
                    let nx0 = xv - (xv - x0) * k;
                    let nx1 = xv + (x1 - xv) * k;
                    let solo_x = ui.input(|i| i.modifiers.shift);
                    let (ny0, ny1) = if solo_x { (y0, y1) } else { (yv - (yv - y0) * k, yv + (y1 - yv) * k) };
                    self.vista = Some([nx0, nx1, ny0, ny1]);
                }
            }
        }
        if resp.dragged() {
            let d = resp.drag_delta();
            let dx = -(d.x as f64) / area.width() as f64 * (x1 - x0);
            let dy = (d.y as f64) / area.height() as f64 * (y1 - y0);
            self.vista = Some([x0 + dx, x1 + dx, y0 + dy, y1 + dy]);
        }
        if resp.double_clicked() {
            self.vista = None;
        }
        if let Some(Accion::Png(_)) = accion {
            accion = Some(Accion::Png(rect));
        }
        (accion, rect)
    }

    /// Título y botones de exportación encima de la gráfica.
    fn cabecera(&mut self, ui: &mut egui::Ui, accion: &mut Option<Accion>) {
        ui.horizontal(|ui| {
            if !self.titulo.is_empty() {
                ui.label(egui::RichText::new(&self.titulo).strong());
            }
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if ui.small_button("SVG").on_hover_text("Guardar como SVG").clicked() {
                    *accion = Some(Accion::Svg);
                }
                if ui.small_button("PNG").on_hover_text("Guardar como PNG").clicked() {
                    *accion = Some(Accion::Png(Rect::NOTHING));
                }
                if ui.small_button("Encuadrar").on_hover_text("Volver a ver todos los datos (o doble clic)").clicked() {
                    self.vista = None;
                }
            });
        });
    }

    /// Datos de las series en CSV: una columna x y una por serie si todas comparten x; si no,
    /// formato largo (serie, x, y).
    pub fn a_csv(&self) -> String {
        let nombre = |i: usize, s: &Serie| if s.nombre.is_empty() { format!("serie {}", i + 1) } else { s.nombre.clone() };
        let comillas = |t: &str| format!("\"{}\"", t.replace('"', "\"\""));
        let mut o = String::new();
        let comun = self.series.first().map(|s| &s.x).filter(|x| self.series.iter().all(|s| &s.x == *x));
        if let Some(x) = comun {
            o.push_str(&comillas(if self.xlabel.is_empty() { "x" } else { &self.xlabel }));
            for (i, s) in self.series.iter().enumerate() {
                o.push(',');
                o.push_str(&comillas(&nombre(i, s)));
            }
            o.push('\n');
            for (k, xv) in x.iter().enumerate() {
                o.push_str(&xv.to_string());
                for s in &self.series {
                    o.push(',');
                    o.push_str(&s.y.get(k).map(|v| v.to_string()).unwrap_or_default());
                }
                o.push('\n');
            }
        } else {
            o.push_str("\"serie\",\"x\",\"y\"\n");
            for (i, s) in self.series.iter().enumerate() {
                let n = comillas(&nombre(i, s));
                for (a, b) in s.x.iter().zip(s.y.iter()) {
                    o.push_str(&format!("{n},{a},{b}\n"));
                }
            }
        }
        o
    }

    pub fn a_svg(&self) -> String {
        let (w, h) = (960.0, 560.0);
        let (l, r, t, b) = (78.0, 950.0, 46.0, 500.0);
        let [x0, x1, y0, y1] = self.vista.unwrap_or_else(|| self.encuadre());
        let px = |x: f64| l + (x - x0) / (x1 - x0) * (r - l);
        let py = |y: f64| b - (y - y0) / (y1 - y0) * (b - t);
        let mut s = format!("<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{w}\" height=\"{h}\" viewBox=\"0 0 {w} {h}\" font-family=\"Helvetica,Arial,sans-serif\">\n<rect width=\"100%\" height=\"100%\" fill=\"white\"/>\n");
        s += &format!("<text x=\"{}\" y=\"28\" text-anchor=\"middle\" font-size=\"17\" font-weight=\"bold\">{}</text>\n", (l + r) / 2.0, esc(&self.titulo));
        for k in ticks(x0, x1, 8) {
            let x = px(k);
            s += &format!("<line x1=\"{x:.1}\" x2=\"{x:.1}\" y1=\"{t}\" y2=\"{b}\" stroke=\"#ddd\"/><text x=\"{x:.1}\" y=\"{}\" text-anchor=\"middle\" font-size=\"12\">{}</text>\n", b + 18.0, numero(if self.log_x { 10f64.powf(k) } else { k }));
        }
        for k in ticks(y0, y1, 6) {
            let y = py(k);
            s += &format!("<line x1=\"{l}\" x2=\"{r}\" y1=\"{y:.1}\" y2=\"{y:.1}\" stroke=\"#ddd\"/><text x=\"{}\" y=\"{:.1}\" text-anchor=\"end\" font-size=\"12\">{}</text>\n", l - 6.0, y + 4.0, numero(if self.log_y { 10f64.powf(k) } else { k }));
        }
        s += &format!("<rect x=\"{l}\" y=\"{t}\" width=\"{}\" height=\"{}\" fill=\"none\" stroke=\"#444\"/>\n<clipPath id=\"a\"><rect x=\"{l}\" y=\"{t}\" width=\"{}\" height=\"{}\"/></clipPath>\n", r - l, b - t, r - l, b - t);
        s += &format!("<text x=\"{}\" y=\"{}\" text-anchor=\"middle\" font-size=\"14\">{}</text>\n", (l + r) / 2.0, b + 40.0, esc(&self.xlabel));
        s += &format!("<text transform=\"translate(18 {}) rotate(-90)\" text-anchor=\"middle\" font-size=\"14\">{}</text>\n", (t + b) / 2.0, esc(&self.ylabel));
        s += "<g clip-path=\"url(#a)\">\n";
        for &hl in &self.lineas_h {
            let y = py(hl);
            s += &format!("<line x1=\"{l}\" x2=\"{r}\" y1=\"{y:.1}\" y2=\"{y:.1}\" stroke=\"#c33\" stroke-dasharray=\"6 4\"/>\n");
        }
        for (i, se) in self.series.iter().enumerate().filter(|(_, q)| q.visible) {
            let c = se.color.unwrap_or(tema::p().series[i % tema::p().series.len()]);
            let col = format!("#{:02x}{:02x}{:02x}", c.r(), c.g(), c.b());
            match se.tipo {
                TipoSerie::Linea | TipoSerie::Discontinua => {
                    let mut d = String::new();
                    let mut nuevo = true;
                    for (&a, &bb) in se.x.iter().zip(se.y.iter()) {
                        if a.is_finite() && bb.is_finite() {
                            d += &format!("{}{:.1} {:.1} ", if nuevo { "M" } else { "L" }, px(self.tx(a)), py(self.ty(bb)));
                            nuevo = false;
                        } else {
                            nuevo = true;
                        }
                    }
                    let guiones = if se.tipo == TipoSerie::Discontinua { " stroke-dasharray=\"6 3\"" } else { "" };
                    s += &format!("<path d=\"{d}\" fill=\"none\" stroke=\"{col}\" stroke-width=\"1.5\"{guiones}/>\n");
                }
                TipoSerie::Puntos => {
                    for (&a, &bb) in se.x.iter().zip(se.y.iter()) {
                        if a.is_finite() && bb.is_finite() {
                            s += &format!("<circle cx=\"{:.1}\" cy=\"{:.1}\" r=\"2.5\" fill=\"{col}\"/>\n", px(self.tx(a)), py(self.ty(bb)));
                        }
                    }
                }
                TipoSerie::Barras => {
                    let an = if se.x.len() > 1 { ((px(self.tx(se.x[1])) - px(self.tx(se.x[0]))).abs() * 0.85).max(1.0) } else { 10.0 };
                    let base = py(0f64.max(y0).min(y1));
                    for (&a, &bb) in se.x.iter().zip(se.y.iter()) {
                        if a.is_finite() && bb.is_finite() {
                            let y = py(self.ty(bb));
                            s += &format!("<rect x=\"{:.1}\" y=\"{:.1}\" width=\"{an:.1}\" height=\"{:.1}\" fill=\"{col}\"/>\n", px(self.tx(a)) - an / 2.0, y.min(base), (y - base).abs());
                        }
                    }
                }
            }
        }
        s += "</g>\n";
        let mut y = t + 16.0;
        for (i, se) in self.series.iter().enumerate().take(14).filter(|(_, q)| !q.nombre.is_empty()) {
            let c = se.color.unwrap_or(tema::p().series[i % tema::p().series.len()]);
            s += &format!("<line x1=\"{}\" x2=\"{}\" y1=\"{y}\" y2=\"{y}\" stroke=\"#{:02x}{:02x}{:02x}\" stroke-width=\"2\"/><text x=\"{}\" y=\"{}\" font-size=\"12\">{}</text>\n", r - 170.0, r - 150.0, c.r(), c.g(), c.b(), r - 145.0, y + 4.0, esc(&se.nombre));
            y += 16.0;
        }
        if !self.nota.is_empty() {
            // La nota explica por qué faltan series: viaja con la figura exportada, centrada en el área
            let lineas = partir_texto(&self.nota, 80);
            let alto = lineas.len() as f64 * 16.0 + 12.0;
            let (cx, cy) = ((l + r) / 2.0, (t + b) / 2.0);
            s += &format!(
                "<rect x=\"{:.1}\" y=\"{:.1}\" width=\"{:.1}\" height=\"{alto:.1}\" fill=\"#f6f6f6\" stroke=\"#bbb\"/>\n",
                l + (r - l) * 0.08,
                cy - alto / 2.0,
                (r - l) * 0.84
            );
            for (k, texto) in lineas.iter().enumerate() {
                s += &format!(
                    "<text x=\"{cx:.1}\" y=\"{:.1}\" text-anchor=\"middle\" font-size=\"13\" fill=\"#444\">{}</text>\n",
                    cy - alto / 2.0 + 20.0 + k as f64 * 16.0,
                    esc(texto)
                );
            }
        }
        s + "</svg>\n"
    }
}

/// Parte un texto en líneas de como mucho `ancho` caracteres, sin cortar palabras.
fn partir_texto(texto: &str, ancho: usize) -> Vec<String> {
    let mut lineas: Vec<String> = vec![];
    for palabra in texto.split_whitespace() {
        match lineas.last_mut() {
            Some(l) if l.chars().count() + 1 + palabra.chars().count() <= ancho => {
                l.push(' ');
                l.push_str(palabra);
            }
            _ => lineas.push(palabra.to_string()),
        }
    }
    lineas
}

fn esc(t: &str) -> String {
    t.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

// ---------------------------------------------------------------- 3D

/// Valor de una malla en (fila, columna), o `None` si la malla no llega hasta ahí.
fn celda(m: &[Vec<f64>], i: usize, j: usize) -> Option<f64> {
    m.get(i)?.get(j).copied()
}

fn mapa(t: f32) -> Color32 {
    tema::mapa_color(t)
}

impl Fig3D {
    fn rangos(&self) -> ([f64; 2], [f64; 2], [f64; 2]) {
        let r = |m: &Vec<Vec<f64>>| -> [f64; 2] {
            let mut a = f64::INFINITY;
            let mut b = f64::NEG_INFINITY;
            for f in m {
                for &v in f {
                    if v.is_finite() {
                        a = a.min(v);
                        b = b.max(v);
                    }
                }
            }
            if !a.is_finite() {
                return [0.0, 1.0];
            }
            if b <= a {
                b = a + 1.0;
            }
            [a, b]
        };
        (r(&self.x), r(&self.y), r(&self.z))
    }

    fn proyectar(&self, centro: Pos2, s: f32, q: [f32; 3]) -> (Pos2, f32) {
        let (ca, sa) = (self.az.cos(), self.az.sin());
        let (ce, se) = (self.el.cos(), self.el.sin());
        let x1 = q[0] * ca - q[1] * sa;
        let y1 = q[0] * sa + q[1] * ca;
        let y2 = y1 * se - q[2] * ce;
        let prof = y1 * ce + q[2] * se;
        (Pos2::new(centro.x + x1 * s, centro.y + y2 * s), prof)
    }

    /// Dibuja la superficie con un botón «Ampliar» que la abre en una ventana grande.
    pub fn mostrar(&mut self, ui: &mut egui::Ui, alto: f32) -> Option<Accion> {
        let (mut accion, rect) = self.dibujar(ui, alto);
        let titulo = self.titulo.clone();
        if let Some(a) = ampliar(ui, rect, &titulo, |ui, alto| self.dibujar(ui, alto).0) {
            accion = Some(a);
        }
        accion
    }

    /// Dibuja la superficie y devuelve la acción pedida y el rectángulo de la zona de trazado.
    fn dibujar(&mut self, ui: &mut egui::Ui, alto: f32) -> (Option<Accion>, Rect) {
        let mut accion = None;
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 10.0;
            ui.label(egui::RichText::new(&self.titulo).strong());
            ui.label(egui::RichText::new("arrastra para girar · rueda para acercar").small().color(tema::p().texto_2));
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if ui.small_button("SVG").clicked() {
                    accion = Some(Accion::Svg);
                }
                if ui.small_button("PNG").clicked() {
                    accion = Some(Accion::Png(Rect::NOTHING));
                }
            });
        });
        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width().max(100.0), alto), Sense::click_and_drag());
        let p = ui.painter_at(rect);
        p.rect_filled(rect, 0.0, tema::p().fondo);
        if resp.dragged() {
            self.az += resp.drag_delta().x * 0.01;
            self.el = (self.el + resp.drag_delta().y * 0.01).clamp(-1.5, 1.5);
        }
        if resp.hovered() {
            let sc = ui.input(|i| i.smooth_scroll_delta.y);
            if sc != 0.0 {
                crate::ui::consumir_rueda(ui);
                self.escala = (self.escala * (sc * 0.003).exp()).clamp(0.3, 4.0);
            }
        }
        let centro = rect.center();
        let s = rect.width().min(rect.height()) * 0.31 * self.escala;
        let (rx, ry, rz) = self.rangos();
        let norm = |v: f64, r: [f64; 2]| ((v - r[0]) / (r[1] - r[0]) * 2.0 - 1.0) as f32;
        // Caja de ejes
        let aristas = [([-1., -1., -1.], [1., -1., -1.]), ([-1., -1., -1.], [-1., 1., -1.]), ([1., 1., -1.], [1., -1., -1.]), ([1., 1., -1.], [-1., 1., -1.]), ([-1., -1., -1.], [-1., -1., 1.])];
        for (a, b) in aristas {
            let (pa, _) = self.proyectar(centro, s, a);
            let (pb, _) = self.proyectar(centro, s, b);
            p.line_segment([pa, pb], Stroke::new(1.0_f32, tema::p().linea));
        }
        let eti = |q: [f32; 3], t: String, p: &egui::Painter, f: &Fig3D| {
            let (pp, _) = f.proyectar(centro, s, q);
            p.text(pp, Align2::CENTER_CENTER, t, FontId::proportional(11.0), tema::p().texto_2);
        };
        eti([1.15, -1.1, -1.0], format!("{} {}", self.xlabel, numero(rx[1])), &p, self);
        eti([-1.1, -1.15, -1.0], numero(rx[0]), &p, self);
        eti([-1.15, 1.1, -1.0], format!("{} {}", self.ylabel, numero(ry[1])), &p, self);
        eti([-1.05, -1.05, 1.12], format!("{} {}", self.zlabel, numero(rz[1])), &p, self);
        eti([-1.2, -1.05, -1.0], numero(rz[0]), &p, self);
        if self.linea {
            if let (Some(x), Some(y), Some(z)) = (self.x.first(), self.y.first(), self.z.first()) {
                let pts: Vec<Pos2> = (0..x.len().min(y.len()).min(z.len()))
                    .map(|i| self.proyectar(centro, s, [norm(x[i], rx), norm(y[i], ry), norm(z[i], rz)]).0)
                    .collect();
                p.add(Shape::line(pts, Stroke::new(1.6_f32, tema::p().acento)));
            }
        } else {
            let mut caras = self.caras(rx, ry, rz);
            for c in caras.iter_mut() {
                c.2 = c.0.iter().map(|q| self.proyectar(centro, s, *q).1).sum::<f32>() / 4.0;
            }
            caras.sort_by(|a, b| a.2.partial_cmp(&b.2).unwrap_or(std::cmp::Ordering::Equal));
            for (q, col, _) in caras {
                let puntos: Vec<Pos2> = q.iter().map(|v| self.proyectar(centro, s, *v).0).collect();
                let mut m = egui::Mesh::default();
                for pp in &puntos {
                    m.colored_vertex(*pp, col);
                }
                m.add_triangle(0, 1, 2);
                m.add_triangle(0, 2, 3);
                p.add(Shape::mesh(m));
                p.add(Shape::closed_line(puntos, Stroke::new(0.5_f32, tema::p().linea)));
            }
        }
        if let Some(Accion::Png(_)) = accion {
            accion = Some(Accion::Png(rect));
        }
        (accion, rect)
    }

    fn caras(&self, rx: [f64; 2], ry: [f64; 2], rz: [f64; 2]) -> Vec<([[f32; 3]; 4], Color32, f32)> {
        let norm = |v: f64, r: [f64; 2]| ((v - r[0]) / (r[1] - r[0]) * 2.0 - 1.0) as f32;
        let mut v = vec![];
        let filas = self.z.len();
        for i in 0..filas.saturating_sub(1) {
            let col = self.z[i].len();
            for j in 0..col.saturating_sub(1) {
                let ind = [(i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)];
                let mut q = [[0f32; 3]; 4];
                let mut zm = 0.0;
                let mut ok = true;
                for (k, (a, b)) in ind.iter().enumerate() {
                    // X e Y pueden venir con otra forma que Z: una celda ausente descarta la cara
                    let (Some(x), Some(y), Some(z)) = (celda(&self.x, *a, *b), celda(&self.y, *a, *b), celda(&self.z, *a, *b)) else {
                        ok = false;
                        break;
                    };
                    if !z.is_finite() {
                        ok = false;
                        break;
                    }
                    q[k] = [norm(x, rx), norm(y, ry), norm(z, rz)];
                    zm += q[k][2];
                }
                if ok {
                    v.push((q, mapa((zm / 4.0 + 1.0) / 2.0), 0.0));
                }
            }
        }
        v
    }

    pub fn a_svg(&self) -> String {
        let (w, h) = (900.0f32, 640.0f32);
        let centro = Pos2::new(w / 2.0, h / 2.0 + 20.0);
        let s = 200.0;
        let (rx, ry, rz) = self.rangos();
        let norm = |v: f64, r: [f64; 2]| ((v - r[0]) / (r[1] - r[0]) * 2.0 - 1.0) as f32;
        let mut o = format!("<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{w}\" height=\"{h}\" font-family=\"Helvetica,Arial,sans-serif\"><rect width=\"100%\" height=\"100%\" fill=\"white\"/><text x=\"{}\" y=\"30\" text-anchor=\"middle\" font-size=\"18\" font-weight=\"bold\">{}</text>\n", w / 2.0, esc(&self.titulo));
        if self.linea {
            if let (Some(x), Some(y), Some(z)) = (self.x.first(), self.y.first(), self.z.first()) {
                let mut d = String::new();
                for i in 0..x.len().min(y.len()).min(z.len()) {
                    let pp = self.proyectar(centro, s, [norm(x[i], rx), norm(y[i], ry), norm(z[i], rz)]).0;
                    d += &format!("{}{:.1} {:.1} ", if i == 0 { "M" } else { "L" }, pp.x, pp.y);
                }
                o += &format!("<path d=\"{d}\" fill=\"none\" stroke=\"#c47f0a\" stroke-width=\"1.5\"/>\n");
            }
        } else {
            let mut caras = self.caras(rx, ry, rz);
            for c in caras.iter_mut() {
                c.2 = c.0.iter().map(|q| self.proyectar(centro, s, *q).1).sum::<f32>() / 4.0;
            }
            caras.sort_by(|a, b| a.2.partial_cmp(&b.2).unwrap_or(std::cmp::Ordering::Equal));
            for (q, col, _) in caras {
                let d: Vec<String> = q.iter().map(|v| { let pp = self.proyectar(centro, s, *v).0; format!("{:.1},{:.1}", pp.x, pp.y) }).collect();
                o += &format!("<polygon points=\"{}\" fill=\"#{:02x}{:02x}{:02x}\" stroke=\"#0004\" stroke-width=\"0.4\"/>\n", d.join(" "), col.r(), col.g(), col.b());
            }
        }
        o + "</svg>\n"
    }
}

impl Fig2D {
    /// Leyenda en línea, para una fila horizontal: muestra de color y nombre de cada serie; pulsar
    /// un nombre oculta o muestra la serie.
    pub fn leyenda_en_linea(&mut self, ui: &mut egui::Ui, maximo: usize) {
        let pal = tema::p();
        let mut conmutar = None;
        for (i, s) in self.series.iter().enumerate().filter(|(_, s)| !s.nombre.is_empty()).take(maximo) {
            let color = s.color.unwrap_or(pal.series[i % pal.series.len()]);
            let color = if s.visible { color } else { pal.linea_fuerte };
            let g = ui.painter().layout_no_wrap(s.nombre.clone(), FontId::proportional(12.0), if s.visible { pal.texto } else { pal.texto_3 });
            let (r, resp) = ui.allocate_exact_size(Vec2::new(14.0 + 6.0 + g.size().x, 18.0), Sense::click());
            let (a, b) = (Pos2::new(r.left(), r.center().y), Pos2::new(r.left() + 14.0, r.center().y));
            if s.tipo == TipoSerie::Discontinua {
                ui.painter().extend(Shape::dashed_line(&[a, b], Stroke::new(2.0_f32, color), 3.0, 2.0));
            } else {
                ui.painter().line_segment([a, b], Stroke::new(2.0_f32, color));
            }
            ui.painter().galley(Pos2::new(r.left() + 20.0, r.center().y - g.size().y / 2.0), g, pal.texto);
            if resp.on_hover_cursor(egui::CursorIcon::PointingHand).clicked() {
                conmutar = Some(i);
            }
        }
        if let Some(i) = conmutar {
            self.series[i].visible = !self.series[i].visible;
        }
    }
}

// ---------------------------------------------------------------- mapas de calor

/// Cómo se colorean las celdas de un mapa de calor.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum EstiloMapa {
    /// Una sola tinta (ámbar) cuya intensidad sigue el valor.
    Continuo,
    /// Matriz de confusión: diagonal en azul, resto en ámbar, con el valor escrito en cada celda.
    Confusion,
}

/// Rejilla de valores con etiquetas, dibujada como celdas coloreadas.
#[derive(Clone)]
pub struct MapaCalor {
    pub filas: Vec<String>,
    pub columnas: Vec<String>,
    pub titulo_filas: String,
    pub titulo_columnas: String,
    pub z: Vec<Vec<f64>>,
    pub estilo: EstiloMapa,
}

impl MapaCalor {
    /// Mínimo y máximo de los valores finitos.
    pub fn rango(&self) -> Option<(f64, f64)> {
        let v = self.z.iter().flatten().copied().filter(|x| x.is_finite());
        v.fold(None, |a, x| Some(a.map_or((x, x), |(lo, hi): (f64, f64)| (lo.min(x), hi.max(x)))))
    }

    /// Mapa continuo a partir de una malla 3D: las filas son los valores de `x` (arriba el mayor)
    /// y las columnas los de `y`. `None` si la malla no es rectangular.
    pub fn desde_malla(f: &Fig3D) -> Option<MapaCalor> {
        let ni = f.z.len();
        let nj = f.z.first()?.len();
        if ni == 0 || nj == 0 || f.z.iter().any(|r| r.len() != nj) {
            return None;
        }
        let x: Vec<f64> = (0..nj).map(|j| celda(&f.x, 0, j)).collect::<Option<_>>()?;
        let y: Vec<f64> = (0..ni).map(|i| celda(&f.y, i, 0)).collect::<Option<_>>()?;
        let z = (0..nj).rev().map(|j| (0..ni).map(|i| f.z[i][j]).collect()).collect();
        Some(MapaCalor {
            filas: x.iter().rev().map(|v| decimal(*v, 0)).collect(),
            columnas: y.iter().map(|v| decimal(*v, 0)).collect(),
            titulo_filas: f.xlabel.clone(),
            titulo_columnas: f.ylabel.clone(),
            z,
            estilo: EstiloMapa::Continuo,
        })
    }

    /// Dibuja el mapa en un rectángulo del ancho disponible y el alto indicado.
    pub fn mostrar(&self, ui: &mut egui::Ui, alto: f32) {
        let pal = tema::p();
        let nf = self.z.len();
        let nc = self.z.first().map_or(0, |f| f.len());
        let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), alto), Sense::hover());
        if nf == 0 || nc == 0 {
            return;
        }
        let p = ui.painter_at(rect);
        let conf = self.estilo == EstiloMapa::Confusion;
        let fuente_etq = if conf { FontId::proportional(13.0) } else { tema::fuente_mono(10.0) };
        let medir = |ui: &egui::Ui, t: &str| ui.fonts_mut(|f| f.layout_no_wrap(t.to_string(), fuente_etq.clone(), pal.texto).size().x);
        let ancho_etq = self.filas.iter().map(|t| medir(ui, t)).fold(0.0f32, f32::max) + 12.0;
        let arriba = if conf {
            26.0
        } else if self.titulo_filas.is_empty() {
            4.0
        } else {
            18.0
        };
        let abajo = if conf {
            0.0
        } else if self.titulo_columnas.is_empty() {
            18.0
        } else {
            34.0
        };
        let area = Rect::from_min_max(Pos2::new(rect.left() + ancho_etq, rect.top() + arriba), Pos2::new(rect.right(), rect.bottom() - abajo));
        if area.width() < 10.0 || area.height() < 10.0 {
            return;
        }
        let (w, h) = (area.width() / nc as f32, area.height() / nf as f32);
        let hueco = if w > 24.0 && h > 24.0 { 3.0 } else { 0.0 };
        let (lo, hi) = self.rango().unwrap_or((0.0, 1.0));
        let max_abs = self.z.iter().flatten().copied().filter(|x| x.is_finite()).fold(0.0f64, f64::max).max(f64::EPSILON);
        let con_numeros = conf;
        // Texto sobre las celdas de color pleno: blanco en claro, negro sobre las tintas claras del tema oscuro.
        let sobre = if tema::modo() == tema::Modo::Oscuro { Color32::BLACK } else { Color32::WHITE };
        let fuente_num = if conf { tema::fuente_mono(22.0) } else { tema::fuente_mono(11.0) };
        for (i, fila) in self.z.iter().enumerate() {
            for (j, &v) in fila.iter().enumerate() {
                let r = Rect::from_min_size(Pos2::new(area.left() + j as f32 * w, area.top() + i as f32 * h), Vec2::new(w, h)).shrink(hueco / 2.0);
                let (color, texto) = if conf {
                    let t = (v / max_abs).clamp(0.0, 1.0) as f32;
                    if i == j {
                        (pal.series[1], sobre)
                    } else {
                        (pal.series[0].gamma_multiply(0.15 + 0.85 * t), if t > 0.6 { sobre } else { pal.texto })
                    }
                } else {
                    let t = if hi > lo { ((v - lo) / (hi - lo)).clamp(0.0, 1.0) as f32 } else { 1.0 };
                    (pal.series[0].gamma_multiply(0.15 + 0.85 * t), if t > 0.6 { sobre } else { pal.texto })
                };
                p.rect_filled(r, 0.0, color);
                if con_numeros && w > 28.0 && h > 16.0 {
                    p.text(r.center(), Align2::CENTER_CENTER, if conf { miles(v) } else { numero(v) }, fuente_num.clone(), texto);
                }
            }
        }
        // Las etiquetas que no caben juntas se omiten a saltos regulares
        let paso_f = ((14.0 / h).ceil() as usize).max(1);
        let paso_c = (((self.columnas.iter().map(|t| medir(ui, t)).fold(0.0f32, f32::max) + 8.0) / w).ceil() as usize).max(1);
        for (i, t) in self.filas.iter().enumerate().filter(|(i, _)| i % paso_f == 0) {
            p.text(Pos2::new(area.left() - 6.0, area.top() + (i as f32 + 0.5) * h), Align2::RIGHT_CENTER, t, fuente_etq.clone(), pal.texto_3);
        }
        for (j, t) in self.columnas.iter().enumerate().filter(|(j, _)| j % paso_c == 0) {
            let x = area.left() + (j as f32 + 0.5) * w;
            if conf {
                p.text(Pos2::new(x, rect.top() + 12.0), Align2::CENTER_CENTER, t, fuente_etq.clone(), pal.texto_2);
            } else {
                p.text(Pos2::new(x, area.bottom() + 4.0), Align2::CENTER_TOP, t, fuente_etq.clone(), pal.texto_3);
            }
        }
        if !conf {
            if !self.titulo_filas.is_empty() {
                p.text(Pos2::new(rect.left(), rect.top()), Align2::LEFT_TOP, &self.titulo_filas, tema::fuente_mono(10.0), pal.texto_3);
            }
            if !self.titulo_columnas.is_empty() {
                p.text(Pos2::new(area.center().x, rect.bottom() - 2.0), Align2::CENTER_BOTTOM, &self.titulo_columnas, tema::fuente_mono(10.0), pal.texto_3);
            }
        }
        if let Some(pp) = resp.hover_pos().filter(|pp| area.contains(*pp)) {
            let j = (((pp.x - area.left()) / w) as usize).min(nc - 1);
            let i = (((pp.y - area.top()) / h) as usize).min(nf - 1);
            let (f, c) = (self.filas.get(i).map_or("", |t| t.as_str()), self.columnas.get(j).map_or("", |t| t.as_str()));
            resp.on_hover_text(format!("{f} · {c}: {}", numero(self.z[i][j])));
        }
    }
}

impl Rejilla {
    /// Dibuja cada ejes en su celda. No devuelve acciones: la exportación afecta a la figura completa.
    pub fn mostrar(&mut self, ui: &mut egui::Ui, alto: f32) {
        let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width().max(100.0), alto), Sense::hover());
        let (ancho_celda, alto_celda) = (rect.width() / self.columnas as f32, rect.height() / self.filas as f32);
        for (k, e) in self.ejes.iter_mut().enumerate() {
            let celda = Rect::from_min_size(
                Pos2::new(rect.left() + e.columna as f32 * ancho_celda, rect.top() + e.fila as f32 * alto_celda),
                Vec2::new(e.ancho as f32 * ancho_celda, e.alto as f32 * alto_celda),
            )
            .shrink(4.0);
            let mut hijo = ui.new_child(egui::UiBuilder::new().max_rect(celda).id_salt(("ejes", k)));
            let titulo = e.figura.titulo().to_string();
            let mut alto_ejes = celda.height();
            if !titulo.is_empty() {
                hijo.label(egui::RichText::new(&titulo).size(12.0).family(tema::semi()).color(tema::p().texto));
                alto_ejes -= 20.0;
            }
            match &mut e.figura {
                Figura::D2(g) => {
                    g.mostrar_con(&mut hijo, alto_ejes.max(40.0), false, true);
                }
                Figura::D3(g) => {
                    g.mostrar(&mut hijo, (alto_ejes - 28.0).max(40.0));
                }
                Figura::Rejilla(_) => {}
            }
        }
    }

    /// SVG con cada ejes escalado para caber en su celda de 480 x 320 puntos.
    pub fn a_svg(&self) -> String {
        let (celda_w, celda_h) = (480.0_f32, 320.0_f32);
        let mut s = format!(
            "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{}\" height=\"{}\"><rect width=\"100%\" height=\"100%\" fill=\"white\"/>\n",
            self.columnas as f32 * celda_w,
            self.filas as f32 * celda_h
        );
        for e in &self.ejes {
            let (w, h) = match e.figura {
                Figura::D3(_) => (900.0_f32, 640.0_f32),
                _ => (960.0, 560.0),
            };
            let (cw, ch) = (e.ancho as f32 * celda_w, e.alto as f32 * celda_h);
            let escala = (cw / w).min(ch / h);
            s += &format!("<g transform=\"translate({} {}) scale({escala})\">{}</g>\n", e.columna as f32 * celda_w, e.fila as f32 * celda_h, e.figura.a_svg());
        }
        s + "</svg>\n"
    }
}

/// Muestra una figura de cualquier clase.
pub fn mostrar(ui: &mut egui::Ui, f: &mut Figura, id: egui::Id, alto: f32) -> Option<Accion> {
    match f {
        Figura::D2(g) => g.mostrar(ui, id, alto),
        Figura::D3(g) => g.mostrar(ui, alto),
        Figura::Rejilla(g) => {
            g.mostrar(ui, alto);
            None
        }
    }
}

/// Gestiona la exportación que pide una gráfica: elige archivo y escribe el SVG, o pide la captura.
pub fn exportar(ctx: &egui::Context, accion: Accion, fig: &Figura, cola_png: &mut Option<(Rect, std::path::PathBuf)>) {
    let nombre = if fig.titulo().is_empty() { "grafica" } else { fig.titulo() };
    let limpio: String = nombre.chars().map(|c| if c.is_alphanumeric() { c } else { '_' }).collect();
    match accion {
        Accion::Svg => {
            if let Some(r) = rfd::FileDialog::new().add_filter("SVG", &["svg"]).set_file_name(format!("{limpio}.svg")).save_file() {
                let _ = std::fs::write(r, fig.a_svg());
            }
        }
        Accion::Csv => {
            if let Figura::D2(g) = fig {
                if let Some(r) = rfd::FileDialog::new().add_filter("CSV", &["csv"]).set_file_name(format!("{limpio}.csv")).save_file() {
                    let _ = crate::app::escribir_atomico(&r, g.a_csv().as_bytes());
                }
            }
        }
        Accion::Png(rect) => {
            if let Some(r) = rfd::FileDialog::new().add_filter("PNG", &["png"]).set_file_name(format!("{limpio}.png")).save_file() {
                *cola_png = Some((rect, r));
                ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot(egui::UserData::new("figura".to_string())));
            }
        }
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;

    fn serie(nombre: &str, x: &[f64], y: &[f64]) -> Serie {
        Serie { x: x.to_vec(), y: y.to_vec(), nombre: nombre.into(), ..Serie::default() }
    }

    fn figura(series: Vec<Serie>) -> Fig2D {
        Fig2D { xlabel: "Tiempo [s]".into(), series, ..Fig2D::default() }
    }

    #[test]
    fn el_boton_ampliar_abre_la_grafica_en_una_ventana_y_esc_la_cierra() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        crate::iconos::registrar(&ctx);
        let mut f = figura(vec![serie("P", &[0.0, 1.0], &[0.0, 1.0])]);
        let mut cuadro = |tiempo: f64, eventos: Vec<egui::Event>| {
            let _ = ctx.run(egui::RawInput { events: eventos, time: Some(tiempo), screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), ..Default::default() }, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    f.mostrar_con(ui, 300.0, false, false);
                });
            });
            ctx.memory(|m| m.top_modal_layer()).is_some()
        };
        assert!(!cuadro(0.0, vec![]));
        // El botón está en la esquina superior derecha de la zona de trazado
        let boton = Pos2::new(ctx.content_rect().right() - 8.0 - 15.0, 8.0 + 15.0);
        let pulsar = |pressed| egui::Event::PointerButton { pos: boton, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE };
        cuadro(0.1, vec![egui::Event::PointerMoved(boton)]);
        cuadro(0.2, vec![pulsar(true)]);
        cuadro(0.3, vec![pulsar(false)]);
        assert!(cuadro(0.4, vec![]), "la ventana ampliada no se abrió");
        let esc = egui::Event::Key { key: egui::Key::Escape, physical_key: None, pressed: true, repeat: false, modifiers: egui::Modifiers::NONE };
        cuadro(0.5, vec![esc]);
        assert!(!cuadro(0.6, vec![]), "Esc no cerró la ventana ampliada");
    }

    #[test]
    fn el_csv_comparte_columna_x_cuando_todas_las_series_la_comparten() {
        let f = figura(vec![serie("P", &[0.0, 0.5], &[1.0, 2.0]), serie("Q \"reactiva\"", &[0.0, 0.5], &[3.0, 4.0])]);
        assert_eq!(f.a_csv(), "\"Tiempo [s]\",\"P\",\"Q \"\"reactiva\"\"\"
0,1,3
0.5,2,4
");
    }

    #[test]
    fn el_csv_pasa_a_formato_largo_si_las_x_difieren() {
        let f = figura(vec![serie("a", &[0.0], &[1.0]), serie("", &[1.0], &[2.0])]);
        assert_eq!(f.a_csv(), "\"serie\",\"x\",\"y\"
\"a\",0,1
\"serie 2\",1,2
");
    }

    fn superficie(x: Vec<Vec<f64>>, y: Vec<Vec<f64>>, z: Vec<Vec<f64>>) -> Fig3D {
        Fig3D { titulo: String::new(), xlabel: String::new(), ylabel: String::new(), zlabel: String::new(), linea: false, x, y, z, az: 0.0, el: 0.0, escala: 1.0, id: None }
    }

    #[test]
    fn una_superficie_con_x_o_y_de_otra_forma_no_indexa_fuera_de_rango() {
        let z = vec![vec![0.0, 1.0, 2.0], vec![1.0, 2.0, 3.0], vec![2.0, 3.0, 4.0]];
        let coherente = superficie(z.clone(), z.clone(), z.clone());
        let (rx, ry, rz) = coherente.rangos();
        assert_eq!(coherente.caras(rx, ry, rz).len(), 4);
        let corta = superficie(vec![vec![0.0, 1.0]], vec![vec![0.0, 1.0]], z.clone());
        let (rx, ry, rz) = corta.rangos();
        assert!(corta.caras(rx, ry, rz).is_empty());
        let vacia = superficie(vec![], vec![], z);
        let (rx, ry, rz) = vacia.rangos();
        assert!(vacia.caras(rx, ry, rz).is_empty());
    }

    #[test]
    fn el_mapa_de_una_malla_pone_las_x_en_filas_con_la_mayor_arriba() {
        let malla = Fig3D {
            titulo: String::new(),
            xlabel: "G".into(),
            ylabel: "T".into(),
            zlabel: "P [W]".into(),
            linea: false,
            x: vec![vec![100.0, 200.0, 300.0], vec![100.0, 200.0, 300.0]],
            y: vec![vec![0.0, 0.0, 0.0], vec![50.0, 50.0, 50.0]],
            z: vec![vec![1.0, 2.0, 3.0], vec![4.0, 5.0, 6.0]],
            az: 0.0,
            el: 0.0,
            escala: 1.0,
            id: None,
        };
        let m = MapaCalor::desde_malla(&malla).unwrap();
        assert_eq!(m.filas, ["300", "200", "100"]);
        assert_eq!(m.columnas, ["0", "50"]);
        assert_eq!(m.z, vec![vec![3.0, 6.0], vec![2.0, 5.0], vec![1.0, 4.0]]);
        assert_eq!(m.rango(), Some((1.0, 6.0)));
        let irregular = Fig3D { z: vec![vec![1.0, 2.0, 3.0], vec![4.0]], ..malla };
        assert!(MapaCalor::desde_malla(&irregular).is_none());
    }

    #[test]
    fn un_eje_logaritmico_marca_decadas_enteras() {
        assert_eq!(ticks_log(1.0, 5.0), vec![1.0, 2.0, 3.0, 4.0, 5.0]);
        assert_eq!(etiqueta_log(100.0), "100");
        assert_eq!(etiqueta_log(10_000.0), "10k");
        assert_eq!(etiqueta_log(2_000_000.0), "2M");
    }

    #[test]
    fn la_nota_viaja_con_el_svg_exportado() {
        let mut f = figura(vec![]);
        f.nota = "Sin días válidos para INV-1: cada día necesita al menos 4 lecturas con irradiancia mayor de 300 W/m² y el inversor en servicio.".into();
        let svg = f.a_svg();
        assert!(svg.contains("Sin días válidos para INV-1"));
        assert!(svg.contains("en servicio."));
        let lineas = partir_texto(&f.nota, 80);
        assert!(lineas.len() > 1 && lineas.iter().all(|l| l.chars().count() <= 80));
        assert_eq!(lineas.join(" "), f.nota);
    }

    fn d2(v: Value) -> Fig2D {
        match Figura::desde_json(&v) {
            Figura::D2(f) => f,
            _ => panic!("se esperaba una figura 2D"),
        }
    }

    #[test]
    fn un_json_2d_sin_campos_nuevos_conserva_los_valores_de_siempre() {
        let f = d2(serde_json::json!({"titulo": "T", "series": [{"x": [0, 1], "y": [2, 3], "nombre": "a", "tipo": "barras", "color": "#ff0000"}], "log_x": true}));
        assert_eq!((f.id, f.limites, f.rejilla, f.leyenda), (None, [None; 4], true, None));
        assert!(f.log_x && !f.log_y);
        let s = &f.series[0];
        assert_eq!((s.tipo.clone(), s.trazo, s.marcador, s.ancho), (TipoSerie::Barras, Trazo::Continuo, None, 2.0));
        assert_eq!(s.color, Some(Color32::from_rgb(255, 0, 0)));
    }

    #[test]
    fn estilo_marcador_ancho_limites_rejilla_y_leyenda_se_leen() {
        let f = d2(serde_json::json!({
            "id": 3, "limites": [0, null, -1.5, 2], "rejilla": false, "leyenda": true,
            "series": [
                {"x": [0], "y": [0], "tipo": "puntos", "estilo": "--", "marcador": "o", "ancho": 3.5},
                {"x": [0], "y": [0], "estilo": ""},
                {"x": [0], "y": [0], "estilo": "-.", "marcador": "z"},
                {"x": [0], "y": [0], "estilo": ":"}
            ]
        }));
        assert_eq!(f.id, Some(3));
        assert_eq!(f.limites, [Some(0.0), None, Some(-1.5), Some(2.0)]);
        assert!(!f.rejilla);
        assert_eq!(f.leyenda, Some(true));
        let s = &f.series;
        assert_eq!((s[0].trazo, s[0].marcador, s[0].ancho, s[0].tipo.clone()), (Trazo::Guiones, Some('o'), 14.0, TipoSerie::Linea));
        assert_eq!(s[1].trazo, Trazo::Ninguno);
        assert_eq!((s[2].trazo, s[2].marcador), (Trazo::GuionPunto, None));
        assert_eq!(s[3].trazo, Trazo::Punteado);
    }

    #[test]
    fn los_limites_fijos_sustituyen_al_encuadre_automatico() {
        let mut f = d2(serde_json::json!({"series": [{"x": [0, 10], "y": [0, 10]}], "limites": [-1, null, null, 20]}));
        let [x0, x1, y0, y1] = f.encuadre();
        assert_eq!((x0, x1, y1), (-1.0, 10.0, 20.0));
        assert!(y0 < 0.0);
        f.limites = [Some(5.0), Some(1.0), None, None];
        assert_eq!(f.encuadre()[..2], [0.0, 10.0]);
    }

    #[test]
    fn las_series_sin_nombre_de_una_figura_matlab_no_entran_en_la_leyenda() {
        let v = serde_json::json!({"clase": "rejilla", "id": 1, "filas": 1, "columnas": 1, "ejes": [
            {"fila": 0, "columna": 0, "alto": 1, "ancho": 1, "figura": {"clase": "2d", "series": [
                {"x": [1], "y": [1], "nombre": "a"}, {"x": [1], "y": [1], "nombre": ""}]}}]});
        let Figura::Rejilla(r) = Figura::desde_json(&v) else { panic!("se esperaba una rejilla") };
        let Figura::D2(g) = &r.ejes[0].figura else { panic!("se esperaban ejes 2D") };
        assert_eq!(g.series.iter().filter(|s| en_leyenda(g.id, s)).count(), 1);
        let suelta = Serie { nombre: String::new(), ..Serie::default() };
        assert!(en_leyenda(None, &suelta));
    }

    #[test]
    fn una_rejilla_se_lee_con_sus_ejes() {
        let v = serde_json::json!({"clase": "rejilla", "id": 2, "filas": 2, "columnas": 3, "ejes": [
            {"fila": 0, "columna": 1, "alto": 1, "ancho": 2, "figura": {"clase": "2d", "titulo": "A", "series": []}},
            {"fila": 1, "columna": 0, "alto": 1, "ancho": 1, "figura": {"clase": "3d", "tipo": "linea3d", "x": [0], "y": [0], "z": [0]}}
        ]});
        let Figura::Rejilla(r) = Figura::desde_json(&v) else { panic!("se esperaba una rejilla") };
        assert_eq!((r.id, r.filas, r.columnas, r.ejes.len()), (Some(2), 2, 3, 2));
        assert_eq!((r.ejes[0].fila, r.ejes[0].columna, r.ejes[0].alto, r.ejes[0].ancho), (0, 1, 1, 2));
        assert!(matches!(&r.ejes[0].figura, Figura::D2(f) if f.titulo == "A"));
        assert!(matches!(r.ejes[1].figura, Figura::D3(_)));
        assert!(Figura::Rejilla(r).a_svg().matches("<svg").count() >= 3);
    }

    #[test]
    fn la_rejilla_se_dibuja_sin_errores() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        crate::iconos::registrar(&ctx);
        let mut f = Figura::desde_json(&serde_json::json!({"clase": "rejilla", "filas": 1, "columnas": 2, "ejes": [
            {"fila": 0, "columna": 0, "alto": 1, "ancho": 1, "figura": {"titulo": "A", "series": [{"x": [0, 1, 2], "y": [0, 1, 0], "estilo": "-.", "marcador": "p"}]}},
            {"fila": 0, "columna": 1, "alto": 1, "ancho": 1, "figura": {"series": [{"x": [0, 1], "y": [1, 0], "marcador": "h", "estilo": ""}]}}
        ]}));
        let _ = ctx.run(egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), ..Default::default() }, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                mostrar(ui, &mut f, egui::Id::new("r"), 400.0);
            });
        });
    }
}
