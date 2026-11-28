FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ ./src/
COPY cheerlights_bot.py .

# config.json and block_list.json are NOT part of the image: docker-compose.yaml bind-mounts them at /app.
# Run as an unprivileged user (uid 1000, same as the Pi's default user); it reads those files and
# writes only /app/state (the rate limiter), which docker-compose.yaml mounts from the host.
RUN useradd --uid 1000 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /app/state && chown app /app/state
USER app

CMD ["python", "cheerlights_bot.py"]
