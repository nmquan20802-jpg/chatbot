FROM python:3.11-slim

WORKDIR /app
COPY . /app

ENV PANCAKE_AI_HOST=0.0.0.0
ENV PANCAKE_AI_PORT=8787

EXPOSE 8787
VOLUME ["/app/data"]

CMD ["python3", "run.py", "--host", "0.0.0.0", "--port", "8787"]
