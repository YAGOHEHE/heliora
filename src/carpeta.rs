//! Panel «Carpeta»: contenido de la carpeta actual de MATLAB, con navegación y filtro.
// Hasta que la ventana lo integre, el binario no usa estas piezas.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use crate::iconos::Icono;
use crate::ui::{self, EstadoNodo};

/// Intervalo mínimo entre dos listados automáticos de la carpeta.
const REFRESCO: Duration = Duration::from_secs(2);
const REFRESCO_MAXIMO: Duration = Duration::from_secs(30);

/// Clase de una entrada según su extensión.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Tipo {
    Carpeta,
    ScriptM,
    Mat,
    Otro,
}

/// Elemento de la carpeta.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entrada {
    pub nombre: String,
    pub ruta: PathBuf,
    pub tipo: Tipo,
    /// Tamaño en bytes; 0 en las carpetas.
    pub tam: u64,
}

/// Acción que el panel pide a la ventana.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AccionCarpeta {
    AbrirScript(PathBuf),
    CargarMat(PathBuf),
    Cambiar(PathBuf),
}

#[cfg(windows)]
fn es_oculto_del_sistema(meta: &std::fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    const FILE_ATTRIBUTE_HIDDEN: u32 = 0x2;
    meta.file_attributes() & FILE_ATTRIBUTE_HIDDEN != 0
}

#[cfg(not(windows))]
fn es_oculto_del_sistema(_: &std::fs::Metadata) -> bool {
    false
}

fn tipo_de(ruta: &Path, es_carpeta: bool) -> Tipo {
    if es_carpeta {
        return Tipo::Carpeta;
    }
    match ruta.extension().map(|e| e.to_string_lossy().to_lowercase()).as_deref() {
        Some("m") => Tipo::ScriptM,
        Some("mat") => Tipo::Mat,
        _ => Tipo::Otro,
    }
}

/// Lista una carpeta: primero las subcarpetas y luego los archivos, cada grupo por nombre sin
/// distinguir mayúsculas. Omite los ocultos y `__pycache__`.
///
/// Args:
///     ruta: carpeta a listar.
///
/// Returns:
///     Las entradas ordenadas, o el error de E/S si la carpeta no se puede leer.
pub fn listar(ruta: &Path) -> std::io::Result<Vec<Entrada>> {
    let mut entradas = Vec::new();
    for e in std::fs::read_dir(ruta)? {
        let e = e?;
        let nombre = e.file_name().to_string_lossy().into_owned();
        // Una entrada que desaparece entre el listado y la consulta se ignora.
        let Ok(meta) = e.metadata() else { continue };
        if nombre.starts_with('.') || nombre == "__pycache__" || es_oculto_del_sistema(&meta) {
            continue;
        }
        let ruta = e.path();
        let tipo = tipo_de(&ruta, meta.is_dir());
        let tam = if meta.is_dir() { 0 } else { meta.len() };
        entradas.push(Entrada { nombre, ruta, tipo, tam });
    }
    entradas.sort_by_key(|e| (e.tipo != Tipo::Carpeta, e.nombre.to_lowercase()));
    Ok(entradas)
}

/// Acción que corresponde a abrir (doble clic o Intro) una entrada.
pub fn accion_de(e: &Entrada) -> Option<AccionCarpeta> {
    match e.tipo {
        Tipo::Carpeta => Some(AccionCarpeta::Cambiar(e.ruta.clone())),
        Tipo::ScriptM => Some(AccionCarpeta::AbrirScript(e.ruta.clone())),
        Tipo::Mat => Some(AccionCarpeta::CargarMat(e.ruta.clone())),
        Tipo::Otro => None,
    }
}

/// Tamaño legible en B, KB o MB (base 1024).
pub fn formato_tam(bytes: u64) -> String {
    const KB: f64 = 1024.0;
    let b = bytes as f64;
    if b < KB {
        format!("{bytes} B")
    } else if b < KB * KB {
        format!("{:.1} KB", b / KB)
    } else {
        format!("{:.1} MB", b / (KB * KB))
    }
}

