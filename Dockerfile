FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY backend/ backend/
RUN pip install --no-cache-dir . \
    && groupadd --system nextup \
    && useradd --system --gid nextup nextup \
    && install -d -m 0700 -o nextup -g nextup data

COPY frontend/ frontend/
COPY --chown=nextup:nextup data/.gitkeep data/.gitkeep

USER nextup
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
