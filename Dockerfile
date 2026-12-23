FROM python:3.12-slim
WORKDIR /app
COPY app.py /app/app.py
COPY static/ /app/static/
ENV PYTHONUNBUFFERED=1 CODO_DB=/data/codo.db CODO_PORT=8080
EXPOSE 8080
CMD ["python", "app.py"]
