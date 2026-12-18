# Transaction-System

Startup:

Starting services:
Start the python venv
source .venv/bin/activate

Start the service
python -m uvicorn services.name_service.app.main:app --reload --port 8001

    Starting db and applying migrations:

    Start psql server:
    sudo service postgresql start

    Check its status:
    sudo service postgresql status

    Sign into psql to see dbs in the server:
    sudo -u postgres psql and \l for listing dbs

    Apply migrations:
    alembic upgrade head (Do this from inside the service folder containing the services alembic init file)
    For payment migrations, run **from the repository root** with the payment configuration:
    alembic -c services/payment_service/alembic.ini upgrade head

Starting worker service:
python -m services.order_service.app.worker

Starting rabbitmq container:
docker start transaction-rabbitmq
url: http://localhost:15672/
username and password: guest

Installing a new package:
pip install ...

Update requirements after installing a new package:
pip freeze > requirements.txt

Start docker container for the whole transaction system:
docker compose up -d --build

Start dokcker container for whole transaction system once all services are running and not containers:
docker compose up -d --build --wait --wait-timeout 120

Run application/unit test
python -m unittest discover -s tests/application -v

Run integration tests
python -m unittest discover -s tests/integration -v
