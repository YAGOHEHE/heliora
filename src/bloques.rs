//! Módulo 2: editor de simulación por bloques. Lienzo, paleta, parámetros, solver y osciloscopios.
use crate::app::Compartido;
use crate::grafica::{self, Fig2D, Figura, Serie, TipoSerie};
use crate::herramientas;
use crate::iconos::Icono;
use crate::motor::Motor;
use crate::tema;
use crate::ui as interfaz;
use egui::{Align2, Color32, FontId, Pos2, Rect, Sense, Shape, Stroke, Vec2};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::PathBuf;

// ================================================================= Modelo del diagrama

#[derive(Clone, Serialize, Deserialize, Default)]
pub struct Sistema {
    #[serde(default)]
    pub bloques: Vec<BloqueD>,
    #[serde(default)]
    pub conexiones: Vec<Conexion>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct BloqueD {
    pub id: String,
    pub tipo: String,
    #[serde(default)]
    pub x: f32,
    #[serde(default)]
    pub y: f32,
    #[serde(default)]
    pub nombre: String,
    #[serde(default)]
    pub params: Map<String, Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sistema: Option<Sistema>,
}

#[derive(Clone, Serialize, Deserialize, PartialEq)]
pub struct Conexion {
    pub de: (String, String),
    pub a: (String, String),
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Diagrama {
    #[serde(default = "formato_defecto")]
    pub formato: String,
    #[serde(default)]
    pub nombre: String,
    #[serde(default)]
    pub solver: Map<String, Value>,
    #[serde(default)]
    pub sistema: Sistema,
}

fn formato_defecto() -> String {
    "heliora-diagrama/1".into()
}

pub fn diagrama_vacio() -> Diagrama {
    let mut solver = Map::new();
    solver.insert("metodo".into(), json!("dopri"));
    solver.insert("t_fin".into(), json!(10.0));
    solver.insert("rtol".into(), json!(1e-3));
    solver.insert("atol".into(), json!(1e-6));
    solver.insert("paso".into(), json!(1e-3));
    Diagrama { formato: formato_defecto(), nombre: "Diagrama sin título".into(), solver, sistema: Sistema::default() }
}

fn nivel<'a>(raiz: &'a mut Sistema, ruta: &[String]) -> &'a mut Sistema {
    let mut s = raiz;
    for r in ruta {
        let i = s.bloques.iter().position(|b| &b.id == r);
        match i {
            Some(i) if s.bloques[i].sistema.is_some() => s = s.bloques[i].sistema.as_mut().unwrap(),
            _ => break,
        }
    }
    s
}

// ================================================================= Catálogo

#[derive(Clone, Default)]
pub struct ParamDef {
    pub nombre: String,
    pub etiqueta: String,
    pub defecto: Value,
    pub unidad: String,
    pub tipo: String,
    pub opciones: Vec<String>,
    pub ayuda: String,
}

#[derive(Clone, Default)]
pub struct Ficha {
    pub tipo: String,
    pub nombre: String,
    pub categoria: String,
    pub doc: String,
    pub params: Vec<ParamDef>,
    pub entradas: Vec<String>,
    pub salidas: Vec<String>,
    pub e: Vec<String>,
    pub e3: Vec<String>,
    pub dinamico: Option<(String, String, String)>,
    pub archivo: String,
    pub linea: usize,
}

fn lista_txt(v: &Value) -> Vec<String> {
    v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
}

pub fn fichas_desde(v: &Value) -> Vec<Ficha> {
    v.as_array()
        .map(|a| {
            a.iter()
                .map(|f| Ficha {
                    tipo: f["tipo"].as_str().unwrap_or("").into(),
                    nombre: f["nombre"].as_str().unwrap_or("").into(),
                    categoria: f["categoria"].as_str().unwrap_or("").into(),
                    doc: f["doc"].as_str().unwrap_or("").into(),
                    params: f["params"]
                        .as_array()
                        .map(|p| {
                            p.iter()
                                .map(|d| ParamDef {
                                    nombre: d["nombre"].as_str().unwrap_or("").into(),
                                    etiqueta: d["etiqueta"].as_str().unwrap_or("").into(),
                                    defecto: d["defecto"].clone(),
                                    unidad: d["unidad"].as_str().unwrap_or("").into(),
                                    tipo: d["tipo"].as_str().unwrap_or("num").into(),
                                    opciones: lista_txt(&d["opciones"]),
                                    ayuda: d["ayuda"].as_str().unwrap_or("").into(),
                                })
                                .collect()
                        })
                        .unwrap_or_default(),
                    entradas: lista_txt(&f["puertos"]["entradas"]),
                    salidas: lista_txt(&f["puertos"]["salidas"]),
                    e: lista_txt(&f["puertos"]["e"]),
                    e3: lista_txt(&f["puertos"]["e3"]),
                    dinamico: f.get("puertos_dinamicos").and_then(|d| {
                        Some((d.get("param")?.as_str()?.to_string(), d.get("modo")?.as_str()?.to_string(), d.get("prefijo")?.as_str()?.to_string()))
                    }),
                    archivo: f["archivo"].as_str().unwrap_or("").into(),
                    linea: f["linea"].as_u64().unwrap_or(1) as usize,
                })
                .collect()
        })
        .unwrap_or_default()
}

// ================================================================= Puertos

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Clase {
    Entrada,
    Salida,
    E,
    E3,
}

#[derive(Clone)]
pub struct PuertoD {
    pub nombre: String,
    pub clase: Clase,
    pub izq: bool,
    pub rel: Vec2,
}

pub const ANCHO: f32 = 148.0;

/// Texto del hover de un parámetro: su etiqueta y, si el bloque la da, su ayuda.
fn texto_ayuda(p: &ParamDef) -> String {
    if p.ayuda.is_empty() {
        p.etiqueta.clone()
    } else {
        format!("{}\n{}", p.etiqueta, p.ayuda)
    }
}

/// Número de bloques «Función Python» y «Función MATLAB» del sistema y de sus subsistemas: ejecutan código al simular.
pub fn bloques_con_codigo(s: &Sistema) -> usize {
    s.bloques.iter().map(|b| usize::from(matches!(b.tipo.as_str(), "funcion_python" | "funcion_matlab")) + b.sistema.as_ref().map_or(0, bloques_con_codigo)).sum()
}

/// Aviso de que `origen` trae `n` bloques con código.
fn aviso_codigo(origen: &str, n: usize) -> Option<String> {
    (n > 0).then(|| format!("{origen} contiene {n} bloque(s) «Función Python» o «Función MATLAB»: ejecutan código al simular. Simula solo si confías en su origen."))
}

/// Posición ajustada a la rejilla de 4 px.
fn a_rejilla(q: Vec2) -> Vec2 {
    (q / 4.0).round() * 4.0
}

fn valor_txt(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Null) | None => String::new(),
        Some(Value::Number(n)) => {
            // Los valores muy pequeños o grandes se leen mejor en notación científica
            let x = n.as_f64().unwrap_or(0.0);
            if x != 0.0 && (x.abs() < 1e-3 || x.abs() >= 1e7) {
                format!("{x:e}")
            } else {
                n.to_string()
            }
        }
        Some(o) => o.to_string(),
    }
}

/// Número de un bloque Entrada, Salida o Puerto dentro de su subsistema.
fn numero_puerto(b: &BloqueD) -> i64 {
    valor_txt(b.params.get("numero")).parse::<f64>().map(|x| x as i64).unwrap_or(1)
}

/// Nombres de los puertos de un bloque, según su tipo y parámetros.
fn nombres_puertos(b: &BloqueD, cat: &HashMap<String, Ficha>) -> (Vec<String>, Vec<String>, Vec<String>, Vec<String>) {
    if b.tipo == "subsistema" {
        let mut ent = vec![];
        let mut sal = vec![];
        let mut e = vec![];
        let mut e3 = vec![];
        if let Some(s) = &b.sistema {
            for i in &s.bloques {
                let n = numero_puerto(i);
                match i.tipo.as_str() {
                    "entrada" => ent.push((n, format!("in{n}"))),
                    "salida" => sal.push((n, format!("out{n}"))),
                    "puerto_e" => e.push((n, format!("e{n}"))),
                    "puerto_e3" => e3.push((n, format!("e{n}"))),
                    _ => {}
                }
            }
        }
        let f = |mut v: Vec<(i64, String)>| {
            v.sort();
            v.into_iter().map(|a| a.1).collect::<Vec<_>>()
        };
        return (f(ent), f(sal), f(e), f(e3));
    }
    let Some(fi) = cat.get(&b.tipo) else {
        return (vec![], vec![], vec![], vec![]);
    };
    let (mut ent, mut sal) = (fi.entradas.clone(), fi.salidas.clone());
    if let Some((param, modo, prefijo)) = &fi.dinamico {
        let defecto = fi.params.iter().find(|p| &p.nombre == param).map(|p| p.defecto.clone()).unwrap_or(Value::Null);
        let val = b.params.get(param).unwrap_or(&defecto);
        let txt = valor_txt(Some(val));
        let n = match modo.as_str() {
            "largo" => txt.chars().count(),
            // Un número desorbitado en un archivo o en lo pegado agotaría la memoria
            _ => txt.parse::<f64>().unwrap_or(1.0).clamp(0.0, 1000.0) as usize,
        };
        let nombres: Vec<String> = (1..=n).map(|i| format!("{prefijo}{i}")).collect();
        if modo == "valor_salidas" {
            sal = nombres;
        } else {
            ent = nombres;
        }
    }
    (ent, sal, fi.e.clone(), fi.e3.clone())
}

/// Coloca los puertos: entradas a la izquierda, salidas a la derecha.
pub fn puertos_de(b: &BloqueD, cat: &HashMap<String, Ficha>) -> (Vec<PuertoD>, f32) {
    let (ent, sal, e, e3) = nombres_puertos(b, cat);
    let mut izq: Vec<(String, Clase)> = ent.into_iter().map(|n| (n, Clase::Entrada)).collect();
    let mut der: Vec<(String, Clase)> = sal.into_iter().map(|n| (n, Clase::Salida)).collect();
    let fuente = b.tipo.starts_with("fuente_") || b.tipo.starts_with("arreglo_fv");
    if !e3.is_empty() {
        for n in &e {
            izq.push((n.clone(), Clase::E));
        }
        for n in &e3 {
            let a_izq = n == "a" || n == "p" || (b.tipo == "subsistema" && n == "e1");
            if a_izq && !fuente {
                izq.push((n.clone(), Clase::E3));
            } else {
                der.push((n.clone(), Clase::E3));
            }
        }
    } else if fuente {
        for n in &e {
            der.push((n.clone(), Clase::E));
        }
    } else {
        let mitad = if e.len() == 3 { 1 } else { e.len().div_ceil(2) };
        for (i, n) in e.iter().enumerate() {
            if i < mitad {
                izq.push((n.clone(), Clase::E));
            } else {
                der.push((n.clone(), Clase::E));
            }
        }
    }
    let filas = izq.len().max(der.len()).max(1) as f32;
    // Cabecera de 18 px, filas de puertos y una línea final con el parámetro principal
    let alto = (26.0 + filas * 19.0 + 14.0).max(64.0);
    let mut v = vec![];
    let coloca = |lista: &Vec<(String, Clase)>, es_izq: bool, v: &mut Vec<PuertoD>| {
        let n = lista.len() as f32;
        for (i, (nom, c)) in lista.iter().enumerate() {
            let y = 24.0 + (alto - 44.0) * (i as f32 + 0.5) / n;
            v.push(PuertoD { nombre: nom.clone(), clase: *c, izq: es_izq, rel: Vec2::new(if es_izq { 0.0 } else { ANCHO }, y) });
        }
    };
    coloca(&izq, true, &mut v);
    coloca(&der, false, &mut v);
    (v, alto)
}

/// Franja del nodo y marca de la librería: eléctrica si el bloque tiene puertos eléctricos,
/// señal si procesa señales; ninguna para fuentes y sumideros de señal.
fn color_ficha(f: &Ficha) -> Option<Color32> {
    if !f.e.is_empty() || !f.e3.is_empty() {
        Some(tema::p().electrica)
    } else if matches!(f.categoria.as_str(), "Fuentes" | "Sumideros") {
        None
    } else {
        Some(tema::p().senal)
    }
}

/// Grupo de la librería al que pertenece una categoría del catálogo.
fn grupo_de(cat: &str) -> String {
    match cat {
        "Matemática" | "Señales" => "Matemática y señales".into(),
        "Continuo" | "Discontinuidades" => "Continuo y discontinuidades".into(),
        c => c.split(" · ").next().unwrap_or(c).to_string(),
    }
}

fn etiqueta_metodo(m: &str) -> &'static str {
    match m {
        "euler" => "Euler (fijo)",
        "rk4" => "RK4 (fijo)",
        "bdf" => "BDF (rígido)",
        "dae" => "DAE (BDF implícito)",
        _ => "Dormand-Prince",
    }
}

/// Cable en ángulo recto: sale y entra en horizontal con un tramo vertical intermedio; si el
/// destino queda detrás del origen, rodea por la altura media.
fn ortogonal(a: Pos2, a_izq: bool, b: Pos2, b_izq: bool, z: f32) -> Vec<Pos2> {
    let tramo = 14.0 * z;
    let sa = if a_izq { -1.0 } else { 1.0 };
    let sb = if b_izq { -1.0 } else { 1.0 };
    let ax = a.x + sa * tramo;
    let bx = b.x + sb * tramo;
    if sa != sb && (bx - ax) * sa >= 0.0 {
        let mx = (ax + bx) / 2.0;
        vec![a, Pos2::new(mx, a.y), Pos2::new(mx, b.y), b]
    } else if sa == sb {
        let x = if sa > 0.0 { ax.max(bx) } else { ax.min(bx) };
        vec![a, Pos2::new(x, a.y), Pos2::new(x, b.y), b]
    } else {
        let my = a.y.max(b.y) + 40.0 * z;
        vec![a, Pos2::new(ax, a.y), Pos2::new(ax, my), Pos2::new(bx, my), Pos2::new(bx, b.y), b]
    }
}

/// Bloques del nivel indicado por la ruta, sin pedir acceso mutable.
fn nivel_ref<'a>(raiz: &'a Sistema, ruta: &[String]) -> &'a Sistema {
    let mut s = raiz;
    for r in ruta {
        match s.bloques.iter().find(|b| &b.id == r).and_then(|b| b.sistema.as_ref()) {
            Some(x) => s = x,
            None => break,
        }
    }
    s
}

fn color_cable(c: Clase) -> Color32 {
    match c {
        Clase::E | Clase::E3 => tema::p().electrica,
        _ => tema::p().senal,
    }
}

/// Texto del parámetro principal de un bloque, para la línea inferior del nodo.
fn parametro_principal(b: &BloqueD, f: Option<&Ficha>) -> String {
    let Some(f) = f else { return String::new() };
    let Some(p) = f.params.iter().find(|p| p.tipo == "num" || p.tipo == "opcion") else { return String::new() };
    let v = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
    let mut t = format!("{} = {}", p.nombre, v);
    if !p.unidad.is_empty() {
        t.push(' ');
        t.push_str(&p.unidad);
    }
    t
}

/// Versiones de Python y de las librerías principales a partir de un bloque `procedencia` del motor.
pub fn versiones_de(p: &Value) -> String {
    let v = |k: &str| p["librerias"][k].as_str().map(|x| format!(" {x}")).unwrap_or_default();
    let py = p["python"].as_str().map(|x| format!(" {x}")).unwrap_or_default();
    format!("Python{py} · NumPy{} · SciPy{} · pvlib{}", v("numpy"), v("scipy"), v("pvlib"))
}

// ================================================================= Estado del editor

/// Resumen de la última simulación para el inspector.
pub struct Ultima {
    pub solver: String,
    pub paso: String,
    pub huella: String,
    /// Pasos aceptados y rechazados, p. ej. «20 000 / 0»
    pub pasos: String,
    pub evaluaciones: String,
    /// Número de estados y de bloques, p. ej. «14 · 21»
    pub tamano: String,
}

/// Acción pedida desde la cinta que solo puede atender `ui`, que dispone del estado compartido.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Pedido {
    Codigo,
    Csv,
    Png,
    Simular,
}

enum Arrastre {
    Nada,
    Mover(Vec<(String, Vec2)>),
    Hilo { bloque: String, puerto: String, clase: Clase, inicio: Pos2 },
    Seleccion(Pos2),
    Lienzo,
}

pub struct Editor {
    pub diagrama: Diagrama,
    pub fichas: HashMap<String, Ficha>,
    orden_cat: Vec<String>,
    pub ejemplos: Vec<(String, String)>,
    ruta: Vec<String>,
    pan: Vec2,
    zoom: f32,
    sel: HashSet<String>,
    sel_hilo: Option<usize>,
    arrastre: Arrastre,
    nuevo: Option<String>,
    buscar: String,
    cat_abiertas: HashSet<String>,
    deshacer: Vec<String>,
    rehacer: Vec<String>,
    contador: u32,
    pub archivo: Option<PathBuf>,
    pub id_sim: Option<u64>,
    id_ejemplo: Option<u64>,
    pub avance: f32,
    pub resultado: Vec<(String, Figura)>,
    pestana_diag: usize,
    ver_solver: bool,
    pub stats: String,
    pub avisos: Vec<String>,
    pub error: Option<String>,
    centrar: bool,
    /// Bloques (identificadores completos) de cada lazo algebraico de la última simulación
    pub lazos: Vec<Vec<String>>,
    /// Petición de linealización en curso y su informe (Bode, escalón, polos)
    pub id_lin: Option<u64>,
    lineal: Option<herramientas::Informe>,
    ver_lineal: bool,
    /// Tipos de bloque añadidos hace poco, el más reciente primero (como mucho 3)
    pub recientes: Vec<String>,
    /// Cables en ángulo recto en lugar de curvas
    pub ordenar_cables: bool,
    /// JSON canónico del diagrama tal como se guardó o abrió; vacío si no se ha guardado
    guardado_json: String,
    /// Solver con el que se lanzó la simulación en curso
    solver_enviado: Map<String, Value>,
    pub ultima: Option<Ultima>,
    /// Procedencia de la última simulación (huellas y versiones del motor)
    procedencia: Value,
    /// Zona del lienzo en el último cuadro, para colocar bloques en su centro
    area_lienzo: Rect,
    /// Aviso al abrir un diagrama de un archivo con bloques que ejecutan código; se cierra con «Entendido»
    pub aviso_apertura: Option<String>,
    /// Punto del diagrama donde irá el bloque que se elija en la paleta, tras un doble clic en el lienzo.
    pub punto_insercion: Option<Vec2>,
    /// Último texto que esta ventana puso en el portapapeles: al pegarlo no hace falta avisar de su origen.
    copiado: String,
    pedido: Option<Pedido>,
    /// Pestaña del panel izquierdo: 0 librería, 1 esquema
    pestana_lib: usize,
    lib_plegada: bool,
    osc_visibles: bool,
    /// Zona de la primera gráfica de osciloscopio en el último cuadro, para exportarla a PNG
    rect_osc: Rect,
}

