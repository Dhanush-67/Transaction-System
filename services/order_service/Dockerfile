FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY services/order_service/ services/order_service/
COPY alembic.ini .
CMD ["python", "-m", "uvicorn", "services.order_service.app.main:app", "--host", "0.0.0.0", "--port", "8001"]