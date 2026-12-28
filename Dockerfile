FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-laptop.txt
COPY . .
CMD ["sh", "-c", "python -m app.prepare && exec uvicorn app.laptop:app --host 0.0.0.0 --port 8000 --log-level warning"]
