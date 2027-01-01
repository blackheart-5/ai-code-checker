# Two images from one file: docker build --target api . and docker build --target worker .
FROM python:3.13-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY api/ api/
# not root, so a bug in our code can do less harm
RUN useradd --uid 10001 --no-create-home app
USER 10001

FROM base AS api
CMD ["python", "-m", "uvicorn", "api.main:server", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS worker
USER root
ARG KUBECTL_VERSION=v1.37.0
ADD --chmod=755 https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl /usr/local/bin/kubectl
ADD https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl.sha256 /tmp/kubectl.sha256
RUN echo "$(cat /tmp/kubectl.sha256)  /usr/local/bin/kubectl" | sha256sum -c - && rm /tmp/kubectl.sha256
COPY proxy/decoys.py proxy/
COPY runner/ runner/
COPY worker/ worker/
COPY k8s/check-job.yaml k8s/
USER 10001
CMD ["python", "-m", "worker"]
