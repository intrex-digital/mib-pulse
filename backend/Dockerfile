FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

RUN groupadd --system app && useradd --system --gid app --home-dir /app app
COPY --chown=app:app backend/ /app
COPY --chown=app:app drivers/ /app/drivers
RUN mkdir -p /app/staticfiles \
    && chown -R app:app /app \
    && DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
       python manage.py collectstatic --noinput

USER app

EXPOSE 8000

CMD ["sh", "-c", "python manage.py collectstatic --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --access-logfile - --error-logfile -"]
