FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY checker.py coordinator.py helper.py corpus.py dashboard.html ./
RUN mkdir -p /data
EXPOSE 8000
CMD ["python", "coordinator.py"]
