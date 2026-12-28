//! Módulo 1: consola interactiva, editor de scripts, variables y figuras.
use crate::app::{Compartido, Variable};
use crate::grafica::{self, Figura};
use crate::iconos::Icono;
use crate::editor_variables::{AccionVariable, EditorVariables, Vista};
use crate::motor::Motor;
use crate::perfil::Perfil;
use crate::ordenes::{prefijo_comun, Historial};
use crate::resaltado::{self, byte_de_caracter, caracter_de_byte};
use crate::tema;
use crate::ui as interfaz;
use egui::text::{LayoutJob, TextFormat};
use egui::text::{CCursor, CCursorRange};
use egui::{Align2, FontId, Id, Key, Modifiers, Pos2, Rect, Sense, Stroke, Vec2};
use serde_json::{json, Value};
use std::cell::Cell;
use std::collections::BTreeSet;
use std::ops::Range;
use std::path::{Path, PathBuf};

enum Linea {
    /// Orden ejecutada, con el aviso de su lenguaje delante (`>>` en MATLAB, `»` en Python).
    Orden(String),
    Salida(String),
    Error(String),
    /// Error situado en una línea de un archivo; la consola lo muestra como enlace al editor.
    ErrorEnArchivo(String, String, usize),
    Nota(String),
}

pub struct Guion {
    /// Identificador estable del script: el estado del editor (cursor, deshacer) va ligado a él y no a
    /// la posición de la pestaña, que cambia al cerrar otras.
    clave: u64,
    pub nombre: String,
    pub ruta: Option<PathBuf>,
    pub texto: String,
    pub sucio: bool,
    pub motor: bool,
    /// Líneas (desde 1) con punto de interrupción, referidas a `texto_de_puntos`.
    puntos: BTreeSet<usize>,
    texto_de_puntos: String,
}

impl Guion {
    /// Crea un script sin cambios pendientes con una clave nueva.
    fn nuevo(nombre: String, ruta: Option<PathBuf>, texto: String, motor: bool) -> Self {
        static CLAVES: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let clave = CLAVES.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        Guion { clave, nombre, ruta, texto, sucio: false, motor, puntos: BTreeSet::new(), texto_de_puntos: String::new() }
    }

    /// Puntos de interrupción situados en el texto actual: siguen a sus líneas cuando se edita.
    fn puntos(&mut self) -> &BTreeSet<usize> {
        if self.texto_de_puntos != self.texto {
            self.puntos = desplazar_puntos(&self.puntos, &self.texto_de_puntos, &self.texto);
            self.texto_de_puntos.clone_from(&self.texto);
        }
        &self.puntos
    }

    /// Pone o quita el punto de interrupción de una línea.
    fn alternar_punto(&mut self, linea: usize) {
        self.puntos();
        if !self.puntos.remove(&linea) {
            self.puntos.insert(linea);
        }
    }
}

/// Traslada los puntos de interrupción de un texto a otro que resulta de editarlo.
///
/// Se comparan las líneas comunes al principio y al final: los puntos de la parte final se desplazan con ella y los
/// de la parte cambiada conservan su línea si sigue existiendo.
fn desplazar_puntos(puntos: &BTreeSet<usize>, antes: &str, despues: &str) -> BTreeSet<usize> {
    let (a, d): (Vec<&str>, Vec<&str>) = (antes.split('\n').collect(), despues.split('\n').collect());
    let corta = a.len().min(d.len());
    let inicio = a.iter().zip(&d).take_while(|(x, y)| x == y).count();
    let fin = a.iter().rev().zip(d.iter().rev()).take(corta - inicio).take_while(|(x, y)| x == y).count();
    puntos
        .iter()
        .filter_map(|&p| match p {
            _ if p <= inicio => Some(p),
            _ if p > a.len() - fin => Some(p + d.len() - a.len()),
            _ => (p <= d.len() - fin).then_some(p),
        })
        .collect()
}

const OCUPADO: &str = "El motor está ocupado: repite la acción cuando termine la ejecución en curso.";
const EN_PARADA: &str = "Durante una parada no se puede borrar todo el espacio de trabajo.";

/// Fragmento de un script abierto que se envió a ejecutar.
struct Lanzado {
    clave: u64,
    /// Ruta con la que lo conoce el motor, aunque después se guarde con otro nombre.
    ruta: Option<String>,
    /// Líneas enviadas (desde 1) y texto completo del script en ese momento.
    lineas: Range<usize>,
    texto: String,
}

/// Ejecución detenida en un punto de interrupción.
struct Parada {
    /// Petición que sigue en curso en el motor.
    id: u64,
    /// Script abierto donde está la sentencia, si lo hay, y su línea (desde 1).
    clave: Option<u64>,
    linea: usize,
    descripcion: String,
}

/// Nombre con que se muestra un marco de la pila de llamadas: la función o, en un script, su archivo.
fn nombre_de_marco(m: &Value) -> String {
    let funcion = m["funcion"].as_str().filter(|f| !f.starts_with('<'));
    let archivo = m["ruta"].as_str().and_then(|r| Path::new(r).file_name()).map(|n| n.to_string_lossy().to_string());
    funcion.map(String::from).or(archivo).unwrap_or_else(|| "el código ejecutado".into())
}

/// Texto que sitúa una parada: función y línea, seguidas de las llamadas que llevan a ella.
fn describir_parada(pila: &[Value]) -> String {
    let marcos: Vec<String> = pila.iter().map(|m| format!("{}, línea {}", nombre_de_marco(m), m["linea"].as_u64().unwrap_or(0))).collect();
    format!("Detenido en {}", marcos.join(" ← "))
}

/// Candidatos de completado con Tab que la consola muestra bajo la entrada.
struct Candidatos {
    lista: Vec<String>,
    /// Caracteres donde empieza y termina la palabra que sustituye el candidato elegido.
    inicio: usize,
    fin: usize,
    elegido: usize,
}

/// Órdenes de la barra de búsqueda recogidas en un fotograma.
#[derive(Clone, Copy, Default)]
struct OrdenBusqueda {
    uno: bool,
    todos: bool,
    /// `Some(true)` avanza a la siguiente coincidencia y `Some(false)` retrocede.
    mover: Option<bool>,
    ir: bool,
}

/// Aplica las órdenes de la barra de búsqueda sobre el texto.
///
/// Las coincidencias se calculan con el patrón vigente al aplicar, no con el del principio del
/// fotograma, porque el campo de búsqueda puede haber cambiado entretanto.
///
/// Returns:
///     Si el texto cambió y la coincidencia que se selecciona, en bytes.
fn aplicar_busqueda(texto: &mut String, b: &mut Busqueda, orden: OrdenBusqueda) -> (bool, Option<Range<usize>>) {
    let mut coincidencias = resaltado::buscar(texto, &b.texto, b.mayusculas);
    let (mut modificado, mut ir) = (false, orden.ir);
    if orden.uno {
        if let Some(m) = coincidencias.get(b.actual.min(coincidencias.len().saturating_sub(1))).cloned() {
            let tras = m.start + b.reemplazo.len();
            texto.replace_range(m, &b.reemplazo);
            coincidencias = resaltado::buscar(texto, &b.texto, b.mayusculas);
            // Sigue tras lo insertado, que puede contener el patrón; al final vuelve a la primera.
            b.actual = coincidencias.iter().position(|c| c.start >= tras).unwrap_or(0);
            modificado = true;
            ir = true;
        }
    }
    if orden.todos && !coincidencias.is_empty() {
        *texto = resaltado::reemplazar_todo(texto, &b.texto, &b.reemplazo, b.mayusculas).0;
        coincidencias.clear();
        modificado = true;
    }
    let n = coincidencias.len();
    if let Some(adelante) = orden.mover.filter(|_| n > 0) {
        b.actual = if adelante { (b.actual + 1) % n } else { (b.actual + n - 1) % n };
        ir = true;
    }
    if !ir || n == 0 {
        return (modificado, None);
    }
    b.actual = b.actual.min(n - 1);
    (modificado, Some(coincidencias[b.actual].clone()))
}

/// Barra de búsqueda y reemplazo del editor.
#[derive(Default)]
struct Busqueda {
    texto: String,
    reemplazo: String,
    mayusculas: bool,
    con_reemplazo: bool,
    /// Coincidencia actual, por posición en la lista de coincidencias.
    actual: usize,
    enfocar: bool,
}

const FILAS_CANDIDATOS: usize = 8;
const ID_CONSOLA: &str = "entrada_consola";
const ID_LISTA_CANDIDATOS: &str = "candidatos_consola";
const ALTO_FILA_BUSQUEDA: f32 = 28.0;
const ID_BUSCAR: &str = "editor_buscar";
const ID_REEMPLAZAR: &str = "editor_reemplazar";

pub struct Calculo {
    historia: Vec<Linea>,
    entrada: String,
    hist_python: Historial,
    hist_matlab: Historial,
    candidatos: Option<Candidatos>,
    /// Petición `completar` en curso: entrada y cursor (en caracteres) con que se envió.
    id_completar: Option<(u64, String, usize)>,
    /// Posición del cursor de la entrada que se aplica en el siguiente fotograma.
    cursor_entrada: Option<usize>,
    pub guiones: Vec<Guion>,
    pub activo: usize,
    figuras: Vec<Figura>,
    fig_activa: usize,
    id_eval: Option<u64>,
    parada: Option<Parada>,
    lanzado: Option<Lanzado>,
    /// Scripts sin guardar de los que ya se ha avisado que sus puntos no se aplican.
    puntos_omitidos: BTreeSet<u64>,
    /// Línea (desde 1) del script activo que se deja a la vista sin mover el cursor.
    mostrar_linea: Option<usize>,
    id_ver: Option<(u64, String)>,
    id_asignar: Option<(u64, String)>,
    id_carpeta: Option<u64>,
    /// Carpeta actual del motor aún sin trasladar al panel Carpeta.
    pub carpeta_nueva: Option<String>,
    editor_variables: EditorVariables,
    perfil: Perfil,
    /// Línea (desde 1) del script activo que se desplaza y selecciona al abrirlo desde un error.
    ir_a_linea: Option<usize>,
    /// Rango de caracteres que el editor selecciona y deja a la vista en el siguiente fotograma.
    seleccionar: Option<Range<usize>>,
    busqueda: Option<Busqueda>,
    id_leer: Option<(u64, String, usize)>,
    id_guardar: Option<u64>,
    id_escribir: Option<(u64, PathBuf)>,
    escritura_fallida: bool,
    enfocar: bool,
    bajar: bool,
    /// Lenguaje de la consola; los scripts lo toman de su extensión.
    matlab: bool,
    pub aviso: String,
    /// Script con cambios sin guardar cuyo cierre espera confirmación
    cerrar_pendiente: Option<usize>,
    /// Variable seleccionada en la tabla, la que exporta la cinta
    seleccion: Option<String>,
    pide_importar: bool,
    pide_borrar: bool,
    pedido_figura: Option<grafica::Accion>,
}

const GUION_INICIAL: &str = "# Ejemplo: álgebra lineal, FFT, interpolación, optimización y gráficas.
# Pulsa «Ejecutar» o usa la consola. Están disponibles np, pd, linalg, optimize, interpolate,
# signal, stats, plot(), scatter(), bar(), hist(), surf(), plot3(), integrar(), cargar() y guardar().

A = np.array([[4.0, 1.0], [2.0, 3.0]])
b = np.array([1.0, 2.0])
x = linalg.solve(A, b)
autovalores = linalg.eigvals(A)
print('Solución de A·x = b:', x)
print('Autovalores:', autovalores)

# FFT de una señal con armónicos
fs = 2000.0
t = np.arange(0, 0.2, 1 / fs)
senal = np.sin(2 * np.pi * 50 * t) + 0.2 * np.sin(2 * np.pi * 250 * t)
espectro = np.abs(np.fft.rfft(senal)) * 2 / t.size
frec = np.fft.rfftfreq(t.size, 1 / fs)
plot(frec, espectro, 'Espectro', titulo='FFT de una señal con 5.º armónico', xlabel='Hz', ylabel='Amplitud')

# Interpolación y optimización
xs = np.linspace(0, 10, 11)
spline = interpolate.CubicSpline(xs, np.sin(xs))
fino = np.linspace(0, 10, 300)
plot(fino, spline(fino), 'Spline', titulo='Interpolación cúbica', xlabel='x', ylabel='y')
scatter(xs, np.sin(xs), 'Datos', nueva=False)
mejor = optimize.minimize_scalar(lambda v: (v - 2) ** 2 + 1)
print('Mínimo en', mejor.x)

# Superficie 3D
X, Y = np.meshgrid(np.linspace(-3, 3, 50), np.linspace(-3, 3, 50))
surf(X, Y, np.sin(X) * np.cos(Y), 'Superficie')
";

impl Calculo {
    /// Cinta de Cálculo: script, ejecución, espacio de trabajo y figuras.
    ///
    /// Las acciones que necesitan el estado compartido (importar, borrar, exportar figuras) quedan
    /// pedidas y las atiende `ui`.
    pub fn cinta(&mut self, ui: &mut egui::Ui, motor: &mut Motor) {
        interfaz::grupo_cinta(ui, "Script", |ui| {
            if interfaz::boton_cinta(ui, Icono::NuevoDocumento, "Nuevo script", false).clicked() {
                self.nuevo_guion();
            }
            match interfaz::columna_cinta(ui, &[(Icono::Abrir, "Abrir", true), (Icono::Guardar, "Guardar", true), (Icono::GuardarComo, "Guardar como", true)]) {
                Some(0) => self.abrir_guion(),
                Some(1) => self.guardar_guion(motor),
                Some(2) => self.guardar_guion_como(motor),
                _ => {}
            }
        });
        interfaz::grupo_cinta(ui, "Ejecutar", |ui| {
            if interfaz::boton_cinta(ui, Icono::Simular, "Ejecutar F5", false).clicked() {
                self.correr_guion(motor);
            }
            let perfilable = self.id_eval.is_none() && self.parada.is_none() && self.guiones.get(self.activo).is_some_and(|g| es_matlab(&g.nombre));
            if let Some(0) = interfaz::columna_cinta(ui, &[(Icono::Histograma, "Perfilar", perfilable)]) {
                self.perfilar_guion(motor);
            }
        });
        interfaz::grupo_cinta(ui, "Espacio de trabajo", |ui| {
            if interfaz::boton_cinta(ui, Icono::Importar, "Importar datos", false).clicked() {
                self.pide_importar = true;
            }
            let con_seleccion = self.seleccion.is_some();
            match interfaz::columna_cinta(ui, &[(Icono::Descargar, "Exportar variable", con_seleccion), (Icono::Borrar, "Borrar todo", true)]) {
                Some(0) => {
                    if let Some(nombre) = self.seleccion.clone() {
                        Calculo::exportar_variable(motor, &nombre);
                    }
                }
                Some(1) => self.pide_borrar = true,
                _ => {}
            }
        });
        interfaz::grupo_cinta(ui, "Figuras", |ui| {
            let exportable = self.figura_activa_exportable();
            match interfaz::columna_cinta(ui, &[(Icono::Imagen, "Exportar PNG", exportable), (Icono::Imagen, "Exportar SVG", exportable)]) {
                Some(0) => self.pedido_figura = Some(grafica::Accion::Png(Rect::NOTHING)),
                Some(1) => self.pedido_figura = Some(grafica::Accion::Svg),
                _ => {}
            }
        });
    }

