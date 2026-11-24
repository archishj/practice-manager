"""Development settings — defaults match the docker-compose db service,
so local development needs no .env file."""

from .base import *  # noqa: F403

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

if not SECRET_KEY:  # noqa: F405
    SECRET_KEY = "dev-only-insecure-key"
