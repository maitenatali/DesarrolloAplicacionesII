import { describe, expect, it, vi } from 'vitest';
import { NOTIFICATION_CREATED, realtimeUrl, startNotificationsSocket } from '../lib/notificationsSocket';

function fakeFactory() {
  const handlers = {};
  const socket = {
    on: vi.fn((ev, fn) => (handlers[ev] = fn)),
    off: vi.fn(),
    close: vi.fn(),
  };
  const factory = vi.fn(() => socket);
  return { factory, socket, handlers };
}

describe('notificationsSocket', () => {
  it('usa el mismo origen salvo que se configure VITE_CORE_WS_URL', () => {
    expect(realtimeUrl({}, 'https://web.example.com')).toBe('https://web.example.com/notifications');
    expect(realtimeUrl({ VITE_CORE_WS_URL: 'https://core.example.com/' }, 'https://web.example.com')).toBe(
      'https://core.example.com/notifications',
    );
  });

  it('se conecta al namespace /notifications con el token vigente en cada reconexión', () => {
    const { factory } = fakeFactory();
    let token = 't1';
    startNotificationsSocket({ getToken: () => token, factory, url: 'http://x/notifications' });
    const [url, opts] = factory.mock.calls[0];
    expect(url).toBe('http://x/notifications');
    expect(opts.path).toBe('/socket.io');
    const cb = vi.fn();
    opts.auth(cb);
    token = 't2'; // el access token se renovó
    opts.auth(cb);
    expect(cb.mock.calls).toEqual([[{ token: 't1' }], [{ token: 't2' }]]);
  });

  it('avisa cuando llega notification.created, al (re)conectar y si CORE rechaza el token', () => {
    const { factory, handlers } = fakeFactory();
    const onCreated = vi.fn();
    const onConnected = vi.fn();
    const onAuthError = vi.fn();
    startNotificationsSocket({ getToken: () => 't', onCreated, onConnected, onAuthError, factory, url: 'u' });
    handlers.connect();
    handlers[NOTIFICATION_CREATED]({ title: 'Nota publicada' });
    handlers.connect_error(new Error('unauthorized'));
    expect(onConnected).toHaveBeenCalledTimes(1);
    expect(onCreated).toHaveBeenCalledWith({ title: 'Nota publicada' });
    expect(onAuthError).toHaveBeenCalledTimes(1);
  });

  it('cierra la conexión al desmontar', () => {
    const { factory, socket } = fakeFactory();
    const stop = startNotificationsSocket({ getToken: () => 't', factory, url: 'u' });
    stop();
    expect(socket.close).toHaveBeenCalled();
  });
});
