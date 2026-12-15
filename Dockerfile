FROM python:3.10-slim

# Install dependencies for Chromium, Chromedriver, and MPV
RUN apt-get update && apt-get install -y \
    chromium \
    chromium-driver \
    mpv \
    ffmpeg \
    --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "main.py"]
