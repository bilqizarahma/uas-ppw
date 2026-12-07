# Image dasar Python ringan
FROM python:3.11-slim

# Agar log langsung tampil dan tidak membuat file .pyc
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# Pasang dependensi lebih dulu agar layer ini bisa di-cache
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Salin seluruh project (termasuk folder data/)
COPY . .

# Aplikasi berjalan di port 5000 di dalam container
EXPOSE 5000

# Cara menjalankan aplikasi (digabung di Dockerfile)
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "120", "app:app"]
