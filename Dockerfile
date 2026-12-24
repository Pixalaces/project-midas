FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest numpy pandas
COPY midas midas
COPY tests tests
# A build that fails its tests can never be deployed.
RUN python -m pytest -q tests -p no:cacheprovider
RUN useradd -u 10001 midas && mkdir -p /data && chown midas /data
USER midas
ENV MIDAS_DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request as u;u.urlopen('http://127.0.0.1:8090/healthz',timeout=4)"
CMD ["python","-m","midas","run"]
