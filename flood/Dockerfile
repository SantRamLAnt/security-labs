# Flood-risk pipeline image. The rasterio, pyogrio and pyproj wheels bundle GDAL and
# PROJ, so the image needs no system GDAL build and no license server.
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# The rasterio wheel bundles GDAL but links the system's libexpat.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY floodrisk/ floodrisk/
COPY tests/ tests/

# Run as an unprivileged user; outputs go to a mounted /app/data.
RUN useradd --create-home --uid 10001 flood && mkdir -p /app/data && chown -R flood /app
USER flood

ENTRYPOINT ["python", "-m", "floodrisk"]
