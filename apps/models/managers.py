from django.contrib.auth.models import UserManager


class CustomUserManager(UserManager):
    """`contact` replaces `username` as the natural key, so every creation helper takes it first."""

    def get_by_natural_key(self, username):
        """Resolve a login identifier against either `contact` or `username`.

        Sign-up stores the e-mail in `contact` and the chosen handle in `username`, and the
        customer may sign in with whichever they remember. `authenticate()` calls this, so
        widening it here is what makes both work.

        `contact` wins: each column is unique on its own, but nothing stops one account's
        `username` from colliding with another's `contact`, and a `MultipleObjectsReturned`
        out of here would surface as a 500 on the login endpoint.
        """
        if not username:
            raise self.model.DoesNotExist

        user = self.filter(contact=username).first() or self.filter(username=username).first()
        if user is None:
            raise self.model.DoesNotExist
        return user

    def _create_user_object(self, contact, password, **extra_fields):
        user = self.model(contact=contact, **extra_fields)
        # set_password hashes; passing None marks the password unusable, which is what an
        # OTP-only account wants. Never assign to user.password directly.
        user.set_password(password)
        return user

    def _create_user(self, contact, password, **extra_fields):
        if not contact:
            raise ValueError('Users must have a contact (phone number, e-mail or admin username).')

        user = self._create_user_object(contact, password, **extra_fields)
        user.save(using=self._db)
        return user

    def create_user(self, contact, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        extra_fields.setdefault('role', self.model.UserRole.USER)
        return self._create_user(contact, password, **extra_fields)

    def create_superuser(self, contact, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('role', self.model.UserRole.ADMIN)
        # A superuser is provisioned out of band, so it never walks the OTP flow. Marking it
        # registered up front is what lets IsRegisteredUser admit it to the customer endpoints.
        extra_fields.setdefault('is_registered', True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(contact, password, **extra_fields)
