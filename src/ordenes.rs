//! Historial de órdenes de la consola y utilidades de completado.

/// Número máximo de órdenes conservadas.
const MAXIMO: usize = 1000;

/// Historial de órdenes con navegación filtrada por el prefijo escrito.
#[derive(Debug, Default, Clone, PartialEq)]
pub struct Historial {
    ordenes: Vec<String>,
    /// Índice de la orden mostrada; `None` si no hay navegación en curso.
    pos: Option<usize>,
    /// Texto que había al iniciar la navegación; filtra y se restituye al salir por abajo.
    prefijo: Option<String>,
}

impl Historial {
    /// Crea un historial vacío.
    pub fn nuevo() -> Self {
        Self::default()
    }

    /// Añade una orden: recorta espacios, ignora las vacías y la repetición de la última.
    /// Descarta las más antiguas al superar el máximo y reinicia la navegación.
    pub fn anadir(&mut self, orden: &str) {
        self.reiniciar();
        let orden = orden.trim();
        if orden.is_empty() || self.ordenes.last().is_some_and(|u| u == orden) {
            return;
        }
        self.ordenes.push(orden.to_string());
        if self.ordenes.len() > MAXIMO {
            self.ordenes.remove(0);
        }
    }

    /// Orden anterior que empieza por el prefijo fijado en la primera llamada de la navegación.
    pub fn anterior(&mut self, actual: &str) -> Option<String> {
        if self.pos.is_none() {
            self.prefijo = Some(actual.to_string());
        }
        let prefijo = self.prefijo.as_deref().unwrap_or("");
        let tope = self.pos.unwrap_or(self.ordenes.len());
        let j = (0..tope).rev().find(|&j| self.ordenes[j].starts_with(prefijo))?;
        self.pos = Some(j);
        Some(self.ordenes[j].clone())
    }

    /// Orden siguiente que empieza por el prefijo; al pasar de la última devuelve el prefijo original.
    pub fn siguiente(&mut self) -> Option<String> {
        let pos = self.pos?;
        let prefijo = self.prefijo.clone().unwrap_or_default();
        match (pos + 1..self.ordenes.len()).find(|&j| self.ordenes[j].starts_with(&prefijo)) {
            Some(j) => {
                self.pos = Some(j);
                Some(self.ordenes[j].clone())
            }
            None => {
                self.pos = None;
                Some(prefijo)
            }
        }
    }

    /// Indica si hay una navegación en curso.
    pub fn navegando(&self) -> bool {
        self.pos.is_some()
    }

    /// Termina la navegación en curso.
    pub fn reiniciar(&mut self) {
        self.pos = None;
        self.prefijo = None;
    }

    /// Serializa las órdenes como JSON; conserva las de varias líneas.
    pub fn a_texto(&self) -> String {
        serde_json::to_string(&self.ordenes).unwrap_or_default()
    }

    /// Reconstruye un historial desde `a_texto`; un texto inválido da un historial vacío.
    pub fn desde_texto(texto: &str) -> Historial {
        let mut ordenes: Vec<String> = serde_json::from_str(texto).unwrap_or_default();
        let sobran = ordenes.len().saturating_sub(MAXIMO);
        ordenes.drain(..sobran);
        Historial { ordenes, pos: None, prefijo: None }
    }
}

/// Prefijo común más largo de los candidatos, medido en caracteres.
pub fn prefijo_comun(candidatos: &[String]) -> String {
    let Some((primero, resto)) = candidatos.split_first() else {
        return String::new();
    };
    let mut comun: Vec<char> = primero.chars().collect();
    for c in resto {
        let n = comun.iter().zip(c.chars()).take_while(|(a, b)| *a == b).count();
        comun.truncate(n);
    }
    comun.into_iter().collect()
}

#[cfg(test)]
mod pruebas {
    use super::*;

    fn con(ordenes: &[&str]) -> Historial {
        let mut h = Historial::nuevo();
        for o in ordenes {
            h.anadir(o);
        }
        h
    }

    #[test]
    fn la_navegacion_sigue_activa_hasta_reiniciar() {
        let mut h = con(&["x = 1", "for k = 1:2\n  disp(k)\nend"]);
        assert!(!h.navegando());
        assert_eq!(h.anterior("").as_deref(), Some("for k = 1:2\n  disp(k)\nend"));
        assert!(h.navegando());
        assert_eq!(h.anterior("for k = 1:2\n  disp(k)\nend").as_deref(), Some("x = 1"));
        h.reiniciar();
        assert!(!h.navegando());
    }

