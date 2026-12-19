FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml sources.json ./
COPY housing_search ./housing_search
RUN pip install --no-cache-dir .
ENV HOUSING_SEARCH_DATA=/data
VOLUME /data
ENTRYPOINT ["housing-search"]
CMD ["--help"]
