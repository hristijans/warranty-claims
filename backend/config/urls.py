from django.urls import path
from evals.api import api as evals_api
from notifications.api import api as notifications_api

from accounts.api import api as auth_api
from catalog.api import api as catalog_api
from claims.api import api as claims_api
from commands.api import api as commands_api
from customers.api import api as customers_api
from health.api import api as health_api
from policies.api import api as policies_api

urlpatterns = [
    path("api/", auth_api.urls),
    path("api/", catalog_api.urls),
    path("api/", policies_api.urls),
    path("api/", customers_api.urls),
    path("api/", claims_api.urls),
    path("api/", notifications_api.urls),
    path("api/", commands_api.urls),
    path("api/", evals_api.urls),
    path("", health_api.urls),
]