impl Editor {
    /// Cinta de Bloques: diagrama, edición, simulación y resultados.
    pub fn cinta(&mut self, ui: &mut egui::Ui, motor: &mut Motor) {
        let libre = self.id_sim.is_none() && self.id_lin.is_none() && motor.listo;
        interfaz::grupo_cinta(ui, "Diagrama", |ui| {
            if interfaz::boton_cinta(ui, Icono::NuevoDocumento, "Nuevo diagrama", false).clicked() {
                self.nuevo_diagrama();
            }
            match interfaz::columna_cinta(ui, &[(Icono::Abrir, "Abrir", true), (Icono::Guardar, "Guardar", true), (Icono::GuardarComo, "Guardar como", true)]) {
                Some(0) => self.abrir_diagrama(),
                Some(1) => self.guardar_diagrama(),
                Some(_) => self.guardar_diagrama_como(),
                None => {}
            }
        });
        interfaz::grupo_cinta(ui, "Edición", |ui| {
            let (hay_deshacer, hay_rehacer) = (!self.deshacer.is_empty(), !self.rehacer.is_empty());
            match interfaz::columna_cinta(ui, &[(Icono::Deshacer, "Deshacer", hay_deshacer), (Icono::Rehacer, "Rehacer", hay_rehacer), (Icono::Encuadrar, "Encuadrar", true)]) {
                Some(0) => self.deshacer_ya(),
                Some(1) => self.rehacer_ya(),
                Some(_) => self.encuadrar(),
                None => {}
            }
            let (hay_codigo, hay_grupo) = (self.codigo_seleccionado().is_some(), self.sel.len() > 1);
            match interfaz::columna_cinta(ui, &[(Icono::OrdenarCables, "Ordenar cables", true), (Icono::Codigo, "Ver código", hay_codigo), (Icono::Subsistema, "Subsistema", hay_grupo)]) {
                Some(0) => self.ordenar_cables = !self.ordenar_cables,
                Some(1) => self.pedido = Some(Pedido::Codigo),
                Some(_) => self.agrupar(),
                None => {}
            }
        });
        interfaz::grupo_cinta(ui, "Simulación", |ui| {
            if interfaz::boton_cinta(ui, Icono::Simular, "Simular", false).clicked() && libre {
                self.ejecutar(motor);
            }
            if interfaz::boton_cinta(ui, Icono::Solver, "Solver", self.ver_solver).clicked() {
                self.ver_solver = !self.ver_solver;
            }
            if interfaz::boton_cinta(ui, Icono::Linealizar, "Linealizar aquí", false)
                .on_hover_text("Modelo lineal en el punto de operación (simula hasta el final y refina con Newton). Entrada: la primera fuente. Salida: el bloque seleccionado o el primer osciloscopio. Abre su Bode, su escalón y sus polos.")
                .clicked()
                && libre
            {
                self.linealizar(motor);
            }
            if self.id_lin.is_some() {
                ui.spinner();
            }
            if self.lineal.is_some() && interfaz::boton_cinta(ui, Icono::Bode, "Modelo lineal", self.ver_lineal).clicked() {
                self.ver_lineal = !self.ver_lineal;
            }
        });
        interfaz::grupo_cinta(ui, "Resultados", |ui| {
            if interfaz::boton_cinta(ui, Icono::Osciloscopio, "Osciloscopios", self.osc_visibles).clicked() {
                self.osc_visibles = !self.osc_visibles;
            }
            let hay = !self.resultado.is_empty();
            match interfaz::columna_cinta(ui, &[(Icono::Descargar, "Exportar CSV", hay), (Icono::Imagen, "Exportar PNG", hay && self.osc_visibles)]) {
                Some(0) => self.pedido = Some(Pedido::Csv),
                Some(_) => self.pedido = Some(Pedido::Png),
                None => {}
            }
        });
    }

    /// Archivo y línea del código del único bloque seleccionado, si su tipo lo tiene.
    fn codigo_seleccionado(&self) -> Option<(String, usize)> {
        let id = (self.sel.len() == 1).then(|| self.sel.iter().next())??;
        let b = nivel_ref(&self.diagrama.sistema, &self.ruta).bloques.iter().find(|b| &b.id == id)?;
        let f = self.fichas.get(&b.tipo)?;
        (!f.archivo.is_empty()).then(|| (f.archivo.clone(), f.linea))
    }

    pub fn nuevo() -> Editor {
        Editor {
            diagrama: diagrama_vacio(),
            fichas: HashMap::new(),
            orden_cat: vec![],
            ejemplos: vec![],
            ruta: vec![],
            pan: Vec2::new(30.0, 30.0),
            zoom: 1.0,
            sel: HashSet::new(),
            sel_hilo: None,
            arrastre: Arrastre::Nada,
            nuevo: None,
            buscar: String::new(),
            cat_abiertas: ["Fotovoltaica"].iter().map(|s| s.to_string()).collect(),
            deshacer: vec![],
            rehacer: vec![],
            contador: 0,
            archivo: None,
            id_sim: None,
            id_ejemplo: None,
            avance: 0.0,
            resultado: vec![],
            pestana_diag: 0,
            ver_solver: false,
            stats: String::new(),
            avisos: vec![],
            error: None,
            centrar: false,
            lazos: vec![],
            id_lin: None,
            lineal: None,
            ver_lineal: false,
            recientes: vec![],
            ordenar_cables: false,
            guardado_json: String::new(),
            solver_enviado: Map::new(),
            ultima: None,
            procedencia: Value::Null,
            area_lienzo: Rect::from_min_size(Pos2::ZERO, Vec2::new(800.0, 500.0)),
            aviso_apertura: None,
            punto_insercion: None,
            copiado: String::new(),
            pedido: None,
            pestana_lib: 0,
            lib_plegada: false,
            osc_visibles: true,
            rect_osc: Rect::NOTHING,
        }
    }

    pub fn fijar_catalogo(&mut self, v: &Value) {
        let f = fichas_desde(v);
        let mut cats: Vec<String> = f.iter().map(|x| x.categoria.clone()).collect();
        cats.sort();
        cats.dedup();
        let prio = ["Fuentes", "Matemática", "Señales", "Continuo", "Discontinuidades", "Discreto", "Sumideros", "Eléctrica · Pasivos", "Eléctrica · Fuentes", "Eléctrica · Semiconductores", "Eléctrica · Medición", "Potencia · Convertidores", "Potencia · Filtros", "Potencia · Modulación", "Potencia · Control", "Potencia · Medición", "Fotovoltaica", "Almacenamiento", "Máquinas", "Mecánica", "Térmica", "Subsistemas"];
        let mut orden: Vec<String> = prio.iter().filter(|p| cats.iter().any(|c| c == *p)).map(|s| s.to_string()).collect();
        for c in cats {
            if !orden.contains(&c) {
                orden.push(c);
            }
        }
        self.orden_cat = orden;
        self.fichas = f.into_iter().map(|x| (x.tipo.clone(), x)).collect();
    }

    /// Carga un diagrama desde JSON; si no lo es, deja el actual intacto y devuelve el error.
    pub fn cargar_valor(&mut self, v: &Value) -> Result<(), String> {
        let d = serde_json::from_value::<Diagrama>(v.clone()).map_err(|_| "El archivo no es un diagrama válido.".to_string())?;
        self.diagrama = d;
        self.ruta.clear();
        self.sel.clear();
        self.sel_hilo = None;
        self.resultado.clear();
        self.stats.clear();
        self.avisos.clear();
        self.error = None;
        self.centrar = true;
        self.deshacer.clear();
        self.rehacer.clear();
        self.guardado_json.clear();
        self.aviso_apertura = None;
        self.ultima = None;
        self.lazos.clear();
        Ok(())
    }

    pub fn pedir_ejemplo(&mut self, motor: &mut Motor, clave: &str) {
        self.id_ejemplo = Some(motor.llamar("ejemplo", json!({"clave": clave})));
    }

    pub fn recibir(&mut self, id: u64, ok: bool, valor: &Value, err: &str, c: &mut Compartido) -> bool {
        if Some(id) == self.id_lin {
            self.id_lin = None;
            if ok {
                self.lineal = Some(herramientas::informe_desde(&valor["informe"]));
                self.ver_lineal = true;
                c.fijar_variables(&valor["variables"]);
            } else {
                self.error = Some(format!("No se pudo linealizar: {err}"));
            }
            return true;
        }
        if Some(id) == self.id_ejemplo {
            self.id_ejemplo = None;
            if ok {
                match self.cargar_valor(valor) {
                    Ok(()) => self.archivo = None,
                    Err(e) => self.error = Some(e),
                }
            } else {
                self.error = Some(err.to_string());
            }
            return true;
        }
        if Some(id) == self.id_sim {
            self.id_sim = None;
            if ok {
                self.error = None;
                self.resultado.clear();
                if let Some(fs) = valor["figuras"].as_array() {
                    for f in fs {
                        let et = f["etiqueta"].as_str().unwrap_or("Osciloscopio").to_string();
                        let mut series = vec![];
                        for t in f["trazas"].as_array().unwrap_or(&vec![]) {
                            let a = |k: &str| -> Vec<f64> { t[k].as_array().map(|v| v.iter().map(|x| x.as_f64().unwrap_or(f64::NAN)).collect()).unwrap_or_default() };
                            series.push(Serie { x: a("x"), y: a("y"), nombre: t["nombre"].as_str().unwrap_or("").into(), tipo: TipoSerie::Linea, color: None, visible: true, ..Serie::default() });
                        }
                        self.resultado.push((et.clone(), Figura::D2(Fig2D { titulo: et, xlabel: "Tiempo [s]".into(), ylabel: String::new(), series, lineas_h: vec![], log_x: false, log_y: false, vista: None, nota: String::new(), ..Fig2D::default() })));
                    }
                }
                let e = &valor["estadisticas"];
                let miles = |v: &Value| grafica::miles(v.as_f64().unwrap_or(0.0));
                let mut s = format!(
                    "{} · {} pasos · {} rechazados · {} evaluaciones · {} estados · {} bloques",
                    e["metodo"].as_str().unwrap_or(""),
                    miles(&e["pasos"]),
                    miles(&e["rechazos"]),
                    miles(&e["evaluaciones"]),
                    e["estados"],
                    e["bloques"],
                );
                if e["cruces"].as_u64().unwrap_or(0) > 0 {
                    s.push_str(&format!(" · {} cruces por cero", miles(&e["cruces"])));
                }
                if let Some(l) = e["estado_limitante"].as_str() {
                    s.push_str(&format!(" · paso limitado por {l} ({:.0} %)", e["limitante_pct"].as_f64().unwrap_or(0.0)).replace('.', ","));
                }
                s.push_str(&format!(" · {} s", grafica::decimal(e["segundos"].as_f64().unwrap_or(0.0), 2)));
                self.stats = s;
                self.avisos = lista_txt(&valor["avisos"]);
                self.lazos = valor["lazos"].as_array().map(|a| a.iter().map(lista_txt).collect()).unwrap_or_default();
                self.procedencia = valor["procedencia"].clone();
                c.fijar_variables(&valor["variables"]);
            } else {
                self.error = Some(err.to_string());
                self.procedencia = Value::Null;
            }
            self.ultima = Some(self.resumen_ultima(if ok { &valor["estadisticas"] } else { &Value::Null }));
            return true;
        }
        false
    }

    /// Solver, paso y huella de la simulación que acaba de terminar.
    fn resumen_ultima(&self, e: &Value) -> Ultima {
        let d = &self.solver_enviado;
        let miles = |v: &Value| grafica::miles(v.as_f64().unwrap_or(0.0));
        let metodo = d.get("metodo").and_then(|v| v.as_str()).unwrap_or("dopri");
        let fijo = metodo == "euler" || metodo == "rk4";
        let paso = if fijo { format!("{} s", valor_txt(d.get("paso"))) } else { format!("variable · rtol {}", valor_txt(d.get("rtol"))) };
        Ultima {
            solver: format!("{metodo} · {}", if fijo { "paso fijo" } else { "paso variable" }),
            paso,
            huella: self.procedencia["sha256"].as_str().unwrap_or("").to_string(),
            pasos: format!("{} / {}", miles(&e["pasos"]), miles(&e["rechazos"])),
            evaluaciones: miles(&e["evaluaciones"]),
            tamano: format!("{} · {}", e["estados"], e["bloques"]),
        }
    }

    pub fn avance(&mut self, id: u64, f: f32) -> bool {
        if Some(id) == self.id_sim {
            self.avance = f;
            return true;
        }
        false
    }

    fn instantanea(&mut self) {
        if let Ok(t) = serde_json::to_string(&self.diagrama) {
            self.deshacer.push(t);
            if self.deshacer.len() > 80 {
                self.deshacer.remove(0);
            }
            self.rehacer.clear();
        }
    }

    pub fn deshacer_ya(&mut self) {
        if let Some(t) = self.deshacer.pop() {
            if let Ok(a) = serde_json::to_string(&self.diagrama) {
                self.rehacer.push(a);
            }
            if let Ok(d) = serde_json::from_str(&t) {
                self.diagrama = d;
            }
            self.sel.clear();
        }
    }

    pub fn rehacer_ya(&mut self) {
        if let Some(t) = self.rehacer.pop() {
            if let Ok(a) = serde_json::to_string(&self.diagrama) {
                self.deshacer.push(a);
            }
            if let Ok(d) = serde_json::from_str(&t) {
                self.diagrama = d;
            }
            self.sel.clear();
        }
    }

    fn sistema(&mut self) -> &mut Sistema {
        let r = self.ruta.clone();
        nivel(&mut self.diagrama.sistema, &r)
    }

    fn id_nuevo(&mut self, tipo: &str) -> String {
        loop {
            self.contador += 1;
            let id = format!("{}{}", tipo.chars().take(3).collect::<String>(), self.contador);
            let existe = {
                let s = self.sistema();
                s.bloques.iter().any(|b| b.id == id)
            };
            if !existe {
                return id;
            }
        }
    }

    fn agregar(&mut self, tipo: &str, pos: Vec2) {
        self.instantanea();
        let id = self.id_nuevo(tipo);
        let nombre = self.fichas.get(tipo).map(|f| f.nombre.clone()).unwrap_or_else(|| tipo.to_string());
        let mut b = BloqueD { id: id.clone(), tipo: tipo.into(), x: pos.x, y: pos.y, nombre, params: Map::new(), sistema: None };
        if let Some(f) = self.fichas.get(tipo) {
            for p in &f.params {
                b.params.insert(p.nombre.clone(), p.defecto.clone());
            }
        }
        if tipo == "subsistema" {
            let num = |n: i64| {
                let mut m = Map::new();
                m.insert("numero".into(), json!(n));
                m
            };
            b.sistema = Some(Sistema {
                bloques: vec![
                    BloqueD { id: "ent".into(), tipo: "entrada".into(), x: 40.0, y: 60.0, nombre: "Entrada 1".into(), params: num(1), sistema: None },
                    BloqueD { id: "sal".into(), tipo: "salida".into(), x: 340.0, y: 60.0, nombre: "Salida 1".into(), params: num(1), sistema: None },
                ],
                conexiones: vec![Conexion { de: ("ent".into(), "y".into()), a: ("sal".into(), "u".into()) }],
            });
        }
        if matches!(tipo, "entrada" | "salida" | "puerto_e" | "puerto_e3") {
            let n = self.numero_libre(tipo);
            b.params.insert("numero".into(), json!(n));
            b.nombre = format!("{} {n}", b.nombre);
        }
        self.sistema().bloques.push(b);
        self.sel.clear();
        self.sel.insert(id);
        self.recientes.retain(|t| t != tipo);
        self.recientes.insert(0, tipo.to_string());
        self.recientes.truncate(3);
    }

    fn borrar_seleccion(&mut self) {
        if self.sel.is_empty() && self.sel_hilo.is_none() {
            return;
        }
        self.instantanea();
        let sel = self.sel.clone();
        let hilo = self.sel_hilo.take();
        let s = self.sistema();
        if let Some(h) = hilo {
            if h < s.conexiones.len() {
                s.conexiones.remove(h);
            }
        }
        s.bloques.retain(|b| !sel.contains(&b.id));
        s.conexiones.retain(|c| !sel.contains(&c.de.0) && !sel.contains(&c.a.0));
        self.sel.clear();
    }

    /// Números que ya usan los puertos del nivel actual que comparten nombre con los de `tipo`.
    fn numeros(&self, tipo: &str) -> Vec<i64> {
        let clase = |t: &str| t.trim_end_matches('3').to_string();
        let s = nivel_ref(&self.diagrama.sistema, &self.ruta);
        s.bloques.iter().filter(|b| clase(&b.tipo) == clase(tipo)).map(numero_puerto).collect()
    }

