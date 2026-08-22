# Roles & Permissions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `Role` model (seeded with `admin`/`owner`/`user` on every boot), reuse Django's
built-in `Permission` model as the many-to-many target for a role's permissions, give `User` a
many-to-many `roles` field, and expose a full CRUD API for roles plus a read-only API for
permissions.

**Architecture:** One new model (`Role`, `apps/models/roles.py`) with a `permissions` M2M
straight to `django.contrib.auth.models.Permission` — no new permission table, since Django's
own `post_migrate` signal already keeps `Permission` in sync with every model's CRUD actions
and any `Meta.permissions` entries, and `migrate` already runs on every boot. A new
`seed_roles` management command (mirroring the existing `seed_admin` command) idempotently
creates the three default roles and is wired into `entrypoint.sh` / `Makefile` the same way
`seed_admin` is. A `RoleModelViewSet` (full CRUD) and `PermissionListAPIView` (list-only) sit
behind the existing `IsAdminOrReadOnly` permission class.

**Tech Stack:** Django 5.2, Django REST Framework, `django.contrib.auth.models.Permission`,
Postgres (via existing migrations), `rest_framework.test.APITestCase` / `django.test.TestCase`.

**Spec:** `docs/superpowers/specs/2026-08-16-roles-permissions-design.md`

## Global Constraints

- Additive only: the existing `User.role` `CharField`, `is_staff_member()`, and every current
  permission class in `apps/permissions.py` are **not** modified. (Spec: Non-goals.)
- No new Permission model or table — `Role.permissions` points at
  `django.contrib.auth.models.Permission`. (Spec: "Why reuse `django.contrib.auth.Permission`".)
- Seed roles are exactly `admin`, `owner`, `user`, defined as `SEED_ROLE_NAMES` in
  `apps/management/commands/seed_roles.py`. (Spec: Seeding.)
- `Role.name` is a plain unique `CharField`, not a closed choice/enum — the CRUD API must be
  able to create roles beyond the seeded three. (Spec: Data model.)
- Both new API views use the existing `IsAdminOrReadOnly` permission class
  (`apps/permissions.py`) — open reads, staff-only writes. (Spec: API.)
- Pagination is inherited from the project-wide `DEFAULT_PAGINATION_CLASS`
  (`root/settings/local.py:173`) — no `pagination_class` override on either new view.
  (Spec: API.)

---

## Task 1: `Role` model, `User.roles` field, migration, admin registration

**Files:**
- Create: `apps/models/roles.py`
- Modify: `apps/models/users.py`
- Modify: `apps/models/__init__.py`
- Modify: `apps/admin/admin.py`
- Create: `apps/migrations/0006_role_user_roles.py` (name assigned by `makemigrations`; verify
  the actual generated name in Step 8 and use it if different)
- Test: `apps/tests/test_roles.py` (new file)

**Interfaces:**
- Produces: `apps.models.Role` — `id` (UUID pk, inherited from `CreatedBaseModel`), `name`
  (`str`, unique), `permissions` (M2M to `auth.Permission`, related_name `roles`),
  `created_at`/`updated_at` (inherited). `User.roles` (M2M to `Role`, related_name `users`).

- [ ] **Step 1: Write the failing test**

Create `apps/tests/test_roles.py`:

```python
"""The Role model: a named row that groups Django's own Permission rows, and that a user can
hold several of at once.
"""

from django.contrib.auth.models import Permission
from django.test import TestCase

from apps.models import Role
from apps.tests.factories import make_user


class RoleModelTests(TestCase):
    def test_role_holds_permissions_and_a_user_can_hold_several_roles(self):
        can_add_car = Permission.objects.get(codename='add_car', content_type__app_label='apps')

        admin = Role.objects.create(name='admin')
        admin.permissions.add(can_add_car)

        owner = Role.objects.create(name='owner')
        user = make_user('998900000001')
        user.roles.set([admin, owner])

        self.assertIn(can_add_car, admin.permissions.all())
        self.assertEqual(set(user.roles.all()), {admin, owner})
        self.assertEqual(set(admin.users.all()), {user})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 manage.py test apps.tests.test_roles -v 2`
Expected: FAIL — `ImportError: cannot import name 'Role' from 'apps.models'`

- [ ] **Step 3: Create the `Role` model**

Create `apps/models/roles.py`:

