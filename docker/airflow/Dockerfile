FROM apache/airflow:2.10.5-python3.12

# Install Python packages needed by DAG tasks
# (httpx for MOEX API, pika for RabbitMQ, psycopg2 for PostgreSQL)
RUN pip install --no-cache-dir \
    httpx==0.28.1 \
    pika==1.3.2 \
    psycopg2-binary==2.9.10
