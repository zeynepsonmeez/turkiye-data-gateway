FROM python:3.13-slim
RUN pip install --no-cache-dir "locust>=2.30,<3"
WORKDIR /loadtest
ENTRYPOINT ["locust"]
