FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot ./bot
COPY courses ./courses
ENV DB_PATH=/srv/data/training.db \
    COURSES_DIR=/srv/courses \
    PYTHONUNBUFFERED=1
VOLUME ["/srv/data"]
CMD ["python", "-m", "bot.main"]
