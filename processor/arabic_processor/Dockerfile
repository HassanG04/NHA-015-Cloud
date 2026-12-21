FROM python:3.11-slim

WORKDIR /app

COPY arabic_processor/requirements.txt .
RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY batches.py arabic_processor/processing_pipeline.py ./

CMD ["python", "processing_pipeline.py"]