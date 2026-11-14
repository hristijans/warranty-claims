from django.urls import path

from accounts.api import api as auth_api
from health.api import api as health_api

urlpatterns = [
    path("api/", auth_api.urls),
    path("", health_api.urls),
]
