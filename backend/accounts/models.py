from django.contrib.auth.models import AbstractUser
from django.db import models

ROLE_TECHNICIAN = "technician"
ROLE_ADMIN = "admin"
ROLE_BUILDER = "builder"
ROLE_STORE_MANAGER = "store_manager"


class Role(models.TextChoices):
    TECHNICIAN = ROLE_TECHNICIAN, "Technician"
    ADMIN = ROLE_ADMIN, "Admin"
    BUILDER = ROLE_BUILDER, "Builder"
    STORE_MANAGER = ROLE_STORE_MANAGER, "Store Manager"


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices)