```python
from django.db.models import CharField, ManyToManyField

from apps.models.base import CreatedBaseModel


class Role(CreatedBaseModel):
    name = CharField(max_length=50, unique=True)
    permissions = ManyToManyField('auth.Permission', related_name='roles', blank=True)

    class Meta:
        verbose_name = 'Role'
        verbose_name_plural = 'Roles'

    def __str__(self):
        return self.name
```

- [ ] **Step 4: Add `roles` to `User`**

In `apps/models/users.py`, change the import line:

```python
from django.db.models import CASCADE, BooleanField, DateField, ManyToManyField, OneToOneField, TextChoices
```

Then add the field to `User`, directly under `role`:

```python
    role = CharField(max_length=15, choices=UserRole.choices, default=UserRole.USER)
    roles = ManyToManyField('apps.Role', related_name='users', blank=True)
    contact = CharField(max_length=255, unique=True)
```

- [ ] **Step 5: Export `Role` from `apps.models`**

In `apps/models/__init__.py`:

```python
from apps.models import news  # noqa: F401  (registers the module for Django)
from apps.models.cars import Car, CarBrand, CarCategory, CarFeature, CarImage, CarPrice, Feature
from apps.models.news import New
from apps.models.rentals import Rental
from apps.models.roles import Role
from apps.models.users import User, UserProfile

__all__ = ['User', 'Car', 'CarCategory',
           'New', 'Feature', 'CarBrand',
           'CarImage', 'CarPrice', "Rental",
           'CarFeature', 'UserProfile', 'Role']
```

- [ ] **Step 6: Register `Role` in the admin**

In `apps/admin/admin.py`, add `Role` to the model import line:

```python
from apps.models import Car, CarBrand, CarCategory, CarFeature, CarImage, CarPrice, Feature, Rental, Role, User, UserProfile
```

Then add, near `UserProfileModelAdmin`:

```python
@admin.register(Role)
class RoleModelAdmin(ModelAdmin):
    list_display = 'id', 'name'
    filter_horizontal = ('permissions',)
```

- [ ] **Step 7: Generate the migration**

Run: `python3 manage.py makemigrations apps`
Expected: a new file under `apps/migrations/`, creating `Role`, the `Role`↔`Permission` join
table, and the `User`↔`Role` join table. Note its actual filename — the plan assumes
`0006_role_user_roles.py` but Django names it from the changes detected.

- [ ] **Step 8: Run test to verify it passes**

Run: `python3 manage.py test apps.tests.test_roles -v 2`
Expected: PASS

- [ ] **Step 9: Sanity-check the whole project still boots clean**

Run: `python3 manage.py check`
Expected: `System check identified no issues (0 silenced).`

- [ ] **Step 10: Commit**

```bash
git add apps/models/roles.py apps/models/users.py apps/models/__init__.py apps/admin/admin.py apps/migrations/ apps/tests/test_roles.py
git commit -m "feat(roles): add Role model and User.roles M2M"
```

---

## Task 2: `seed_roles` management command, wired into boot

**Files:**
- Create: `apps/management/commands/seed_roles.py`
- Modify: `entrypoint.sh`
- Modify: `Makefile`
- Test: `apps/tests/test_roles.py` (append)

**Interfaces:**
- Consumes: `apps.models.Role` (Task 1).
- Produces: management command `seed_roles`, runnable via
  `django.core.management.call_command('seed_roles')` or `python3 manage.py seed_roles`. The
  canonical role-name list lives at `apps.management.commands.seed_roles.SEED_ROLE_NAMES`.

- [ ] **Step 1: Write the failing test**

Append to `apps/tests/test_roles.py`:

```python
from django.core.management import call_command
```

(add this import alongside the existing ones at the top of the file), then add:

```python
class SeedRolesCommandTests(TestCase):
    def test_seeds_the_three_default_roles(self):
        call_command('seed_roles')

        self.assertEqual(set(Role.objects.values_list('name', flat=True)), {'admin', 'owner', 'user'})

    def test_running_it_twice_does_not_duplicate_or_raise(self):
        call_command('seed_roles')
        call_command('seed_roles')

        self.assertEqual(Role.objects.count(), 3)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 manage.py test apps.tests.test_roles.SeedRolesCommandTests -v 2`
Expected: FAIL — `django.core.management.base.CommandError: Unknown command: 'seed_roles'`

- [ ] **Step 3: Write the command**

