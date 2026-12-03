FROM python:3.13-slim

LABEL Name=Searcharr

WORKDIR /app

# Fork: /video needs ffmpeg (joins video and audio) and deno (yt-dlp solves YouTube's JS challenges with it)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
ADD . /app

RUN python3 -m pip install --upgrade pip
RUN python3 -m pip install -r requirements.txt

CMD ["python3", "searcharr.py"]
