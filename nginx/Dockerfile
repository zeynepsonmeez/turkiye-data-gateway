# The web app is built here and baked into the nginx image together with its
# configuration, so the server needs only Docker: no Node.js, no copied files, and a
# config change cannot be forgotten in a running container (`up --build` replaces it).

FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
# Install scripts stay disabled (npm's default); nothing in this tree needs them.
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.30-alpine
# Apply Alpine's published security updates on top of the base image.
RUN apk upgrade --no-cache
COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/snippets /etc/nginx/snippets
COPY --from=web /web/dist /usr/share/nginx/html
