"""WSGI config. Defaults to production settings so a misconfigured deploy fails
loudly instead of silently running with development settings."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

application = get_wsgi_application()
