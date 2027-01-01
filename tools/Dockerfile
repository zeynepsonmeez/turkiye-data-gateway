# The browser check (tools/ui_check.py): Playwright's image ships the browsers, not the
# Python package.
FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
RUN pip install --no-cache-dir --break-system-packages playwright==1.66.0