    /// Primer número que no repite el de ningún puerto: dos iguales se pisarían al simular.
    fn numero_libre(&self, tipo: &str) -> i64 {
        self.numeros(tipo).into_iter().max().unwrap_or(0) + 1
    }

    /// Desplazamiento, a partir del dado, con el que ninguna de las posiciones queda encima de un bloque.
    fn sin_tapar(&self, posiciones: &[Vec2], mut desplazar: Vec2) -> Vec2 {
        let s = nivel_ref(&self.diagrama.sistema, &self.ruta);
        for _ in 0..1000 {
            let tapa = |q: &Vec2| s.bloques.iter().any(|b| (*q + desplazar - Vec2::new(b.x, b.y)).abs().max_elem() < 30.0);
            if !posiciones.iter().any(tapa) {
                break;
            }
            desplazar += Vec2::splat(30.0);
        }
        desplazar
    }

    /// Bloques seleccionados y las conexiones entre ellos.
    fn fragmento(&self) -> Sistema {
        let s = nivel_ref(&self.diagrama.sistema, &self.ruta);
        Sistema {
            bloques: s.bloques.iter().filter(|b| self.sel.contains(&b.id)).cloned().collect(),
            conexiones: s.conexiones.iter().filter(|c| self.sel.contains(&c.de.0) && self.sel.contains(&c.a.0)).cloned().collect(),
        }
    }

    /// Añade un fragmento al nivel actual, desplazado y con identificadores nuevos, y lo deja seleccionado.
    fn insertar(&mut self, f: Sistema, desplazar: Vec2) {
        if f.bloques.is_empty() {
            return;
        }
        self.instantanea();
        let posiciones: Vec<Vec2> = f.bloques.iter().map(|b| Vec2::new(b.x, b.y)).collect();
        let desplazar = self.sin_tapar(&posiciones, desplazar);
        self.sel.clear();
        self.sel_hilo = None;
        let mut mapa = HashMap::new();
        for mut b in f.bloques {
            let nid = self.id_nuevo(&b.tipo);
            mapa.insert(std::mem::replace(&mut b.id, nid.clone()), nid.clone());
            b.x += desplazar.x;
            b.y += desplazar.y;
            let n = numero_puerto(&b);
            if matches!(b.tipo.as_str(), "entrada" | "salida" | "puerto_e" | "puerto_e3") && self.numeros(&b.tipo).contains(&n) {
                let libre = self.numero_libre(&b.tipo);
                b.params.insert("numero".into(), json!(libre));
                if let Some(base) = b.nombre.strip_suffix(&format!(" {n}")) {
                    b.nombre = format!("{base} {libre}");
                }
            }
            self.sel.insert(nid);
            self.sistema().bloques.push(b);
        }
        for c in f.conexiones {
            if let (Some(de), Some(a)) = (mapa.get(&c.de.0), mapa.get(&c.a.0)) {
                self.sistema().conexiones.push(Conexion { de: (de.clone(), c.de.1), a: (a.clone(), c.a.1) });
            }
        }
    }

    fn duplicar(&mut self) {
        self.insertar(self.fragmento(), Vec2::splat(30.0));
    }

    /// Texto de la selección para el portapapeles; `None` si no hay bloques seleccionados.
    fn copiar(&mut self) -> Option<String> {
        let f = self.fragmento();
        if f.bloques.is_empty() {
            return None;
        }
        self.copiado = serde_json::to_string(&f).ok()?;
        Some(self.copiado.clone())
    }

    /// Pega los bloques del texto centrados en un punto del diagrama; un texto que no los contiene se ignora.
    fn pegar(&mut self, texto: &str, centro: Vec2) {
        let Ok(f) = serde_json::from_str::<Sistema>(texto) else { return };
        // Fuera de este margen, los `f32` ya no distinguen posiciones de la rejilla
        if f.bloques.iter().any(|b| b.x.abs().max(b.y.abs()) > 1e6) {
            return;
        }
        let caja = f.bloques.iter().fold(Rect::NOTHING, |r, b| r.union(Rect::from_min_size(Pos2::new(b.x, b.y), Vec2::new(ANCHO, puertos_de(b, &self.fichas).1))));
        if texto != self.copiado {
            self.aviso_apertura = aviso_codigo("Lo que se ha pegado", bloques_con_codigo(&f)).or(self.aviso_apertura.take());
        }
        self.insertar(f, a_rejilla(centro - caja.center().to_vec2()));
    }

    /// Mete los bloques seleccionados en un subsistema nuevo y conserva sus conexiones.
    fn agrupar(&mut self) {
        if self.sel.len() < 2 {
            return;
        }
        self.instantanea();
        let sel = self.sel.clone();
        let fichas = self.fichas.clone();
        let nid = self.id_nuevo("sub");
        let s = self.sistema();
        let dentro: Vec<BloqueD> = s.bloques.iter().filter(|b| sel.contains(&b.id)).cloned().collect();
        let mx = dentro.iter().map(|b| b.x).sum::<f32>() / dentro.len() as f32;
        let my = dentro.iter().map(|b| b.y).sum::<f32>() / dentro.len() as f32;
        let min_x = dentro.iter().map(|b| b.x).fold(f32::MAX, f32::min);
        let max_x = dentro.iter().map(|b| b.x).fold(f32::MIN, f32::max);
        let clase_puerto = |bid: &str, p: &str, lista: &[BloqueD]| -> Option<Clase> {
            let b = lista.iter().find(|x| x.id == bid)?;
            let (v, _) = puertos_de(b, &fichas);
            v.into_iter().find(|q| q.nombre == p).map(|q| q.clase)
        };
        let num = |n: i32| {
            let mut m = Map::new();
            m.insert("numero".into(), json!(n));
            m
        };
        let mut interior = Sistema { bloques: dentro.clone(), conexiones: vec![] };
        let mut exterior = vec![];
        let (mut ne, mut ns, mut nel) = (0, 0, 0);
        let todos = s.bloques.clone();
        let mut alias: HashMap<(String, String), String> = HashMap::new();
        for c in s.conexiones.iter() {
            let (da, aa) = (sel.contains(&c.de.0), sel.contains(&c.a.0));
            if da && aa {
                interior.conexiones.push(c.clone());
            } else if !da && !aa {
                exterior.push(c.clone());
            } else {
                let (fuera, dent) = if aa { (&c.de, &c.a) } else { (&c.a, &c.de) };
                let clase = clase_puerto(&dent.0, &dent.1, &todos).unwrap_or(Clase::Entrada);
                match clase {
                    Clase::E | Clase::E3 => {
                        let nombre = if let Some(a) = alias.get(dent) {
                            a.clone()
                        } else {
                            nel += 1;
                            let idp = format!("pe{nel}");
                            let tipo = if clase == Clase::E3 { "puerto_e3" } else { "puerto_e" };
                            interior.bloques.push(BloqueD { id: idp.clone(), tipo: tipo.into(), x: min_x - 160.0, y: my + 60.0 * nel as f32, nombre: format!("Puerto {nel}"), params: num(nel), sistema: None });
                            interior.conexiones.push(Conexion { de: (idp, "e".into()), a: dent.clone() });
                            let n = format!("e{nel}");
                            alias.insert(dent.clone(), n.clone());
                            n
                        };
                        exterior.push(Conexion { de: fuera.clone(), a: (nid.clone(), nombre) });
                    }
                    Clase::Entrada => {
                        ne += 1;
                        let idp = format!("ent{ne}");
                        interior.bloques.push(BloqueD { id: idp.clone(), tipo: "entrada".into(), x: min_x - 160.0, y: my + 60.0 * ne as f32 - 60.0, nombre: format!("Entrada {ne}"), params: num(ne), sistema: None });
                        interior.conexiones.push(Conexion { de: (idp, "y".into()), a: dent.clone() });
                        exterior.push(Conexion { de: fuera.clone(), a: (nid.clone(), format!("in{ne}")) });
                    }
                    Clase::Salida => {
                        let nombre = if let Some(a) = alias.get(dent) {
                            a.clone()
                        } else {
                            ns += 1;
                            let idp = format!("sal{ns}");
                            interior.bloques.push(BloqueD { id: idp.clone(), tipo: "salida".into(), x: max_x + 200.0, y: my + 60.0 * ns as f32 - 60.0, nombre: format!("Salida {ns}"), params: num(ns), sistema: None });
                            interior.conexiones.push(Conexion { de: dent.clone(), a: (idp, "u".into()) });
                            let n = format!("out{ns}");
                            alias.insert(dent.clone(), n.clone());
                            n
                        };
                        exterior.push(Conexion { de: (nid.clone(), nombre), a: fuera.clone() });
                    }
                }
            }
        }
        s.bloques.retain(|b| !sel.contains(&b.id));
        s.bloques.push(BloqueD { id: nid.clone(), tipo: "subsistema".into(), x: mx, y: my, nombre: "Subsistema".into(), params: Map::new(), sistema: Some(interior) });
        s.conexiones = exterior;
        self.sel.clear();
        self.sel.insert(nid);
    }

    pub fn ejecutar(&mut self, motor: &mut Motor) {
        match serde_json::to_value(&self.diagrama) {
            Ok(v) => {
                self.error = None;
                self.avance = 0.0;
                self.solver_enviado = self.diagrama.solver.clone();
                self.id_sim = Some(motor.llamar("simular", json!({"diagrama": v})));
            }
            Err(e) => self.error = Some(e.to_string()),
        }
    }

    fn ajustar_vista(&mut self, area: Rect) {
        let fichas = &self.fichas;
        let r = self.ruta.clone();
        let s = nivel(&mut self.diagrama.sistema, &r);
        if s.bloques.is_empty() {
            return;
        }
        let (mut x0, mut y0, mut x1, mut y1) = (f32::MAX, f32::MAX, f32::MIN, f32::MIN);
        for b in &s.bloques {
            let (_, alto) = puertos_de(b, fichas);
            x0 = x0.min(b.x);
            y0 = y0.min(b.y);
            x1 = x1.max(b.x + ANCHO);
            y1 = y1.max(b.y + alto);
        }
        let z = ((area.width() - 60.0) / (x1 - x0)).min((area.height() - 60.0) / (y1 - y0)).clamp(0.25, 1.3);
        self.zoom = z;
        self.pan = Vec2::new((area.width() - (x1 - x0) * z) / 2.0 - x0 * z, (area.height() - (y1 - y0) * z) / 2.0 - y0 * z);
    }

    /// Linealiza el diagrama en su punto de operación. Si hay un solo bloque seleccionado, su
    /// primera salida es la salida del modelo; si no, la señal del primer osciloscopio. La entrada
    /// es la primera fuente del diagrama (la referencia).
    pub fn linealizar(&mut self, motor: &mut Motor) {
        let v = match serde_json::to_value(&self.diagrama) {
            Ok(v) => v,
            Err(e) => {
                self.error = Some(e.to_string());
                return;
            }
        };
        let mut params = json!({"diagrama": v});
        if self.sel.len() == 1 {
            let id = self.sel.iter().next().cloned().unwrap_or_default();
            let completo = if self.ruta.is_empty() { id } else { format!("{}/{}", self.ruta.join("/"), id) };
            params["salidas"] = json!([completo]);
        }
        self.error = None;
        self.id_lin = Some(motor.llamar("linealizar", params));
    }

    /// Guarda el diagrama en JSON canónico: claves ordenadas, bloques por id, conexiones por
    /// extremos y sangría fija, para que un cambio pequeño dé un diff de Git pequeño. Esa ruta
    /// pasa a ser el archivo del diagrama, contra el que se miden los cambios sin guardar.
    pub fn guardar_en(&mut self, ruta: &std::path::Path) -> Result<(), String> {
        let t = json_canonico(&self.diagrama)?;
        crate::app::escribir_atomico(ruta, t.as_bytes())?;
        self.guardado_json = t;
        self.archivo = Some(ruta.to_path_buf());
        Ok(())
    }

    pub fn abrir_de(&mut self, ruta: &std::path::Path) -> Result<(), String> {
        let t = std::fs::read_to_string(ruta).map_err(|e| e.to_string())?;
        let v: Value = serde_json::from_str(&t).map_err(|e| e.to_string())?;
        self.cargar_valor(&v)?;
        self.archivo = Some(ruta.to_path_buf());
        self.guardado_json = json_canonico(&self.diagrama).unwrap_or_default();
        self.aviso_apertura = aviso_codigo("Este diagrama", bloques_con_codigo(&self.diagrama.sistema));
        Ok(())
    }

    // ============================================================= API para la ventana

    /// Hay cambios sin guardar (o el diagrama nunca se ha guardado).
    pub fn sucio(&self) -> bool {
        self.guardado_json.is_empty() || json_canonico(&self.diagrama).ok().as_deref() != Some(self.guardado_json.as_str())
    }

    /// Resumen del solver para la barra superior, p. ej. «RK4 fijo · 0 → 1.0 s · h 5e-5».
    pub fn resumen_solver(&self) -> String {
        let d = &self.diagrama.solver;
        let metodo = d.get("metodo").and_then(|v| v.as_str()).unwrap_or("dopri");
        let nombre = match metodo {
            "euler" => "Euler fijo",
            "rk4" => "RK4 fijo",
            "bdf" => "BDF",
            "dae" => "DAE",
            _ => "Dormand-Prince",
        };
        // Un campo ausente muestra el mismo valor por defecto que el panel del solver
        let o = |k: &str, def: &str| {
            let t = valor_txt(d.get(k));
            if t.is_empty() { def.to_string() } else { t }
        };
        let fin = if matches!(metodo, "euler" | "rk4") { format!("h {}", o("paso", "1e-3")) } else { format!("rtol {}", o("rtol", "1e-3")) };
        format!("{nombre} · {} → {} s · {fin}", o("t_ini", "0"), o("t_fin", "10"))
    }

    /// Ajustes del solver en el desplegable de la barra superior.
    pub fn panel_solver_rapido(&mut self, ui: &mut egui::Ui) {
        tema::titulo(ui, "Solver");
        ui.add_space(4.0);
        self.panel_solver(ui);
    }

    /// Versiones de Python y de las librerías con las que corrió la última simulación.
    pub fn versiones(&self) -> String {
        versiones_de(&self.procedencia)
    }

    /// Indica si ya hay una simulación con su procedencia (huella y versiones).
    pub fn tiene_procedencia(&self) -> bool {
        !self.procedencia.is_null()
    }

    /// Bloques del nivel que se está viendo.
    pub fn bloques_visibles(&self) -> usize {
        nivel_ref(&self.diagrama.sistema, &self.ruta).bloques.len()
    }

    /// Bloques del catálogo y ejemplos, para la paleta de comandos.
    pub fn entradas_paleta(&self) -> Vec<crate::comandos::Entrada> {
        use crate::comandos::{Accion, Entrada};
        let mut f: Vec<&Ficha> = self.fichas.values().collect();
        f.sort_by(|a, b| a.nombre.cmp(&b.nombre));
        let mut v: Vec<Entrada> = f.into_iter().map(|x| Entrada::nueva("Bloque", x.nombre.clone(), x.categoria.clone(), Accion::Bloque(x.tipo.clone()))).collect();
        v.extend(self.ejemplos.iter().map(|(k, n)| Entrada::nueva("Ejemplo", n.clone(), "", Accion::Ejemplo(k.clone()))));
        v
    }

    pub fn encuadrar(&mut self) {
        self.centrar = true;
    }

    /// Punto del diagrama que hay en una posición de la pantalla.
    fn a_diagrama(&self, p: Pos2) -> Vec2 {
        (p - self.area_lienzo.min - self.pan) / self.zoom
    }

    /// Añade un bloque en el punto del último doble clic o, si no lo hay, en el centro de la vista.
    pub fn agregar_al_centro(&mut self, tipo: &str) {
        let q = self.punto_insercion.take().unwrap_or(self.a_diagrama(self.area_lienzo.center()));
        let q = a_rejilla(q - Vec2::new(ANCHO / 2.0, 32.0));
        self.agregar(tipo, self.sin_tapar(&[Vec2::ZERO], q));
    }

    pub fn nuevo_diagrama(&mut self) {
        self.instantanea();
        self.diagrama = diagrama_vacio();
        self.ruta.clear();
        self.sel.clear();
        self.archivo = None;
        self.guardado_json.clear();
        self.aviso_apertura = None;
        self.resultado.clear();
        self.stats.clear();
        self.ultima = None;
        self.error = None;
        self.avisos.clear();
        self.lazos.clear();
    }

    pub fn abrir_diagrama(&mut self) {
        if let Some(r) = rfd::FileDialog::new().add_filter("Diagrama JSON", &["json"]).pick_file() {
            if let Err(e) = self.abrir_de(&r) {
                self.error = Some(e);
            }
        }
    }

    pub fn guardar_diagrama(&mut self) {
        let ruta = self.archivo.clone().or_else(|| rfd::FileDialog::new().add_filter("Diagrama JSON", &["json"]).set_file_name("diagrama.json").save_file());
        if let Some(r) = ruta {
            if let Err(e) = self.guardar_en(&r) {
                self.error = Some(e);
            }
        }
    }

    /// Guarda el diagrama pidiendo siempre el archivo de destino.
    pub fn guardar_diagrama_como(&mut self) {
        if let Some(r) = rfd::FileDialog::new().add_filter("Diagrama JSON", &["json"]).set_file_name("diagrama.json").save_file() {
            if let Err(e) = self.guardar_en(&r) {
                self.error = Some(e);
            }
        }
    }

    // ============================================================= Interfaz

    /// Atiende lo que la cinta pidió en el cuadro anterior y necesita el estado compartido o el motor.
    fn atender_pedido(&mut self, ctx: &egui::Context, motor: &mut Motor, c: &mut Compartido) {
        let Some(p) = self.pedido.take() else { return };
        match p {
            Pedido::Codigo => c.abrir_codigo = self.codigo_seleccionado(),
            Pedido::Csv => {
                if let Some((_, f)) = self.resultado.first() {
                    c.exportar(ctx, grafica::Accion::Csv, f);
                }
            }
            Pedido::Png => {
                if let Some((_, f)) = self.resultado.first() {
                    c.exportar(ctx, grafica::Accion::Png(self.rect_osc), f);
                }
            }
            Pedido::Simular => {
                if self.id_sim.is_none() && self.id_lin.is_none() && motor.listo {
                    self.ejecutar(motor);
                }
            }
        }
    }

