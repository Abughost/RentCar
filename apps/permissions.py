from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import NotAuthenticated, PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.models import User


def is_staff_member(user):
    """True for the accounts that run the shop: superusers, admins and moderators."""
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and (user.is_superuser or user.is_staff or user.role in (User.UserRole.ADMIN, User.UserRole.MODERATOR))
    )


class IsAdminOrReadOnly(BasePermission):
    message = 'Only an administrator or moderator may modify this resource.'

    def has_permission(self, request, view):
        # SAFE_METHODS rather than == 'GET', so HEAD and OPTIONS stop being treated as writes.
        if request.method in SAFE_METHODS:
            return True
        # Guarded through is_staff_member: reading .role straight off an AnonymousUser raised
        # AttributeError and turned every anonymous write into a 500.
        return is_staff_member(request.user)


class IsRegisteredUser(BasePermission):
    def has_permission(self, request, view):
        user = request.user

        if not (user and user.is_authenticated):
            raise NotAuthenticated('Authentication credentials were not provided.')

        # Staff are provisioned out of band and never walk the OTP flow, so they are admitted
        # without the is_registered check that customers have to satisfy.
        if is_staff_member(user):
            return True

        if user.is_active and user.is_registered:
            return True

        raise PermissionDenied('You need to register first to rent the car')


class IsGetOrLocked(BaseAuthentication):

    def __init__(self):
        self.base_auth = JWTAuthentication()

    def authenticate(self, request):
        # action olish uchun view
        view = getattr(request, "parser_context", {}).get("view", None)
        action = getattr(view, "action", None)

        # GET / list/retrieve bo'lsa authni o'chirish
        if request.method == "GET" and action in ["list", "retrieve"]:
            return None

        # boshqa requestlar uchun base authenticator ishlaydi
        return self.base_auth.authenticate(request)
