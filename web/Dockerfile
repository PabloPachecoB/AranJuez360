# Panel web servido por Caddy interno; HTTPS lo termina el Caddy compartido.
# Node 22 LTS (Node 20 llegó a fin de soporte en abril de 2026); el mismo que se usa en desarrollo.
FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /web/dist /srv/web
COPY Caddyfile /etc/caddy/Caddyfile
