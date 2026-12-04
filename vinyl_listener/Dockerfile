# Debian-based on purpose: apt-get below does not work on the Alpine HA base image
FROM python:3.11-slim

# Install ALSA, the required PulseAudio bridge plugins, and ffmpeg
RUN apt-get update && apt-get install -y \
    alsa-utils \
    libasound2-plugins \
    libpulse0 \
    ffmpeg \
    python3-pip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/src/app

# Install dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the app logic
COPY run.py stream_source.py level_detector.py ./

# Run the script
CMD [ "python", "-u", "./run.py" ]
