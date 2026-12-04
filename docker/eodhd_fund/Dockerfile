# Descargador de fundamentales EODHD (scripts/eodhd_fund.py). El código y los datos se montan desde el
# proyecto (no se copian): la imagen solo trae Python y las dependencias que usa el script.
FROM python:3.10-slim
RUN pip install --no-cache-dir "sqlalchemy>=2.0" "psycopg2-binary>=2.9" "pydantic-settings>=2.6" "requests>=2.31"
WORKDIR /app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "scripts/eodhd_fund.py"]
CMD ["status"]
