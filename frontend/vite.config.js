import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// En local el front habla con dos servicios, igual que el nginx de Docker / Railway:
//   TEACHER_URL  teacher-service           (por defecto http://localhost:8080; BACKEND_URL se mantiene como alias)
//   CORE_URL     CORE o mock-core externo  (por defecto http://localhost:8090): auth, wallet, notificaciones, Socket.IO
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const teacher = env.TEACHER_URL || env.BACKEND_URL || 'http://localhost:8080';
  const core = env.CORE_URL || 'http://localhost:8090';
  // El orden importa: primero el gateway del Portal Docente, después CORE.
  const proxy = {
    '/docs': { target: teacher, changeOrigin: true }, // Swagger del teacher-service
    '/api/v1/teacher': { target: teacher, changeOrigin: true, rewrite: (p) => p.replace(/^\/api\/v1\/teacher/, '/api/v1') },
    '/api/v1': { target: core, changeOrigin: true },
    '/.well-known': { target: core, changeOrigin: true },
    // Socket.IO valida que el Origin del navegador coincida con el Host: acá NO se reescribe el Host (changeOrigin: false).
    '/socket.io': { target: core, changeOrigin: false, ws: true },
  };
  return {
    plugins: [react()],
    server: { port: 5173, proxy },
    preview: { port: 4173, proxy },
    test: { environment: 'jsdom', globals: true, setupFiles: './src/test/setup.js' },
  };
});
