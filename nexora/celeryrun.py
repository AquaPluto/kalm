from celery import Celery
import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'nexora.settings')
app = Celery('nexora')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()