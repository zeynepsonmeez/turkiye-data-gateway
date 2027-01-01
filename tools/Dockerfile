# The browser check (tools/ui_check.py): Playwright's image ships the browsers, not the
# Python package.
FROM mcr.microsoft.com/playwright/python:v1.66.0-noble@sha256:3bf4f79ee1a783259b966e0b6f5ec2275c50090afdcb08b12bb4cc03d53396d0
RUN pip install --no-cache-dir --break-system-packages playwright==1.66.0