    pub fn nuevo() -> Calculo {
        Calculo {
            historia: vec![Linea::Nota("Consola de Python con NumPy y SciPy. Escribe una expresión y pulsa Intro.".into())],
            entrada: String::new(),
            hist_python: Historial::nuevo(),
            hist_matlab: Historial::nuevo(),
            candidatos: None,
            id_completar: None,
            cursor_entrada: None,
            guiones: vec![Guion::nuevo("ejemplo.py".into(), None, GUION_INICIAL.into(), false)],
            activo: 0,
            figuras: vec![],
            fig_activa: 0,
            id_eval: None,
            parada: None,
            lanzado: None,
            puntos_omitidos: BTreeSet::new(),
            mostrar_linea: None,
            id_ver: None,
            id_asignar: None,
            id_carpeta: None,
            carpeta_nueva: None,
            editor_variables: EditorVariables::default(),
            perfil: Perfil::default(),
            ir_a_linea: None,
            seleccionar: None,
            busqueda: None,
            id_leer: None,
            id_guardar: None,
            id_escribir: None,
            escritura_fallida: false,
            cerrar_pendiente: None,
            seleccion: None,
            pide_importar: false,
            pide_borrar: false,
            matlab: false,
            pedido_figura: None,
            enfocar: false,
            bajar: false,
            aviso: String::new(),
        }
    }

    /// Sustituye los guiones abiertos por los de un proyecto; sin ninguno, vuelve al guion de ejemplo.
    pub fn fijar_guiones(&mut self, guiones: Vec<Guion>) {
        self.guiones = if guiones.is_empty() { Calculo::nuevo().guiones } else { guiones };
        self.activo = 0;
        self.aviso.clear();
        self.editor_variables.caducar();
    }

    /// Pregunta al motor por su carpeta actual.
    pub fn pedir_carpeta(&mut self, motor: &mut Motor) {
        self.id_carpeta = Some(motor.llamar("carpeta", json!({})));
    }

    fn recibir_carpeta(&mut self, v: &Value) {
        if let Some(c) = v["carpeta"].as_str().filter(|c| !c.is_empty()) {
            self.carpeta_nueva = Some(c.to_string());
        }
    }

    /// Abre un script por su ruta, sin diálogo, y lo activa; si ya está abierto solo lo activa. Con `linea`
    /// (desde 1) el editor se desplaza a ella.
    pub fn abrir_ruta(&mut self, ruta: &Path, linea: Option<usize>) {
        match self.guiones.iter().position(|g| g.ruta.as_deref().is_some_and(|r| misma_ruta(r, ruta))) {
            Some(i) => self.activo = i,
            None => match std::fs::read_to_string(ruta) {
                Ok(texto) => {
                    let nombre = ruta.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
                    self.guiones.push(Guion::nuevo(nombre, Some(ruta.to_path_buf()), texto, false));
                    self.activo = self.guiones.len() - 1;
                }
                Err(e) => {
                    self.aviso = format!("No se abrió {}: {e}", ruta.display());
                    return;
                }
            },
        }
        self.ir_a_linea = linea;
    }

    pub fn abrir_codigo(&mut self, motor: &mut Motor, ruta: String, linea: usize) {
        if let Some(i) = self.guiones.iter().position(|g| g.ruta.as_deref().is_some_and(|r| misma_ruta(r, Path::new(&ruta)))) {
            self.activo = i;
            return;
        }
        self.id_leer = Some((motor.llamar("leer_archivo", json!({"ruta": ruta})), ruta, linea));
    }

    /// Traslada a la consola, las figuras y las variables lo que ha producido una ejecución.
    fn recibir_ejecucion(&mut self, v: &Value, c: &mut Compartido) {
        if v["limpiar"].as_bool() == Some(true) {
            self.historia.clear();
        }
        self.recibir_carpeta(v);
        let s = v["salida"].as_str().unwrap_or("");
        if !s.is_empty() {
            self.historia.push(Linea::Salida(s.trim_end().to_string()));
        }
        if let Some(r) = v["resultado"].as_str() {
            self.historia.push(Linea::Salida(r.to_string()));
        }
        if let Some(e) = v["error"].as_str() {
            self.historia.push(error_de(e, v));
        }
        let nuevas = v["figuras"].as_array().map(|f| f.iter().map(Figura::desde_json).collect()).unwrap_or_default();
        let cerrar: Vec<u32> = v["cerrar"].as_array().map(|c| c.iter().filter_map(|n| n.as_u64()).map(|n| n as u32).collect()).unwrap_or_default();
        actualizar_figuras(&mut self.figuras, &mut self.fig_activa, nuevas, &cerrar);
        c.fijar_variables(&v["variables"]);
        if !v["perfil"].is_null() {
            self.perfil.abrir(&v["perfil"]);
        }
        self.bajar = true;
    }

    /// Atiende una parada: libera la consola, que pasa a MATLAB, y muestra la sentencia detenida.
    pub fn recibir_parada(&mut self, id: u64, v: &Value, c: &mut Compartido) {
        if self.id_eval != Some(id) {
            return;
        }
        self.id_eval = None;
        self.matlab = true;
        self.cambiar_estado();
        // Una variable pedida antes es de otro espacio de trabajo.
        self.id_ver = None;
        self.recibir_ejecucion(v, c);
        let pila = v["pila"].as_array().map_or(&[][..], Vec::as_slice);
        let linea = pila.first().and_then(|m| m["linea"].as_u64()).unwrap_or(1) as usize;
        let ruta = pila.first().and_then(|m| m["ruta"].as_str()).map(Path::new);
        let en_lanzado = self.lanzado.as_ref().filter(|l| match (l.ruta.as_deref().map(Path::new), ruta) {
            (Some(a), Some(b)) => misma_ruta(a, b),
            (a, b) => a == b,
        });
        let i = en_lanzado.and_then(|l| self.guiones.iter().position(|g| g.clave == l.clave)).or_else(|| {
            let ruta = ruta?;
            self.abrir_ruta(ruta, None);
            self.guiones.iter().position(|g| g.ruta.as_deref().is_some_and(|r| misma_ruta(r, ruta)))
        });
        if let Some(i) = i {
            self.activo = i;
            self.mostrar_linea = Some(linea);
        }
        self.parada = Some(Parada { id, clave: i.map(|i| self.guiones[i].clave), linea, descripcion: describir_parada(pila) });
    }

    /// Reanuda la ejecución detenida: `continuar`, `paso`, `entrar` o `salir`.
    fn avanzar(&mut self, motor: &mut Motor, orden: &str) {
        if self.id_eval.is_some() {
            return;
        }
        let Some(p) = self.parada.take() else { return };
        self.confirmar_celda(motor);
        let puntos = self.puntos_para_motor();
        self.cambiar_estado();
        self.id_ver = None;
        motor.llamar("depurar", json!({"orden": orden, "puntos": puntos}));
        self.id_eval = Some(p.id);
    }

    /// Retira lo que deja de ser cierto cuando la ejecución se detiene, se reanuda o termina.
    fn cambiar_estado(&mut self) {
        if [OCUPADO, EN_PARADA].contains(&self.aviso.as_str()) {
            self.aviso.clear();
        }
        self.editor_variables.caducar();
    }

    /// Caduca las pestañas si el espacio de trabajo ha cambiado, desde la consola o desde otro módulo.
    fn caducar_cambiadas(&mut self, c: &mut Compartido) {
        if std::mem::take(&mut c.valores_cambiados) {
            self.editor_variables.caducar();
        }
    }

    /// Envía al motor la celda que se está escribiendo, antes de la ejecución que puede usarla.
    fn confirmar_celda(&mut self, motor: &mut Motor) {
        if let Some(a) = self.editor_variables.confirmar() {
            self.atender_editor_variables(motor, a);
        }
    }

    /// Indica si hay una ejecución detenida en un punto de interrupción.
    fn detenido(&self) -> bool {
        self.parada.is_some()
    }

    /// Indica si hay una ejecución en curso o detenida en un punto de interrupción.
    pub fn ejecutando(&self) -> bool {
        self.id_eval.is_some() || self.detenido()
    }

    /// Avisa y devuelve `true` si hay una ejecución en curso. La petición se atendería al terminar, y el panel puede
    /// mostrar las variables de la función en la que se detuvo antes, no las de la sesión.
    fn ocupado(&mut self) -> bool {
        if self.id_eval.is_some() {
            self.aviso = OCUPADO.into();
        }
        self.id_eval.is_some()
    }

    /// Puntos de interrupción como pares `[ruta, líneas]`. Del script lanzado cuentan los de las líneas enviadas,
    /// numerados como en el texto que se ejecuta aunque se haya editado después; los de otro archivo, solo si está
    /// guardado, porque el motor ejecuta lo que hay en el disco.
    fn puntos_para_motor(&mut self) -> Vec<Value> {
        let mut pares = vec![];
        for g in self.guiones.iter_mut().filter(|g| es_matlab(&g.nombre)) {
            let lanzado = self.lanzado.as_ref().filter(|l| l.clave == g.clave);
            if g.puntos().is_empty() || (lanzado.is_none() && g.ruta.is_none()) {
                continue;
            }
            if lanzado.is_none() && g.sucio {
                if !self.puntos_omitidos.insert(g.clave) {
                    continue;
                }
                self.historia.push(Linea::Nota(format!("Los puntos de interrupción de {} no se aplican hasta que se guarde.", g.nombre)));
                continue;
            }
            let (ruta, lineas): (_, Vec<usize>) = match lanzado {
                Some(l) => (l.ruta.clone(), desplazar_puntos(&g.puntos, &g.texto, &l.texto).into_iter().filter(|p| l.lineas.contains(p)).collect()),
                None => (g.ruta.as_ref().map(|r| r.display().to_string()), g.puntos.iter().copied().collect()),
            };
            if !lineas.is_empty() {
                pares.push(json!([ruta, lineas]));
            }
        }
        pares
    }

    pub fn recibir(&mut self, id: u64, ok: bool, v: &Value, err: &str, c: &mut Compartido) -> bool {
        let detenida = self.parada.take_if(|p| p.id == id).is_some();
        if Some(id) == self.id_eval || detenida {
            if !detenida {
                self.id_eval = None;
            }
            self.cambiar_estado();
            if ok {
                self.recibir_ejecucion(v, c);
            } else {
                self.historia.push(Linea::Error(err.to_string()));
            }
            self.bajar = true;
            return true;
        }
        if self.id_ver.as_ref().is_some_and(|a| a.0 == id) {
            let nombre = self.id_ver.take().unwrap().1;
            if ok {
                // Un cambio anterior a esta respuesta no afecta a la pestaña que se abre
                self.caducar_cambiadas(c);
                self.editor_variables.abrir(Vista::desde_json(&nombre, v));
            } else if self.editor_variables.abierto() {
                self.editor_variables.fijar_error(Some(err.to_string()));
            } else {
                self.aviso = err.to_string();
            }
            return true;
        }
        if self.id_carpeta == Some(id) {
            self.id_carpeta = None;
            if ok {
                self.recibir_carpeta(v);
            }
            return true;
        }
        if self.id_asignar.as_ref().is_some_and(|a| a.0 == id) {
            let nombre = self.id_asignar.take().unwrap().1;
            if ok {
                c.refrescar_variables(&v["variables"]);
                self.editor_variables.actualizar(Vista::desde_json(&nombre, &v["tabla"]));
            } else {
                self.editor_variables.fijar_error(Some(err.to_string()));
            }
            return true;
        }
        if self.id_completar.as_ref().is_some_and(|a| a.0 == id) {
            let (_, entrada, cursor) = self.id_completar.take().unwrap();
            if ok && entrada == self.entrada {
                let candidatos: Vec<String> = v["candidatos"].as_array().into_iter().flatten().filter_map(|x| x.as_str().map(String::from)).collect();
                let inicio = v["inicio"].as_u64().unwrap_or(0) as usize;
                if let Some(c) = completar(&entrada, cursor, inicio, &candidatos) {
                    self.fijar_entrada(c.texto, c.cursor);
                    self.candidatos = c.mostrar_lista.then_some(Candidatos { lista: candidatos, inicio: c.inicio, fin: c.cursor, elegido: 0 });
                }
            }
            return true;
        }
        if self.id_leer.as_ref().is_some_and(|a| a.0 == id) {
            let (_, ruta, linea) = self.id_leer.take().unwrap();
            if ok {
                let texto = v.as_str().unwrap_or("").to_string();
                let p = PathBuf::from(&ruta);
                let nombre = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
                self.guiones.push(Guion::nuevo(nombre, Some(p), texto, true));
                self.activo = self.guiones.len() - 1;
                self.aviso = format!("Código de la librería abierto (la clase del bloque empieza en la línea {linea}). Al guardar, el motor recarga los bloques.");
            } else {
                self.aviso = err.to_string();
            }
            return true;
        }
        if self.id_escribir.as_ref().is_some_and(|a| a.0 == id) {
            let (_, ruta) = self.id_escribir.take().unwrap();
            if ok {
                if let Some(g) = self.guiones.iter_mut().find(|g| g.ruta.as_ref() == Some(&ruta)) {
                    g.sucio = false;
                }
            } else {
                self.escritura_fallida = true;
                self.aviso = format!("No se guardó: {err}");
            }
            return true;
        }
        if Some(id) == self.id_guardar {
            self.id_guardar = None;
            if std::mem::take(&mut self.escritura_fallida) {
                return true;
            }
            self.aviso = if ok {
                c.catalogo_nuevo = Some(v.clone());
                "Guardado y recargado.".to_string()
            } else {
                format!("Guardado, pero la recarga falló y siguen activos los bloques anteriores: {err}")
            };
            return true;
        }
        false
    }

    fn historial(&mut self) -> &mut Historial {
        if self.matlab {
            &mut self.hist_matlab
        } else {
            &mut self.hist_python
        }
    }

    /// Historiales de órdenes serializados, de MATLAB y de Python, para guardarlos entre sesiones.
    pub fn historiales(&self) -> (String, String) {
        (self.hist_matlab.a_texto(), self.hist_python.a_texto())
    }

    /// Restituye los historiales guardados por `historiales`.
    pub fn fijar_historiales(&mut self, matlab: &str, python: &str) {
        self.hist_matlab = Historial::desde_texto(matlab);
        self.hist_python = Historial::desde_texto(python);
    }

    fn enviar(&mut self, motor: &mut Motor) {
        let t = self.entrada.trim().to_string();
        if t.is_empty() || self.id_eval.is_some() {
            return;
        }
        self.historial().anadir(&t);
        self.entrada.clear();
        self.candidatos = None;
        let lenguaje = if self.matlab { "matlab" } else { "python" };
        self.evaluar(motor, &t, lenguaje);
    }

    /// Evalúa una orden en la consola y la deja anotada en la historia.
    fn evaluar(&mut self, motor: &mut Motor, codigo: &str, lenguaje: &str) {
        let aviso = self.indicador(lenguaje == "matlab");
        self.historia.push(Linea::Orden(format!("{aviso} {codigo}")));
        if self.parada.is_none() {
            self.lanzado = None;
            self.puntos_omitidos.clear();
        }
        self.confirmar_celda(motor);
        let puntos = if lenguaje == "matlab" && self.parada.is_none() { self.puntos_para_motor() } else { vec![] };
        self.id_eval = Some(motor.llamar("evaluar", json!({"codigo": codigo, "lenguaje": lenguaje, "puntos": puntos})));
        self.bajar = true;
    }

