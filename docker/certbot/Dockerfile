# The official certbot image, with Alpine's published security updates on top (the
# release image lags behind them) and without pip, which certbot does not need at run
# time and whose vendored copies scanners count as installed code.
FROM certbot/certbot:v5.12.0
RUN apk upgrade --no-cache \
    && pip install --no-cache-dir --root-user-action=ignore --upgrade "setuptools>=78.1.1" \
    && pip uninstall --yes --root-user-action=ignore pip
