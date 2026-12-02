import { useEffect } from 'react';
import { useDispatch, useStore } from 'react-redux';
import { api } from '../api/api';
import { startNotificationsSocket } from '../lib/notificationsSocket';

/**
 * Mantiene UNA conexión Socket.IO con CORE mientras haya sesión (se monta en RequireAuth, no por pantalla).
 * Cuando llega una notificación, o al reconectar, invalida la caché: el contador de la campana y el listado
 * se actualizan solos, sin consultar cada 30 s.
 */
export default function RealtimeNotifications() {
  const dispatch = useDispatch();
  const store = useStore();

  useEffect(() => {
    const refresh = () => dispatch(api.util.invalidateTags(['Notification']));
    let lastAuthCheck = 0;
    return startNotificationsSocket({
      getToken: () => store.getState().auth.accessToken,
      onCreated: refresh,
      onConnected: refresh,
      // Token vencido: una consulta autenticada dispara el refresh (solo con 401, nunca desloguea por una caída de red)
      // y el reintento automático del socket ya toma el token nuevo.
      // Como mucho una vez cada 30 s: si el servidor está caído no se debe generar una tormenta de requests.
      onAuthError: () => {
        if (Date.now() - lastAuthCheck < 30000) return;
        lastAuthCheck = Date.now();
        dispatch(api.endpoints.getUnreadCount.initiate(undefined, { forceRefetch: true }));
      },
    });
  }, [dispatch, store]);

  return null;
}
