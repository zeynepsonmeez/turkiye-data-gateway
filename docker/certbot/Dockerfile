# The official certbot image, with Alpine's published security updates on top (the
# release image lags behind them) and without pip, which certbot does not need at run
# time and whose vendored copies scanners count as installed code.
FROM certbot/certbot:v5.12.0@sha256:dcbbd3a80e18b7f36b2c901ccacf48902a6403feab191f8cc9807a106bd0b52c
RUN apk upgrade --no-cache \
    && pip install --no-cache-dir --root-user-action=ignore "setuptools==84.2.1" \
    && pip uninstall --yes --root-user-action=ignore pip
