// Destino del botón "Ver más" de una notificación de CORE (`actionUrl`).
// - URL absoluta http(s) (p. ej. Eventos manda la de su portal): se abre en otra pestaña.
// - Ruta relativa de ESTE portal: se navega dentro de la app.
// - Cualquier otra ruta relativa (de otro portal, p. ej. /student/... o /events/...): sin botón, porque el
//   router la mandaría a "*" (inicio).

// Prefijos de las rutas de src/App.jsx (mantener alineado si se agregan pantallas).
const OWN_ROUTES = /^\/(cursos|actas|calendario|notificaciones|compras|cuenta|perfil)(\/|$|\?)/;

export function actionLink(actionUrl) {
  if (typeof actionUrl !== 'string' || !actionUrl.trim()) return null;
  const url = actionUrl.trim();
  if (/^https?:\/\//i.test(url)) {
    try {
      return { kind: 'external', href: new URL(url).toString() };
    } catch {
      return null;
    }
  }
  if (url === '/' || OWN_ROUTES.test(url)) return { kind: 'internal', to: url };
  return null;
}