    pub fn ui(&mut self, ui: &mut egui::Ui, motor: &mut Motor, c: &mut Compartido) {
        let pal = tema::p();
        self.atender_pedido(ui.ctx(), motor, c);
        // Plegada tiene ancho fijo; desplegada se ajusta arrastrando el borde y egui recuerda el ancho
        let libreria = if self.lib_plegada {
            egui::SidePanel::left("panel_libreria_plegada").exact_width(40.0).resizable(false)
        } else {
            egui::SidePanel::left("panel_libreria").default_width(260.0).width_range(200.0..=480.0).resizable(true)
        };
        libreria.frame(egui::Frame::new().fill(pal.panel)).show_inside(ui, |ui| {
            let r = ui.max_rect();
            ui.painter().line_segment([r.right_top(), r.right_bottom()], Stroke::new(1.0_f32, pal.linea));
            self.panel_libreria(ui);
        });
        egui::SidePanel::right("panel_inspector").default_width(360.0).width_range(360.0..=720.0).resizable(true).frame(egui::Frame::new().fill(pal.panel)).show_inside(ui, |ui| {
            let r = ui.max_rect();
            ui.painter().line_segment([r.left_top(), r.left_bottom()], Stroke::new(1.0_f32, pal.linea));
            egui::TopBottomPanel::bottom("panel_diagnostico").default_height(140.0).height_range(80.0..=480.0).resizable(true).frame(egui::Frame::new().fill(pal.panel)).show_inside(ui, |ui| {
                ui.painter().line_segment([ui.max_rect().left_top(), ui.max_rect().right_top()], Stroke::new(1.0_f32, pal.linea));
                self.diagnostico_y_consola(ui);
            });
            egui::CentralPanel::default().frame(egui::Frame::new().inner_margin(egui::Margin::symmetric(24, 16))).show_inside(ui, |ui| {
                egui::ScrollArea::vertical().id_salt("scroll_inspector").auto_shrink([false, false]).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    self.bloque_seleccionado(ui, c);
                    separador_panel(ui);
                    self.resumen_del_solver(ui);
                    separador_panel(ui);
                    self.panel_ultima(ui);
                });
            });
        });
        egui::CentralPanel::default().frame(egui::Frame::new().fill(pal.fondo)).show_inside(ui, |ui| {
            let nombre = self.archivo.as_ref().and_then(|a| a.file_name()).map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| "Diagrama sin guardar".into());
            let mut activa = 0;
            interfaz::pestanas_documento(ui, &[(Icono::Diagrama, nombre.as_str())], &mut activa, false);
            if let Some(a) = self.aviso_apertura.clone() {
                let mut cerrar = false;
                let marco = egui::Frame::new().fill(pal.panel).inner_margin(egui::Margin::symmetric(20, 6)).stroke(Stroke::new(1.0_f32, pal.linea));
                egui::TopBottomPanel::top("aviso_codigo").frame(marco).show_inside(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(egui::RichText::new("⚠").color(pal.alerta));
                        ui.add(egui::Label::new(egui::RichText::new(&a).color(pal.texto)).wrap());
                        cerrar = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Entendido", "", true).clicked();
                    });
                });
                if cerrar {
                    self.aviso_apertura = None;
                }
            }
            if self.osc_visibles {
                egui::TopBottomPanel::bottom("franja_osciloscopios")
                    .default_height(190.0)
                    .height_range(120.0..=640.0)
                    .resizable(true)
                    .frame(egui::Frame::new().fill(pal.panel).inner_margin(egui::Margin::symmetric(20, 8)))
                    .show_inside(ui, |ui| {
                        let r = ui.max_rect();
                        ui.painter().line_segment([Pos2::new(r.left() - 20.0, r.top() - 8.0), Pos2::new(r.right() + 20.0, r.top() - 8.0)], Stroke::new(1.0_f32, pal.linea));
                        self.franja_osciloscopios(ui, c);
                    });
            }
            egui::CentralPanel::default().frame(egui::Frame::new()).show_inside(ui, |ui| self.lienzo(ui));
        });
        if self.ver_solver {
            let mut abierta = true;
            egui::Window::new("Solver").open(&mut abierta).collapsible(false).resizable(false).default_pos(ui.max_rect().right_top() + Vec2::new(-440.0, 60.0)).show(ui.ctx(), |ui| self.panel_solver(ui));
            self.ver_solver = abierta;
        }
        if self.ver_lineal {
            let mut abierta = true;
            if let Some(inf) = self.lineal.as_mut() {
                egui::Window::new("Modelo linealizado")
                    .open(&mut abierta)
                    .default_size([760.0, 640.0])
                    .default_pos(ui.max_rect().left_top() + Vec2::new(260.0, 30.0))
                    .show(ui.ctx(), |ui| {
                        ui.label(egui::RichText::new("La variable «lin» de la consola guarda A, B, C, D y G(s). Las herramientas de Control de Potencia la usan con «Planta: modelo linealizado».").small().color(tema::p().texto_2));
                        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
                            herramientas::dibujar_informe(ui, inf, c, "lin");
                        });
                    });
            }
            self.ver_lineal = abierta;
        }
    }

    /// Panel izquierdo: pestañas «Librería | Esquema» con el botón de plegado; plegado, solo el botón de abrir.
    fn panel_libreria(&mut self, ui: &mut egui::Ui) {
        if self.lib_plegada {
            ui.add_space(6.0);
            ui.horizontal(|ui| {
                ui.add_space(5.0);
                if interfaz::boton_icono(ui, Icono::Desplegar, 16.0, "Mostrar la librería").clicked() {
                    self.lib_plegada = false;
                }
            });
            return;
        }
        let mut plegar = false;
        egui::Frame::new().inner_margin(egui::Margin::symmetric(12, 0)).show(ui, |ui| {
            interfaz::barra_pestanas(ui, &["Librería", "Esquema"], &mut self.pestana_lib, |ui| {
                plegar = interfaz::boton_icono(ui, Icono::Plegar, 16.0, "Plegar el panel").clicked();
            });
        });
        if plegar {
            self.lib_plegada = true;
        }
        tema::separador(ui);
        if self.pestana_lib == 0 {
            self.paleta(ui);
        } else {
            self.esquema_diagrama(ui);
        }
    }

    /// Bloques del nivel abierto del diagrama; un clic selecciona el bloque.
    fn esquema_diagrama(&mut self, ui: &mut egui::Ui) {
        let pal = tema::p();
        let bloques: Vec<(String, String, String)> = nivel_ref(&self.diagrama.sistema, &self.ruta)
            .bloques
            .iter()
            .map(|b| {
                let ficha = self.fichas.get(&b.tipo).map_or(b.tipo.as_str(), |f| f.nombre.as_str());
                (b.id.clone(), if b.nombre.is_empty() { ficha.to_string() } else { b.nombre.clone() }, ficha.to_string())
            })
            .collect();
        if bloques.is_empty() {
            if interfaz::estado_vacio(ui, "El diagrama no tiene bloques.", "Abrir diagrama") {
                self.abrir_diagrama();
            }
            return;
        }
        ui.add_space(8.0);
        ui.label(egui::RichText::new(format!("   {} bloques", bloques.len())).size(12.0).color(pal.texto_2));
        egui::ScrollArea::vertical().id_salt("scroll_esquema").auto_shrink([false, false]).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 0.0;
            for (id, nombre, tipo) in bloques {
                let (r, _) = interfaz::nodo_arbol(ui, 0, None, interfaz::EstadoNodo::Ninguno, Some(Icono::Subsistema), &nombre, &tipo, self.sel.contains(&id));
                if r.clicked() {
                    self.sel.clear();
                    self.sel.insert(id);
                }
            }
        });
    }

    /// Bloque seleccionado: título, nombre, categoría, parámetros, puertos y acciones.
    fn bloque_seleccionado(&mut self, ui: &mut egui::Ui, c: &mut Compartido) {
        let pal = tema::p();
        ui.label(egui::RichText::new("Bloque seleccionado").font(tema::fuente_negrita(20.0)).color(pal.texto));
        ui.add_space(10.0);
        if self.sel.len() == 1 {
            if let Some(id) = self.sel.iter().next().cloned() {
                self.inspector_bloque(ui, &id, c);
            }
        } else if self.sel.len() > 1 {
            ui.label(egui::RichText::new(format!("{} bloques seleccionados", self.sel.len())).color(pal.texto));
            ui.add_space(6.0);
            ui.horizontal_wrapped(|ui| {
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, Some(Icono::Subsistema), "Crear subsistema", "", true).clicked() {
                    self.agrupar();
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Duplicar", "", true).clicked() {
                    self.duplicar();
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Borrar", "", true).clicked() {
                    self.borrar_seleccion();
                }
            });
        } else {
            ui.add(egui::Label::new(egui::RichText::new(
                "Arrastra bloques desde la librería al lienzo. Un doble clic en un hueco los busca por nombre. Une puertos tirando de uno a otro: triángulos para señales, cuadrados para conexiones eléctricas; los que quedan sin conectar se ven huecos. Ctrl+C, Ctrl+X y Ctrl+V copian, cortan y pegan. Doble clic en un subsistema para entrar. Mueve el lienzo con el botón derecho o dos dedos.",
            ).size(13.0).color(pal.texto_2)).wrap());
        }
    }

    /// Método, intervalo y paso del solver, con el enlace «Editar».
    fn resumen_del_solver(&mut self, ui: &mut egui::Ui) {
        let pal = tema::p();
        let d = &self.diagrama.solver;
        let metodo = d.get("metodo").and_then(|v| v.as_str()).unwrap_or("dopri");
        let t0 = valor_txt(d.get("t_ini"));
        let t0 = if t0.is_empty() { "0".to_string() } else { t0 };
        let paso = if matches!(metodo, "euler" | "rk4") { format!("{} s", valor_txt(d.get("paso"))) } else { format!("rtol {}", valor_txt(d.get("rtol"))) };
        let filas = [("Método", etiqueta_metodo(metodo).to_string()), ("Intervalo", format!("{t0} → {} s", valor_txt(d.get("t_fin")))), ("Paso", paso)];
        let mut editar = false;
        ui.horizontal(|ui| {
            interfaz::titulo_seccion(ui, "Solver");
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                let enlace = egui::Label::new(egui::RichText::new("Editar").size(13.0).underline().color(pal.texto)).sense(Sense::click());
                editar = ui.add(enlace).on_hover_cursor(egui::CursorIcon::PointingHand).clicked();
            });
        });
        ui.add_space(4.0);
        for (etiqueta, valor) in &filas {
            fila_dato(ui, etiqueta, valor);
        }
        if editar {
            self.ver_solver = !self.ver_solver;
        }
    }

    /// Franja inferior del lienzo: título, intervalo simulado, «CSV» y los osciloscopios en columnas.
    fn franja_osciloscopios(&mut self, ui: &mut egui::Ui, c: &mut Compartido) {
        let pal = tema::p();
        let hay = !self.resultado.is_empty();
        let intervalo = if hay {
            let t0 = valor_txt(self.solver_enviado.get("t_ini"));
            format!("t = {} → {} s", if t0.is_empty() { "0".to_string() } else { t0 }, valor_txt(self.solver_enviado.get("t_fin")))
        } else {
            String::new()
        };
        ui.horizontal(|ui| {
            ui.set_height(30.0);
            ui.label(egui::RichText::new("Osciloscopios").family(tema::semi()).size(15.0).color(pal.texto));
            ui.label(egui::RichText::new(intervalo).font(tema::fuente_mono(12.0)).color(pal.texto_2));
            if hay {
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, Some(Icono::Descargar), "CSV", "", true).on_hover_text("Exporta el primer osciloscopio a CSV").clicked() {
                        self.pedido = Some(Pedido::Csv);
                    }
                });
            }
        });
        self.osciloscopios(ui, c);
    }

    /// Pestañas del diagnóstico y de la consola de la última simulación.
    fn diagnostico_y_consola(&mut self, ui: &mut egui::Ui) {
        ui.spacing_mut().item_spacing.y = 0.0;
        let n_diag = self.avisos.len() + usize::from(self.error.is_some()) + self.lazos.len();
        let diagnostico = format!("Diagnóstico {n_diag}");
        egui::Frame::new().inner_margin(egui::Margin::symmetric(12, 0)).show(ui, |ui| {
            interfaz::barra_pestanas(ui, &[diagnostico.as_str(), "Consola"], &mut self.pestana_diag, |_| {});
        });
        let r = ui.available_rect_before_wrap();
        ui.painter().rect_filled(r, 0.0, tema::p().campo);
        egui::Frame::new().inner_margin(egui::Margin::symmetric(24, 10)).show(ui, |ui| {
            if self.pestana_diag == 0 {
                self.panel_diagnostico(ui);
            } else {
                self.panel_consola(ui);
            }
        });
    }

    /// Migas del camino dentro de los subsistemas.
    fn migas(&mut self, ui: &mut egui::Ui) {
        let pal = tema::p();
        ui.horizontal(|ui| {
            if ui.add(egui::Button::new(egui::RichText::new("Modelo").color(pal.texto_3)).frame(false)).clicked() {
                self.ruta.clear();
                self.sel.clear();
                self.centrar = true;
            }
            let r = self.ruta.clone();
            for (i, p) in r.iter().enumerate() {
                ui.label(egui::RichText::new("/").color(pal.texto_3));
                let n = {
                    let mut s = &self.diagrama.sistema;
                    let mut nom = p.clone();
                    for q in &r[..=i] {
                        if let Some(b) = s.bloques.iter().find(|b| &b.id == q) {
                            nom = if b.nombre.is_empty() { b.id.clone() } else { b.nombre.clone() };
                            if let Some(x) = &b.sistema {
                                s = x;
                            }
                        }
                    }
                    nom
                };
                let color = if i + 1 == r.len() { pal.texto } else { pal.texto_3 };
                if ui.add(egui::Button::new(egui::RichText::new(n).color(color)).frame(false)).clicked() {
                    self.ruta.truncate(i + 1);
                    self.sel.clear();
                    self.centrar = true;
                }
            }
        });
    }

    /// Leyenda de cables y zoom arriba a la derecha del lienzo, y las migas arriba a la izquierda.
    fn superposicion(&mut self, ui: &mut egui::Ui, area: Rect) {
        let pal = tema::p();
        let marco = || egui::Frame::new().fill(pal.panel).stroke(Stroke::new(1.0_f32, pal.borde)).inner_margin(egui::Margin::symmetric(10, 4));
        let zona_der = Rect::from_min_max(area.right_top() + Vec2::new(-270.0, 10.0), area.right_top() + Vec2::new(-10.0, 44.0));
        let mut der = ui.new_child(egui::UiBuilder::new().max_rect(zona_der).layout(egui::Layout::right_to_left(egui::Align::Min)));
        marco().show(&mut der, |ui| {
            ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 12.0;
                interfaz::leyenda(ui, pal.electrica, "eléctrica", interfaz::Muestra::Linea);
                interfaz::leyenda(ui, pal.senal, "señal", interfaz::Muestra::Discontinua);
                if ui.add(egui::Button::new(egui::RichText::new(format!("{:.0} %", self.zoom * 100.0)).font(tema::fuente_mono(12.0)).color(pal.texto_3)).frame(false)).on_hover_text("Volver al 100 %").clicked() {
                    self.zoom = 1.0;
                }
            });
        });
        if !self.ruta.is_empty() {
            let zona_izq = Rect::from_min_max(area.left_top() + Vec2::new(10.0, 10.0), area.left_top() + Vec2::new(area.width() - 360.0, 46.0));
            let mut izq = ui.new_child(egui::UiBuilder::new().max_rect(zona_izq));
            marco().show(&mut izq, |ui| self.migas(ui));
        }
    }

    /// Arrastrar una ficha al lienzo la añade donde se suelta; el doble clic, en cascada.
    fn atender_ficha(&mut self, r: &egui::Response, f: &Ficha) {
        if r.hovered() && !f.doc.is_empty() {
            r.clone().on_hover_text(primera_linea(&f.doc));
        }
        if r.drag_started() {
            self.nuevo = Some(f.tipo.clone());
        }
        if r.double_clicked() {
            self.agregar_al_centro(&f.tipo);
        }
    }

    /// Fila de bloque de la librería: se puede arrastrar al lienzo.
    fn fila_bloque(&mut self, ui: &mut egui::Ui, f: &Ficha) {
        let (r, _) = interfaz::nodo_arbol(ui, 1, None, interfaz::EstadoNodo::Ninguno, Some(Icono::Subsistema), &f.nombre, "", false);
        let r = ui.interact(r.rect, ui.id().with(("bloque_libreria", &f.tipo)), Sense::click_and_drag());
        self.atender_ficha(&r, f);
    }

    /// Buscador y categorías plegables con el número de bloques de cada una.
    fn paleta(&mut self, ui: &mut egui::Ui) {
        let pal = tema::p();
        egui::Frame::new().inner_margin(egui::Margin::symmetric(16, 12)).show(ui, |ui| {
            egui::Frame::new().fill(pal.panel).stroke(Stroke::new(1.0_f32, pal.borde)).inner_margin(egui::Margin::symmetric(10, 6)).show(ui, |ui| {
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(Vec2::splat(16.0), Sense::hover());
                    crate::iconos::dibujar(ui.painter(), r, Icono::Buscar, pal.texto_2);
                    ui.add(egui::TextEdit::singleline(&mut self.buscar).hint_text("Filtrar bloques…").frame(false).desired_width(f32::INFINITY));
                });
            });
        });
        if self.fichas.is_empty() {
            ui.label(egui::RichText::new("   Esperando al motor de cálculo…").color(pal.texto_2));
            return;
        }
        let filtro = self.buscar.to_lowercase();
        egui::ScrollArea::vertical().id_salt("scroll_paleta").auto_shrink([false, false]).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 0.0;
            if filtro.is_empty() && !self.recientes.is_empty() {
                let abierta = self.cat_abiertas.contains("Recientes");
                let (r, conmutado) = interfaz::nodo_arbol(ui, 0, Some(abierta), interfaz::EstadoNodo::Ninguno, None, "Recientes", &self.recientes.len().to_string(), abierta);
                if (r.clicked() || conmutado) && !self.cat_abiertas.remove("Recientes") {
                    self.cat_abiertas.insert("Recientes".into());
                }
                if abierta {
                    for t in self.recientes.clone() {
                        if let Some(f) = self.fichas.get(&t).cloned() {
                            self.fila_bloque(ui, &f);
                        }
                    }
                }
            }
            for (grupo, cats) in self.grupos() {
                let mut items: Vec<(String, Ficha)> = vec![];
                for cat in &cats {
                    let mut lista: Vec<Ficha> = self.fichas.values().filter(|f| &f.categoria == cat && (filtro.is_empty() || f.nombre.to_lowercase().contains(&filtro))).cloned().collect();
                    lista.sort_by(|a, b| a.nombre.cmp(&b.nombre));
                    items.extend(lista.into_iter().map(|f| (cat.clone(), f)));
                }
                if items.is_empty() {
                    continue;
                }
                let abierta = !filtro.is_empty() || self.cat_abiertas.contains(&grupo);
                let (r, conmutado) = interfaz::nodo_arbol(ui, 0, Some(abierta), interfaz::EstadoNodo::Ninguno, None, &grupo, &items.len().to_string(), abierta);
                if (r.clicked() || conmutado) && !self.cat_abiertas.remove(&grupo) {
                    self.cat_abiertas.insert(grupo.clone());
                }
                if abierta {
                    let subtitulos = cats.len() > 1;
                    let mut actual = String::new();
                    for (cat, f) in items {
                        if subtitulos && cat != actual {
                            let sub = cat.split(" · ").last().unwrap_or(&cat).to_string();
                            ui.horizontal(|ui| {
                                ui.add_space(48.0);
                                ui.label(egui::RichText::new(sub).size(11.0).color(pal.texto_2));
                            });
                            actual = cat;
                        }
                        self.fila_bloque(ui, &f);
                    }
                }
            }
        });
    }

    /// Categorías de la librería agrupadas como en el diseño, en el orden del catálogo.
    fn grupos(&self) -> Vec<(String, Vec<String>)> {
        let mut v: Vec<(String, Vec<String>)> = vec![];
        for cat in &self.orden_cat {
            let g = grupo_de(cat);
            match v.iter_mut().find(|(n, _)| *n == g) {
                Some((_, l)) => l.push(cat.clone()),
                None => v.push((g, vec![cat.clone()])),
            }
        }
        v
    }

    /// Método, intervalo, paso y tolerancias del solver.
    pub fn panel_solver(&mut self, ui: &mut egui::Ui) {
        let metodo = self.diagrama.solver.get("metodo").and_then(|v| v.as_str()).unwrap_or("dopri").to_string();
        let fijo = metodo == "euler" || metodo == "rk4";
        let d = &mut self.diagrama.solver;
        egui::Grid::new("g_solver").num_columns(3).spacing([8.0, 8.0]).min_col_width(24.0).show(ui, |ui| {
            ui.label(egui::RichText::new("Método").color(tema::p().texto_2));
            egui::ComboBox::from_id_salt("solver").selected_text(etiqueta_metodo(&metodo)).width(130.0).show_ui(ui, |ui| {
                for m in ["euler", "rk4", "dopri", "bdf", "dae"] {
                    if ui.selectable_label(metodo == m, etiqueta_metodo(m)).clicked() {
                        d.insert("metodo".into(), json!(m));
                    }
                }
            });
            ui.end_row();
            let mut campo = |ui: &mut egui::Ui, etiq: &str, k: &str, unidad: &str, ayuda: &str, def: &str, habilitado: bool| {
                ui.label(egui::RichText::new(etiq).color(tema::p().texto_2));
                let mut t = valor_txt(d.get(k));
                if t.is_empty() {
                    t = def.to_string();
                }
                let r = ui.add_enabled(habilitado, egui::TextEdit::singleline(&mut t).font(tema::fuente_mono(12.0)).desired_width(120.0)).on_hover_text(ayuda);
                if r.changed() {
                    d.insert(k.into(), texto_a_valor(&t));
                }
                ui.label(egui::RichText::new(unidad).color(tema::p().texto_3));
                ui.end_row();
            };
            campo(ui, "Inicio", "t_ini", "s", "Tiempo inicial de la simulación", "0", true);
            campo(ui, "Fin", "t_fin", "s", "Tiempo final de la simulación", "10", true);
            campo(ui, "Paso fijo", "paso", "s", "Paso de Euler y RK4", "1e-3", fijo);
            campo(ui, "Tol. relativa", "rtol", "", "rtol: error relativo por paso (por defecto 1e-3)", "1e-3", !fijo);
            campo(ui, "Tol. absoluta", "atol", "", "atol: error absoluto por paso (por defecto 1e-6)", "1e-6", !fijo);
            campo(ui, "Paso máximo", "paso_max", "s", "Vacío: 1/10 del intervalo", "", !fijo);
        });
        ui.add_space(4.0);
        let txt = match metodo.as_str() {
            "euler" => "Euler explícito, orden 1. Sencillo; requiere pasos muy pequeños.",
            "rk4" => "Runge-Kutta clásico, orden 4. Recomendado para modelos conmutados con paso pequeño.",
            "bdf" => "BDF de orden variable (1 a 5). Para sistemas rígidos, como cargas con constantes de tiempo muy distintas.",
            "dae" => "Red y diagrama como un solo sistema implícito (BDF de orden 1 y 2). Admite condensadores en paralelo e inercias unidas por un engranaje sin sumarlas a mano. Error global de unas decenas de veces rtol.",
            _ => "Dormand-Prince 5(4) con paso variable. Recomendado para modelos suaves.",
        };
        ui.label(egui::RichText::new(txt).small().color(tema::p().texto_3));
    }

    /// Estado, pasos, evaluaciones, tamaño y huella de la última simulación.
    fn panel_ultima(&mut self, ui: &mut egui::Ui) {
        interfaz::titulo_seccion(ui, "Última simulación");
        ui.add_space(6.0);
        let Some(u) = &self.ultima else {
            if interfaz::estado_vacio(ui, "Aún no se ha simulado este diagrama.", "Simular") {
                self.pedido = Some(Pedido::Simular);
            }
            return;
        };
        if let Some(e) = &self.error {
            tema::estado(ui, tema::Nivel::Falla, "Terminó con error").on_hover_text(e);
        } else if !self.avisos.is_empty() {
            tema::estado(ui, tema::Nivel::Alerta, &format!("Completada con {} avisos", self.avisos.len()));
        } else {
            tema::estado(ui, tema::Nivel::Ok, "Completada sin avisos");
        }
        ui.add_space(4.0);
        fila_dato(ui, "Pasos / rechazados", &u.pasos);
        fila_dato(ui, "Evaluaciones", &u.evaluaciones);
        fila_dato(ui, "Estados · bloques", &u.tamano);
        if !u.huella.is_empty() {
            let corta = format!("{}…", &u.huella[..u.huella.len().min(10)]);
            let resp = fila_dato(ui, "Huella", &corta);
            let resp = resp.on_hover_text(format!("{}\nClic para copiar", u.huella));
            if resp.clicked() {
                ui.ctx().copy_text(u.huella.clone());
            }
        }
    }

    fn inspector_bloque(&mut self, ui: &mut egui::Ui, id: &str, c: &mut Compartido) {
        let pal = tema::p();
        let fichas = self.fichas.clone();
        let r = self.ruta.clone();
        let mut hacer: Option<&str> = None;
        let mut entrar = false;
        let mut cambio = false;
        {
            let s = nivel(&mut self.diagrama.sistema, &r);
            let Some(b) = s.bloques.iter_mut().find(|b| b.id == id) else { return };
            let ficha = fichas.get(&b.tipo).cloned().unwrap_or_default();
            ui.label(egui::RichText::new(if ficha.nombre.is_empty() { &b.tipo } else { &ficha.nombre }).size(20.0).family(tema::semi()).color(pal.texto));
            ui.label(egui::RichText::new(&ficha.categoria).size(13.0).color(pal.texto_2));
            ui.add_space(8.0);
            interfaz::fila_parametro(ui, "Nombre", &mut b.nombre, "");
            for p in &ficha.params {
                match p.tipo.as_str() {
                    "columna" | "variable" => {
                        let t = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
                        let opciones = if p.tipo == "variable" { c.variables.iter().filter(|v| v.tipo == "tabla" || v.tipo.starts_with("matriz")).map(|v| v.nombre.clone()).collect() } else { c.columnas_de(&b.params) };
                        if opciones.is_empty() {
                            let mut t = t;
                            if interfaz::fila_parametro(ui, &p.etiqueta, &mut t, &p.unidad).changed() {
                                b.params.insert(p.nombre.clone(), json!(t));
                                cambio = true;
                            }
                        } else {
                            let mostrado = if t.is_empty() { "(por defecto)".to_string() } else { t.clone() };
                            fila_con_selector(ui, &p.etiqueta, |ui| {
                                egui::ComboBox::from_id_salt(&p.nombre).selected_text(egui::RichText::new(mostrado).font(tema::fuente_mono(12.0))).width(128.0).show_ui(ui, |ui| {
                                    if p.tipo == "columna" && ui.selectable_label(t.is_empty(), "(por defecto)").clicked() {
                                        b.params.insert(p.nombre.clone(), json!(""));
                                        cambio = true;
                                    }
                                    for o in &opciones {
                                        if ui.selectable_label(&t == o, o).clicked() {
                                            b.params.insert(p.nombre.clone(), json!(o));
                                            cambio = true;
                                        }
                                    }
                                });
                            });
                        }
                    }
                    "opcion" => {
                        let t = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
                        fila_con_selector(ui, &p.etiqueta, |ui| {
                            egui::ComboBox::from_id_salt(&p.nombre).selected_text(egui::RichText::new(&t).font(tema::fuente_mono(12.0))).width(128.0).show_ui(ui, |ui| {
                                for o in &p.opciones {
                                    if ui.selectable_label(&t == o, o).clicked() {
                                        b.params.insert(p.nombre.clone(), json!(o));
                                        cambio = true;
                                    }
                                }
                            });
                        });
                    }
                    "codigo" => {
                        let mut t = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
                        ui.label(egui::RichText::new(&p.etiqueta).size(13.0).color(pal.texto));
                        if ui.add(egui::TextEdit::multiline(&mut t).code_editor().desired_rows(4).desired_width(f32::INFINITY)).changed() {
                            b.params.insert(p.nombre.clone(), json!(t));
                            cambio = true;
                        }
                    }
                    "ruta" => {
                        let mut t = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
                        ui.label(egui::RichText::new(&p.etiqueta).size(13.0).color(pal.texto));
                        let mut nueva = None;
                        ui.horizontal(|ui| {
                            if ui.add(egui::TextEdit::singleline(&mut t).font(tema::fuente_mono(12.0)).desired_width(ui.available_width() - 40.0)).changed() {
                                nueva = Some(t.clone());
                            }
                            if ui.small_button("…").clicked() {
                                if let Some(a) = rfd::FileDialog::new().add_filter("Datos", &["csv", "tsv", "txt", "parquet"]).pick_file() {
                                    nueva = Some(a.display().to_string());
                                }
                            }
                        });
                        if let Some(n) = nueva {
                            // Las columnas elegidas pertenecen al archivo anterior
                            for col in ["col_t", "col_y"] {
                                if b.params.contains_key(col) {
                                    b.params.insert(col.into(), json!(""));
                                }
                            }
                            b.params.insert(p.nombre.clone(), json!(n));
                            cambio = true;
                        }
                    }
                    _ => {
                        let mut t = valor_txt(b.params.get(&p.nombre).or(Some(&p.defecto)));
                        let ancho = ui.available_width();
                        let y0 = ui.cursor().min;
                        let resp = interfaz::fila_parametro(ui, &p.etiqueta, &mut t, &p.unidad);
                        if resp.changed() {
                            let v = if p.tipo == "num" { texto_a_valor(&t) } else { json!(t) };
                            b.params.insert(p.nombre.clone(), v);
                            cambio = true;
                        }
                        let zona_etiqueta = Rect::from_min_size(y0, Vec2::new((ancho - 128.0 - 40.0 - 16.0).max(10.0), resp.rect.height()));
                        ui.interact(zona_etiqueta, ui.id().with(("ayuda_param", &p.nombre)), Sense::hover()).on_hover_text(texto_ayuda(p));
                    }
                }
            }
            if !ficha.params.is_empty() {
                ui.add(egui::Label::new(egui::RichText::new("Admite expresiones y variables del espacio de trabajo, como 2*pi*50 o Vdc/2.").size(11.0).color(pal.texto_2)).wrap());
            }
            let (puertos, _) = puertos_de(b, &fichas);
            if !puertos.is_empty() {
                ui.add_space(8.0);
                ui.horizontal_wrapped(|ui| {
                    ui.spacing_mut().item_spacing = Vec2::new(6.0, 6.0);
                    for q in &puertos {
                        let marca = if matches!(q.clase, Clase::E | Clase::E3) { "■" } else { "▸" };
                        interfaz::chip(ui, &format!("{marca} {}", q.nombre), false);
                    }
                });
            }
            ui.add_space(10.0);
            if !ficha.archivo.is_empty() && interfaz::boton(ui, interfaz::EstiloBoton::Secundario, Some(Icono::Codigo), "Ver y editar código", "", false).clicked() {
                c.abrir_codigo = Some((ficha.archivo.clone(), ficha.linea));
            }
            ui.add_space(6.0);
            ui.horizontal_wrapped(|ui| {
                if b.tipo == "subsistema" && interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Entrar", "", true).clicked() {
                    entrar = true;
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Duplicar", "", true).clicked() {
                    hacer = Some("duplicar");
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Borrar", "", true).clicked() {
                    hacer = Some("borrar");
                }
            });
            if !ficha.doc.is_empty() {
                ui.add_space(4.0);
                egui::CollapsingHeader::new(egui::RichText::new("Ecuaciones").size(12.0).color(pal.texto_2)).id_salt("ecuaciones").show(ui, |ui| {
                    ui.label(egui::RichText::new(&ficha.doc).family(egui::FontFamily::Monospace).size(12.0));
                });
            }
        }
        if cambio {
            // Los puertos pueden cambiar con el parámetro: se quitan conexiones huérfanas
            let fichas = self.fichas.clone();
            let s = self.sistema();
            let nombres: HashMap<String, Vec<String>> = s.bloques.iter().map(|b| (b.id.clone(), puertos_de(b, &fichas).0.into_iter().map(|q| q.nombre).collect())).collect();
            s.conexiones.retain(|c| nombres.get(&c.de.0).is_some_and(|n| n.contains(&c.de.1)) && nombres.get(&c.a.0).is_some_and(|n| n.contains(&c.a.1)));
        }
        if entrar {
            self.ruta.push(id.to_string());
            self.sel.clear();
            self.centrar = true;
        }
        match hacer {
            Some("duplicar") => self.duplicar(),
            Some("borrar") => self.borrar_seleccion(),
            _ => {}
        }
    }

    /// Un osciloscopio por columna (hasta tres a lo ancho; con más, desplazamiento horizontal), con su
    /// leyenda y el menú de exportación.
    fn osciloscopios(&mut self, ui: &mut egui::Ui, c: &mut Compartido) {
        let pal = tema::p();
        if self.resultado.is_empty() {
            if self.error.is_some() {
                ui.label(egui::RichText::new("La simulación terminó con error: el detalle está en Diagnóstico.").color(pal.falla));
            } else if interfaz::estado_vacio(ui, "Simula el modelo (F5) para ver los osciloscopios.", "Simular") {
                self.pedido = Some(Pedido::Simular);
            }
            return;
        }
        let hueco = 24.0;
        let visibles = self.resultado.len().min(3) as f32;
        let ancho = ((ui.available_width() - hueco * (visibles - 1.0)) / visibles).max(160.0);
        let alto = ui.available_height();
        egui::ScrollArea::horizontal().id_salt("scroll_osciloscopios").auto_shrink([false, false]).show(ui, |ui| {
            ui.horizontal_top(|ui| {
                ui.spacing_mut().item_spacing.x = 0.0;
                for (i, (nombre, figura)) in self.resultado.iter_mut().enumerate() {
                    if i > 0 {
                        let (r, _) = ui.allocate_exact_size(Vec2::new(hueco, alto), Sense::hover());
                        ui.painter().line_segment([r.center_top(), r.center_bottom()], Stroke::new(1.0_f32, pal.linea));
                    }
                    let Figura::D2(f) = figura else { continue };
                    ui.allocate_ui_with_layout(Vec2::new(ancho, alto), egui::Layout::top_down(egui::Align::Min), |ui| {
                        ui.set_width(ancho);
                        ui.spacing_mut().item_spacing.y = 2.0;
                        let mut accion = None;
                        ui.horizontal(|ui| {
                            ui.set_height(22.0);
                            ui.add(egui::Label::new(egui::RichText::new(nombre.as_str()).family(tema::semi()).size(13.0).color(pal.texto)).truncate());
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                ui.menu_button("Exportar", |ui| {
                                    for (texto, a) in [("PNG", grafica::Accion::Png(Rect::NOTHING)), ("SVG", grafica::Accion::Svg), ("CSV", grafica::Accion::Csv)] {
                                        if ui.button(texto).clicked() {
                                            accion = Some(a);
                                            ui.close();
                                        }
                                    }
                                });
                            });
                        });
                        let alto_graf = (alto - 54.0).max(50.0);
                        let zona = ui.available_rect_before_wrap();
                        if i == 0 {
                            self.rect_osc = Rect::from_min_size(zona.min, Vec2::new(ancho, alto_graf));
                        }
                        let desde_grafica = f.mostrar_con(ui, alto_graf, false, false);
                        accion = accion.or(desde_grafica);
                        egui::ScrollArea::horizontal().id_salt(("leyenda_osc", i)).auto_shrink([false, true]).show(ui, |ui| {
                            ui.horizontal(|ui| {
                                ui.spacing_mut().item_spacing.x = 6.0;
                                for (k, s) in f.series.iter_mut().enumerate() {
                                    let color = s.color.unwrap_or(pal.series[k % pal.series.len()]);
                                    ui.checkbox(&mut s.visible, "");
                                    let (r, _) = ui.allocate_exact_size(Vec2::new(12.0, 14.0), Sense::hover());
                                    ui.painter().line_segment([r.left_center(), r.right_center()], Stroke::new(2.0_f32, color));
                                    let n = if s.nombre.is_empty() { format!("serie {}", k + 1) } else { s.nombre.replace(": ", " · ") };
                                    ui.label(egui::RichText::new(n).size(12.0).color(pal.texto_2));
                                    ui.add_space(6.0);
                                }
                            });
                        });
                        if let Some(a) = accion {
                            let a = match a {
                                grafica::Accion::Png(r) if r == Rect::NOTHING => grafica::Accion::Png(Rect::from_min_size(zona.min, Vec2::new(ancho, alto_graf))),
                                a => a,
                            };
                            c.exportar(ui.ctx(), a, &Figura::D2(f.clone()));
                        }
                    });
                }
            });
        });
    }

    /// Fallas, alertas y lazos de la última simulación, cada uno con su punto y su texto.
    fn panel_diagnostico(&self, ui: &mut egui::Ui) {
        egui::ScrollArea::vertical().id_salt("scroll_diagnostico").auto_shrink([false, false]).show(ui, |ui| {
            let mut hay = false;
            if let Some(e) = &self.error {
                tema::estado(ui, tema::Nivel::Falla, e);
                hay = true;
            }
            for l in &self.lazos {
                tema::estado(ui, tema::Nivel::Falla, &format!("Lazo algebraico: {}", l.join(" ↔ ")));
                hay = true;
            }
            for a in &self.avisos {
                tema::estado(ui, tema::Nivel::Alerta, a);
                hay = true;
            }
            if !hay && !self.stats.is_empty() {
                tema::estado(ui, tema::Nivel::Ok, "Simulación completada sin avisos");
            } else if !hay {
                ui.label(egui::RichText::new("Simula el modelo para ver su diagnóstico.").small().color(tema::p().texto_2));
            }
        });
    }

    /// Mensajes de la última simulación: solver, estadísticas, avisos y errores.
    fn panel_consola(&self, ui: &mut egui::Ui) {
        let pal = tema::p();
        egui::ScrollArea::vertical().id_salt("scroll_mensajes").auto_shrink([false, false]).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 4.0;
            let mono = |ui: &mut egui::Ui, t: &str, color: Color32| {
                ui.label(egui::RichText::new(t).font(tema::fuente_mono(12.0)).color(color));
            };
            let Some(u) = &self.ultima else {
                ui.label(egui::RichText::new("Simula el modelo (F5) para ver sus mensajes.").color(pal.texto_2));
                return;
            };
            let nombre = self.archivo.as_ref().and_then(|a| a.file_stem()).map_or("diagrama sin guardar".to_string(), |n| n.to_string_lossy().to_string());
            mono(ui, &format!("» simular · {nombre}"), pal.texto);
            mono(ui, &format!("{} · {}", u.solver, u.paso), pal.texto_2);
            if !self.stats.is_empty() {
                mono(ui, &self.stats, pal.texto);
            }
            if let Some(e) = &self.error {
                mono(ui, e, pal.falla);
            }
            for a in &self.avisos {
                mono(ui, a, pal.alerta);
            }
            if self.error.is_none() && self.avisos.is_empty() {
                mono(ui, "sin avisos", pal.ok);
            }
            ui.add_space(6.0);
            ui.label(egui::RichText::new("La consola interactiva de Python está en el módulo Cálculo.").size(11.0).color(pal.texto_2));
        });
    }

    fn lienzo(&mut self, ui: &mut egui::Ui) {
        let (area, resp) = ui.allocate_exact_size(ui.available_size(), Sense::click_and_drag());
        self.area_lienzo = area;
        if self.centrar {
            self.ajustar_vista(area);
            self.centrar = false;
        }
        let p = ui.painter_at(area);
        p.rect_filled(area, 0.0, tema::p().fondo);
        let origen = area.min.to_vec2() + self.pan;
        let z = self.zoom;
        // Rejilla de puntos cada 16 px
        let paso = 16.0 * z;
        if paso > 6.0 {
            let c = tema::p().rejilla;
            let inicio_x = area.left() + (origen.x - area.left()).rem_euclid(paso);
            let inicio_y = area.top() + (origen.y - area.top()).rem_euclid(paso);
            let mut x = inicio_x;
            while x < area.right() {
                let mut y = inicio_y;
                while y < area.bottom() {
                    p.rect_filled(Rect::from_center_size(Pos2::new(x, y), Vec2::splat(1.5)), 0.0, c);
                    y += paso;
                }
                x += paso;
            }
        }
        let a_pantalla = |x: f32, y: f32| Pos2::new(origen.x + x * z, origen.y + y * z);
        let puntero = ui.input(|i| i.pointer.hover_pos());
        let fichas = self.fichas.clone();
        let r = self.ruta.clone();
        let s = nivel(&mut self.diagrama.sistema, &r);
        // Geometría de bloques y puertos
        let geom: Vec<(Rect, Vec<(PuertoD, Pos2)>)> = s
            .bloques
            .iter()
            .map(|b| {
                let (pu, alto) = puertos_de(b, &fichas);
                let rect = Rect::from_min_size(a_pantalla(b.x, b.y), Vec2::new(ANCHO, alto) * z);
                let con: Vec<(PuertoD, Pos2)> = pu
                    .into_iter()
                    .map(|q| {
                        let pos = rect.min + q.rel * z;
                        (q, pos)
                    })
                    .collect();
                (rect, con)
            })
            .collect();
        let ids: Vec<String> = s.bloques.iter().map(|b| b.id.clone()).collect();
        let conectados: HashSet<&(String, String)> = s.conexiones.iter().flat_map(|c| [&c.de, &c.a]).collect();
        let pos_puerto = |bid: &str, pn: &str| -> Option<(Pos2, Clase, bool)> {
            let i = ids.iter().position(|b| b == bid)?;
            geom[i].1.iter().find(|(q, _)| q.nombre == pn).map(|(q, pp)| (*pp, q.clase, q.izq))
        };
        // Bloques que forman un lazo algebraico en este nivel (un bloque de dentro marca su subsistema)
        let prefijo = if r.is_empty() { String::new() } else { format!("{}/", r.join("/")) };
        let mut en_lazo: HashSet<String> = HashSet::new();
        let mut nombres_lazo: Vec<String> = vec![];
        for lazo in &self.lazos {
            let mut aqui = vec![];
            for full in lazo {
                if let Some(resto) = full.strip_prefix(&prefijo) {
                    let id = resto.split('/').next().unwrap_or(resto).to_string();
                    if ids.contains(&id) && !aqui.contains(&id) {
                        aqui.push(id);
                    }
                }
            }
            if !aqui.is_empty() {
                let etiqueta = |id: &String| s.bloques.iter().find(|b| &b.id == id).map(|b| if b.nombre.is_empty() { fichas.get(&b.tipo).map(|f| f.nombre.clone()).unwrap_or(b.tipo.clone()) } else { b.nombre.clone() }).unwrap_or(id.clone());
                nombres_lazo.push(aqui.iter().take(3).map(etiqueta).collect::<Vec<_>>().join(" ↔ "));
                en_lazo.extend(aqui);
            }
        }
        // Hilos: eléctricos 2 px en ámbar, señales 1,5 px en azul; los de un lazo, discontinuos en FALLA
        let mut hilo_cercano = None;
        for (ci, con) in s.conexiones.iter().enumerate() {
            let (Some(a), Some(b)) = (pos_puerto(&con.de.0, &con.de.1), pos_puerto(&con.a.0, &con.a.1)) else { continue };
            let pts = if self.ordenar_cables { ortogonal(a.0, a.2, b.0, b.2, z) } else { curva(a.0, a.2, b.0, b.2, z) };
            let electrico = matches!(a.1, Clase::E | Clase::E3);
            let falla = en_lazo.contains(&con.de.0) && en_lazo.contains(&con.a.0);
            let mut trazo = tema::trazo_cable(electrico, falla);
            trazo.width *= z.clamp(0.7, 1.6);
            let elegido = self.sel_hilo == Some(ci);
            if let Some(pp) = puntero {
                if area.contains(pp) && pts.windows(2).any(|w| dist_seg(pp, w[0], w[1]) < 5.0) {
                    hilo_cercano = Some(ci);
                }
            }
            if elegido {
                p.add(Shape::line(pts.clone(), Stroke::new(trazo.width + 3.0, tema::p().acento.gamma_multiply(0.5))));
            }
            if falla {
                p.extend(Shape::dashed_line(&pts, trazo, 4.0, 3.0));
            } else if !electrico {
                p.extend(Shape::dashed_line(&pts, trazo, 5.0 * z.clamp(0.7, 1.6), 4.0 * z.clamp(0.7, 1.6)));
            } else if a.1 == Clase::E3 {
                // Trifásico: el mismo cable, con una línea central del color del fondo
                p.add(Shape::line(pts.clone(), Stroke::new(trazo.width * 1.6, trazo.color)));
                p.add(Shape::line(pts, Stroke::new(trazo.width * 0.5, tema::p().fondo)));
            } else {
                p.add(Shape::line(pts, trazo));
            }
        }
        // Bloques
        let pal = tema::p();
        let radio = tema::radio_ventana() as f32;
        let fuente = tema::fuente_semi((11.0 * z).max(6.5));
        let fuente_p = FontId::proportional((10.0 * z).max(6.0));
        let fuente_param = tema::fuente_mono((10.0 * z).max(6.0));
        for (i, b) in s.bloques.iter().enumerate() {
            let (rect, pu) = &geom[i];
            if !rect.intersects(area) {
                continue;
            }
            let fi = fichas.get(&b.tipo);
            let sel = self.sel.contains(&b.id);
            let falla = en_lazo.contains(&b.id);
            if sel {
                p.rect_filled(rect.expand(4.0), 0.0, pal.borde);
            }
            p.rect_filled(*rect, 0.0, pal.nodo);
            let (grosor, borde) = if falla {
                (1.0_f32, pal.falla)
            } else if sel {
                (2.0_f32, pal.acento)
            } else {
                (1.0_f32, pal.acento)
            };
            p.rect_stroke(*rect, 0.0, Stroke::new(grosor, borde), egui::StrokeKind::Inside);
            let nombre = if b.nombre.is_empty() { fi.map(|f| f.nombre.as_str()).unwrap_or(&b.tipo) } else { &b.nombre };
            let pin = p.with_clip_rect(rect.shrink(2.0));
            pin.text(rect.left_top() + Vec2::new(8.0 * z, 11.0 * z), Align2::LEFT_CENTER, nombre, fuente.clone(), pal.texto);
            if b.tipo == "subsistema" {
                pin.text(rect.right_top() + Vec2::new(-8.0 * z, 10.0 * z), Align2::RIGHT_CENTER, "⊞", fuente.clone(), pal.texto_2);
            }
            if z > 0.45 {
                let par = parametro_principal(b, fi);
                if !par.is_empty() {
                    pin.text(Pos2::new(rect.left() + 8.0 * z, rect.bottom() - 9.0 * z), Align2::LEFT_CENTER, par, fuente_param.clone(), pal.texto_3);
                }
            }
            for (q, pp) in pu {
                // Un puerto sin conectar se dibuja hueco
                let color = color_cable(q.clase);
                let (color_p, borde_p) = if conectados.contains(&(b.id.clone(), q.nombre.clone())) { (color, Stroke::NONE) } else { (pal.nodo, Stroke::new(1.5 * z.clamp(0.6, 1.4), color)) };
                let t = 5.0 * z;
                match q.clase {
                    Clase::E => {
                        p.rect(Rect::from_center_size(*pp, Vec2::splat(t * 1.6)), 0.0, color_p, borde_p, egui::StrokeKind::Inside);
                    }
                    Clase::E3 => {
                        p.rect(Rect::from_center_size(*pp, Vec2::new(t * 1.6, t * 2.2)), 0.0, color_p, borde_p, egui::StrokeKind::Inside);
                        let franja = if borde_p.is_empty() { pal.nodo } else { color };
                        p.line_segment([*pp + Vec2::new(-t * 0.8, 0.0), *pp + Vec2::new(t * 0.8, 0.0)], Stroke::new(1.0_f32, franja));
                    }
                    Clase::Entrada => {
                        p.add(Shape::convex_polygon(vec![*pp + Vec2::new(-t * 0.5, -t), *pp + Vec2::new(t, 0.0), *pp + Vec2::new(-t * 0.5, t)], color_p, borde_p));
                    }
                    Clase::Salida => {
                        p.add(Shape::convex_polygon(vec![*pp + Vec2::new(-t, -t), *pp + Vec2::new(t * 0.5, 0.0), *pp + Vec2::new(-t, t)], color_p, borde_p));
                    }
                }
                if z > 0.4 {
                    let (al, d) = if q.izq { (Align2::LEFT_CENTER, 8.0 * z) } else { (Align2::RIGHT_CENTER, -8.0 * z) };
                    p.text(*pp + Vec2::new(d, 0.0), al, q.nombre.replace('_', " "), fuente_p.clone(), tema::p().texto_2);
                }
            }
        }
        // Puertos bajo el puntero
        let puerto_en = |pp: Pos2| -> Option<(String, String, Clase)> {
            let mut mejor = None;
            let mut d = 10.0f32.max(9.0 * z);
            for (i, bid) in ids.iter().enumerate() {
                for (q, pos) in &geom[i].1 {
                    let dd = pos.distance(pp);
                    if dd < d {
                        d = dd;
                        mejor = Some((bid.clone(), q.nombre.clone(), q.clase));
                    }
                }
            }
            mejor
        };
        let bloque_en = |pp: Pos2| -> Option<usize> { (0..ids.len()).rev().find(|&i| geom[i].0.contains(pp)) };
        if let Some(pp) = puntero.filter(|q| area.contains(*q)) {
            if let Some((_, _, cl)) = puerto_en(pp) {
                p.circle_stroke(pp, 7.0, Stroke::new(1.5_f32, color_cable(cl)));
            }
        }
        // Etiqueta de lazo algebraico, arriba a la izquierda del lienzo
        let mut y_et = area.top() + 10.0;
        for n in &nombres_lazo {
            let texto = format!("LAZO ALGEBRAICO · {n}");
            let gal = ui.painter().layout_no_wrap(texto, tema::fuente_semi(11.0), pal.falla);
            let caja = Rect::from_min_size(Pos2::new(area.left() + 10.0, y_et), gal.size() + Vec2::new(26.0, 10.0));
            p.rect(caja, radio, pal.falla_fondo, Stroke::new(1.0_f32, pal.falla), egui::StrokeKind::Inside);
            tema::cuadrado(&p, Pos2::new(caja.left() + 10.0, caja.center().y), pal.falla);
            p.galley(Pos2::new(caja.left() + 19.0, caja.top() + 5.0), gal, pal.falla);
            y_et += caja.height() + 6.0;
        }

        // ---------------------------------------- interacción
        let shift = ui.input(|i| i.modifiers.shift);
        let boton_sec = ui.input(|i| i.pointer.secondary_down() || i.pointer.middle_down());
        let mut accion_hilo: Option<Conexion> = None;
        let mut mover: Vec<(String, Vec2)> = vec![];
        let mut entrar: Option<String> = None;
        if resp.double_clicked() {
            if let Some(pp) = resp.interact_pointer_pos() {
                if let Some(i) = bloque_en(pp) {
                    if s.bloques[i].tipo == "subsistema" {
                        entrar = Some(s.bloques[i].id.clone());
                    }
                } else if hilo_cercano.is_none() && !fichas.is_empty() {
                    self.punto_insercion = Some((pp - area.min - self.pan) / z);
                }
            }
        }
        if resp.drag_started() {
            if let Some(pp) = resp.interact_pointer_pos() {
                if boton_sec {
                    self.arrastre = Arrastre::Lienzo;
                } else if let Some((bid, pn, cl)) = puerto_en(pp) {
                    self.arrastre = Arrastre::Hilo { bloque: bid, puerto: pn, clase: cl, inicio: pp };
                } else if let Some(i) = bloque_en(pp) {
                    let id = s.bloques[i].id.clone();
                    if !self.sel.contains(&id) {
                        if !shift {
                            self.sel.clear();
                        }
                        self.sel.insert(id);
                    }
                    let actual = (pp.to_vec2() - area.min.to_vec2() - self.pan) / z;
                    let m: Vec<(String, Vec2)> = s.bloques.iter().filter(|b| self.sel.contains(&b.id)).map(|b| (b.id.clone(), Vec2::new(b.x, b.y) - actual)).collect();
                    self.arrastre = Arrastre::Mover(m);
                    self.sel_hilo = None;
                } else {
                    if !shift {
                        self.sel.clear();
                    }
                    self.sel_hilo = None;
                    self.arrastre = Arrastre::Seleccion(pp);
                }
            }
        }
        if resp.clicked() {
            if let Some(pp) = resp.interact_pointer_pos() {
                if let Some(i) = bloque_en(pp) {
                    let id = s.bloques[i].id.clone();
                    if shift {
                        if !self.sel.remove(&id) {
                            self.sel.insert(id);
                        }
                    } else {
                        self.sel.clear();
                        self.sel.insert(id);
                    }
                    self.sel_hilo = None;
                } else {
                    self.sel.clear();
                    self.sel_hilo = hilo_cercano;
                }
            }
        }
        let mut pan_d = Vec2::ZERO;
        match &self.arrastre {
            Arrastre::Mover(m) if resp.dragged() => {
                if let Some(pp) = resp.interact_pointer_pos() {
                    let actual = (pp.to_vec2() - area.min.to_vec2() - self.pan) / z;
                    mover = m.iter().map(|(id, off)| (id.clone(), a_rejilla(actual + *off))).collect();
                }
            }
            Arrastre::Lienzo if resp.dragged() => pan_d = resp.drag_delta(),
            Arrastre::Hilo { clase, inicio, .. } if resp.dragged() => {
                if let Some(pp) = resp.interact_pointer_pos() {
                    let (a_izq, b_izq) = (*clase == Clase::Entrada, *clase != Clase::Entrada);
                    let pts = if self.ordenar_cables { ortogonal(*inicio, a_izq, pp, b_izq, z) } else { curva(*inicio, a_izq, pp, b_izq, z) };
                    p.add(Shape::line(pts, tema::trazo_cable(matches!(clase, Clase::E | Clase::E3), false)));
                }
            }
            Arrastre::Seleccion(a) if resp.dragged() => {
                if let Some(pp) = resp.interact_pointer_pos() {
                    let r2 = Rect::from_two_pos(*a, pp);
                    p.rect(r2, 2.0, tema::p().acento.gamma_multiply(0.08), Stroke::new(1.0_f32, tema::p().acento), egui::StrokeKind::Middle);
                    self.sel.clear();
                    for (i, bid) in ids.iter().enumerate() {
                        if r2.intersects(geom[i].0) {
                            self.sel.insert(bid.clone());
                        }
                    }
                }
            }
            _ => {}
        }
        if resp.drag_stopped() {
            if let Arrastre::Hilo { bloque, puerto, clase, .. } = &self.arrastre {
                if let Some(pp) = resp.interact_pointer_pos().or(puntero) {
                    if let Some((bb, pb, cl2)) = puerto_en(pp) {
                        if ids.contains(bloque) && !(bb == *bloque && pb == *puerto) {
                            let c = match (*clase, cl2) {
                                (Clase::Salida, Clase::Entrada) => Some(Conexion { de: (bloque.clone(), puerto.clone()), a: (bb, pb) }),
                                (Clase::Entrada, Clase::Salida) => Some(Conexion { de: (bb, pb), a: (bloque.clone(), puerto.clone()) }),
                                (Clase::E, Clase::E) | (Clase::E3, Clase::E3) => Some(Conexion { de: (bloque.clone(), puerto.clone()), a: (bb, pb) }),
                                _ => None,
                            };
                            accion_hilo = c;
                        }
                    }
                }
            }
            self.arrastre = Arrastre::Nada;
        }
        // Clase del destino, calculada antes de modificar el sistema
        let destino = accion_hilo.as_ref().and_then(|con| {
            ids.iter().position(|b| *b == con.a.0).and_then(|i| geom[i].1.iter().find(|(q, _)| q.nombre == con.a.1).map(|(q, _)| q.clase))
        });
        // Un bloque borrado o deshecho a mitad del arrastre ya no está
        for (id, q) in mover {
            if let Some(b) = s.bloques.iter_mut().find(|b| b.id == id) {
                (b.x, b.y) = (q.x, q.y);
            }
        }
        if let Some(con) = accion_hilo {
            // Una entrada de señal solo admite una fuente: el hilo nuevo reemplaza al anterior
            if destino == Some(Clase::Entrada) {
                s.conexiones.retain(|c| c.a != con.a);
            }
            if !s.conexiones.contains(&con) {
                s.conexiones.push(con);
            }
        }
        let vacio = s.bloques.is_empty();
        self.pan += pan_d;
        if resp.hovered() {
            let (scroll, zoom_d) = ui.input(|i| (i.smooth_scroll_delta, i.zoom_delta()));
            if zoom_d != 1.0 {
                if let Some(pp) = puntero {
                    let antes = (pp.to_vec2() - area.min.to_vec2() - self.pan) / self.zoom;
                    self.zoom = (self.zoom * zoom_d).clamp(0.2, 2.5);
                    self.pan = pp.to_vec2() - area.min.to_vec2() - antes * self.zoom;
                }
            } else if scroll != Vec2::ZERO {
                self.pan += scroll;
            }
            // La rueda ya la usó el lienzo: la página que lo contiene no debe desplazarse también
            interfaz::consumir_rueda(ui);
        }
        if let Some(e) = entrar {
            self.ruta.push(e);
            self.sel.clear();
            self.centrar = true;
        }
        // Bloque nuevo arrastrado desde la paleta
        if let Some(tipo) = self.nuevo.clone() {
            if let Some(pp) = puntero {
                let capa = ui.ctx().layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("fantasma")));
                let r = Rect::from_center_size(pp, Vec2::new(ANCHO, 46.0) * self.zoom);
                capa.rect(r, tema::radio_ventana() as f32, tema::p().nodo, Stroke::new(1.5_f32, tema::p().acento), egui::StrokeKind::Middle);
                capa.text(r.center(), Align2::CENTER_CENTER, fichas.get(&tipo).map(|f| f.nombre.as_str()).unwrap_or(&tipo), FontId::proportional(12.0), tema::p().texto);
            }
            if ui.input(|i| i.pointer.any_released()) {
                if let Some(pp) = puntero {
                    if area.contains(pp) {
                        self.agregar(&tipo, a_rejilla(self.a_diagrama(pp) - Vec2::new(ANCHO / 2.0, 23.0)));
                    }
                }
                self.nuevo = None;
            }
        }
        // Teclado
        if !ui.ctx().wants_keyboard_input() {
            let (bor, des, dup, gru, reh) = ui.input(|i| {
                (
                    i.key_pressed(egui::Key::Delete) || i.key_pressed(egui::Key::Backspace),
                    i.modifiers.command && !i.modifiers.shift && i.key_pressed(egui::Key::Z),
                    i.modifiers.command && i.key_pressed(egui::Key::D),
                    i.modifiers.command && i.key_pressed(egui::Key::G),
                    i.modifiers.command && i.modifiers.shift && i.key_pressed(egui::Key::Z),
                )
            });
            if bor {
                self.borrar_seleccion();
            }
            if des {
                self.deshacer_ya();
            }
            if reh {
                self.rehacer_ya();
            }
            if dup {
                self.duplicar();
            }
            if gru {
                self.agrupar();
            }
            // Con texto de una etiqueta seleccionado, Ctrl+C y Ctrl+X son de ese texto: egui lo copia al final del cuadro
            let texto_elegido = ui.ctx().plugin::<egui::text_selection::LabelSelectionState>().lock().has_selection();
            for ev in ui.input(|i| i.events.clone()) {
                match ev {
                    egui::Event::Copy | egui::Event::Cut if texto_elegido => {}
                    egui::Event::Copy | egui::Event::Cut => {
                        if let Some(t) = self.copiar() {
                            ui.ctx().copy_text(t);
                            if ev == egui::Event::Cut {
                                self.borrar_seleccion();
                            }
                        }
                    }
                    egui::Event::Paste(t) => {
                        let donde = puntero.filter(|q| area.contains(*q)).unwrap_or(area.center());
                        self.pegar(&t, self.a_diagrama(donde));
                    }
                    _ => {}
                }
            }
        }
        // Texto de ayuda con el lienzo vacío
        if vacio {
            p.text(area.center(), Align2::CENTER_CENTER, "Arrastra bloques desde la librería, haz doble clic para buscarlos o abre un ejemplo", FontId::proportional(16.0), tema::p().texto_2);
        } else {
            self.minimapa(ui, area);
        }
        self.superposicion(ui, area);
    }

    /// Minimapa de 140 × 84 px abajo a la derecha: los bloques del nivel y la vista actual.
    /// Un clic o un arrastre centra la vista en ese punto.
    fn minimapa(&mut self, ui: &mut egui::Ui, area: Rect) {
        let pal = tema::p();
        let caja = Rect::from_min_size(area.right_bottom() - Vec2::new(152.0, 96.0), Vec2::new(140.0, 84.0));
        if !area.contains_rect(caja.expand(4.0)) {
            return;
        }
        let fichas = &self.fichas;
        let s = nivel_ref(&self.diagrama.sistema, &self.ruta);
        let bloques: Vec<(Rect, Option<Color32>)> = s
            .bloques
            .iter()
            .map(|b| {
                let (pu, alto) = puertos_de(b, fichas);
                let franja = if pu.iter().any(|q| matches!(q.clase, Clase::E | Clase::E3)) { Some(pal.electrica) } else { fichas.get(&b.tipo).and_then(color_ficha) };
                (Rect::from_min_size(Pos2::new(b.x, b.y), Vec2::new(ANCHO, alto)), franja)
            })
            .collect();
        // La vista, en coordenadas del diagrama
        let vista = Rect::from_min_max((-self.pan / self.zoom).to_pos2(), ((area.size() - self.pan) / self.zoom).to_pos2());
        let mundo = bloques.iter().fold(vista, |m, (r, _)| m.union(*r));
        let dentro = caja.shrink(8.0);
        let k = (dentro.width() / mundo.width()).min(dentro.height() / mundo.height());
        let base = dentro.center() - mundo.center().to_vec2() * k;
        let a_mini = |q: Pos2| base + q.to_vec2() * k;
        let resp = ui.interact(caja, ui.id().with("minimapa"), Sense::click_and_drag());
        let p = ui.painter_at(caja.expand(1.0));
        p.rect(caja, 0.0, pal.panel.gamma_multiply(0.92), Stroke::new(1.0_f32, pal.borde), egui::StrokeKind::Inside);
        for (r, franja) in &bloques {
            let m = Rect::from_min_max(a_mini(r.min), a_mini(r.max));
            p.rect_filled(m, 1.0, franja.unwrap_or(pal.linea_fuerte).gamma_multiply(0.6));
        }
        p.rect_stroke(Rect::from_min_max(a_mini(vista.min), a_mini(vista.max)), 3.0, Stroke::new(1.0_f32, pal.acento.gamma_multiply(0.8)), egui::StrokeKind::Middle);
        if resp.is_pointer_button_down_on() {
            if let Some(pp) = resp.interact_pointer_pos() {
                let w = ((pp - base) / k).to_pos2();
                self.pan = area.size() / 2.0 - w.to_vec2() * self.zoom;
            }
        }
    }
}