    #[test]
    fn recorta_ignora_vacias_y_no_repite_la_ultima() {
        let h = con(&["  a = 1  ", "", "   ", "a = 1", "b", "a = 1"]);
        assert_eq!(h.ordenes, vec!["a = 1", "b", "a = 1"]);
    }

    #[test]
    fn limite_descarta_las_mas_antiguas() {
        let mut h = Historial::nuevo();
        for i in 0..1005 {
            h.anadir(&format!("x{i}"));
        }
        assert_eq!(h.ordenes.len(), 1000);
        assert_eq!(h.ordenes[0], "x5");
        assert_eq!(h.ordenes[999], "x1004");
    }

    #[test]
    fn navega_sin_prefijo() {
        let mut h = con(&["a", "b", "c"]);
        assert_eq!(h.anterior("").as_deref(), Some("c"));
        assert_eq!(h.anterior("c").as_deref(), Some("b"));
        assert_eq!(h.anterior("b").as_deref(), Some("a"));
        assert_eq!(h.anterior("a"), None);
        assert_eq!(h.siguiente().as_deref(), Some("b"));
        assert_eq!(h.siguiente().as_deref(), Some("c"));
        assert_eq!(h.siguiente().as_deref(), Some(""));
        assert_eq!(h.siguiente(), None);
    }

    #[test]
    fn filtra_por_prefijo_y_lo_restituye() {
        let mut h = con(&["plot(x)", "disp(1)", "plot(y)", "zeros(2)"]);
        assert_eq!(h.anterior("pl").as_deref(), Some("plot(y)"));
        assert_eq!(h.anterior("plot(y)").as_deref(), Some("plot(x)"));
        assert_eq!(h.anterior("plot(x)"), None);
        assert_eq!(h.siguiente().as_deref(), Some("plot(y)"));
        assert_eq!(h.siguiente().as_deref(), Some("pl"));
    }

    #[test]
    fn prefijo_sin_coincidencias_no_mueve() {
        let mut h = con(&["a", "b"]);
        assert_eq!(h.anterior("z"), None);
        assert_eq!(h.siguiente(), None);
    }

    #[test]
    fn anadir_reinicia_la_navegacion() {
        let mut h = con(&["a", "b"]);
        h.anterior("");
        h.anadir("c");
        assert_eq!(h.anterior("").as_deref(), Some("c"));
    }

    #[test]
    fn texto_ida_y_vuelta_con_multilinea() {
        let h = con(&["x = 1", "for i=1:3\n  disp(i)\nend", "áñµ \"q\""]);
        let r = Historial::desde_texto(&h.a_texto());
        assert_eq!(r, h);
    }

    #[test]
    fn texto_invalido_da_historial_vacio() {
        assert_eq!(Historial::desde_texto("no es json"), Historial::nuevo());
    }

    #[test]
    fn desde_texto_respeta_el_limite() {
        let todas: Vec<String> = (0..1200).map(|i| format!("o{i}")).collect();
        let h = Historial::desde_texto(&serde_json::to_string(&todas).unwrap());
        assert_eq!(h.ordenes.len(), 1000);
        assert_eq!(h.ordenes[0], "o200");
    }

    #[test]
    fn prefijo_comun_basico() {
        let c = |v: &[&str]| prefijo_comun(&v.iter().map(|s| s.to_string()).collect::<Vec<_>>());
        assert_eq!(c(&[]), "");
        assert_eq!(c(&["zeros"]), "zeros");
        assert_eq!(c(&["zeros", "zerosl", "zer"]), "zer");
        assert_eq!(c(&["a", "b"]), "");
    }

    #[test]
    fn prefijo_comun_por_caracteres() {
        let c = |v: &[&str]| prefijo_comun(&v.iter().map(|s| s.to_string()).collect::<Vec<_>>());
        assert_eq!(c(&["niño_a", "niño_b"]), "niño_");
        // 'á' y 'à' comparten el primer byte UTF-8: un corte por bytes dejaría texto inválido.
        assert_eq!(c(&["á", "à"]), "");
        assert_eq!(c(&["µa", "µb"]), "µ");
    }
}
