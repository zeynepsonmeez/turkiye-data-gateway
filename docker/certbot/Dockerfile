# The official certbot image, with Alpine's published security updates on top (the
# release image lags behind them) and without pip, which certbot does not need at run
# time and whose vendored copies scanners count as installed code.
FROM certbot/certbot:v5.12.1@sha256:413b8d8eecba42541b89c2e0fa9bcc858ac110447371a7f4fd79b789283344dc
RUN apk upgrade --no-cache \
    && pip install --no-cache-dir --root-user-action=ignore "setuptools==84.2.1" \
    && pip uninstall --yes --root-user-action=ignore pip
