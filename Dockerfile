# Stage 1: Build React + Vite frontend
FROM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python backend + ONNX embeddings + static frontend
FROM python:3.10-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    PORT=7860

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download BAAI/bge-small-en-v1.5 ONNX weights into the image for fast startup
RUN python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='BAAI/bge-small-en-v1.5')"

# Copy backend code
COPY api.py config.py main.py ./
COPY core/ ./core/
COPY llm/ ./llm/
COPY storage/ ./storage/

# Copy compiled React bundle into ./static (served by FastAPI at "/")
COPY --from=frontend-builder /app/frontend/dist ./static

RUN mkdir -p /app/memory /app/.cache/fastembed && chmod -R 777 /app/memory /app/.cache

EXPOSE 7860

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "7860"]
