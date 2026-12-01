import { describe, expect, it } from 'vitest';
import { paymentInfo, purchaseCode, purchaseName } from '../lib/purchases';

const purchase = {
  purchaseId: '3f2a9c1e-0000-4000-8000-000000000001',
  currency: 'ARS',
  paymentMethod: 'INSTITUTIONAL_BALANCE',
  items: [{ productName: 'Cuaderno A4 UADE' }, { productName: 'Lapicera' }],
};

describe('compras', () => {
  it('se pagan solo con saldo institucional, nunca con tarjeta', () => {
    const info = paymentInfo(purchase);
    expect(info.title).toBe('Saldo institucional');
    expect(`${info.title} ${info.detail}`).not.toMatch(/tarjeta|crédito|visa/i);
    expect(info.detail).toContain('ARS');
  });

  it('arma código y nombre de la compra', () => {
    expect(purchaseCode(purchase)).toBe('#3F2A9C1E');
    expect(purchaseName(purchase)).toBe('Cuaderno A4 UADE y 1 más');
  });
});
