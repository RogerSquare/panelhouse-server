FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/RogerSquare/panelhouse-server" \
      org.opencontainers.image.description="Panelhouse server: the hub, console and feed in front of Suwayomi" \
      org.opencontainers.image.licenses="MIT"
RUN pip install --no-cache-dir pillow==11.0.0 segno==1.6.1
# The release ("0.2.0"), or the branch for builds from one; the console shows it
ARG VERSION=dev
ENV PANELHOUSE_RELEASE=$VERSION
WORKDIR /app
COPY feed.py dedupe.py connect.py console.py walkthrough.py hub.py backfill.py reset_login.py ./
USER 1000:1000
EXPOSE 4567 4580
CMD ["python", "-u", "feed.py"]
