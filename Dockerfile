FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --create-home app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app manage.py ./
COPY --chown=app:app config ./config
COPY --chown=app:app pipelines ./pipelines
COPY --chown=app:app src/journey ./src/journey
COPY --chown=app:app src/templates ./src/templates

RUN DJANGO_SECRET_KEY=build-only-not-used-at-runtime DJANGO_DEBUG=false python manage.py collectstatic --noinput \
    && chown -R app:app /app/staticfiles

USER app
EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", "--bind=0.0.0.0:8000", "--workers=2", "--access-logfile=-", "--error-logfile=-"]
