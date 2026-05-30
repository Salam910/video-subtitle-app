FROM python:3.12-slim

# Install FFmpeg via apt
RUN apt-get update && \
    apt-get install -y ffmpeg && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE $PORT

CMD gunicorn server:app --bind 0.0.0.0:$PORT --timeout 600 --workers 1
