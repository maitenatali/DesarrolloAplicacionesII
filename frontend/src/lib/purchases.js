// Compras de la Tienda del Campus (GET /purchases, shape del evento store.purchase.completed.v1).
export const purchaseCode = (p) => `#${p.purchaseId.slice(0, 8).toUpperCase()}`;

export function purchaseName(p) {
  const first = p.items?.[0]?.productName || 'Compra';
  return p.items?.length > 1 ? `${first} y ${p.items.length - 1} más` : first;
}

/**
 * Medio de pago de una compra. Las compras se abonan ÚNICAMENTE con saldo institucional (débito de la billetera de
 * CORE); el backend lo informa en `paymentMethod`. Nunca se muestra una tarjeta: la tarjeta solo existe al CARGAR saldo.
 */
export function paymentInfo(p) {
  return {
    title: 'Saldo institucional',
    detail: `Débito de tu cuenta institucional UADEnet (${p.currency || 'ARS'})`,
  };
}