/// Fila de 28 px del panel derecho: etiqueta gris a la izquierda y valor en monoespaciada a la derecha.
fn fila_dato(ui: &mut egui::Ui, etiqueta: &str, valor: &str) -> egui::Response {
    let pal = tema::p();
    let (r, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 28.0), Sense::click());
    ui.painter().text(r.left_center(), Align2::LEFT_CENTER, etiqueta, FontId::proportional(13.0), pal.texto_2);
    ui.painter().text(r.right_center(), Align2::RIGHT_CENTER, valor, tema::fuente_mono(13.0), pal.texto);
    resp
}

/// Línea horizontal con aire a ambos lados entre las secciones del panel derecho.
fn separador_panel(ui: &mut egui::Ui) {
    ui.add_space(8.0);
    let r = ui.allocate_exact_size(Vec2::new(ui.available_width(), 1.0), Sense::hover()).0;
    ui.painter().rect_filled(r, 0.0, tema::p().linea);
    ui.add_space(8.0);
}

/// Fila de parámetro de 36 px con la etiqueta a la izquierda y un selector a la derecha, alineado con las cajas de valor.
fn fila_con_selector(ui: &mut egui::Ui, etiqueta: &str, selector: impl FnOnce(&mut egui::Ui)) {
    ui.horizontal(|ui| {
        ui.set_height(36.0);
        ui.label(egui::RichText::new(etiqueta).size(13.0).color(tema::p().texto));
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            ui.add_space(48.0);
            selector(ui);
        });
    });
}

