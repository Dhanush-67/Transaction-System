FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY services/payment_service/ services/payment_service/

CMD ["python", "-m", "uvicorn", "services.payment_service.app.main:app", "--host", "0.0.0.0", "--port", "8003"]