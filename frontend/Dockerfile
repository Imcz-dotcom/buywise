FROM python:3.12-slim

RUN pip install --no-cache-dir uv

WORKDIR /app

# Copy dependency files first so this layer is cached unless deps change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen

COPY . .

EXPOSE 8501

CMD ["uv", "run", "streamlit", "run", "app.py", "--server.address", "0.0.0.0", "--server.port", "8501"]
