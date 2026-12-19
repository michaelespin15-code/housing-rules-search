FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml sources.json ./
COPY housing_search ./housing_search
COPY evals ./evals
RUN pip install --no-cache-dir -e .
ENV HOUSING_SEARCH_DATA=/data
VOLUME /data
ENTRYPOINT ["housing-search"]
CMD ["--help"]