    /// Indicador de la entrada de la consola; `K>>` durante una parada, como en MATLAB.
    fn indicador(&self, matlab: bool) -> &'static str {
        match (matlab, &self.parada) {
            (true, Some(_)) => "K>>",
            (true, None) => ">>",
            (false, _) => "»",
        }
    }

    /// Evalúa una orden MATLAB aunque la consola esté en Python (acciones del panel Carpeta).
    pub fn evaluar_matlab(&mut self, motor: &mut Motor, codigo: &str) {
        if !self.ocupado() {
            self.evaluar(motor, codigo, "matlab");
        }
    }

    /// Ejecuta el script activo o, durante una parada, continúa la ejecución detenida.
    pub fn correr_guion(&mut self, motor: &mut Motor) {
        if self.parada.is_some() {
            self.avanzar(motor, "continuar");
            return;
        }
        let Some(g) = self.guiones.get(self.activo) else { return };
        let (texto, nota) = (g.texto.clone(), format!("» ejecutando {}", g.nombre));
        self.ejecutar_texto(motor, texto, 0, nota, false);
    }

    /// Ejecuta el script activo sin puntos de interrupción y muestra el tiempo de cada línea.
    fn perfilar_guion(&mut self, motor: &mut Motor) {
        let Some(g) = self.guiones.get(self.activo) else { return };
        let (texto, nota) = (g.texto.clone(), format!("» perfilando {}", g.nombre));
        self.ejecutar_texto(motor, texto, 0, nota, true);
    }

    /// Ejecuta un fragmento del script activo como `ejecutar_script` con la ruta del script: así MATLAB
    /// fija la carpeta del script, cosa que `evaluar` no hace. `previas` son las líneas anteriores al
    /// fragmento: se envían como líneas vacías para que el motor numere los errores como en el archivo.
    /// Durante una parada el fragmento se evalúa en el espacio de la función detenida.
    fn ejecutar_texto(&mut self, motor: &mut Motor, texto: String, previas: usize, nota: String, perfilar: bool) {
        if self.id_eval.is_some() {
            return;
        }
        self.confirmar_celda(motor);
        let Some(g) = self.guiones.get(self.activo) else { return };
        let lenguaje = if es_matlab(&g.nombre) { "matlab" } else { "python" };
        let ruta = g.ruta.as_ref().map(|r| r.display().to_string());
        let lanzado = Lanzado { clave: g.clave, ruta: ruta.clone(), lineas: previas + 1..previas + texto.split('\n').count() + 1, texto: g.texto.clone() };
        let codigo = con_lineas_previas(&texto, previas);
        self.historia.push(Linea::Nota(nota));
        self.id_eval = Some(if self.parada.is_some() {
            motor.llamar("evaluar", json!({"codigo": codigo, "lenguaje": lenguaje}))
        } else {
            self.lanzado = Some(lanzado);
            self.puntos_omitidos.clear();
            let puntos = if lenguaje == "matlab" && !perfilar { self.puntos_para_motor() } else { vec![] };
            motor.llamar("ejecutar_script", json!({"codigo": codigo, "ruta": ruta, "lenguaje": lenguaje, "puntos": puntos, "perfilar": perfilar}))
        });
        self.bajar = true;
    }

    pub fn ui(&mut self, ui: &mut egui::Ui, motor: &mut Motor, c: &mut Compartido) {
        let pal = tema::p();
        let borrar = std::mem::take(&mut self.pide_borrar);
        let importar = std::mem::take(&mut self.pide_importar);
        self.atender_acciones_variables(motor, c, borrar, importar);
        let editor = self.guiones.get(self.activo).map(id_editor);
        let libre = editor.is_some_and(|id| atajo_del_editor(ui.memory(|m| m.focused()), &[id])) && self.cerrar_pendiente.is_none();
        let detenido = self.parada.is_some();
        let mut ejecutar = (libre || detenido) && ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::F5));
        let mut avance = None;
        if detenido {
            // Mayús+F11 va antes: el patrón sin modificadores también la aceptaría.
            for (modificador, tecla, orden) in [(Modifiers::SHIFT, Key::F11, "salir"), (Modifiers::NONE, Key::F11, "entrar"), (Modifiers::NONE, Key::F10, "paso")] {
                if ui.input_mut(|i| i.consume_key(modificador, tecla)) {
                    avance = Some(orden);
                }
            }
        }
        egui::CentralPanel::default().frame(egui::Frame::new().fill(pal.fondo)).show_inside(ui, |ui| {
            ui.spacing_mut().item_spacing = Vec2::ZERO;
            self.pestanas(ui);
            let (rect, _) = ui.allocate_exact_size(ui.available_size(), Sense::hover());
            let area = rect.shrink2(Vec2::new(interfaz::MARGEN, 16.0));
            // Rejilla 1,55 : 1; a la izquierda script y consola en 1,5 : 1.
            let [izq, der] = interfaz::dividir(ui, "calculo_columnas", area, true, 14.0, 1.55 / 2.55, [420.0, 300.0]);
            let [script, consola] = interfaz::dividir(ui, "calculo_izquierda", izq, false, 14.0, 0.6, [160.0, 120.0]);
            let [espacio, figuras] = interfaz::dividir(ui, "calculo_derecha", der, false, 14.0, 0.38, [140.0, 200.0]);
            en_celda(ui, script, "calculo_script", |ui| {
                let nombre = self.guiones.get(self.activo).map_or("", |g| g.nombre.as_str());
                let titulo = format!("Script · {nombre}");
                let ayuda = if es_matlab(nombre) { "MATLAB · funciones .m de la carpeta del script" } else { "Python · np, pd, linalg, optimize, interpolate, signal, stats" };
                let acciones = |ui: &mut egui::Ui| {
                    let texto = if detenido { "Continuar" } else { "Ejecutar" };
                    ejecutar |= interfaz::boton(ui, interfaz::EstiloBoton::Principal, Some(Icono::SimularLleno), texto, "F5", true).clicked();
                    if detenido {
                        // La cabecera se rellena de derecha a izquierda.
                        for (texto, tecla, orden, ayuda) in [
                            ("Salir", "⇧F11", "salir", "Termina la función y se detiene en la sentencia que sigue a la llamada"),
                            ("Entrar", "F11", "entrar", "Se detiene en la primera sentencia de la función que se llama"),
                            ("Paso", "F10", "paso", "Ejecuta la sentencia sin entrar en las funciones que llama"),
                        ] {
                            if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, texto, tecla, true).on_hover_text(ayuda).clicked() {
                                avance = Some(orden);
                            }
                        }
                        return;
                    }
                    ui.add(egui::Label::new(egui::RichText::new(ayuda).size(12.0).color(pal.texto_2)).truncate());
                };
                interfaz::tarjeta_con_titulo(ui, &titulo, acciones, |ui| self.editor(ui, motor));
            });
            en_celda(ui, consola, "calculo_consola", |ui| {
                let ejecutando = self.id_eval.is_some();
                let (mut limpiar, mut detener, mut cambiar) = (false, false, false);
                let otro = if self.matlab { "Python" } else { "MATLAB" };
                let acciones = |ui: &mut egui::Ui| {
                    limpiar = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Limpiar", "", true).clicked();
                    cambiar = ui
                        .add_enabled_ui(!ejecutando && !detenido, |ui| interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, otro, "", true))
                        .inner
                        .on_hover_text(format!("Cambia la consola a {otro}; las variables se comparten"))
                        .clicked();
                    if ejecutando || detenido {
                        detener = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, Some(Icono::Detener), "Detener", "", true).clicked();
                    }
                    if ejecutando {
                        ui.spinner();
                    }
                };
                let titulo = if self.matlab { "Consola · MATLAB" } else { "Consola · Python" };
                interfaz::tarjeta_con_titulo(ui, titulo, acciones, |ui| self.consola(ui, motor));
                if limpiar {
                    self.historia.clear();
                }
                if cambiar {
                    self.matlab = !self.matlab;
                    self.historia.push(Linea::Nota(format!("Consola de {}.", if self.matlab { "MATLAB" } else { "Python" })));
                }
                // Una orden de la consola de la parada se atiende dentro de la ejecución detenida.
                if let Some(id) = self.parada.as_ref().map(|p| p.id).or(self.id_eval).filter(|_| detener) {
                    motor.cancelar(id);
                }
            });
            en_celda(ui, espacio, "calculo_espacio", |ui| {
                let (mut borrar, mut importar) = (false, false);
                let acciones = |ui: &mut egui::Ui| {
                    borrar = interfaz::boton_icono(ui, Icono::Borrar, 16.0, "Borrar todo el espacio de trabajo").clicked();
                    importar = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, Some(Icono::Importar), "Importar datos", "", true).on_hover_text("CSV, TSV, TXT o Parquet").clicked();
                };
                interfaz::tarjeta_con_titulo(ui, "Espacio de trabajo", acciones, |ui| self.variables(ui, motor, c));
                self.atender_acciones_variables(motor, c, borrar, importar);
            });
            en_celda(ui, figuras, "calculo_figuras", |ui| self.panel_figuras(ui, motor, c));
        });
        if ejecutar {
            self.correr_guion(motor);
        } else if let Some(orden) = avance {
            self.avanzar(motor, orden);
        }
        self.confirmar_cierre(ui.ctx());
        if let Some((ruta, linea)) = self.perfil.ui(ui.ctx()) {
            self.abrir_ruta(Path::new(&ruta), Some(linea));
        }
        self.caducar_cambiadas(c);
        self.editor_variables.caducar_ausentes(|nombre| c.variables.iter().any(|v| v.nombre == nombre));
        if let Some(a) = self.editor_variables.ui(ui.ctx()) {
            self.atender_editor_variables(motor, a);
        }
    }

    /// Traslada al motor lo que pide el editor de variables.
    fn atender_editor_variables(&mut self, motor: &mut Motor, accion: AccionVariable) {
        match accion {
            AccionVariable::Asignar { .. } if self.ocupado() => {}
            AccionVariable::Asignar { nombre, fila, columna, valor } => {
                let id = motor.llamar("asignar_elemento", json!({"nombre": nombre, "fila": fila, "columna": columna, "valor": valor}));
                self.id_asignar = Some((id, nombre));
            }
            AccionVariable::Abrir(ruta) => self.id_ver = Some((motor.llamar("ver_variable", json!({"nombre": ruta})), ruta)),
        }
    }

    /// Pestañas de documento con los scripts abiertos; la cruz cierra el script (con confirmación si tiene cambios).
    fn pestanas(&mut self, ui: &mut egui::Ui) {
        let nombres: Vec<String> = self.guiones.iter().map(|g| format!("{}{}", g.nombre, if g.sucio { " •" } else { "" })).collect();
        let pestanas: Vec<(Icono, &str)> = nombres.iter().map(|n| (Icono::Codigo, n.as_str())).collect();
        let mut activo = self.activo.min(self.guiones.len().saturating_sub(1));
        let cerrar = interfaz::pestanas_documento(ui, &pestanas, &mut activo, self.guiones.len() > 1);
        self.activo = activo;
        if let Some(i) = cerrar {
            if self.guiones[i].sucio {
                self.cerrar_pendiente = Some(i);
            } else {
                self.cerrar_guion(i);
            }
        }
    }

    /// Añade un script vacío con un nombre libre y lo activa.
    fn nuevo_guion(&mut self) {
        let ext = if self.matlab { "m" } else { "py" };
        let nombre = nombre_libre(&self.guiones.iter().map(|g| g.nombre.as_str()).collect::<Vec<_>>(), ext);
        self.guiones.push(Guion::nuevo(nombre, None, String::new(), false));
        self.activo = self.guiones.len() - 1;
    }

    /// Abre un archivo `.py` o `.m` elegido por el usuario como script.
    fn abrir_guion(&mut self) {
        if let Some(r) = rfd::FileDialog::new().add_filter("Scripts", &["py", "m"]).pick_file() {
            self.abrir_ruta(&r, None);
        }
    }

    /// Guarda el script activo en una ruta elegida por el usuario; el script deja de ser de la librería del motor.
    fn guardar_guion_como(&mut self, motor: &mut Motor) {
        let Some(g) = self.guiones.get_mut(self.activo) else { return };
        let Some(r) = rfd::FileDialog::new().add_filter("Scripts", &["py", "m"]).set_file_name(&g.nombre).save_file() else { return };
        g.nombre = r.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        let anterior = g.ruta.replace(r);
        let otra = anterior.is_some() && anterior != g.ruta;
        let (nombre, con_puntos) = (g.nombre.clone(), !g.puntos().is_empty());
        let es_lanzado = self.lanzado.as_ref().is_some_and(|l| l.clave == g.clave);
        g.motor = false;
        if otra && con_puntos && !es_lanzado && self.ejecutando() {
            self.historia.push(Linea::Nota(format!("Los puntos de interrupción pasan a {nombre}: la ejecución en curso ya no se detiene en ellos.")));
        }
        self.guardar_guion(motor);
    }

    /// Pide la ruta de destino y exporta la variable al motor (CSV o Parquet según la extensión).
    fn exportar_variable(motor: &mut Motor, nombre: &str) {
        if let Some(r) = rfd::FileDialog::new().add_filter("CSV", &["csv"]).add_filter("Parquet", &["parquet"]).set_file_name(format!("{nombre}.csv")).save_file() {
            motor.llamar("guardar_variable", json!({"nombre": nombre, "ruta": r.display().to_string()}));
        }
    }

    fn cerrar_guion(&mut self, i: usize) {
        if self.guiones.len() > 1 && i < self.guiones.len() {
            self.guiones.remove(i);
            if i < self.activo {
                self.activo -= 1;
            }
            self.activo = self.activo.min(self.guiones.len() - 1);
        }
    }

    /// Pide confirmación antes de descartar los cambios sin guardar de un script.
    fn confirmar_cierre(&mut self, ctx: &egui::Context) {
        let Some(i) = self.cerrar_pendiente else { return };
        let nombre = self.guiones.get(i).map(|g| g.nombre.clone()).unwrap_or_default();
        let mut decision = None;
        let r = egui::Modal::new(egui::Id::new("cerrar_guion")).show(ctx, |ui| {
            ui.set_width(420.0);
            ui.label(egui::RichText::new(format!("¿Cerrar «{nombre}» sin guardar?")).size(16.0).family(tema::semi()));
            ui.add_space(4.0);
            ui.label(egui::RichText::new("Tiene cambios que no se han guardado y se perderán.").color(tema::p().texto_2));
            ui.add_space(8.0);
            ui.horizontal(|ui| {
                if interfaz::boton(ui, interfaz::EstiloBoton::Principal, None, "Cerrar sin guardar", "", false).clicked() {
                    decision = Some(true);
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Cancelar", "", false).clicked() {
                    decision = Some(false);
                }
            });
        });
        if r.should_close() {
            decision.get_or_insert(false);
        }
        if let Some(si) = decision {
            self.cerrar_pendiente = None;
            if si {
                self.cerrar_guion(i);
            }
        }
    }

    /// Cuerpo de la tarjeta del script: aviso del último guardado, barra de búsqueda y editor con números
    /// de línea; en `.m` marca las secciones `%%` y resalta la del cursor.
    fn editor(&mut self, ui: &mut egui::Ui, motor: &mut Motor) {
        ui.spacing_mut().item_spacing.y = 4.0;
        if !self.aviso.is_empty() {
            ui.label(egui::RichText::new(&self.aviso).small().color(tema::p().texto));
        }
        if let Some(p) = &self.parada {
            ui.add(egui::Label::new(egui::RichText::new(&p.descripcion).small().color(tema::p().ok)).truncate()).on_hover_text(&p.descripcion);
        }
        let activo = self.activo.min(self.guiones.len().saturating_sub(1));
        let Some(matlab) = self.guiones.get(activo).map(|g| es_matlab(&g.nombre)) else { return };
        let id = id_editor(&self.guiones[activo]);
        let foco = ui.memory(|m| m.focused());
        let enfocado = foco == Some(id);
        let libre = atajo_del_editor(foco, &[id]) && self.cerrar_pendiente.is_none();
        let en_busqueda = atajo_del_editor(foco, &[id, Id::new(ID_BUSCAR), Id::new(ID_REEMPLAZAR)]) && self.cerrar_pendiente.is_none();
        let (f9, f12, seccion, comentar, descomentar, buscar, reemplazar) = ui.input_mut(|i| {
            (
                libre && i.consume_key(Modifiers::NONE, Key::F9),
                enfocado && matlab && i.consume_key(Modifiers::NONE, Key::F12),
                libre && matlab && i.consume_key(Modifiers::COMMAND, Key::Enter),
                enfocado && i.consume_key(Modifiers::COMMAND, Key::R),
                enfocado && i.consume_key(Modifiers::COMMAND, Key::T),
                en_busqueda && i.consume_key(Modifiers::COMMAND, Key::F),
                en_busqueda && i.consume_key(Modifiers::COMMAND, Key::H),
            )
        });
        if buscar || reemplazar {
            let b = self.busqueda.get_or_insert(Busqueda { texto: String::new(), reemplazo: String::new(), mayusculas: false, con_reemplazo: false, actual: 0, enfocar: true });
            b.con_reemplazo = reemplazar || (b.con_reemplazo && !buscar);
            b.enfocar = true;
        }
        self.barra_busqueda(ui, activo);

        let mut pedido: Option<(String, usize, String)> = None;
        let linea = self.ir_a_linea.take();
        let mostrar = self.mostrar_linea.take();
        let detenida = self.parada.as_ref().filter(|p| self.guiones.get(activo).is_some_and(|g| p.clave == Some(g.clave))).map(|p| p.linea);
        let lanzado = self.lanzado.as_ref().filter(|l| self.guiones.get(activo).is_some_and(|g| l.clave == g.clave));
        // La sentencia detenida se busca en el texto actual, que puede haberse editado desde que se lanzó.
        let detenida = detenida.and_then(|l| match lanzado {
            Some(x) => desplazar_puntos(&BTreeSet::from([l]), &x.texto, &self.guiones[activo].texto).first().copied(),
            None => Some(l),
        });
        let seleccionar = self.seleccionar.take().or_else(|| linea.and_then(|l| self.guiones.get(activo).map(|g| rango_de_linea(&g.texto, l))));
        let pal = tema::p();
        egui::ScrollArea::both().id_salt("scroll_guion").auto_shrink([false, false]).show(ui, |ui| {
            let Some(g) = self.guiones.get_mut(activo) else { return };
            if let Some(r) = &seleccionar {
                fijar_seleccion(ui.ctx(), id, r.clone());
            }
            let sel = rango_seleccionado(ui.ctx(), id, &g.texto);
            if comentar || descomentar {
                let prefijo = if matlab { "% " } else { "# " };
                let (nuevo, r) = resaltado::alternar_comentario(&g.texto, sel.clone(), comentar, prefijo);
                if nuevo != g.texto {
                    fijar_seleccion(ui.ctx(), id, caracter_de_byte(&nuevo, r.start)..caracter_de_byte(&nuevo, r.end));
                    g.texto = nuevo;
                    g.sucio = true;
                }
            }
            if seccion {
                let r = resaltado::seccion_en(&g.texto, sel.start);
                pedido = Some((g.texto[r.clone()].to_string(), g.texto[..r.start].matches('\n').count(), "» ejecutando la sección".into()));
            } else if f9 {
                let (t, previas) = fragmento_a_ejecutar(&g.texto, sel.clone());
                let nota = if sel.is_empty() { format!("» ejecutando la línea {}", previas + 1) } else { "» ejecutando la selección".to_string() };
                pedido = Some((t, previas, nota));
            }
            if f12 {
                g.alternar_punto(g.texto[..sel.start].matches('\n').count() + 1);
            }
            let lineas = g.texto.split('\n').count().max(1);
            // En MATLAB los números dejan sitio a la izquierda para los puntos de interrupción.
            let ancho = if matlab { 7 } else { 4 };
            let numeros: String = (1..=lineas).map(|i| format!("{i:>ancho$}")).collect::<Vec<_>>().join("\n");
            let mut lay = |ui: &egui::Ui, b: &dyn egui::TextBuffer, _ancho: f32| {
                let j = if matlab { resaltado::resaltar_matlab(b.as_str()) } else { resaltar(b.as_str()) };
                ui.fonts_mut(|f| f.layout_job(j))
            };
            let fondo = ui.painter().add(egui::Shape::Noop);
            ui.horizontal_top(|ui| {
                let margen = ui.add(egui::Label::new(egui::RichText::new(numeros).font(FontId::monospace(13.5)).color(pal.texto_3)).selectable(false).sense(if matlab { Sense::click() } else { Sense::hover() }));
                let (margen_izq, margen_sup, alto) = (margen.rect.left(), margen.rect.top(), margen.rect.height() / lineas as f32);
                if let Some(p) = margen.interact_pointer_pos().filter(|_| margen.clicked()) {
                    g.alternar_punto((((p.y - margen_sup) / alto) as usize).min(lineas - 1) + 1);
                }
                if matlab {
                    margen.on_hover_text("Clic: pone o quita un punto de interrupción (F12)");
                }
                let salida = egui::TextEdit::multiline(&mut g.texto).id(id).code_editor().frame(false).desired_width(f32::INFINITY).desired_rows(12).layouter(&mut lay).show(ui);
                if salida.response.changed() {
                    g.sucio = true;
                }
                // Al llegar desde el enlace de un error, el editor toma el foco: sin él no se ve la línea
                // seleccionada.
                if linea.is_some() {
                    salida.response.request_focus();
                }
                let mut formas = Vec::new();
                let fila = |l: usize| Rect::from_min_max(Pos2::new(margen_izq, margen_sup + (l - 1) as f32 * alto), Pos2::new(ui.clip_rect().right(), margen_sup + l as f32 * alto));
                if matlab {
                    formas = formas_de_secciones(&salida, &g.texto, rango_seleccionado(ui.ctx(), id, &g.texto).start, ui.clip_rect().right());
                }
                if let Some(b) = self.busqueda.as_ref().filter(|b| !b.texto.is_empty()) {
                    formas.extend(formas_de_coincidencias(&salida, &g.texto, b));
                }
                for &l in g.puntos() {
                    ui.painter().circle_filled(fila(l).left_center() + Vec2::new(7.0, 0.0), 4.5, pal.falla);
                }
                if let Some(l) = detenida {
                    formas.push(egui::Shape::rect_filled(fila(l), 0.0, pal.ok.gamma_multiply(0.2)));
                    let c = fila(l).left_center() + Vec2::new(19.0, 0.0);
                    let flecha = vec![c + Vec2::new(-5.0, -4.5), c + Vec2::new(5.0, 0.0), c + Vec2::new(-5.0, 4.5)];
                    ui.painter().add(egui::Shape::convex_polygon(flecha, pal.ok, egui::Stroke::NONE));
                }
                if let Some(l) = mostrar {
                    ui.scroll_to_rect(fila(l), None);
                }
                ui.painter().set(fondo, egui::Shape::Vec(formas));
                if let Some(r) = seleccionar {
                    let p = salida.galley.pos_from_cursor(CCursor::new(r.start));
                    let y = salida.galley_pos.y + p.min.y;
                    ui.scroll_to_rect(Rect::from_min_size(Pos2::new(salida.galley_pos.x + p.min.x, y), Vec2::new(1.0, p.height())), Some(egui::Align::Center));
                }
            });
        });
        if let Some((texto, previas, nota)) = pedido {
            self.ejecutar_texto(motor, texto, previas, nota, false);
        }
    }

    /// Barra de búsqueda y reemplazo sobre el editor; navegar selecciona la coincidencia en el editor.
    fn barra_busqueda(&mut self, ui: &mut egui::Ui, activo: usize) {
        let (Some(b), Some(g)) = (self.busqueda.as_mut(), self.guiones.get_mut(activo)) else { return };
        let (mut cerrar, mut mover, mut uno, mut todos, mut ir) = (false, None::<bool>, false, false, false);
        let coincidencias = resaltado::buscar(&g.texto, &b.texto, b.mayusculas);
        // De derecha a izquierda: los botones conservan su tamaño y el campo ocupa el ancho que queda,
        // para que la barra no se salga de la tarjeta cuando el editor es estrecho. Cada fila tiene la altura
        // de un botón: un diseño de derecha a izquierda sin límite ocuparía todo el alto del editor.
        ui.allocate_ui_with_layout(Vec2::new(ui.available_width(), ALTO_FILA_BUSQUEDA), egui::Layout::right_to_left(egui::Align::Center), |ui| {
            cerrar |= interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Cerrar", "Esc", true).clicked();
            if ui.checkbox(&mut b.mayusculas, "Aa").on_hover_text("Distinguir mayúsculas").changed() {
                b.actual = 0;
                ir = true;
            }
            if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Siguiente", "", true).clicked() {
                mover = Some(true);
            }
            if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Anterior", "", true).clicked() {
                mover = Some(false);
            }
            let cuenta = if b.texto.is_empty() {
                String::new()
            } else if coincidencias.is_empty() {
                "0 de 0".to_string()
            } else {
                format!("{} de {}", b.actual.min(coincidencias.len() - 1) + 1, coincidencias.len())
            };
            ui.label(egui::RichText::new(cuenta).small().color(tema::p().texto_2));
            let r = ui.add(egui::TextEdit::singleline(&mut b.texto).id(Id::new(ID_BUSCAR)).hint_text("Buscar").desired_width(ui.available_width().max(60.0)));
            if std::mem::take(&mut b.enfocar) {
                r.request_focus();
            }
            if r.changed() {
                b.actual = 0;
                ir = true;
            }
            if r.lost_focus() {
                let (intro, escape, mayus) = ui.input(|i| (i.key_pressed(Key::Enter), i.key_pressed(Key::Escape), i.modifiers.shift));
                cerrar |= escape;
                if intro {
                    mover = Some(!mayus);
                }
            }
        });
        if b.con_reemplazo {
            ui.allocate_ui_with_layout(Vec2::new(ui.available_width(), ALTO_FILA_BUSQUEDA), egui::Layout::right_to_left(egui::Align::Center), |ui| {
                todos = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Reemplazar todo", "", !coincidencias.is_empty()).clicked();
                uno = interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "Reemplazar", "", !coincidencias.is_empty()).clicked();
                ui.add(egui::TextEdit::singleline(&mut b.reemplazo).id(Id::new(ID_REEMPLAZAR)).hint_text("Reemplazar por").desired_width(ui.available_width().max(60.0)));
            });
        }
        if cerrar {
            self.busqueda = None;
            return;
        }
        let orden = OrdenBusqueda { uno, todos, mover, ir };
        let (modificado, seleccion) = aplicar_busqueda(&mut g.texto, b, orden);
        g.sucio |= modificado;
        if let Some(m) = seleccion {
            self.seleccionar = Some(caracter_de_byte(&g.texto, m.start)..caracter_de_byte(&g.texto, m.end));
        }
    }

    fn guardar_guion(&mut self, motor: &mut Motor) {
        let Some(g) = self.guiones.get_mut(self.activo) else { return };
        if g.ruta.is_none() {
            g.ruta = rfd::FileDialog::new().add_filter("Scripts", &["py", "m"]).set_file_name(&g.nombre).save_file();
            if let Some(r) = &g.ruta {
                g.nombre = r.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
            }
        }
        if let Some(r) = &g.ruta {
            if g.motor {
                // El guion no se da por guardado hasta que el motor confirme la escritura
                self.id_escribir = Some((motor.llamar("escribir_archivo", json!({"ruta": r.display().to_string(), "texto": g.texto})), r.clone()));
                self.id_guardar = Some(motor.llamar("recargar_librerias", json!({})));
            } else {
                match std::fs::write(r, &g.texto) {
                    Ok(()) => {
                        g.sucio = false;
                        self.aviso = format!("Guardado en {}", r.display());
                    }
                    Err(e) => self.aviso = format!("No se guardó {}: {e}", r.display()),
                }
            }
        }
    }

    fn consola(&mut self, ui: &mut egui::Ui, motor: &mut Motor) {
        let pal = tema::p();
        ui.spacing_mut().item_spacing.y = 8.0;
        // El cuerpo de la consola llena la tarjeta de borde a borde sobre fondo gris.
        let origen = ui.max_rect();
        ui.painter().rect_filled(Rect::from_min_max(Pos2::new(origen.left() - 15.0, origen.top() - 11.0), Pos2::new(origen.right() + 15.0, origen.bottom() + 9.0)), 0.0, pal.campo);
        let alto = (ui.available_height() - 40.0).max(40.0);
        let mut abrir: Option<(String, usize)> = None;
        egui::ScrollArea::vertical().id_salt("scroll_consola").max_height(alto).auto_shrink([false, false]).stick_to_bottom(true).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 3.0;
            for l in &self.historia {
                match l {
                    Linea::Orden(t) => {
                        ui.label(egui::RichText::new(t).monospace().color(pal.texto_2));
                    }
                    Linea::Salida(t) => {
                        ui.label(egui::RichText::new(t).monospace());
                    }
                    Linea::Error(t) => {
                        ui.label(egui::RichText::new(t).monospace().color(pal.falla));
                    }
                    Linea::ErrorEnArchivo(t, ruta, linea) => {
                        let r = ui.add(egui::Label::new(egui::RichText::new(t).monospace().color(pal.falla).underline()).sense(Sense::click()));
                        if r.on_hover_text(format!("Abrir {ruta} en la línea {linea}")).on_hover_cursor(egui::CursorIcon::PointingHand).clicked() {
                            abrir = Some((ruta.clone(), *linea));
                        }
                    }
                    Linea::Nota(t) => {
                        ui.label(egui::RichText::new(t).color(pal.texto_2));
                    }
                }
            }
            if self.bajar {
                ui.scroll_to_cursor(Some(egui::Align::BOTTOM));
                self.bajar = false;
            }
        });
        if let Some((ruta, linea)) = abrir {
            self.abrir_ruta(Path::new(&ruta), Some(linea));
        }
        egui::Frame::new().show(ui, |ui| {
            self.entrada_consola(ui, motor);
        });
    }

    /// Línea de entrada de la consola con historial por prefijo y completado con Tab.
    fn entrada_consola(&mut self, ui: &mut egui::Ui, motor: &mut Motor) {
        let pal = tema::p();
        let id = Id::new(ID_CONSOLA);
        let enfocada = ui.memory(|m| m.has_focus(id));
        if let Some(n) = self.cursor_entrada.take() {
            fijar_cursor(ui.ctx(), id, n);
        }
        let (mut tab, mut arriba, mut abajo, mut intro) = (false, false, false, false);
        // egui quita el foco al campo en cuanto llega Escape, antes de este punto: la lista se cierra sin
        // depender del foco y el campo lo recupera, como en la ventana de órdenes de MATLAB.
        let escape = self.candidatos.is_some() && ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Escape));
        if escape {
            self.enfocar = true;
        }
        if enfocada {
            // El Tab se consume antes de que lo vea el campo: ni inserta un tabulador ni mueve el foco.
            ui.input_mut(|i| {
                tab = i.consume_key(Modifiers::NONE, Key::Tab);
                if self.candidatos.is_some() {
                    arriba = i.consume_key(Modifiers::NONE, Key::ArrowUp);
                    abajo = i.consume_key(Modifiers::NONE, Key::ArrowDown);
                    // Mayús+Intro sigue partiendo la línea aunque la lista esté abierta.
                    intro = !i.modifiers.shift && i.consume_key(Modifiers::NONE, Key::Enter);
                }
            });
            let cursor = cursor_de(ui.ctx(), id).unwrap_or_else(|| self.entrada.chars().count());
            let antes: String = self.entrada.chars().take(cursor).collect();
            if tab && !tab_completa(&antes) {
                let (texto, nuevo) = sustituir(&self.entrada, cursor, cursor, "    ");
                self.fijar_entrada(texto, nuevo);
                tab = false;
            }
        }
        let mut aceptar = None;
        let mut cambio_seleccion = false;
        if let Some(c) = self.candidatos.as_mut() {
            if escape {
                self.candidatos = None;
            } else {
                let n = c.lista.len();
                if arriba {
                    c.elegido = (c.elegido + n - 1) % n;
                    cambio_seleccion = true;
                }
                if abajo {
                    c.elegido = (c.elegido + 1) % n;
                    cambio_seleccion = true;
                }
                if intro {
                    aceptar = Some(c.elegido);
                }
            }
        }
        let mut rect_entrada = Rect::NOTHING;
        ui.horizontal(|ui| {
            ui.label(egui::RichText::new(self.indicador(self.matlab)).monospace().color(pal.texto_2));
            let r = ui.add(
                egui::TextEdit::multiline(&mut self.entrada)
                    .id(id)
                    .code_editor()
                    .frame(false)
                    .desired_rows(1)
                    .desired_width(f32::INFINITY)
                    .hint_text(if self.matlab { "Escribe aquí: A = eye(3)" } else { "Escribe aquí: A = np.eye(3)" })
                    .return_key(Some(egui::KeyboardShortcut::new(Modifiers::SHIFT, Key::Enter))),
            );
            rect_entrada = r.rect;
            if r.changed() {
                self.candidatos = None;
                self.historial().reiniciar();
            }
            if self.enfocar {
                r.request_focus();
                self.enfocar = false;
            }
            if r.has_focus() {
                let (enter, arriba, abajo) = ui.input(|i| (i.key_pressed(Key::Enter) && !i.modifiers.shift, i.key_pressed(Key::ArrowUp), i.key_pressed(Key::ArrowDown)));
                if enter {
                    self.enviar(motor);
                    self.enfocar = true;
                }
                // Una orden de varias líneas recuperada del historial no bloquea la navegación.
                let navegable = !self.entrada.contains('\n') || self.historial().navegando();
                if arriba && navegable {
                    let actual = self.entrada.clone();
                    if let Some(o) = self.historial().anterior(&actual) {
                        self.entrada = o;
                        self.cursor_entrada = Some(self.entrada.chars().count());
                    }
                }
                if abajo && navegable {
                    if let Some(o) = self.historial().siguiente() {
                        self.entrada = o;
                        self.cursor_entrada = Some(self.entrada.chars().count());
                    }
                }
                if tab && self.id_completar.is_none() {
                    self.pedir_completado(ui.ctx(), motor, id);
                }
            }
        });
        if let Some(c) = &self.candidatos {
            let (lista, elegido) = (c.lista.clone(), c.elegido);
            aceptar = aceptar.or(lista_candidatos(ui.ctx(), rect_entrada, &lista, elegido, cambio_seleccion));
            // Un clic fuera de la lista la cierra; el clic en una fila llega en la suelta y se acepta arriba.
            let capa = egui::LayerId::new(egui::Order::Foreground, Id::new(ID_LISTA_CANDIDATOS));
            // `layer_id_at` va fuera del cierre de `input`: dentro bloquearía el contexto de egui.
            let pulsado = ui.input(|i| i.pointer.any_pressed().then_some(i.pointer.interact_pos()).flatten());
            let fuera = pulsado.is_some_and(|p| ui.ctx().layer_id_at(p) != Some(capa));
            if fuera && aceptar.is_none() {
                self.candidatos = None;
            }
        }
        if let Some(i) = aceptar {
            self.aceptar_candidato(i);
        }
    }

    fn pedir_completado(&mut self, ctx: &egui::Context, motor: &mut Motor, id: Id) {
        let cursor = cursor_de(ctx, id).unwrap_or_else(|| self.entrada.chars().count());
        let hasta: String = self.entrada.chars().take(cursor).collect();
        let lenguaje = if self.matlab { "matlab" } else { "python" };
        let peticion = motor.llamar("completar", json!({"texto": hasta, "lenguaje": lenguaje}));
        self.id_completar = Some((peticion, self.entrada.clone(), cursor));
    }

    /// Sustituye la palabra en curso por el candidato `i` y cierra la lista.
    fn aceptar_candidato(&mut self, i: usize) {
        let Some(c) = self.candidatos.take() else { return };
        let Some(cand) = c.lista.get(i) else { return };
        let (texto, cursor) = sustituir(&self.entrada, c.inicio, c.fin, cand);
        self.fijar_entrada(texto, cursor);
        self.enfocar = true;
    }

    /// Edita la entrada desde fuera del campo; como una edición a mano, termina la navegación del historial.
    fn fijar_entrada(&mut self, texto: String, cursor: usize) {
        self.entrada = texto;
        self.cursor_entrada = Some(cursor);
        self.historial().reiniciar();
    }

    /// Borra el espacio de trabajo o importa un archivo de datos como variable.
    fn atender_acciones_variables(&mut self, motor: &mut Motor, c: &mut Compartido, borrar: bool, importar: bool) {
        if borrar && self.detenido() {
            self.aviso = EN_PARADA.into();
        } else if borrar && !self.ocupado() {
            motor.llamar("limpiar_espacio", json!({}));
            c.variables.clear();
        }
        if importar {
            if let Some(r) = rfd::FileDialog::new().add_filter("Datos", &["csv", "tsv", "txt", "parquet"]).pick_file() {
                let nombre: String = r.file_stem().map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| "datos".into()).chars().map(|c| if c.is_alphanumeric() { c } else { '_' }).collect();
                c.id_vars = Some(motor.llamar("importar_datos", json!({"ruta": r.display().to_string(), "nombre": nombre})));
            }
        }
    }

    /// Tabla de variables: nombre (abre su contenido), tipo, tamaño y resumen. La fila pulsada queda
    /// seleccionada para exportarla desde la cinta y la cruz de cada fila borra la variable.
    fn variables(&mut self, ui: &mut egui::Ui, motor: &mut Motor, c: &mut Compartido) {
        let pal = tema::p();
        if self.seleccion.as_ref().is_some_and(|s| !c.variables.iter().any(|v| &v.nombre == s)) {
            self.seleccion = None;
        }
        let vars: Vec<Variable> = c.variables.clone();
        if vars.is_empty() {
            if interfaz::estado_vacio(ui, "Aún no hay variables. Ejecuta un script o importa datos.", "Importar datos") {
                self.pide_importar = true;
            }
            return;
        }
        // La tabla llega hasta el borde de la tarjeta, sin los márgenes del contenido.
        let origen = ui.max_rect();
        let marco = Rect::from_min_max(Pos2::new(origen.left() - 15.0, origen.top() - 11.0), Pos2::new(origen.right() + 15.0, origen.bottom() + 9.0));
        let mut tabla = ui.new_child(egui::UiBuilder::new().max_rect(marco));
        let ui = &mut tabla;
        ui.spacing_mut().item_spacing.y = 0.0;
        let ancho = ui.available_width();
        let x = [16.0, ancho * 0.27, ancho * 0.58, ancho * 0.72];
        let fin_texto = ancho - 40.0;
        let (cab, _) = ui.allocate_exact_size(Vec2::new(ancho, 32.0), Sense::hover());
        ui.painter().rect_filled(cab, 0.0, pal.campo);
        ui.painter().line_segment([cab.left_bottom(), cab.right_bottom()], Stroke::new(1.0_f32, pal.linea));
        for (t, dx) in ["Nombre", "Tipo", "Tamaño", "Contenido"].into_iter().zip(x) {
            ui.painter().text(Pos2::new(cab.left() + dx, cab.center().y), Align2::LEFT_CENTER, t, FontId::proportional(13.0), pal.texto);
        }
        egui::ScrollArea::vertical().id_salt("scroll_vars").auto_shrink([false, false]).show(ui, |ui| {
            for (i, v) in vars.iter().enumerate() {
                let (fila, _) = ui.allocate_exact_size(Vec2::new(ancho, 32.0), Sense::hover());
                let elegida = self.seleccion.as_ref() == Some(&v.nombre);
                if ui.interact(fila, ui.id().with(("fila_var", &v.nombre)), Sense::click()).clicked() {
                    self.seleccion = Some(v.nombre.clone());
                }
                if elegida {
                    ui.painter().rect_filled(fila, 0.0, pal.realce);
                }
                interfaz::fondo_fila(ui, fila, i);
                let celda = |dx: f32, fin: f32| Rect::from_min_max(Pos2::new(fila.left() + dx, fila.top()), Pos2::new(fila.left() + fin, fila.bottom()));
                let p = ui.painter();
                let texto = |r: Rect, t: &str, f: FontId, color: egui::Color32| {
                    p.with_clip_rect(r).text(Pos2::new(r.left(), r.center().y), Align2::LEFT_CENTER, t, f, color);
                };
                let r_nombre = celda(x[0], x[1] - 6.0);
                texto(r_nombre, &v.nombre, tema::fuente_mono(13.0), pal.texto);
                texto(celda(x[1], x[2] - 6.0), &v.tipo, tema::fuente_mono(12.0), pal.texto);
                texto(celda(x[2], x[3] - 6.0), &v.forma, tema::fuente_mono(13.0), pal.texto);
                texto(celda(x[3], fin_texto), &v.resumen.replace('\n', " "), tema::fuente_mono(13.0), pal.texto_2);
                if ui.interact(r_nombre, ui.id().with(("var", &v.nombre)), Sense::click()).on_hover_text("Ver contenido").clicked() {
                    self.id_ver = Some((motor.llamar("ver_variable", json!({"nombre": v.nombre})), v.nombre.clone()));
                }
                let zona = Rect::from_center_size(Pos2::new(fila.right() - 20.0, fila.center().y), Vec2::splat(22.0));
                let borrar = ui.interact(zona, ui.id().with(("borrar_var", &v.nombre)), Sense::click()).on_hover_text("Borrar la variable");
                if borrar.hovered() {
                    ui.painter().rect_filled(zona, 0.0, pal.realce);
                }
                crate::iconos::dibujar(ui.painter(), Rect::from_center_size(zona.center(), Vec2::splat(12.0)), Icono::Cerrar, pal.texto);
                if borrar.clicked() && !self.ocupado() {
                    c.id_borrar = Some(motor.llamar("borrar_variable", json!({"nombre": v.nombre})));
                }
            }
        });
    }

    /// Tarjeta de figuras: pestañas con las figuras, exportación a PNG y SVG y cierre en la cabecera.
    fn panel_figuras(&mut self, ui: &mut egui::Ui, motor: &mut Motor, c: &mut Compartido) {
        let exportable = self.figura_activa_exportable();
        let hay = !self.figuras.is_empty();
        let (png, svg, quitar) = (Cell::new(false), Cell::new(false), Cell::new(false));
        let acciones = |ui: &mut egui::Ui| {
            if hay && interfaz::boton_icono(ui, Icono::Cerrar, 14.0, "Cerrar la figura").clicked() {
                quitar.set(true);
            }
            if exportable {
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "SVG", "", true).on_hover_text("Guardar como SVG").clicked() {
                    svg.set(true);
                }
                if interfaz::boton(ui, interfaz::EstiloBoton::Secundario, None, "PNG", "", true).on_hover_text("Guardar como PNG").clicked() {
                    png.set(true);
                }
            }
        };
        interfaz::tarjeta_con_titulo(ui, "Figuras", acciones, |ui| self.cuerpo_figuras(ui, motor, c, png.get(), svg.get()));
        if quitar.get() && self.fig_activa < self.figuras.len() {
            let quitada = self.figuras.remove(self.fig_activa);
            self.fig_activa = self.fig_activa.saturating_sub(1);
            // Una figura MATLAB cerrada en la ventana también se cierra en el motor, como al cerrar su ventana en
            // MATLAB: el siguiente `plot` no la recupera y `figure` puede reutilizar su número.
            if let Some(id) = quitada.id() {
                motor.llamar("cerrar_figuras", json!({"ids": [id]}));
            }
        }
    }

    /// Indica si la figura activa es una gráfica 2D o una rejilla, las que se exportan a PNG y SVG.
    fn figura_activa_exportable(&self) -> bool {
        matches!(self.figuras.get(self.fig_activa.min(self.figuras.len().saturating_sub(1))), Some(Figura::D2(_) | Figura::Rejilla(_)))
    }

    /// Pestañas de las figuras y la figura activa; `png` y `svg` piden exportarla.
    fn cuerpo_figuras(&mut self, ui: &mut egui::Ui, motor: &mut Motor, c: &mut Compartido, png: bool, svg: bool) {
        let pal = tema::p();
        ui.spacing_mut().item_spacing.y = 0.0;
        let mut accion = self.pedido_figura.take();
        if png {
            accion = Some(grafica::Accion::Png(Rect::NOTHING));
        }
        if svg {
            accion = Some(grafica::Accion::Svg);
        }
        if self.figuras.is_empty() {
            if interfaz::estado_vacio(ui, "Las gráficas aparecerán aquí: prueba plot(x, y) o surf(X, Y, Z).", "Ejecutar script") {
                self.correr_guion(motor);
            }
            return;
        }
        let nombres: Vec<String> = self
            .figuras
            .iter()
            .enumerate()
            .map(|(i, f)| {
                let t = f.titulo();
                if let Some(n) = f.id() {
                    format!("Figura {n}")
                } else if t.is_empty() {
                    format!("Figura {}", i + 1)
                } else {
                    t.chars().take(18).collect()
                }
            })
            .collect();
        let refs: Vec<&str> = nombres.iter().map(String::as_str).collect();
        self.fig_activa = self.fig_activa.min(self.figuras.len() - 1);
        egui::ScrollArea::horizontal().id_salt("pestanas_figuras").auto_shrink([false, true]).show(ui, |ui| {
            interfaz::barra_pestanas(ui, &refs, &mut self.fig_activa, |_| {});
        });
        tema::separador(ui);
        let i = self.fig_activa;
        match self.figuras[i] {
            Figura::D2(_) => {
                ui.add_space(8.0);
                ui.label(egui::RichText::new(self.figuras[i].titulo()).size(13.0).family(tema::semi()).color(pal.texto));
            }
            Figura::D3(_) => accion = None,
            Figura::Rejilla(_) => {}
        }
        ui.add_space(4.0);
        let alto = (ui.available_height() - 2.0).max(80.0);
        let Some(f) = self.figuras.get_mut(i) else { return };
        let area = ui.available_rect_before_wrap();
        match f {
            Figura::D2(g) => {
                let a = g.mostrar_con(ui, alto, false, true);
                accion = accion.or(a);
            }
            Figura::D3(_) => accion = accion.or_else(|| grafica::mostrar(ui, f, egui::Id::new(("fig", i)), alto - 28.0)),
            Figura::Rejilla(g) => g.mostrar(ui, alto),
        }
        if let Some(grafica::Accion::Png(r)) = &mut accion {
            if *r == Rect::NOTHING {
                *r = Rect::from_min_size(area.min, Vec2::new(area.width(), alto));
            }
        }
        if let Some(a) = accion.take() {
            c.exportar(ui.ctx(), a, f);
        }
    }
}

