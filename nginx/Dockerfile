# The web app is built here and baked into the nginx image together with its
# configuration, so the server needs only Docker: no Node.js, no copied files, and a
# config change cannot be forgotten in a running container (`up --build` replaces it).

FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
# No install scripts (frontend/.npmrc); the flag repeats it in case the file is missing.
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# The unprivileged variant: master and workers run as nginx (uid 101), not root.
FROM nginxinc/nginx-unprivileged:1.30-alpine
USER root
# Apply Alpine's published security updates on top of the base image;
# openssl makes the self-signed fallback certificate (nginx/entrypoint/40-site.sh).
RUN apk upgrade --no-cache && apk add --no-cache openssl
COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/snippets /etc/nginx/snippets
COPY nginx/sites /etc/nginx/sites
COPY --chmod=755 nginx/entrypoint/40-site.sh /docker-entrypoint.d/40-site.sh
# Defaults for when the entrypoint does not run (e.g. `nginx -t` with another entrypoint):
# HTTP only, no HSTS.
RUN mkdir -p /etc/nginx/site /etc/nginx/runtime /var/www/acme \
    && cp /etc/nginx/sites/http.conf /etc/nginx/site/active.conf \
    && : > /etc/nginx/runtime/hsts.conf \
    && echo "default 0;" > /etc/nginx/runtime/hosts.map \
    && chown -R nginx:nginx /etc/nginx/site /etc/nginx/runtime
COPY --from=web /web/dist /usr/share/nginx/html
# The entrypoint rewrites site/ and runtime/ at start-up, so nginx owns those two; the
# rest of the configuration stays root-owned, read-only to it.
USER nginx
