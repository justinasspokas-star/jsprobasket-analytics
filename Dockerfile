FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-opencv poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
RUN useradd -u 10001 -m jsp
USER jsp
ENV PORT=8000
EXPOSE 8000
CMD ["python3","server.py"]