/// Rango en bytes de la selección del editor, o el cursor como rango vacío; sin estado, el inicio del texto.
fn rango_seleccionado(ctx: &egui::Context, id: Id, texto: &str) -> Range<usize> {
    let Some(r) = egui::TextEdit::load_state(ctx, id).and_then(|e| e.cursor.char_range()) else { return 0..0 };
    let [a, b] = r.sorted_cursors();
    byte_de_caracter(texto, a.index)..byte_de_caracter(texto, b.index)
}

/// Texto que ejecuta F9 y líneas que lo preceden: la selección, o la línea del cursor si no hay selección.
fn fragmento_a_ejecutar(texto: &str, seleccion: Range<usize>) -> (String, usize) {
    let previas = texto[..seleccion.start].matches('\n').count();
    if !seleccion.is_empty() {
        return (texto[seleccion].to_string(), previas);
    }
    let ini = texto[..seleccion.start].rfind('\n').map_or(0, |p| p + 1);
    let fin = texto[seleccion.start..].find('\n').map_or(texto.len(), |p| seleccion.start + p);
    (texto[ini..fin].to_string(), previas)
}

/// Caracteres de la línea `linea` (desde 1), sin el salto final; una línea inexistente da el final del texto.
fn rango_de_linea(texto: &str, linea: usize) -> Range<usize> {
    let ini: usize = texto.split_inclusive('\n').take(linea.saturating_sub(1)).map(str::len).sum();
    let fin = texto[ini..].find('\n').map_or(texto.len(), |p| ini + p);
    caracter_de_byte(texto, ini)..caracter_de_byte(texto, fin)
}

