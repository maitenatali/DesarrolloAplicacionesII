import { io } from 'socket.io-client';

/**
 * Notificaciones en tiempo real (reemplaza el polling): Socket.IO de CORE, namespace `/notifications`,
 * evento `notification.created` (planilla CORE v5, canal WebSocket).
 *
 * El navegador se conecta al MISMO origen que la web (`/socket.io`): en local lo reenvía el proxy de Vite y en Docker /
 * Railway el nginx del front, igual que el resto de las rutas de CORE. Si CORE se sirve desde otro dominio, se
 * define VITE_CORE_WS_URL al compilar.
 */
export const NOTIFICATION_CREATED = 'notification.created';
export const SOCKET_PATH = '/socket.io';
export const SOCKET_NAMESPACE = '/notifications';

export function realtimeUrl(env = import.meta.env, origin = window.location.origin) {
  const base = (env?.VITE_CORE_WS_URL || origin).replace(/\/$/, '');
  return `${base}${SOCKET_NAMESPACE}`;
}

/**
 * Abre la conexión y devuelve la función para cerrarla.
 * - `getToken()` se evalúa en CADA (re)conexión, así que siempre viaja el access token vigente.
 * - `onConnected` corre al conectar y al reconectar: sirve para recuperar lo que llegó mientras estaba caído.
 * - `onAuthError` corre si CORE rechaza la conexión (token vencido): el que llama renueva la sesión y socket.io reintenta.
 */
export function startNotificationsSocket({ getToken, onCreated, onConnected, onAuthError, factory = io, url = realtimeUrl() }) {
  const socket = factory(url, {
    path: SOCKET_PATH,
    transports: ['websocket', 'polling'],
    withCredentials: true,
    reconnectionDelayMax: 10000,
    auth: (cb) => cb({ token: getToken() }),
  });
  socket.on('connect', () => onConnected?.());
  socket.on(NOTIFICATION_CREATED, (payload) => onCreated?.(payload));
  socket.on('connect_error', (err) => onAuthError?.(err));
  return () => {
    socket.off();
    socket.close();
  };
}
