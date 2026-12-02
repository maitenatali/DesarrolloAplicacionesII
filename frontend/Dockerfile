FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html vite.config.js ./
COPY src ./src
# Si CORE se sirve desde OTRO dominio que el front (sin pasar por nginx), definir al compilar:
#   --build-arg VITE_CORE_WS_URL=https://core.example.com
ARG VITE_CORE_WS_URL=""
ENV VITE_CORE_WS_URL=$VITE_CORE_WS_URL
RUN npm run build

FROM nginx:1.27-alpine
# La imagen de nginx reemplaza ${VARIABLES} de /etc/nginx/templates/*.template al arrancar (ver nginx.conf.template).
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
ENV PORT=80 \
    TEACHER_SERVICE_URL=http://api:8080 \
    CORE_URL=http://mock-core:8090 \
    NGINX_RESOLVER=127.0.0.11 \
    SOCKET_HOST_MODE=public
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD wget -qO- http://127.0.0.1:${PORT}/healthz || exit 1