/// Recorta el texto por la izquierda para que ocupe como mucho `max` caracteres.
fn abreviar_izquierda(texto: &str, max: usize) -> String {
    let n = texto.chars().count();
    if n <= max {
        return texto.to_string();
    }
    let cola: String = texto.chars().skip(n - max.saturating_sub(1)).collect();
    format!("…{cola}")
}

fn icono_de(t: Tipo) -> Icono {
    match t {
        Tipo::Carpeta => Icono::Carpeta,
        Tipo::ScriptM => Icono::Codigo,
        Tipo::Mat => Icono::Datos,
        Tipo::Otro => Icono::Documento,
    }
}

/// Estado del panel «Carpeta».
pub struct PanelCarpeta {
    ruta: PathBuf,
    entradas: Vec<Entrada>,
    error: Option<String>,
    filtro: String,
    /// Ruta de la entrada seleccionada; sobrevive a los relistados aunque cambie el orden.
    seleccion: Option<PathBuf>,
    proximo_listado: Instant,
}

impl PanelCarpeta {
    /// Panel sobre el directorio de trabajo del proceso.
    pub fn nuevo() -> Self {
        let ruta = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
        let mut p = Self { ruta, entradas: Vec::new(), error: None, filtro: String::new(), seleccion: None, proximo_listado: Instant::now() };
        p.refrescar();
        p
    }

    /// Muestra otra carpeta; solo relista si la ruta cambia.
    pub fn fijar_ruta(&mut self, ruta: PathBuf) {
        if ruta != self.ruta {
            self.ruta = ruta;
            self.seleccion = None;
            self.refrescar();
        }
    }

    /// Vuelve a leer la carpeta actual.
    pub fn refrescar(&mut self) {
        let inicio = Instant::now();
        match listar(&self.ruta) {
            Ok(e) => {
                self.entradas = e;
                self.error = None;
            }
            Err(e) => {
                self.entradas.clear();
                self.error = Some(e.to_string());
            }
        }
        // El listado ocupa el hilo de la ventana: en una carpeta de red lenta se espacia para no pasar del 5 % del tiempo.
        self.proximo_listado = Instant::now() + (inicio.elapsed() * 20).clamp(REFRESCO, REFRESCO_MAXIMO);
    }

    #[cfg(test)]
    pub fn ruta(&self) -> &Path {
        &self.ruta
    }

