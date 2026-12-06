FROM python:3.12-slim
WORKDIR /srv/marinedata
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN useradd --system --no-create-home --uid 10001 marinedata \
 && mkdir -p /data && chown -R marinedata:marinedata /data
ENV MARINEDATA_DATA_DIR=/data
VOLUME /data
USER marinedata
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