/// Rectángulo de la línea `n` (desde 0) del texto de un campo, en coordenadas de pantalla.
fn fila_de(salida: &egui::text_edit::TextEditOutput, n: usize) -> Option<Rect> {
    salida.galley.rows.get(n).map(|f| f.rect().translate(salida.galley_pos.to_vec2()))
}

/// Líneas divisorias sobre las `%%` y fondo de la sección que contiene el byte `cursor`.
fn formas_de_secciones(salida: &egui::text_edit::TextEditOutput, texto: &str, cursor: usize, derecha: f32) -> Vec<egui::Shape> {
    let pal = tema::p();
    let marcas = resaltado::lineas_de_seccion(texto);
    if marcas.is_empty() {
        return Vec::new();
    }
    let izquierda = salida.response.rect.left();
    let mut formas = Vec::new();
    let r = resaltado::seccion_en(texto, cursor);
    let primera = texto[..r.start].matches('\n').count();
    let ultima = primera + texto[r].split_inclusive('\n').count().max(1) - 1;
    if let (Some(a), Some(b)) = (fila_de(salida, primera), fila_de(salida, ultima)) {
        formas.push(egui::Shape::rect_filled(Rect::from_min_max(Pos2::new(izquierda, a.top()), Pos2::new(derecha.max(izquierda), b.bottom())), 0.0, pal.acento_fondo.gamma_multiply(0.5)));
    }
    for n in marcas {
        if let Some(f) = fila_de(salida, n) {
            formas.push(egui::Shape::line_segment([Pos2::new(izquierda, f.top()), Pos2::new(derecha.max(izquierda), f.top())], Stroke::new(1.0_f32, pal.linea_fuerte)));
        }
    }
    formas
}

