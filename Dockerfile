FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-opencv python3-pil poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
RUN python3 -m py_compile server.py reader_guard.py reader_formats.py reader_grid.py reader_ncaa_grid.py qa_reader.py && python3 qa_reader.py
RUN useradd -u 10001 -m jsp
USER jsp
ENV PORT=8000
EXPOSE 8000
CMD ["python3","server.py"]