Create `apps/management/commands/seed_roles.py`:

```python
from django.core.management.base import BaseCommand

from apps.models import Role

SEED_ROLE_NAMES = ['admin', 'owner', 'user']


class Command(BaseCommand):
    """Idempotently create the default roles. Safe to run on every boot, like seed_admin."""

    help = 'Create the default roles (admin, owner, user) if they do not already exist.'

    def handle(self, *args, **options):
        for name in SEED_ROLE_NAMES:
            role, created = Role.objects.get_or_create(name=name)
            if created:
                self.stdout.write(self.style.SUCCESS(f'Created role "{name}".'))
            else:
                self.stdout.write(f'Role "{name}" already exists — skipped.')
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 manage.py test apps.tests.test_roles.SeedRolesCommandTests -v 2`
Expected: PASS

- [ ] **Step 5: Wire it into `entrypoint.sh`**

In `entrypoint.sh`, add a block right after the `seed_admin` block:

```sh
echo "Seeding the default admin account..."
uv run python3 manage.py seed_admin

echo "Seeding default roles..."
uv run python3 manage.py seed_roles

echo "Collecting static files..."
```

- [ ] **Step 6: Wire it into the `Makefile`**

In `Makefile`, add a target right after `seed_admin`:

```makefile
# Idempotent — creates the ADMIN_USERNAME account if it is missing, repairs its flags if not.
seed_admin:
	python3 manage.py seed_admin

# Idempotent — creates the admin/owner/user Role rows if they don't already exist.
seed_roles:
	python3 manage.py seed_roles

# Native equivalent of what entrypoint.sh does in Docker.
run: mig seed_admin seed_roles
	python3 manage.py runserver
```

And add `seed_roles` to the `.PHONY` line at the bottom of the file.

- [ ] **Step 7: Commit**

```bash
git add apps/management/commands/seed_roles.py entrypoint.sh Makefile apps/tests/test_roles.py
git commit -m "feat(roles): seed default roles on every boot"
```

---

## Task 3: Role CRUD API + Permission read-only API

**Files:**
- Create: `apps/serializers/roles.py`
- Modify: `apps/serializers/__init__.py`
- Create: `apps/views/roles.py`
- Modify: `apps/views/__init__.py`
- Modify: `apps/urls.py`
- Test: `apps/tests/test_roles.py` (append)

**Interfaces:**
- Consumes: `apps.models.Role` (Task 1), `apps.permissions.IsAdminOrReadOnly` (existing).
- Produces: `apps.serializers.RoleModelSerializer`, `apps.serializers.PermissionModelSerializer`,
  `apps.views.RoleModelViewSet`, `apps.views.PermissionListAPIView`. Routes: `/roles` (full
  router CRUD, via `DefaultRouter`) and `/permissions` (list only).

- [ ] **Step 1: Write the failing tests**

Append to `apps/tests/test_roles.py`. Add these imports at the top of the file alongside the
existing ones:

```python
from rest_framework.test import APITestCase

from apps.models import User
```

Then add:

```python
ROLES_URL = '/en/api/v1/roles'
PERMISSIONS_URL = '/en/api/v1/permissions'


class RoleAPITests(APITestCase):
    def test_anyone_can_list_roles(self):
        Role.objects.create(name='admin')

        res = self.client.get(ROLES_URL)

        self.assertEqual(res.status_code, 200)

    def test_anonymous_write_is_rejected(self):
        res = self.client.post(ROLES_URL, {'name': 'support'}, format='json')

        self.assertEqual(res.status_code, 403)

    def test_staff_can_create_update_and_delete_a_role(self):
        staff = User.objects.create_superuser(contact='998900000099', password='TestPass123!')
        self.client.force_authenticate(user=staff)
        can_add_car = Permission.objects.get(codename='add_car', content_type__app_label='apps')

        create_res = self.client.post(
            ROLES_URL, {'name': 'support', 'permissions': [can_add_car.id]}, format='json'
        )
        self.assertEqual(create_res.status_code, 201)
        role_id = create_res.data['id']

        update_res = self.client.patch(f'{ROLES_URL}/{role_id}', {'name': 'support-agent'}, format='json')
        self.assertEqual(update_res.status_code, 200)
        self.assertEqual(update_res.data['name'], 'support-agent')

        delete_res = self.client.delete(f'{ROLES_URL}/{role_id}')
        self.assertEqual(delete_res.status_code, 204)
        self.assertFalse(Role.objects.filter(id=role_id).exists())


class PermissionAPITests(APITestCase):
    def test_permissions_are_listed_without_authentication(self):
        res = self.client.get(PERMISSIONS_URL)

        self.assertEqual(res.status_code, 200)
        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        codenames = {row['codename'] for row in rows}
        self.assertIn('add_car', codenames)

    def test_write_methods_are_not_allowed(self):
        res = self.client.post(PERMISSIONS_URL, {'name': 'x', 'codename': 'x'}, format='json')

        self.assertEqual(res.status_code, 405)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 manage.py test apps.tests.test_roles.RoleAPITests apps.tests.test_roles.PermissionAPITests -v 2`