    /// Dibuja el panel y devuelve la acción pedida por el usuario, si la hay.
    pub fn ui(&mut self, ui: &mut egui::Ui) -> Option<AccionCarpeta> {
        let pal = crate::tema::p();
        let mut accion = None;
        if Instant::now() >= self.proximo_listado {
            self.refrescar();
        }
        ui.ctx().request_repaint_after(REFRESCO);

        egui::Frame::new().inner_margin(egui::Margin { left: 12, right: 12, top: 8, bottom: 6 }).show(ui, |ui| {
            ui.horizontal(|ui| {
                let padre = self.ruta.parent().map(Path::to_path_buf);
                let sube = ui.add_enabled(padre.is_some(), egui::Button::new("..")).on_hover_text("Subir a la carpeta superior");
                if let (true, Some(p)) = (sube.clicked(), padre) {
                    accion = Some(AccionCarpeta::Cambiar(p));
                }
                if ui.button("Actualizar").on_hover_text("Volver a leer la carpeta").clicked() {
                    self.refrescar();
                }
            });
            let completa = self.ruta.to_string_lossy().into_owned();
            let max = (ui.available_width() / 7.0).max(8.0) as usize;
            ui.add(egui::Label::new(egui::RichText::new(abreviar_izquierda(&completa, max)).small().color(pal.texto_2)).truncate()).on_hover_text(completa);
        });

        let filtro_resp = egui::Frame::new()
            .inner_margin(egui::Margin { left: 12, right: 12, top: 0, bottom: 8 })
            .show(ui, |ui| ui.add(egui::TextEdit::singleline(&mut self.filtro).hint_text("Filtrar…").desired_width(f32::INFINITY).margin(egui::Margin::symmetric(8, 7))))
            .inner;
        crate::tema::separador(ui);

        if let Some(e) = &self.error {
            ui.add_space(8.0);
            ui.horizontal_wrapped(|ui| ui.colored_label(pal.falla, e));
            return accion;
        }

        let filtro = self.filtro.to_lowercase();
        let mut seleccionada = None;
        let mut abrir = None;
        let area = egui::ScrollArea::vertical().id_salt("lista_carpeta").auto_shrink([false, false]).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 0.0;
            for e in self.entradas.iter().filter(|e| filtro.is_empty() || e.nombre.to_lowercase().contains(&filtro)) {
                let tam = if e.tipo == Tipo::Carpeta { String::new() } else { formato_tam(e.tam) };
                let activa = self.seleccion.as_ref() == Some(&e.ruta);
                let (r, _) = ui::nodo_arbol(ui, 0, None, EstadoNodo::Ninguno, Some(icono_de(e.tipo)), &e.nombre, &tam, activa);
                if r.clicked() || r.double_clicked() {
                    seleccionada = Some(e.ruta.clone());
                }
                if r.double_clicked() {
                    abrir = accion_de(e);
                }
            }
        });
        if seleccionada.is_some() {
            self.seleccion = seleccionada;
        }

        // Intro actúa sobre la selección solo si ningún campo de texto tiene el foco.
        let intro = ui.input(|i| i.key_pressed(egui::Key::Enter)) && !filtro_resp.lost_focus() && ui.memory(|m| m.focused().is_none()) && ui.rect_contains_pointer(area.inner_rect);
        if intro && abrir.is_none() {
            abrir = self.entradas.iter().find(|e| self.seleccion.as_ref() == Some(&e.ruta)).and_then(accion_de);
        }
        accion.or(abrir)
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use std::fs;

    /// Carpeta temporal única que se borra al soltarla.
    struct Temporal(PathBuf);

    impl Temporal {
        fn nueva(nombre: &str) -> Self {
            let d = std::env::temp_dir().join(format!("heliora_carpeta_{nombre}_{}", std::process::id()));
            let _ = fs::remove_dir_all(&d);
            fs::create_dir_all(&d).unwrap();
            Self(d)
        }
    }

    impl Drop for Temporal {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn nombres(v: &[Entrada]) -> Vec<&str> {
        v.iter().map(|e| e.nombre.as_str()).collect()
    }

    #[test]
    fn lista_carpetas_primero_y_sin_distinguir_mayusculas() {
        let t = Temporal::nueva("orden");
        for d in ["zeta", "Alfa"] {
            fs::create_dir(t.0.join(d)).unwrap();
        }
        for f in ["b.txt", "A.txt", "c.m"] {
            fs::write(t.0.join(f), "x").unwrap();
        }
        let v = listar(&t.0).unwrap();
        assert_eq!(nombres(&v), ["Alfa", "zeta", "A.txt", "b.txt", "c.m"]);
    }

    #[test]
    fn omite_ocultos_y_pycache() {
        let t = Temporal::nueva("ocultos");
        fs::create_dir(t.0.join("__pycache__")).unwrap();
        fs::create_dir(t.0.join(".git")).unwrap();
        fs::write(t.0.join(".oculto"), "x").unwrap();
        fs::write(t.0.join("visible.m"), "x").unwrap();
        assert_eq!(nombres(&listar(&t.0).unwrap()), ["visible.m"]);
    }

    #[cfg(windows)]
    #[test]
    fn omite_el_atributo_oculto_de_windows() {
        let t = Temporal::nueva("atributo");
        fs::write(t.0.join("secreto.txt"), "x").unwrap();
        fs::write(t.0.join("normal.txt"), "x").unwrap();
        let ok = std::process::Command::new("attrib").arg("+h").arg(t.0.join("secreto.txt")).status().unwrap().success();
        assert!(ok);
        assert_eq!(nombres(&listar(&t.0).unwrap()), ["normal.txt"]);
    }

    #[test]
    fn tipos_por_extension_sin_distinguir_mayusculas() {
        let t = Temporal::nueva("tipos");
        fs::create_dir(t.0.join("sub")).unwrap();
        for f in ["a.m", "b.M", "c.mat", "d.MAT", "e.txt", "sin_extension"] {
            fs::write(t.0.join(f), "abc").unwrap();
        }
        let tipos: Vec<(String, Tipo)> = listar(&t.0).unwrap().into_iter().map(|e| (e.nombre, e.tipo)).collect();
        let de = |n: &str| tipos.iter().find(|(x, _)| x == n).unwrap().1;
        assert_eq!(de("sub"), Tipo::Carpeta);
        assert_eq!((de("a.m"), de("b.M")), (Tipo::ScriptM, Tipo::ScriptM));
        assert_eq!((de("c.mat"), de("d.MAT")), (Tipo::Mat, Tipo::Mat));
        assert_eq!((de("e.txt"), de("sin_extension")), (Tipo::Otro, Tipo::Otro));
    }

    #[test]
    fn el_tamano_es_el_del_archivo() {
        let t = Temporal::nueva("tam");
        fs::write(t.0.join("a.txt"), "12345").unwrap();
        assert_eq!(listar(&t.0).unwrap()[0].tam, 5);
    }

    #[test]
    fn carpeta_inexistente_da_error() {
        let t = Temporal::nueva("inexistente");
        assert!(listar(&t.0.join("no_existe")).is_err());
    }

    #[test]
    fn fijar_ruta_solo_relista_si_cambia() {
        let t = Temporal::nueva("fijar");
        let mut p = PanelCarpeta::nuevo();
        p.fijar_ruta(t.0.clone());
        assert!(p.entradas.is_empty());
        fs::write(t.0.join("nuevo.m"), "x").unwrap();
        p.fijar_ruta(t.0.clone());
        assert!(p.entradas.is_empty(), "la misma ruta no debe relistar");
        p.refrescar();
        assert_eq!(nombres(&p.entradas), ["nuevo.m"]);
        assert_eq!(p.ruta(), t.0);
    }

    #[test]
    fn ruta_ilegible_se_guarda_como_error() {
        let t = Temporal::nueva("error");
        let mut p = PanelCarpeta::nuevo();
        p.fijar_ruta(t.0.join("no_existe"));
        assert!(p.error.is_some() && p.entradas.is_empty());
    }

    #[test]
    fn formatos_de_tamano() {
        assert_eq!(formato_tam(0), "0 B");
        assert_eq!(formato_tam(1023), "1023 B");
        assert_eq!(formato_tam(1024), "1.0 KB");
        assert_eq!(formato_tam(1536), "1.5 KB");
        assert_eq!(formato_tam(1024 * 1024), "1.0 MB");
        assert_eq!(formato_tam(5 * 1024 * 1024 + 512 * 1024), "5.5 MB");
    }

    #[test]
    fn abrevia_por_la_izquierda() {
        assert_eq!(abreviar_izquierda("C:\\a\\b", 20), "C:\\a\\b");
        assert_eq!(abreviar_izquierda("C:\\proyectos\\planta", 8), "…\\planta");
    }

    #[test]
    fn la_accion_depende_del_tipo() {
        let e = |tipo| Entrada { nombre: "x".into(), ruta: PathBuf::from("x"), tipo, tam: 0 };
        assert_eq!(accion_de(&e(Tipo::Carpeta)), Some(AccionCarpeta::Cambiar("x".into())));
        assert_eq!(accion_de(&e(Tipo::ScriptM)), Some(AccionCarpeta::AbrirScript("x".into())));
        assert_eq!(accion_de(&e(Tipo::Mat)), Some(AccionCarpeta::CargarMat("x".into())));
        assert_eq!(accion_de(&e(Tipo::Otro)), None);
    }

    #[test]
    fn el_panel_se_dibuja_sin_errores() {
        let t = Temporal::nueva("dibujo");
        fs::create_dir(t.0.join("sub")).unwrap();
        fs::write(t.0.join("a.m"), "x").unwrap();
        fs::write(t.0.join("d.mat"), "x").unwrap();
        let ctx = egui::Context::default();
        crate::tema::aplicar(&ctx, crate::tema::Modo::Claro);
        crate::iconos::registrar(&ctx);
        let mut p = PanelCarpeta::nuevo();
        p.fijar_ruta(t.0.clone());
        let mut accion = None;
        let _ = ctx.run(egui::RawInput { screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, egui::Vec2::new(300.0, 500.0))), ..Default::default() }, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| accion = p.ui(ui));
        });
        assert_eq!(accion, None);
    }
}