/// Fondos de las coincidencias de la búsqueda que caben en una sola fila; la actual va más intensa.
fn formas_de_coincidencias(salida: &egui::text_edit::TextEditOutput, texto: &str, b: &Busqueda) -> Vec<egui::Shape> {
    let alerta = tema::p().alerta;
    let mut formas = Vec::new();
    for (i, m) in resaltado::buscar(texto, &b.texto, b.mayusculas).iter().enumerate() {
        let a = salida.galley.pos_from_cursor(CCursor::new(caracter_de_byte(texto, m.start)));
        let z = salida.galley.pos_from_cursor(CCursor::new(caracter_de_byte(texto, m.end)));
        if a.min.y == z.min.y {
            let r = Rect::from_min_max(a.min, Pos2::new(z.min.x, a.max.y)).translate(salida.galley_pos.to_vec2());
            formas.push(egui::Shape::rect_filled(r, 2.0, alerta.gamma_multiply(if i == b.actual { 0.7 } else { 0.3 })));
        }
    }
    formas
}

/// Dibuja los candidatos en una lista flotante sobre la entrada, como el completado de MATLAB, para que
/// no la recorte el borde de la consola. Devuelve el candidato pulsado con el ratón, si lo hay.
fn lista_candidatos(ctx: &egui::Context, entrada: Rect, lista: &[String], elegido: usize, seguir: bool) -> Option<usize> {
    let pal = tema::p();
    let mut clic = None;
    egui::Area::new(Id::new(ID_LISTA_CANDIDATOS)).order(egui::Order::Foreground).pivot(Align2::LEFT_BOTTOM).fixed_pos(entrada.left_top()).show(ctx, |ui| {
        egui::Frame::popup(ui.style()).inner_margin(4.0).show(ui, |ui| {
            ui.set_width(260.0);
            egui::ScrollArea::vertical().id_salt("candidatos").max_height(FILAS_CANDIDATOS as f32 * 20.0).show(ui, |ui| {
                ui.spacing_mut().item_spacing.y = 0.0;
                for (i, t) in lista.iter().enumerate() {
                    let (rect, r) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 20.0), Sense::click());
                    let color = if i == elegido {
                        ui.painter().rect_filled(rect, 2.0, pal.acento);
                        pal.sobre_acento
                    } else {
                        if r.hovered() {
                            ui.painter().rect_filled(rect, 2.0, pal.realce);
                        }
                        pal.texto
                    };
                    ui.painter().text(rect.left_center() + Vec2::new(6.0, 0.0), Align2::LEFT_CENTER, t, FontId::monospace(13.0), color);
                    if seguir && i == elegido {
                        r.scroll_to_me(None);
                    }
                    if r.clicked() {
                        clic = Some(i);
                    }
                }
            });
        });
    });
    clic
}

/// Posición del cursor (en caracteres) de un campo de texto, si ha tenido foco alguna vez.
fn cursor_de(ctx: &egui::Context, id: Id) -> Option<usize> {
    egui::TextEdit::load_state(ctx, id)?.cursor.char_range().map(|r| r.primary.index)
}

/// Coloca el cursor de un campo de texto en el carácter `n`.
fn fijar_cursor(ctx: &egui::Context, id: Id, n: usize) {
    fijar_seleccion(ctx, id, n..n);
}

/// Selecciona el rango de caracteres de un campo de texto.
fn fijar_seleccion(ctx: &egui::Context, id: Id, r: Range<usize>) {
    let mut estado = egui::TextEdit::load_state(ctx, id).unwrap_or_default();
    estado.cursor.set_char_range(Some(CCursorRange::two(CCursor::new(r.start), CCursor::new(r.end))));
    estado.store(ctx, id);
}

/// Indica si dos rutas nombran el mismo archivo; en Windows `cd` puede escribirlas con otras mayúsculas.
fn misma_ruta(a: &Path, b: &Path) -> bool {
    a == b || matches!((std::fs::canonicalize(a), std::fs::canonicalize(b)), (Ok(x), Ok(y)) if x == y)
}

/// Identificador del editor de un script, estable aunque cambie la posición de su pestaña.
fn id_editor(g: &Guion) -> Id {
    Id::new(("editor_guion", g.clave))
}

/// Indica si un atajo del editor puede actuar: sin foco o con el foco en uno de sus campos, para no
/// robar la tecla a la consola, al editor de variables ni a otros campos de texto.
fn atajo_del_editor(foco: Option<Id>, propios: &[Id]) -> bool {
    foco.is_none_or(|f| propios.contains(&f))
}

/// Indica si Tab completa el texto anterior al cursor, que acaba en un nombre o en un punto; si no, sangra.
fn tab_completa(antes: &str) -> bool {
    antes.chars().last().is_some_and(|c| c.is_alphanumeric() || c == '_' || c == '.')
}

/// Sustituye los caracteres `inicio..fin` de `texto` por `nuevo`; devuelve el texto y el cursor tras lo insertado.
fn sustituir(texto: &str, inicio: usize, fin: usize, nuevo: &str) -> (String, usize) {
    let (a, b) = (byte_de_caracter(texto, inicio), byte_de_caracter(texto, fin.max(inicio)));
    (format!("{}{}{}", &texto[..a], nuevo, &texto[b..]), inicio + nuevo.chars().count())
}

/// Resultado de aplicar los candidatos del motor a la entrada.
struct Completado {
    texto: String,
    cursor: usize,
    inicio: usize,
    mostrar_lista: bool,
}

/// Aplica el completado de Tab: un candidato sustituye la palabra en curso (desde `inicio` hasta `cursor`,
/// en caracteres); varios dejan su prefijo común y piden mostrar la lista. Sin candidatos no cambia nada.
fn completar(entrada: &str, cursor: usize, inicio: usize, candidatos: &[String]) -> Option<Completado> {
    let inicio = inicio.min(cursor);
    let palabra = cursor - inicio;
    match candidatos {
        [] => None,
        [uno] => {
            let (texto, cursor) = sustituir(entrada, inicio, cursor, uno);
            Some(Completado { texto, cursor, inicio, mostrar_lista: false })
        }
        varios => {
            let comun = prefijo_comun(varios);
            if comun.chars().count() > palabra {
                let (texto, cursor) = sustituir(entrada, inicio, cursor, &comun);
                Some(Completado { texto, cursor, inicio, mostrar_lista: true })
            } else {
                Some(Completado { texto: entrada.to_string(), cursor, inicio, mostrar_lista: true })
            }
        }
    }
}

/// Antepone `previas` saltos de línea a un fragmento para que conserve su numeración en el archivo.
fn con_lineas_previas(texto: &str, previas: usize) -> String {
    format!("{}{texto}", "\n".repeat(previas))
}

/// Convierte el error de una orden en la línea de consola, con enlace si el motor lo sitúa en un archivo.
fn error_de(texto: &str, v: &Value) -> Linea {
    match (v["error_ruta"].as_str(), v["error_linea"].as_u64()) {
        (Some(ruta), Some(linea)) => Linea::ErrorEnArchivo(texto.to_string(), ruta.to_string(), linea as usize),
        _ => Linea::Error(texto.to_string()),
    }
}

/// Aplica a las pestañas de figuras lo que devuelve el motor: elimina las de `cerrar` y después
/// sustituye en su sitio la que comparte `id` con cada figura nueva, o la añade. La pestaña activa
/// pasa a ser la última figura recibida; si solo se cierra, conserva la misma figura o la vecina.
fn actualizar_figuras(figuras: &mut Vec<Figura>, activa: &mut usize, nuevas: Vec<Figura>, cerrar: &[u32]) {
    let cerrada = |f: &Figura| f.id().is_some_and(|n| cerrar.contains(&n));
    let anteriores = figuras.iter().take(*activa).filter(|f| cerrada(f)).count();
    figuras.retain(|f| !cerrada(f));
    *activa = activa.saturating_sub(anteriores).min(figuras.len().saturating_sub(1));
    for nueva in nuevas {
        let existente = nueva.id().and_then(|n| figuras.iter().position(|f| f.id() == Some(n)));
        match existente {
            Some(i) => {
                figuras[i] = nueva;
                *activa = i;
            }
            None => {
                figuras.push(nueva);
                *activa = figuras.len() - 1;
            }
        }
    }
}

/// Indica si un script es MATLAB por su extensión `.m`.
fn es_matlab(nombre: &str) -> bool {
    nombre.to_lowercase().ends_with(".m")
}

/// Primer nombre `scriptN.<ext>` (N desde 1) que no usa ningún guion abierto.
fn nombre_libre(usados: &[&str], ext: &str) -> String {
    (1..).map(|n| format!("script{n}.{ext}")).find(|c| !usados.iter().any(|u| u.eq_ignore_ascii_case(c))).unwrap_or_default()
}

/// Nombres de archivo sin repetidos (ni por mayúsculas, que en Windows son el mismo archivo): el segundo `a.py`
/// pasa a `a_2.py`, y así.
pub fn nombres_unicos(nombres: &[String]) -> Vec<String> {
    let mut vistos: Vec<String> = vec![];
    let mut salida = vec![];
    for n in nombres {
        let (raiz, ext) = n.rsplit_once('.').map_or((n.as_str(), String::new()), |(r, e)| (r, format!(".{e}")));
        let mut candidato = n.clone();
        let mut k = 2;
        while vistos.contains(&candidato.to_lowercase()) {
            candidato = format!("{raiz}_{k}{ext}");
            k += 1;
        }
        vistos.push(candidato.to_lowercase());
        salida.push(candidato);
    }
    salida
}

/// Lee los `.py` y `.m` de la carpeta `scripts` de un proyecto como guiones, ordenados por nombre. Los que no se
/// pueden leer se devuelven como errores; una carpeta ausente no da guiones ni errores.
pub fn guiones_de(carpeta: &Path) -> (Vec<Guion>, Vec<String>) {
    let (mut guiones, mut errores) = (vec![], vec![]);
    let Ok(lista) = std::fs::read_dir(carpeta) else { return (guiones, errores) };
    let mut rutas: Vec<PathBuf> = lista.filter_map(|e| e.ok().map(|e| e.path())).filter(|p| p.extension().is_some_and(|x| x == "py" || x == "m")).collect();
    rutas.sort();
    for r in rutas {
        match std::fs::read_to_string(&r) {
            Ok(texto) => guiones.push(Guion::nuevo(r.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default(), Some(r), texto, false)),
            Err(e) => errores.push(format!("{}: {e}", r.display())),
        }
    }
    (guiones, errores)
}

