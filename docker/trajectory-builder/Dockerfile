FROM python:3.12-slim

WORKDIR /app

# The representative check page clusters with the backend's own code.
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/src ./src
COPY backend/tests/benchmarks ./tests/benchmarks
COPY backend/tests/trajectory_builder ./tests/trajectory_builder

ENV PYTHONPATH=/app/src:/app/tests

EXPOSE 80

CMD ["python", "-m", "trajectory_builder.server"]
