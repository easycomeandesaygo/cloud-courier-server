FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY server.py config.json ./
EXPOSE 10000
CMD ["python", "server.py"]