fn primera_linea(d: &str) -> String {
    d.lines().take(3).collect::<Vec<_>>().join("\n")
}

/// Texto a número si se puede; si no, se guarda la expresión tal cual.
pub fn texto_a_valor(t: &str) -> Value {
    match t.trim().parse::<f64>() {
        Ok(v) if v.is_finite() => json!(v),
        _ => json!(t),
    }
}

/// Curva suave entre dos puertos, para un trazo propio y fácil de seguir.
fn curva(a: Pos2, a_izq: bool, b: Pos2, b_izq: bool, z: f32) -> Vec<Pos2> {
    let dist = ((b.x - a.x).abs() * 0.5).max(30.0 * z).min(180.0 * z);
    let c1 = a + Vec2::new(if a_izq { -dist } else { dist }, 0.0);
    let c2 = b + Vec2::new(if b_izq { -dist } else { dist }, 0.0);
    (0..=28)
        .map(|i| {
            let t = i as f32 / 28.0;
            let u = 1.0 - t;
            Pos2::new(
                u * u * u * a.x + 3.0 * u * u * t * c1.x + 3.0 * u * t * t * c2.x + t * t * t * b.x,
                u * u * u * a.y + 3.0 * u * u * t * c1.y + 3.0 * u * t * t * c2.y + t * t * t * b.y,
            )
        })
        .collect()
}

