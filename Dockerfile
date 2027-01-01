FROM python:3.13-slim-trixie AS build
RUN pip install --no-cache-dir --root-user-action=ignore uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# The libraries change less often than the code and get a layer of their own.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra gcp --no-install-project
COPY README.md LICENSE ./
COPY warning_guide ./warning_guide
RUN uv sync --locked --no-dev --extra gcp --no-editable

FROM python:3.13-slim-trixie
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 DATA_FOLDER=/tmp/data PORT=8080
USER 65532
EXPOSE 8080
CMD ["python", "-m", "warning_guide", "--host", "0.0.0.0"]
