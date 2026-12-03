FROM python:3.13-slim AS build
WORKDIR /src
RUN pip install --no-cache-dir --upgrade pip
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BRIDGE_DB_PATH=/data/bridge.db \
    BRIDGE_TOKENS_FILE=/etc/bridge/tokens.yaml
COPY --from=build /install /usr/local
RUN useradd --uid 10001 --no-create-home bridge && mkdir -p /data && chown 10001 /data
USER 10001
EXPOSE 8000
VOLUME ["/data"]
ENTRYPOINT ["bridge"]
