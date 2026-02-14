FROM python:3.11-slim

WORKDIR /app

# Install uv for fast dependency management
RUN pip install uv

# Copy project files
COPY pyproject.toml .
COPY src/ src/

# Install dependencies
RUN uv pip install --system -e ".[dev]"

# Create data directory
RUN mkdir -p /app/data

# Copy config
COPY tmh.toml.example tmh.toml

EXPOSE 8000

CMD ["uvicorn", "team_memory_hub.server.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
