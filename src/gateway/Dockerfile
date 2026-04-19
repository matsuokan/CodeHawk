FROM python:3.12-slim

WORKDIR /app

# システムパッケージ（ヘルスチェック用 curl のみ）
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 依存パッケージのインストール（レイヤーキャッシュ最適化）
COPY pyproject.toml .
RUN pip install --upgrade pip --quiet && \
    pip install --quiet \
    "fastapi>=0.115.0" \
    "uvicorn[standard]>=0.30.0" \
    "celery[redis]>=5.4.0" \
    "redis>=5.2.0" \
    "anthropic>=0.40.0" \
    "httpx>=0.27.0" \
    "PyGithub>=2.5.0" \
    "unidiff>=0.7.5" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.6.0" \
    "jinja2>=3.1.4" \
    "pyyaml>=6.0.2"

# アプリケーションコード
COPY src/ ./src/
COPY prompts/ ./prompts/

# 非rootユーザーで実行（セキュリティ）
RUN useradd -m -u 1000 codehawk
USER codehawk

EXPOSE 8080

CMD ["uvicorn", "src.gateway.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]