Expected: FAIL — `404` on every call (routes `/roles` and `/permissions` don't exist yet)

- [ ] **Step 3: Write the serializers**

Create `apps/serializers/roles.py`:

```python
from django.contrib.auth.models import Permission
from rest_framework.serializers import CharField, ModelSerializer

from apps.models import Role


class PermissionModelSerializer(ModelSerializer):
    app_label = CharField(source='content_type.app_label', read_only=True)

    class Meta:
        model = Permission
        fields = 'id', 'name', 'codename', 'app_label'


class RoleModelSerializer(ModelSerializer):
    class Meta:
        model = Role
        fields = 'id', 'name', 'permissions', 'created_at', 'updated_at'
```

- [ ] **Step 4: Export the serializers**

In `apps/serializers/__init__.py`:

```python
from apps.serializers.auth import LoginSerializer, SendCodeSerializer, VerifyCodeSerializer
from apps.serializers.cars import (
    CarBrandModelSerializer, CarCategoryModelSerializer, CarColorModelSerializer, CarDetailModelSerializer,
    CarModelSerializer, CarWriteSerializer,
)
from apps.serializers.news import NewsModelSerializer
from apps.serializers.rentals import HostRentalSerializer, RentModelSerializer
from apps.serializers.roles import PermissionModelSerializer, RoleModelSerializer
from apps.serializers.user import UserModelSerializer, VerifiedUserModelSerializer

__all__ = ['CarModelSerializer', 'CarDetailModelSerializer', 'CarWriteSerializer',
           'CarBrandModelSerializer', 'CarCategoryModelSerializer', 'CarColorModelSerializer',
           'RentModelSerializer', 'HostRentalSerializer', 'LoginSerializer',
           'SendCodeSerializer', 'VerifyCodeSerializer',
           'UserModelSerializer', 'VerifiedUserModelSerializer',
           'NewsModelSerializer',
           'RoleModelSerializer', 'PermissionModelSerializer']
```

- [ ] **Step 5: Write the views**

Create `apps/views/roles.py`:

```python
from django.contrib.auth.models import Permission
from rest_framework.generics import ListAPIView
from rest_framework.viewsets import ModelViewSet

from apps.models import Role
from apps.permissions import IsAdminOrReadOnly
from apps.serializers import PermissionModelSerializer, RoleModelSerializer


class RoleModelViewSet(ModelViewSet):
    queryset = Role.objects.prefetch_related('permissions')
    serializer_class = RoleModelSerializer
    permission_classes = [IsAdminOrReadOnly]


class PermissionListAPIView(ListAPIView):
    queryset = Permission.objects.select_related('content_type').order_by(
        'content_type__app_label', 'codename'
    )
    serializer_class = PermissionModelSerializer
    permission_classes = [IsAdminOrReadOnly]
```

- [ ] **Step 6: Export the views**

In `apps/views/__init__.py`:

```python
from apps.views.auth import CheckUserLogin, LoginAPIView, SendCodeAPIView, VerifyCodeAPIView
from apps.views.cars import (
    CarBrandListCreateAPIView, CarBrandUpdateDestroyAPIView, CarCategoryRetrieveUpdateDestroyAPIView,
    CarColorListCreateAPIView, CarModelViewSet, CarTypeListCreateAPIView,
)
from apps.views.health import HealthAPIView
from apps.views.news import NewsModelViewSet
from apps.views.rentals import (
    Conflict, HostRentalListAPIView, OwnRentalsMixin, RentCarHistoryListAPIView, RentCarListCreateApiView,
    RentCarRetrieveDestroyAPIView,
)
from apps.views.roles import PermissionListAPIView, RoleModelViewSet
from apps.views.user import UserProfileCreateAPIView

__all__ = ['HealthAPIView',
           'SendCodeAPIView', 'VerifyCodeAPIView', 'LoginAPIView', 'CheckUserLogin',
           'UserProfileCreateAPIView',
           'CarModelViewSet', 'CarBrandListCreateAPIView', 'CarBrandUpdateDestroyAPIView',
           'CarTypeListCreateAPIView', 'CarCategoryRetrieveUpdateDestroyAPIView', 'CarColorListCreateAPIView',
           'Conflict', 'OwnRentalsMixin', 'RentCarListCreateApiView', 'RentCarRetrieveDestroyAPIView',
           'RentCarHistoryListAPIView', 'HostRentalListAPIView',
           'NewsModelViewSet',
           'RoleModelViewSet', 'PermissionListAPIView']
```

- [ ] **Step 7: Wire the URLs**

In `apps/urls.py`:

```python
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from apps.views import (
    CarBrandListCreateAPIView, CarBrandUpdateDestroyAPIView, CarCategoryRetrieveUpdateDestroyAPIView,
    CarColorListCreateAPIView, CarModelViewSet, CarTypeListCreateAPIView, CheckUserLogin, HealthAPIView,
    HostRentalListAPIView, LoginAPIView, NewsModelViewSet, PermissionListAPIView, RentCarHistoryListAPIView,
    RentCarListCreateApiView, RentCarRetrieveDestroyAPIView, RoleModelViewSet, SendCodeAPIView,
    UserProfileCreateAPIView, VerifyCodeAPIView,
)

router = DefaultRouter(trailing_slash=False)
router.register('news', NewsModelViewSet, basename='news')
router.register('cars', CarModelViewSet, basename='cars')
router.register('roles', RoleModelViewSet, basename='roles')

urlpatterns = [
    # ops
    path('health', HealthAPIView.as_view(), name='health'),

    # auth
    path('auth/send-code', SendCodeAPIView.as_view(), name='send_code'),
    path('auth/verify-code', VerifyCodeAPIView.as_view(), name='verify_code'),
    path('auth/token/refresh', TokenRefreshView.as_view(), name='token_refresh'),
    path('auth/login', LoginAPIView.as_view(), name='login'),
    path('auth/user/status', CheckUserLogin.as_view(), name='checking'),
    path('auth/register', UserProfileCreateAPIView.as_view(), name='user_profile'),
    path('user/rentals', RentCarListCreateApiView.as_view(), name='rent_car'),
    path('user/rentals/<uuid:pk>', RentCarRetrieveDestroyAPIView.as_view(), name='rent_user_cars'),
    path('cars/brand', CarBrandListCreateAPIView.as_view(), name='car_detail'),
    path('cars/brand/<str:name>', CarBrandUpdateDestroyAPIView.as_view(), name='car_brand_detail'),
    path('cars/category', CarTypeListCreateAPIView.as_view(), name='car_category'),
    path('cars/category/<str:name>', CarCategoryRetrieveUpdateDestroyAPIView.as_view(), name='car_category_detail'),
    path('cars/color', CarColorListCreateAPIView.as_view(), name='car_color'),
    path('rentals/history', RentCarHistoryListAPIView.as_view(), name='rents_history'),
    path('host/rentals', HostRentalListAPIView.as_view(), name='host_rentals'),
    path('permissions', PermissionListAPIView.as_view(), name='permissions'),

    path('', include(router.urls)),
]
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `python3 manage.py test apps.tests.test_roles -v 2`
Expected: PASS — all of `RoleModelTests`, `SeedRolesCommandTests`, `RoleAPITests`,
`PermissionAPITests`.

- [ ] **Step 9: Run the full suite and the schema generator**

Run: `python3 manage.py test apps.tests --noinput`
Expected: all tests pass (existing suite + the new ones).

Run: `python3 manage.py spectacular --file /dev/null`
Expected: `Errors: 0`. (Warnings unrelated to this change, e.g. the pre-existing
`HostRentalListAPIView` swagger-fake-view warning, are fine.)

- [ ] **Step 10: Commit**

```bash
git add apps/serializers/roles.py apps/serializers/__init__.py apps/views/roles.py apps/views/__init__.py apps/urls.py apps/tests/test_roles.py
git commit -m "feat(roles): add Role CRUD API and read-only Permission API"
```
