FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shop_agent shop_agent
ENV SHOP_DB=/data/shop.db
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app /data
USER app
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn shop_agent.main:app_factory --factory --host 0.0.0.0 --port ${PORT:-8000}"]
