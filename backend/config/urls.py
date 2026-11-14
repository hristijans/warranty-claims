from django.urls import path

from health.api import api

urlpatterns = [path("", api.urls)]
