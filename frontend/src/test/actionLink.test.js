import { describe, expect, it } from 'vitest';
import { actionLink } from '../lib/actionLink';

describe('actionLink (botón "Ver más" de una notificación)', () => {
  it('abre en otra pestaña la URL absoluta de otro portal (Eventos, I-08)', () => {
    expect(actionLink('https://eventos.example.app/eventos/12')).toEqual({
      kind: 'external',
      href: 'https://eventos.example.app/eventos/12',
    });
  });

  it('navega dentro del portal docente solo con rutas propias', () => {
    expect(actionLink('/cursos/42/calificaciones')).toEqual({ kind: 'internal', to: '/cursos/42/calificaciones' });
    expect(actionLink('/actas/7')).toEqual({ kind: 'internal', to: '/actas/7' });
  });

  it('sin botón para rutas relativas de otros portales o valores vacíos', () => {
    expect(actionLink('/events/12')).toBeNull();
    expect(actionLink('/student/subjects/15/results/7')).toBeNull();
    expect(actionLink('javascript:alert(1)')).toBeNull();
    expect(actionLink('')).toBeNull();
    expect(actionLink(null)).toBeNull();
  });
});
