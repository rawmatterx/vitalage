"""Entry point the server (gunicorn) uses to run the app."""

import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vitalage_site.settings")

application = get_wsgi_application()

# A branch preview with its own throwaway database (see settings.py) builds
# its tables when it starts. The real site never does this here.
if settings.PREVIEW_SQLITE:
    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)
