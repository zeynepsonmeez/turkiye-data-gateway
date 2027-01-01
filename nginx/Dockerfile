# The web app is built here and baked into the nginx image together with its
# configuration, so the server needs only Docker: no Node.js, no copied files, and a
# config change cannot be forgotten in a running container (`up --build` replaces it).

FROM node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
# No install scripts (frontend/.npmrc); the flag repeats it in case the file is missing.
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# The official image, run as its nginx user (uid 101) instead of root. Not the
# nginx-unprivileged variant: that one lagged behind nginx security releases by months.
FROM nginx:1.31-alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8
# Apply Alpine's published security updates on top of the base image;
# openssl makes the self-signed fallback certificate (nginx/entrypoint/40-site.sh).
RUN apk upgrade --no-cache && apk add --no-cache openssl
COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/snippets /etc/nginx/snippets
COPY nginx/sites /etc/nginx/sites
COPY --chmod=755 nginx/entrypoint/40-site.sh /docker-entrypoint.d/40-site.sh
# Defaults for when the entrypoint does not run (e.g. `nginx -t` with another entrypoint):
# HTTP only, no HSTS.
RUN mkdir -p /etc/nginx/site /etc/nginx/runtime /etc/nginx/tls /etc/nginx/tls-selfsigned \
        /var/www/acme /var/cache/nginx \
    && cp /etc/nginx/sites/http.conf /etc/nginx/site/active.conf \
    && : > /etc/nginx/runtime/hsts.conf \
    && echo "default 0;" > /etc/nginx/runtime/hosts.map \
    && chown -R nginx:nginx /etc/nginx/site /etc/nginx/runtime /etc/nginx/tls \
        /etc/nginx/tls-selfsigned /var/cache/nginx
COPY --from=web /web/dist /usr/share/nginx/html
# nginx owns only what it writes at run time: the entrypoint's output (site/, runtime/,
# the certificate links) and the micro-cache. The configuration stays root-owned,
# read-only to it; the pid file and temporary files go to /tmp (nginx.conf).
USER nginx
