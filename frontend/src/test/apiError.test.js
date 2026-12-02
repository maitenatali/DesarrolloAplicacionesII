import { describe, expect, it } from 'vitest';
import { toApiError } from '../api/baseQuery';

describe('toApiError', () => {
  it('usa el detail del problem+json cuando existe', () => {
    const e = toApiError({ status: 409, data: { detail: 'Ya existe un acta vigente.', code: 'ACTA_ALREADY_EXISTS' } });
    expect(e).toMatchObject({ status: 409, code: 'ACTA_ALREADY_EXISTS', detail: 'Ya existe un acta vigente.' });
  });

  it.each([
    [401, /sesión venció/i],
    [403, /permisos/i],
    [404, /no encontramos/i],
    [429, /demasiados intentos/i],
    [502, /módulo/i],
    [503, /no está disponible/i],
    [504, /tardó demasiado/i],
  ])('mensaje en español para %i sin cuerpo', (status, re) => {
    expect(toApiError({ status, data: 'upstream error' }).detail).toMatch(re);
  });

  it('distingue caída de red', () => {
    expect(toApiError({ status: 'FETCH_ERROR', error: 'x' }).detail).toMatch(/conectar/i);
  });
});
