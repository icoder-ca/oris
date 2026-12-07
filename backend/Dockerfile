FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --system --create-home --uid 10001 oris
WORKDIR /srv/oris

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
# Apple root certificates (*.cer) for StoreKit verification; see README.
COPY certs ./certs

USER oris
EXPOSE 8080

# One process: live streams hold in-process state. Scale with more machines.
# --timeout-graceful-shutdown: on deploy, give open streams time to write
# their final debit before the process exits (see kill_timeout in fly.toml).
CMD ["python", "-m", "uvicorn", "--factory", "app.main:create_app", \
     "--host", "0.0.0.0", "--port", "8080", \
     "--no-access-log", "--ws-max-size", "1048576", \
     "--timeout-graceful-shutdown", "20"]