fn dist_seg(p: Pos2, a: Pos2, b: Pos2) -> f32 {
    let ab = b - a;
    let t = ((p - a).dot(ab) / ab.length_sq().max(1e-6)).clamp(0.0, 1.0);
    (a + ab * t).distance(p)
}


/// Agrupa las fichas por categoría, para la página de referencia.
pub fn por_categoria(fichas: &HashMap<String, Ficha>) -> BTreeMap<String, Vec<Ficha>> {
    let mut m: BTreeMap<String, Vec<Ficha>> = BTreeMap::new();
    for f in fichas.values() {
        m.entry(f.categoria.clone()).or_default().push(f.clone());
    }
    for v in m.values_mut() {
        v.sort_by(|a, b| a.nombre.cmp(&b.nombre));
    }
    m
}


/// Ordena de forma estable un valor de diagrama: bloques por id y conexiones por extremos, en
/// todos los niveles. Las claves ya salen ordenadas (los mapas de serde_json son ordenados).
fn ordenar_canonico(v: &mut Value) {
    match v {
        Value::Object(m) => {
            if let Some(Value::Array(b)) = m.get_mut("bloques") {
                b.sort_by(|x, y| x["id"].as_str().unwrap_or("").cmp(y["id"].as_str().unwrap_or("")));
            }
            if let Some(Value::Array(c)) = m.get_mut("conexiones") {
                let clave = |x: &Value| format!("{}\u{1}{}\u{1}{}\u{1}{}", x["de"][0].as_str().unwrap_or(""), x["de"][1].as_str().unwrap_or(""), x["a"][0].as_str().unwrap_or(""), x["a"][1].as_str().unwrap_or(""));
                c.sort_by_key(clave);
            }
            for (_, x) in m.iter_mut() {
                ordenar_canonico(x);
            }
        }
        Value::Array(a) => {
            for x in a.iter_mut() {
                ordenar_canonico(x);
            }
        }
        _ => {}
    }
}

/// Texto JSON canónico de un diagrama: el mismo diagrama da siempre los mismos bytes.
pub fn json_canonico(d: &Diagrama) -> Result<String, String> {
    let mut v = serde_json::to_value(d).map_err(|e| e.to_string())?;
    ordenar_canonico(&mut v);
    let mut t = serde_json::to_string_pretty(&v).map_err(|e| e.to_string())?;
    t.push('\n');
    Ok(t)
}

/// Bloques y cables del nivel raíz con sus posiciones en el lienzo, para la vista previa de Inicio.
pub struct VistaPrevia {
    pub bloques: Vec<Rect>,
    /// Pares (origen, destino) como índices de `bloques`.
    pub cables: Vec<(usize, usize)>,
}