/// Resaltado sencillo de sintaxis de Python.
pub fn resaltar(texto: &str) -> LayoutJob {
    const CLAVES: [&str; 30] = ["def", "class", "return", "if", "else", "elif", "for", "while", "in", "import", "from", "as", "with", "try", "except", "finally", "raise", "lambda", "not", "and", "or", "is", "None", "True", "False", "pass", "break", "continue", "yield", "self"];
    let f = FontId::monospace(13.5);
    let mut j = LayoutJob::default();
    let normal = TextFormat { font_id: f.clone(), color: tema::p().texto, ..Default::default() };
    let clave = TextFormat { font_id: f.clone(), color: tema::p().series[2], ..Default::default() };
    let cadena = TextFormat { font_id: f.clone(), color: tema::p().series[2], ..Default::default() };
    let coment = TextFormat { font_id: f.clone(), color: tema::p().texto_3, ..Default::default() };
    let numero = TextFormat { font_id: f.clone(), color: tema::p().series[1], ..Default::default() };
    let func = TextFormat { font_id: f.clone(), color: tema::p().acento_2, ..Default::default() };
    let c: Vec<(usize, char)> = texto.char_indices().collect();
    let fin_de = |k: usize| if k < c.len() { c[k].0 } else { texto.len() };
    let mut i = 0;
    while i < c.len() {
        let ch = c[i].1;
        let ini = c[i].0;
        if ch == '#' {
            let mut k = i;
            while k < c.len() && c[k].1 != '\n' {
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, coment.clone());
            i = k;
        } else if ch == '"' || ch == '\'' {
            let triple = i + 2 < c.len() && c[i + 1].1 == ch && c[i + 2].1 == ch;
            let mut k = i + if triple { 3 } else { 1 };
            while k < c.len() {
                if c[k].1 == '\\' {
                    k += 2;
                    continue;
                }
                if triple {
                    if k + 2 < c.len() && c[k].1 == ch && c[k + 1].1 == ch && c[k + 2].1 == ch {
                        k += 3;
                        break;
                    }
                } else if c[k].1 == ch || c[k].1 == '\n' {
                    k += 1;
                    break;
                }
                k += 1;
            }
            let k = k.min(c.len());
            j.append(&texto[ini..fin_de(k)], 0.0, cadena.clone());
            i = k;
        } else if ch.is_ascii_digit() {
            let mut k = i;
            while k < c.len() && (c[k].1.is_ascii_alphanumeric() || c[k].1 == '.') {
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, numero.clone());
            i = k;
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
        } else {
            let mut k = i + 1;
            while k < c.len() && !(c[k].1.is_alphanumeric() || matches!(c[k].1, '_' | '#' | '"' | '\'')) {
                k += 1;
            }
            j.append(&texto[ini..fin_de(k)], 0.0, normal.clone());
            i = k;
        }
    }
    j
}


