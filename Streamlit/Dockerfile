FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn && useradd -m mokhber
COPY *.py ./
COPY config config
COPY database database
COPY views views
COPY ui ui
COPY utils utils
USER mokhber
CMD ["streamlit","run","app.py","--server.address=0.0.0.0","--server.port=8501","--server.headless=true","--browser.gatherUsageStats=false"]

