# The browser check (tools/ui_check.py): Playwright's image ships the browsers, not the
# Python package. axe-core runs the accessibility audit; the file is checked against its
# SHA-256 (the same as in the npm package axe-core 4.14.1), so nothing else can be loaded.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble@sha256:1d5f6a9023d01cfbde83df74ac04bd7993bdde2ca3533ae78d1d06db8a2bc9f2
RUN pip install --no-cache-dir --break-system-packages playwright==1.66.0
ADD --checksum=sha256:29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c \
    https://cdn.jsdelivr.net/npm/axe-core@4.14.1/axe.min.js /opt/axe/axe.min.js
