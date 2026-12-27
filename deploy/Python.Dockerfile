FROM python:3.13.18-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && mkdir /documents && chown 10001 /documents
COPY backend backend
COPY contracts/project-files.json contracts/
COPY alembic.ini .
COPY deploy/*.py deploy/*.sh deploy/
ENV PATH="/srv/.venv/bin:$PATH" PYTHONPATH=/srv/backend PYTHONDONTWRITEBYTECODE=1
USER 10001
ENTRYPOINT ["bash","deploy/start.sh"]