/// Dibuja `contenido` en un hijo de `ui` limitado al rectángulo `r`.
fn en_celda(ui: &mut egui::Ui, r: Rect, id: &str, contenido: impl FnOnce(&mut egui::Ui)) {
    let mut hijo = ui.new_child(egui::UiBuilder::new().id_salt(id).max_rect(r));
    hijo.set_clip_rect(r.intersect(ui.clip_rect()));
    contenido(&mut hijo);
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use crate::motor::Mensaje;

    fn lista(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn los_puntos_de_interrupcion_siguen_a_sus_lineas_al_editar() {
        let puntos = |v: &[usize]| v.iter().copied().collect::<BTreeSet<usize>>();
        let mover = |antes: &str, despues: &str| desplazar_puntos(&puntos(&[2, 4]), antes, despues).into_iter().collect::<Vec<_>>();
        let texto = "a\nb\nc\nd";
        assert_eq!(mover(texto, "nueva\na\nb\nc\nd"), [3, 5]);
        assert_eq!(mover(texto, "a\n\nb\nc\nd"), [3, 5], "Intro al principio de la línea del punto");
        assert_eq!(mover(texto, "a\nb\n\nc\nd"), [2, 5], "Intro al final de la línea del punto");
        assert_eq!(mover(texto, "a\nb = 1\nc\nd"), [2, 4]);
        assert_eq!(mover(texto, "a\nc\nd"), [3], "la línea del punto se borra");
        assert_eq!(mover(texto, ""), Vec::<usize>::new());
        assert_eq!(mover(texto, texto), [2, 4]);
    }

    #[test]
    fn se_envian_los_puntos_del_fragmento_y_los_de_archivos_guardados() {
        let mut c = Calculo::nuevo();
        let texto = "a = 1;\nb = 2;\nc = 3;";
        for (nombre, ruta, sucio, linea) in [("x.m", None, true, 2), ("f.m", Some("C:/t/f.m"), false, 3), ("g.m", Some("C:/t/g.m"), true, 1), ("p.py", Some("C:/t/p.py"), false, 1)] {
            let mut g = Guion::nuevo(nombre.into(), ruta.map(PathBuf::from), texto.into(), false);
            g.sucio = sucio;
            g.alternar_punto(linea);
            c.guiones.push(g);
        }
        let x = c.guiones[1].clave;
        let f = json!([PathBuf::from("C:/t/f.m").display().to_string(), [3]]);
        c.lanzado = Some(Lanzado { clave: x, ruta: None, lineas: 1..4, texto: texto.into() });
        assert_eq!(c.puntos_para_motor(), [json!([null, [2]]), f.clone()]);
        assert!(matches!(c.historia.last(), Some(Linea::Nota(t)) if t.contains("g.m")));
        c.lanzado = Some(Lanzado { clave: x, ruta: None, lineas: 3..4, texto: texto.into() });
        assert_eq!(c.puntos_para_motor(), std::slice::from_ref(&f), "el punto queda fuera de la sección ejecutada");
        c.guiones[1].texto = format!("% nota\n\n{texto}");
        c.lanzado = Some(Lanzado { clave: x, ruta: None, lineas: 1..4, texto: texto.into() });
        c.guiones[1].ruta = Some("C:/t/x.m".into());
        assert_eq!(c.puntos_para_motor(), [json!([null, [2]]), f.clone()], "se numeran como en el texto que se ejecuta y conservan su ruta aunque se guarde");
        let avisos = c.historia.iter().filter(|l| matches!(l, Linea::Nota(t) if t.contains("g.m"))).count();
        assert_eq!(avisos, 1, "el aviso no se repite en cada avance");
        c.lanzado = None;
        assert_eq!(c.puntos_para_motor(), [f], "un script sin guardar solo cuenta si es el que se ejecuta");
    }

    #[test]
    fn una_parada_libera_la_consola_y_senala_la_sentencia() {
        let (mut c, mut compartido) = (Calculo::nuevo(), Compartido::default());
        c.guiones.push(Guion::nuevo("x.m".into(), None, "a = 1;\nb = f(a);".into(), false));
        c.lanzado = Some(Lanzado { clave: c.guiones[1].clave, ruta: None, lineas: 1..3, texto: String::new() });
        c.id_eval = Some(7);
        let v = json!({"pila": [{"funcion": "<module>", "ruta": null, "linea": 2}], "salida": "a = 1\n", "variables": []});
        c.recibir_parada(6, &v, &mut compartido);
        assert!(c.parada.is_none(), "una parada de otra petición se ignora");
        c.recibir_parada(7, &v, &mut compartido);
        let p = c.parada.as_ref().expect("parada");
        assert_eq!((p.linea, p.clave, c.activo, c.id_eval), (2, Some(c.guiones[1].clave), 1, None));
        assert_eq!(c.indicador(true), "K>>");
        assert!(c.recibir(7, true, &json!({"error": "Detenido por el usuario."}), "", &mut compartido));
        assert!(c.parada.is_none() && c.id_eval.is_none());
    }

    /// Dibuja la página una vez por grupo de eventos y devuelve el texto dibujado que empieza por `buscado`.
    fn cuadros(c: &mut Calculo, m: &mut Motor, v: &mut Compartido, ctx: &egui::Context, grupos: Vec<Vec<egui::Event>>, buscado: &str) -> Option<egui::epaint::TextShape> {
        let mut hallado = None;
        for events in grupos {
            let entrada = egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1440.0, 900.0))), events, ..Default::default() };
            let r = ctx.run(entrada, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| c.ui(ui, m, v));
            });
            hallado = r.shapes.into_iter().find_map(|f| match f.shape {
                egui::Shape::Text(t) if t.galley.text().starts_with(buscado) => Some(t),
                _ => None,
            });
        }
        hallado
    }

    fn tecla(key: Key, modifiers: Modifiers) -> Vec<Vec<egui::Event>> {
        vec![vec![egui::Event::Key { key, physical_key: None, pressed: true, repeat: false, modifiers }], vec![]]
    }

    /// Clic en la fila `linea` de un texto dibujado, tras los cuadros necesarios para que no cuente como doble.
    fn clic(t: &egui::epaint::TextShape, linea: usize) -> Vec<Vec<egui::Event>> {
        let alto = t.galley.size().y / t.galley.text().split('\n').count() as f32;
        let pos = t.pos + Vec2::new(4.0, (linea as f32 - 0.5) * alto);
        let boton = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Modifiers::NONE };
        let mut grupos = vec![vec![]; 60];
        grupos.extend([vec![egui::Event::PointerMoved(pos)], vec![boton(true)], vec![boton(false)], vec![]]);
        grupos
    }

    /// Atiende al motor hasta la próxima parada o hasta que termine lo que se ejecuta; devuelve la línea detenida.
    fn atender(c: &mut Calculo, m: &mut Motor, v: &mut Compartido) -> Option<usize> {
        let fin = std::time::Instant::now() + std::time::Duration::from_secs(60);
        while std::time::Instant::now() < fin {
            for msg in m.recibir() {
                match msg {
                    Mensaje::Parada { id, valor } => {
                        c.recibir_parada(id, &valor, v);
                        return c.parada.as_ref().map(|p| p.linea);
                    }
                    Mensaje::Respuesta { id, ok, valor, error } => {
                        assert!(ok && valor["error"].is_null(), "{valor} {error}");
                        if c.recibir(id, ok, &valor, &error, v) && c.id_eval.is_none() {
                            return None;
                        }
                    }
                    _ => {}
                }
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        panic!("el motor no respondió");
    }

    #[test]
    fn el_editor_atiende_el_margen_y_las_teclas_del_depurador() {
        const NINGUNO: Modifiers = Modifiers::NONE;
        const CONTROL: Modifiers = Modifiers { ctrl: true, command: true, ..Modifiers::NONE };
        let texto = "a = 1;\nb = doble(a);\nc = b;\nd = c;\n% e = d;\nfunction y = doble(x)\n  y = 2 * x;\nend";
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        c.guiones.push(Guion::nuevo("x.m".into(), None, texto.into(), false));
        c.activo = 1;
        let puntos = |c: &Calculo| c.guiones[1].puntos.iter().copied().collect::<Vec<_>>();
        let margen = cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "      1\n").expect("margen con los números");
        let codigo = cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], "a = 1;").expect("texto del script");

        cuadros(&mut c, &mut m, &mut v, &ctx, clic(&margen, 2), "");
        assert_eq!(puntos(&c), [2], "clic en el margen");
        cuadros(&mut c, &mut m, &mut v, &ctx, clic(&codigo, 4), "");
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::F12, NINGUNO), "");
        assert_eq!(puntos(&c), [2, 4], "F12 pone un punto en la línea del cursor");
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::F12, NINGUNO), "");
        assert_eq!(puntos(&c), [2], "F12 lo quita");
        cuadros(&mut c, &mut m, &mut v, &ctx, clic(&codigo, 5), "");
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::T, CONTROL), "");
        assert_eq!(c.guiones[1].texto, texto.replace("% e", "e"), "Ctrl+T solo quita el comentario");

        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::F5, NINGUNO), "");
        assert_eq!(atender(&mut c, &mut m, &mut v), Some(2), "F5 se detiene en el punto");
        for (tecla_, modificador, linea) in [(Key::F11, NINGUNO, 7), (Key::F11, Modifiers::SHIFT, 3), (Key::F10, NINGUNO, 4)] {
            cuadros(&mut c, &mut m, &mut v, &ctx, tecla(tecla_, modificador), "");
            assert_eq!(atender(&mut c, &mut m, &mut v), Some(linea), "{tecla_:?} {modificador:?}");
        }
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::F5, NINGUNO), "");
        assert_eq!(atender(&mut c, &mut m, &mut v), None, "F5 continúa hasta el final");

        cuadros(&mut c, &mut m, &mut v, &ctx, clic(&codigo, 1), "");
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::F9, NINGUNO), "");
        assert!(c.historia.iter().any(|l| matches!(l, Linea::Nota(t) if t == "» ejecutando la línea 1")));
        assert_eq!(atender(&mut c, &mut m, &mut v), None, "F9 ejecuta solo esa línea");
    }

    #[test]
    fn el_editor_de_variables_no_escribe_en_otro_espacio_de_trabajo() {
        let texto = "x = 1789;\nb = doble(5123);\nx = x + 1;\nfunction y = doble(x)\n  y = 2 * x;\nend";
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        c.guiones.push(Guion::nuevo("x.m".into(), None, texto.into(), false));
        c.activo = 1;
        c.guiones[1].alternar_punto(5);
        c.correr_guion(&mut m);
        assert_eq!(atender(&mut c, &mut m, &mut v), Some(5));
        c.atender_editor_variables(&mut m, AccionVariable::Abrir("x".into()));
        atender(&mut c, &mut m, &mut v);
        let celda = cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "5123.0").expect("en la parada, la x de la función");
        cuadros(&mut c, &mut m, &mut v, &ctx, clic(&celda, 1), "");

        c.avanzar(&mut m, "continuar");
        c.atender_editor_variables(&mut m, AccionVariable::Asignar { nombre: "x".into(), fila: 0, columna: 0, valor: "99".into() });
        assert!(c.id_asignar.is_none() && c.aviso == OCUPADO, "con la ejecución en marcha no se escribe");
        while c.ejecutando() {
            atender(&mut c, &mut m, &mut v);
        }
        assert!(c.aviso.is_empty(), "el aviso se retira al terminar");
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::Enter, Modifiers::NONE), "");
        assert!(c.id_asignar.is_none(), "la celda que estaba abierta no llega a la x de la sesión");
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], "Valores anteriores").is_some());

        c.atender_editor_variables(&mut m, AccionVariable::Abrir("x".into()));
        atender(&mut c, &mut m, &mut v);
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "1790.0").is_some(), "al volver a abrirla, la x de la sesión");
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], "Valores anteriores").is_none());
    }

    #[test]
    fn una_pestana_que_puede_estar_desfasada_lo_dice_y_no_admite_escritura() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        for cambio in ["A = 1:5;", "clear A", ""] {
            c.evaluar(&mut m, "A = [1789 20];", "matlab");
            atender(&mut c, &mut m, &mut v);
            c.atender_editor_variables(&mut m, AccionVariable::Abrir("A".into()));
            atender(&mut c, &mut m, &mut v);
            assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "1789.0").is_some());
            assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], "Valores anteriores").is_none(), "recién abierta");
            if cambio.is_empty() {
                c.atender_acciones_variables(&mut m, &mut v, true, false);
            } else {
                c.evaluar(&mut m, cambio, "matlab");
                atender(&mut c, &mut m, &mut v);
            }
            let celda = cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "1789.0").expect("la pestaña sigue abierta");
            assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], "Valores anteriores").is_some(), "tras «{cambio}»");
            let escribir = vec![vec![egui::Event::Text("9".into())]];
            for grupos in [clic(&celda, 1), escribir, tecla(Key::Enter, Modifiers::NONE)] {
                cuadros(&mut c, &mut m, &mut v, &ctx, grupos, "");
            }
            assert!(c.id_asignar.is_none(), "tras «{cambio}» no se escribe");
        }
    }

    #[test]
    fn un_cambio_ajeno_a_la_consola_caduca_las_pestanas_y_avisa_de_la_celda_sin_enviar() {
        const SIN_ENVIAR: &str = "La celda que se estaba escribiendo";
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        let vista = vec![vec![]; 3];
        let ajeno = json!([{"nombre": "A", "tipo": "double", "forma": "1×2", "resumen": ""}]);
        c.evaluar(&mut m, "A = [1789 20];", "matlab");
        atender(&mut c, &mut m, &mut v);
        c.atender_editor_variables(&mut m, AccionVariable::Abrir("A".into()));
        atender(&mut c, &mut m, &mut v);
        let celda = cuadros(&mut c, &mut m, &mut v, &ctx, vista.clone(), "1789.0").expect("la pestaña abierta");
        c.atender_editor_variables(&mut m, AccionVariable::Asignar { nombre: "A".into(), fila: 1, columna: 2, valor: "31".into() });
        atender(&mut c, &mut m, &mut v);
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vista.clone(), "Valores anteriores").is_none(), "asignar no la caduca");

        for grupos in [clic(&celda, 1), vec![vec![egui::Event::Text("9".into())]]] {
            cuadros(&mut c, &mut m, &mut v, &ctx, grupos, "");
        }
        // Lo que hacen las respuestas de simular, linealizar, herramientas e importaciones
        v.fijar_variables(&ajeno);
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vista.clone(), "Valores anteriores").is_some());
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]], SIN_ENVIAR).is_some());
        cuadros(&mut c, &mut m, &mut v, &ctx, tecla(Key::Enter, Modifiers::NONE), "");
        assert!(c.id_asignar.is_none(), "no se escribe sobre los valores nuevos");

        v.fijar_variables(&ajeno);
        c.atender_editor_variables(&mut m, AccionVariable::Abrir("A".into()));
        atender(&mut c, &mut m, &mut v);
        assert!(cuadros(&mut c, &mut m, &mut v, &ctx, vista, "Valores anteriores").is_none(), "abierta después del cambio");
    }

    #[test]
    fn la_celda_a_medio_escribir_llega_antes_de_reanudar_o_ejecutar() {
        let ctx = egui::Context::default();
        tema::aplicar(&ctx, tema::Modo::Claro);
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        c.guiones.push(Guion::nuevo("x.m".into(), None, "x = 1789;\nz = 0;\nb = x;".into(), false));
        c.guiones.push(Guion::nuevo("y.m".into(), None, "b = x;".into(), false));
        c.activo = 1;
        c.guiones[1].alternar_punto(2);
        c.correr_guion(&mut m);
        assert_eq!(atender(&mut c, &mut m, &mut v), Some(2));
        for _ in 0..2 {
            c.atender_editor_variables(&mut m, AccionVariable::Abrir("x".into()));
            atender(&mut c, &mut m, &mut v);
            let celda = cuadros(&mut c, &mut m, &mut v, &ctx, vec![vec![]; 3], "1789.0").expect("la celda de x");
            cuadros(&mut c, &mut m, &mut v, &ctx, clic(&celda, 1), "");
            for grupos in [tecla(Key::End, Modifiers::NONE), vec![vec![egui::Event::Text("9".into())]]] {
                cuadros(&mut c, &mut m, &mut v, &ctx, grupos, "");
            }
            if c.parada.is_some() {
                c.avanzar(&mut m, "continuar");
            } else {
                c.activo = 2;
                c.correr_guion(&mut m);
            }
            while c.ejecutando() {
                atender(&mut c, &mut m, &mut v);
            }
            let b = v.variables.iter().find(|x| x.nombre == "b").expect("b calculada");
            assert!(b.resumen.contains("1789.09"), "{}", b.resumen);
            assert!(c.aviso.is_empty(), "{}", c.aviso);
            c.evaluar(&mut m, "x = 1789; b = 0;", "matlab");
            atender(&mut c, &mut m, &mut v);
        }
    }

    #[test]
    fn guardar_con_otro_nombre_en_la_parada_conserva_la_pestana_y_los_puntos() {
        let (mut c, mut m, mut v) = (Calculo::nuevo(), Motor::iniciar(), Compartido::default());
        c.guiones.push(Guion::nuevo("x.m".into(), None, "a = 1;\nb = 2;\nc = 3;".into(), false));
        c.activo = 1;
        for linea in [1, 3] {
            c.guiones[1].alternar_punto(linea);
        }
        c.correr_guion(&mut m);
        assert_eq!(atender(&mut c, &mut m, &mut v), Some(1));
        c.guiones[1].ruta = Some(std::env::temp_dir().join("heliora_nuevo.m"));
        c.avanzar(&mut m, "continuar");
        assert_eq!(atender(&mut c, &mut m, &mut v), Some(3));
        assert_eq!(c.parada.as_ref().and_then(|p| p.clave), Some(c.guiones[1].clave));
    }

    #[test]
    fn la_descripcion_de_una_parada_nombra_la_funcion_y_quien_la_llama() {
        let pila = [json!({"funcion": "doble", "ruta": "/t/doble.m", "linea": 3}), json!({"funcion": "<module>", "ruta": "/t/guion.m", "linea": 5}), json!({"funcion": "<module>", "ruta": null, "linea": 1})];
        assert_eq!(describir_parada(&pila), "Detenido en doble, línea 3 ← guion.m, línea 5 ← el código ejecutado, línea 1");
    }

    #[test]
    fn un_candidato_unico_sustituye_la_palabra_hasta_el_cursor() {
        let c = completar("y = sin(ángulo) + 1", 7, 4, &lista(&["sinh"])).unwrap();
        assert_eq!(c.texto, "y = sinh(ángulo) + 1");
        assert_eq!(c.cursor, 8);
        assert!(!c.mostrar_lista);
    }

    #[test]
    fn varios_candidatos_aplican_el_prefijo_comun_con_texto_no_ascii() {
        let c = completar("añ", 2, 0, &lista(&["añadir", "añadido", "año"])).unwrap();
        assert_eq!(c.texto, "añ");
        assert!(c.mostrar_lista);
        let c = completar("añ", 2, 0, &lista(&["añadir", "añadido"])).unwrap();
        assert_eq!(c.texto, "añadi");
        assert_eq!(c.cursor, 5);
        assert!(c.mostrar_lista);
    }

    #[test]
    fn la_busqueda_sin_coincidencias_tras_cambiar_el_texto_no_selecciona_nada() {
        let mut texto = "a = 1".to_string();
        let mut b = Busqueda { actual: 0, ..Default::default() };
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, Default::default()), (false, None));
        b.texto = "zz".into();
        let ir = OrdenBusqueda { ir: true, ..Default::default() };
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, ir), (false, None));
        b.texto = "a".into();
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, ir), (false, Some(0..1)));
    }

    #[test]
    fn reemplazar_por_un_texto_que_contiene_el_patron_avanza() {
        let mut texto = "valor x valor".to_string();
        let mut b = Busqueda { texto: "valor".into(), reemplazo: "valor_max".into(), ..Default::default() };
        let uno = OrdenBusqueda { uno: true, ..Default::default() };
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, uno), (true, Some(12..17)));
        aplicar_busqueda(&mut texto, &mut b, uno);
        assert_eq!(texto, "valor_max x valor_max");
    }

    #[test]
    fn reemplazar_una_selecciona_la_siguiente_coincidencia() {
        let mut texto = "añ x añ".to_string();
        let mut b = Busqueda { texto: "añ".into(), reemplazo: "b".into(), ..Default::default() };
        let uno = OrdenBusqueda { uno: true, ..Default::default() };
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, uno), (true, Some(4..7)));
        assert_eq!(texto, "b x añ");
        let todos = OrdenBusqueda { todos: true, ..Default::default() };
        assert_eq!(aplicar_busqueda(&mut texto, &mut b, todos), (true, None));
        assert_eq!(texto, "b x b");
    }

    #[test]
    fn tab_completa_tras_un_nombre_y_sangra_en_lo_demas() {
        assert!(tab_completa("x = np.li"));
        assert!(tab_completa("s."));
        assert!(tab_completa("año"));
        assert!(!tab_completa(""));
        assert!(!tab_completa("for k in r:\n"));
        assert!(!tab_completa("x = f(1, "));
    }

    #[test]
    fn los_atajos_del_editor_no_actuan_con_el_foco_en_otro_campo() {
        let a = Guion::nuevo("a.m".into(), None, String::new(), false);
        let b = Guion::nuevo("a.m".into(), None, String::new(), false);
        assert_ne!(id_editor(&a), id_editor(&b));
        assert!(atajo_del_editor(None, &[id_editor(&a)]));
        assert!(atajo_del_editor(Some(id_editor(&a)), &[id_editor(&a)]));
        assert!(!atajo_del_editor(Some(Id::new(ID_CONSOLA)), &[id_editor(&a)]));
    }

    #[test]
    fn la_misma_ruta_se_reconoce_con_otras_mayusculas_o_separadores() {
        let dir = std::env::temp_dir().join("heliora_misma_ruta");
        std::fs::create_dir_all(&dir).unwrap();
        let f = dir.join("Principal.m");
        std::fs::write(&f, "x = 1;").unwrap();
        assert!(misma_ruta(&f, &dir.join(".").join("Principal.m")));
        if cfg!(windows) {
            assert!(misma_ruta(&f, Path::new(&f.display().to_string().to_lowercase())));
        }
        assert!(!misma_ruta(&f, &dir.join("otro.m")));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn sin_candidatos_no_cambia_nada() {
        assert!(completar("abc", 3, 0, &[]).is_none());
    }

    #[test]
    fn la_seleccion_se_ejecuta_con_las_lineas_previas_y_sin_seleccion_la_linea() {
        let t = "a = 1\nb = 2\nc = 3";
        assert_eq!(fragmento_a_ejecutar(t, 6..11), ("b = 2".to_string(), 1));
        assert_eq!(fragmento_a_ejecutar(t, 8..8), ("b = 2".to_string(), 1));
        assert_eq!(fragmento_a_ejecutar(t, 15..15), ("c = 3".to_string(), 2));
    }

    #[test]
    fn el_rango_de_una_linea_se_da_en_caracteres() {
        assert_eq!(rango_de_linea("ñ\nabc\nz", 2), 2..5);
        assert_eq!(rango_de_linea("ñ\nabc", 9), 5..5);
    }

    #[test]
    fn un_fragmento_conserva_su_numeracion_y_el_error_enlaza_al_archivo() {
        let (t, previas) = fragmento_a_ejecutar("a\nb\nñ = q", 4..10);
        assert_eq!(con_lineas_previas(&t, previas), "\n\nñ = q");
        let v = json!({"error_ruta": "C:/a.m", "error_linea": 3});
        assert!(matches!(error_de("e", &v), Linea::ErrorEnArchivo(_, _, 3)));
        assert!(matches!(error_de("e", &json!({})), Linea::Error(_)));
    }

    #[test]
    fn un_script_nuevo_no_repite_el_nombre_de_uno_abierto() {
        assert_eq!(nombre_libre(&["ejemplo.py"], "py"), "script1.py");
        assert_eq!(nombre_libre(&["script1.m"], "m"), "script2.m");
        // Con script1 cerrado y script2 abierto, el siguiente no puede volver a llamarse script2
        assert_eq!(nombre_libre(&["ejemplo.py", "script2.py"], "py"), "script1.py");
        assert_eq!(nombre_libre(&["script1.py", "Script2.PY"], "py"), "script3.py");
    }

    #[test]
    fn al_guardar_dos_scripts_con_el_mismo_nombre_no_se_pisan() {
        let n: Vec<String> = ["a.py", "b.py", "A.py", "a.py"].iter().map(|s| s.to_string()).collect();
        assert_eq!(nombres_unicos(&n), ["a.py", "b.py", "A_2.py", "a_3.py"]);
    }

    #[test]
    fn los_scripts_de_un_proyecto_se_cargan_con_su_ruta_y_en_orden() {
        let dir = std::env::temp_dir().join(format!("heliora_scripts_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("b.py"), "print(2)").unwrap();
        std::fs::write(dir.join("a.py"), "print(1)").unwrap();
        std::fs::write(dir.join("notas.txt"), "no").unwrap();
        let (g, e) = guiones_de(&dir);
        assert!(e.is_empty());
        assert_eq!(g.iter().map(|x| x.nombre.as_str()).collect::<Vec<_>>(), ["a.py", "b.py"]);
        assert_eq!(g[0].ruta.as_deref(), Some(dir.join("a.py").as_path()));
        assert_eq!(g[1].texto, "print(2)");
        let (g, e) = guiones_de(&dir.join("no_existe"));
        assert!(g.is_empty() && e.is_empty());
        let mut c = Calculo::nuevo();
        c.fijar_guiones(vec![]);
        assert_eq!(c.guiones.len(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    fn con_id(id: Option<u32>, titulo: &str) -> Figura {
        let mut v = json!({"titulo": titulo, "series": []});
        if let Some(n) = id {
            v["id"] = json!(n);
        }
        Figura::desde_json(&v)
    }

    fn ids(f: &[Figura]) -> Vec<Option<u32>> {
        f.iter().map(Figura::id).collect()
    }

    #[test]
    fn una_figura_con_id_existente_sustituye_en_su_sitio_y_se_activa() {
        let mut figs = vec![con_id(Some(1), "a"), con_id(None, "b"), con_id(Some(2), "c")];
        let mut activa = 2;
        actualizar_figuras(&mut figs, &mut activa, vec![con_id(Some(1), "nueva")], &[]);
        assert_eq!(ids(&figs), [Some(1), None, Some(2)]);
        assert_eq!((figs[0].titulo(), activa), ("nueva", 0));
    }

    #[test]
    fn las_figuras_nuevas_o_sin_id_se_anaden_al_final() {
        let mut figs = vec![con_id(Some(1), "a")];
        let mut activa = 0;
        actualizar_figuras(&mut figs, &mut activa, vec![con_id(Some(2), "b"), con_id(None, "c"), con_id(None, "d")], &[]);
        assert_eq!(ids(&figs), [Some(1), Some(2), None, None]);
        assert_eq!(activa, 3);
    }

    #[test]
    fn cerrar_elimina_pestañas_y_ajusta_la_activa_sin_salirse() {
        let mut figs = vec![con_id(Some(1), "a"), con_id(Some(2), "b"), con_id(None, "c"), con_id(Some(3), "d")];
        let mut activa = 3;
        actualizar_figuras(&mut figs, &mut activa, vec![], &[1, 9]);
        assert_eq!(ids(&figs), [Some(2), None, Some(3)]);
        assert_eq!(figs[activa].id(), Some(3));
        activa = 2;
        actualizar_figuras(&mut figs, &mut activa, vec![], &[3]);
        assert_eq!(activa, 1);
        actualizar_figuras(&mut figs, &mut activa, vec![], &[2]);
        assert_eq!((figs.len(), activa), (1, 0));
    }

    #[test]
    fn cerrar_todas_deja_la_lista_vacia_y_la_activa_en_cero() {
        let mut figs = vec![con_id(Some(1), "a")];
        let mut activa = 0;
        actualizar_figuras(&mut figs, &mut activa, vec![], &[1]);
        assert!(figs.is_empty());
        assert_eq!(activa, 0);
    }

    #[test]
    fn cerrar_se_aplica_antes_que_las_figuras_nuevas() {
        let mut figs = vec![con_id(Some(1), "vieja")];
        let mut activa = 0;
        actualizar_figuras(&mut figs, &mut activa, vec![con_id(Some(1), "nueva")], &[1]);
        assert_eq!((figs.len(), figs[0].titulo()), (1, "nueva"));
    }
}
