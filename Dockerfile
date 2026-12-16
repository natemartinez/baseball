FROM python:3.13-slim

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/
COPY main.py wsgi.py ./

RUN mkdir -p backend/database && chmod -R u+rwX backend/database

ENV PORT=5050
ENV PYTHONUNBUFFERED=1

EXPOSE 5050

# Single worker keeps in-memory per-session GameEngine instances coherent across requests.
CMD ["sh", "-c", "gunicorn --workers 1 --threads 4 --bind 0.0.0.0:${PORT:-5050} wsgi:app"]