impl Editor {
    /// Rectángulos de los bloques del nivel raíz (con el alto nominal de un bloque) y sus conexiones.
    pub fn vista_previa(&self) -> VistaPrevia {
        const ALTO: f32 = 56.0;
        let s = &self.diagrama.sistema;
        let bloques = s.bloques.iter().map(|b| Rect::from_min_size(Pos2::new(b.x, b.y), Vec2::new(ANCHO, ALTO))).collect();
        let indice = |id: &str| s.bloques.iter().position(|b| b.id == id);
        let cables = s.conexiones.iter().filter_map(|c| Some((indice(&c.de.0)?, indice(&c.a.0)?))).collect();
        VistaPrevia { bloques, cables }
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use crate::motor::Mensaje;

    #[test]
    fn un_cable_ortogonal_hacia_atras_no_recorre_la_fila_de_sus_extremos() {
        // Salida a la derecha de un bloque e entrada a la izquierda de otro situado detrás, a la misma altura
        let (a, b) = (Pos2::new(300.0, 100.0), Pos2::new(100.0, 100.0));
        let pts = ortogonal(a, false, b, true, 1.0);
        assert_eq!((pts[0], *pts.last().unwrap()), (a, b));
        for w in pts.windows(2) {
            let horizontal = w[0].y == w[1].y;
            let largo = (w[0].x - w[1].x).abs();
            assert!(!(horizontal && w[0].y == 100.0 && largo > 20.0), "tramo largo sobre la fila: {w:?}");
        }
        // Cada tramo es horizontal o vertical
        assert!(pts.windows(2).all(|w| w[0].x == w[1].x || w[0].y == w[1].y));
    }

    #[test]
    fn abrir_un_diagrama_con_codigo_avisa_y_uno_sin_codigo_no() {
        let dir = std::env::temp_dir().join(format!("heliora_codigo_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let con = dir.join("con.json");
        let anidado = r#"{"id": "s", "tipo": "subsistema", "sistema": {"bloques": [{"id": "f", "tipo": "funcion_matlab"}], "conexiones": []}}"#;
        std::fs::write(&con, format!(r#"{{"sistema": {{"bloques": [{{"id": "a", "tipo": "funcion_python"}}, {anidado}], "conexiones": []}}}}"#)).unwrap();
        let sin = dir.join("sin.json");
        std::fs::write(&sin, r#"{"sistema": {"bloques": [{"id": "g", "tipo": "ganancia"}], "conexiones": []}}"#).unwrap();
        let mut e = Editor::nuevo();
        e.abrir_de(&con).unwrap();
        assert!(e.aviso_apertura.as_deref().is_some_and(|a| a.contains("2 bloque(s)") && a.contains("ejecutan código")), "{:?}", e.aviso_apertura);
        e.abrir_de(&sin).unwrap();
        assert!(e.aviso_apertura.is_none());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    /// Editor con a → b → c, de tipos sin ficha en el catálogo, y las posiciones dadas.
    fn editor_en_serie() -> Editor {
        let mut e = Editor::nuevo();
        e.diagrama.sistema = serde_json::from_value(json!({
            "bloques": [{"id": "a", "tipo": "t", "x": 0.0, "y": 0.0}, {"id": "b", "tipo": "t", "x": 200.0, "y": 0.0}, {"id": "c", "tipo": "funcion_python", "x": 400.0, "y": 0.0}],
            "conexiones": [{"de": ["a", "y"], "a": ["b", "u"]}, {"de": ["b", "y"], "a": ["c", "u"]}],
        })).unwrap();
        e
    }

    fn elegir(e: &mut Editor, ids: &[&str]) {
        e.sel = ids.iter().map(|s| s.to_string()).collect();
    }

    #[test]
    fn pegar_conserva_las_conexiones_internas_y_no_tapa_otros_bloques() {
        let mut e = editor_en_serie();
        elegir(&mut e, &["a", "b"]);
        let t = e.copiar().unwrap();
        e.pegar(&t, Vec2::new(500.0, 500.0));
        let s = &e.diagrama.sistema;
        assert_eq!((s.bloques.len(), s.conexiones.len()), (5, 3));
        // El hilo nuevo une las dos copias; el que iba de «b» a «c» no se copia
        let c = &s.conexiones[2];
        assert_eq!((&c.de.0, &c.a.0), (&s.bloques[3].id, &s.bloques[4].id));
        assert!(!["a", "b", "c"].contains(&s.bloques[3].id.as_str()));
        assert_eq!(s.bloques[4].x - s.bloques[3].x, 200.0);
        assert!((s.bloques[3].x + (200.0 + ANCHO) / 2.0 - 500.0).abs() <= 2.0);
        assert_eq!(e.sel, s.bloques[3..].iter().map(|b| b.id.clone()).collect());
        e.pegar(&t, Vec2::new(500.0, 500.0));
        let s = &e.diagrama.sistema;
        assert_eq!(s.bloques[5].x - s.bloques[3].x, 30.0);
        e.deshacer_ya();
        assert_eq!(e.diagrama.sistema.bloques.len(), 5);
        // Un texto cualquiera del portapapeles no cambia el diagrama ni gasta un paso de deshacer
        let pasos = e.deshacer.len();
        for t in ["hola", "{}", "[1, 2]", "3"] {
            e.pegar(t, Vec2::ZERO);
        }
        assert_eq!((e.diagrama.sistema.bloques.len(), e.deshacer.len()), (5, pasos));
        elegir(&mut e, &[]);
        assert!(e.copiar().is_none());
    }

    #[test]
    fn pegar_codigo_de_otro_origen_avisa_y_el_propio_no() {
        let mut e = editor_en_serie();
        elegir(&mut e, &["c"]);
        let t = e.copiar().unwrap();
        e.pegar(&t, Vec2::ZERO);
        assert!(e.aviso_apertura.is_none());
        let mut otra = Editor::nuevo();
        otra.pegar(&t, Vec2::ZERO);
        assert!(otra.aviso_apertura.is_some_and(|a| a.contains("pegado") && a.contains("1 bloque(s)")));
    }

    #[test]
    fn pegar_puertos_les_da_un_numero_libre() {
        let mut e = Editor::nuevo();
        e.agregar("entrada", Vec2::ZERO);
        let t = e.copiar().unwrap();
        e.pegar(&t, Vec2::ZERO);
        e.agregar("puerto_e", Vec2::ZERO);
        e.agregar("puerto_e3", Vec2::ZERO);
        e.duplicar();
        let n: Vec<i64> = e.diagrama.sistema.bloques.iter().map(numero_puerto).collect();
        // Los dos tipos de puerto eléctrico comparten los nombres e1, e2…
        assert_eq!(n, [1, 2, 1, 2, 3]);
        assert!(e.diagrama.sistema.bloques[1].nombre.ends_with(" 2"));
    }

    #[test]
    fn pegar_valores_desorbitados_no_bloquea_la_ventana() {
        let mut e = editor_en_serie();
        e.fijar_catalogo(&json!([{"tipo": "s", "nombre": "S", "categoria": "C", "puertos": {}, "puertos_dinamicos": {"param": "n", "modo": "valor", "prefijo": "u"}}]));
        e.pegar(r#"{"bloques": [{"id": "z", "tipo": "t", "x": 1e30, "y": 1e30}]}"#, Vec2::ZERO);
        assert_eq!(e.diagrama.sistema.bloques.len(), 3);
        e.pegar(r#"{"bloques": [{"id": "z", "tipo": "s", "params": {"n": 1e18}}]}"#, Vec2::ZERO);
        assert_eq!(e.diagrama.sistema.bloques.len(), 4);
        assert!(puertos_de(&e.diagrama.sistema.bloques[3], &e.fichas).0.len() == 1000);
    }

    #[test]
    fn dos_altas_seguidas_no_se_tapan() {
        let mut e = Editor::nuevo();
        e.agregar_al_centro("t");
        e.agregar_al_centro("t");
        let b = &e.diagrama.sistema.bloques;
        assert_eq!((b[1].x - b[0].x, b[1].y - b[0].y), (30.0, 30.0));
    }

    /// Cortar, borrar o deshacer sin soltar el ratón no debe mover otro bloque ni cerrar la ventana.
    #[test]
    fn cortar_a_mitad_de_un_arrastre_solo_quita_el_bloque() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let mut e = editor_en_serie();
        cuadros(&mut e, &ctx, vec![vec![]]);
        let desde = e.area_lienzo.min + e.pan + Vec2::new(ANCHO / 2.0, 20.0);
        let mover = |d: f32| egui::Event::PointerMoved(desde + Vec2::splat(d));
        let pulsar = egui::Event::PointerButton { pos: desde, button: egui::PointerButton::Primary, pressed: true, modifiers: Default::default() };
        cuadros(&mut e, &ctx, vec![vec![mover(0.0)], vec![pulsar], vec![mover(40.0)], vec![mover(60.0)]]);
        assert_eq!(e.diagrama.sistema.bloques[0].x, 20.0);
        cuadros(&mut e, &ctx, vec![vec![egui::Event::Cut], vec![mover(120.0)], vec![mover(160.0)]]);
        let x: Vec<(String, f32)> = e.diagrama.sistema.bloques.iter().map(|b| (b.id.clone(), b.x)).collect();
        assert_eq!(x, [("b".to_string(), 200.0), ("c".to_string(), 400.0)]);
    }

    /// Dibuja el lienzo una vez por cada grupo de eventos y devuelve lo último que se copió.
    fn cuadros(e: &mut Editor, ctx: &egui::Context, grupos: Vec<Vec<egui::Event>>) -> Option<String> {
        let mut copiado = None;
        for events in grupos {
            let entrada = egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1000.0, 700.0))), events, ..Default::default() };
            let r = ctx.run(entrada, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| e.lienzo(ui));
            });
            for c in r.platform_output.commands {
                if let egui::OutputCommand::CopyText(t) = c {
                    copiado = Some(t);
                }
            }
        }
        copiado
    }

    fn doble_clic(pos: Pos2) -> Vec<Vec<egui::Event>> {
        let boton = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
        vec![vec![egui::Event::PointerMoved(pos)], vec![boton(true)], vec![boton(false)], vec![boton(true)], vec![boton(false)]]
    }

    #[test]
    fn el_lienzo_atiende_el_doble_clic_y_el_portapapeles() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let mut e = editor_en_serie();
        e.fijar_catalogo(&json!([{"tipo": "t", "nombre": "T", "categoria": "C", "puertos": {"entradas": ["u"], "salidas": ["y"]}}]));
        cuadros(&mut e, &ctx, vec![vec![]]);
        // Sobre un bloque, el doble clic no busca; en un hueco, el bloque elegido va a ese punto
        let en_pantalla = |e: &Editor, q: Vec2| e.area_lienzo.min + e.pan + q * e.zoom;
        let bloque = en_pantalla(&e, Vec2::new(ANCHO / 2.0, 20.0));
        cuadros(&mut e, &ctx, doble_clic(bloque));
        assert!(e.punto_insercion.is_none());
        let hueco = en_pantalla(&e, Vec2::new(300.0, 300.0));
        // Un segundo de cuadros vacíos: pasado el plazo de los clics múltiples, se vuelve a contar desde uno
        cuadros(&mut e, &ctx, vec![vec![]; 60]);
        cuadros(&mut e, &ctx, doble_clic(hueco));
        assert!((e.punto_insercion.expect("punto") - Vec2::new(300.0, 300.0)).length() < 1.0);
        e.agregar_al_centro("t");
        let b = e.diagrama.sistema.bloques.last().unwrap();
        assert!((b.x + ANCHO / 2.0 - 300.0).abs() <= 2.0 && (b.y + 32.0 - 300.0).abs() <= 2.0, "{} {}", b.x, b.y);
        assert!(e.punto_insercion.is_none());
        elegir(&mut e, &["a", "b"]);
        let t = cuadros(&mut e, &ctx, vec![vec![egui::Event::Copy]]).expect("texto copiado");
        cuadros(&mut e, &ctx, vec![vec![egui::Event::Paste(t)]]);
        assert_eq!(e.diagrama.sistema.bloques.len(), 6);
        assert!(cuadros(&mut e, &ctx, vec![vec![egui::Event::Cut]]).is_some());
        assert_eq!(e.diagrama.sistema.bloques.len(), 4);
    }

    #[test]
    fn la_ayuda_de_un_parametro_llega_al_hover() {
        let fichas = fichas_desde(&json!([{"tipo": "t", "params": [{"nombre": "k", "etiqueta": "Ganancia", "ayuda": "Factor de escala"}, {"nombre": "j", "etiqueta": "Otro"}]}]));
        let p = &fichas[0].params;
        assert_eq!(p[0].ayuda, "Factor de escala");
        assert_eq!(texto_ayuda(&p[0]), "Ganancia\nFactor de escala");
        assert_eq!(texto_ayuda(&p[1]), "Otro");
    }

    #[test]
    fn abrir_un_json_que_no_es_diagrama_no_cambia_ni_el_archivo_ni_el_estado_guardado() {
        let dir = std::env::temp_dir().join(format!("heliora_abrir_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let mut e = Editor::nuevo();
        e.diagrama.nombre = "original".into();
        let bueno = dir.join("bueno.json");
        e.guardar_en(&bueno).unwrap();
        assert!(!e.sucio());
        let malo = dir.join("proyecto.json");
        std::fs::write(&malo, br#"{"formato": "heliora-proyecto/1", "sistema": 3}"#).unwrap();
        assert!(e.abrir_de(&malo).is_err());
        assert_eq!(e.archivo.as_deref(), Some(bueno.as_path()));
        assert_eq!(e.diagrama.nombre, "original");
        assert!(!e.sucio());
        e.diagrama.nombre = "editado".into();
        assert!(e.sucio());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// Espera la respuesta a una petición del motor real.
    fn esperar(m: &mut Motor, id: u64) -> Value {
        for _ in 0..6000 {
            for r in m.recibir() {
                if let Mensaje::Respuesta { id: i, ok, valor, error } = r {
                    if i == id {
                        assert!(ok, "el motor respondió con un error: {error}");
                        return valor;
                    }
                }
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        panic!("el motor no respondió");
    }

    fn valor_final(res: &Value, traza: usize) -> f64 {
        let y = res["figuras"][0]["trazas"][traza]["y"].as_array().expect("traza");
        y.last().and_then(|v| v.as_f64()).expect("número")
    }

    fn preparar() -> (Motor, Editor) {
        let mut m = Motor::iniciar();
        let id = m.llamar("catalogo", json!({}));
        let cat = esperar(&mut m, id);
        let mut e = Editor::nuevo();
        e.fijar_catalogo(&cat);
        (m, e)
    }

    fn ejemplo(m: &mut Motor, e: &mut Editor, clave: &str) {
        let id = m.llamar("ejemplo", json!({"clave": clave}));
        let v = esperar(m, id);
        e.cargar_valor(&v).unwrap();
    }

    fn simular(m: &mut Motor, e: &Editor) -> Value {
        let id = m.llamar("simular", json!({"diagrama": serde_json::to_value(&e.diagrama).unwrap()}));
        esperar(m, id)
    }

    /// Crear un subsistema con bloques eléctricos no debe cambiar el resultado.
    #[test]
    fn subsistema_electrico_conserva_el_resultado() {
        let (mut m, mut e) = preparar();
        ejemplo(&mut m, &mut e, "rc");
        let antes = valor_final(&simular(&mut m, &e), 0);
        e.sel = ["r", "c"].iter().map(|s| s.to_string()).collect();
        e.agrupar();
        assert!(e.diagrama.sistema.bloques.iter().any(|b| b.tipo == "subsistema"));
        let despues = valor_final(&simular(&mut m, &e), 0);
        assert!((antes - despues).abs() < 1e-6, "antes {antes}, después {despues}");
        // Sigue funcionando tras guardar y volver a leer el diagrama
        let t = serde_json::to_string(&e.diagrama).unwrap();
        let v: Value = serde_json::from_str(&t).unwrap();
        e.cargar_valor(&v).unwrap();
        assert!((valor_final(&simular(&mut m, &e), 0) - antes).abs() < 1e-6);
    }

    /// Lo mismo con señales que entran y salen, dentro de un lazo cerrado.
    #[test]
    fn subsistema_de_senales_y_edicion() {
        let (mut m, mut e) = preparar();
        ejemplo(&mut m, &mut e, "lazo");
        let antes = valor_final(&simular(&mut m, &e), 1);
        e.sel = ["s", "pi"].iter().map(|s| s.to_string()).collect();
        e.agrupar();
        let despues = valor_final(&simular(&mut m, &e), 1);
        assert!((antes - despues).abs() < 1e-3, "antes {antes}, después {despues}");
        // Añadir, duplicar y borrar; deshacer recupera el estado anterior
        let n = e.diagrama.sistema.bloques.len();
        e.agregar("ganancia", Vec2::new(10.0, 10.0));
        assert_eq!(e.diagrama.sistema.bloques.len(), n + 1);
        e.duplicar();
        assert_eq!(e.diagrama.sistema.bloques.len(), n + 2);
        e.borrar_seleccion();
        assert_eq!(e.diagrama.sistema.bloques.len(), n + 1);
        e.deshacer_ya();
        assert_eq!(e.diagrama.sistema.bloques.len(), n + 2);
    }

    /// Los puertos que dibuja la ventana existen en el motor, en todos los bloques.
    #[test]
    fn guardado_canonico_y_diff_minimo() {
        let (mut m, mut e) = preparar();
        ejemplo(&mut m, &mut e, "lazo");
        let a = json_canonico(&e.diagrama).unwrap();
        // Desordenar bloques y conexiones no cambia el texto
        e.diagrama.sistema.bloques.reverse();
        e.diagrama.sistema.conexiones.reverse();
        assert_eq!(a, json_canonico(&e.diagrama).unwrap());
        // Cambiar un parámetro cambia una sola línea
        let b = e.diagrama.sistema.bloques.iter_mut().find(|b| b.id == "pi").unwrap();
        b.params.insert("Kp".into(), json!(3.0));
        let c = json_canonico(&e.diagrama).unwrap();
        let distintas = a.lines().zip(c.lines()).filter(|(x, y)| x != y).count();
        assert_eq!(a.lines().count(), c.lines().count());
        assert_eq!(distintas, 1, "el cambio de un parámetro debe tocar una línea");
        // Guardar dos veces: ficheros idénticos byte a byte
        let dir = std::env::temp_dir();
        let (r1, r2) = (dir.join("heliora_canon_1.json"), dir.join("heliora_canon_2.json"));
        e.guardar_en(&r1).unwrap();
        e.guardar_en(&r2).unwrap();
        assert_eq!(std::fs::read(&r1).unwrap(), std::fs::read(&r2).unwrap());
    }

    #[test]
    fn linealizar_el_lazo() {
        let (mut m, mut e) = preparar();
        ejemplo(&mut m, &mut e, "lazo");
        let v = serde_json::to_value(&e.diagrama).unwrap();
        let id = m.llamar("linealizar", json!({"diagrama": v}));
        let r = esperar(&mut m, id);
        let den: Vec<f64> = r["den"].as_array().unwrap().iter().map(|x| x.as_f64().unwrap()).collect();
        for (a, b) in den.iter().zip([1.0, 2.0, 3.0, 1.0]) {
            assert!((a - b).abs() < 1e-6, "denominador {den:?}");
        }
        assert!(r["procedencia"]["sha256"].as_str().unwrap().len() == 64);
        assert!(r["informe"]["secciones"].as_array().unwrap().len() > 3);
    }

    #[test]
    fn puertos_dinamicos() {
        let (_m, e) = preparar();
        let mut params = Map::new();
        params.insert("signos".into(), json!("+-+"));
        let b = BloqueD { id: "x".into(), tipo: "suma".into(), x: 0.0, y: 0.0, nombre: String::new(), params, sistema: None };
        let (p, _) = puertos_de(&b, &e.fichas);
        assert_eq!(p.iter().filter(|q| q.clase == Clase::Entrada).count(), 3);
        assert_eq!(p.iter().filter(|q| q.clase == Clase::Salida).count(), 1);
    }
}
