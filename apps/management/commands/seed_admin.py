from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.models import User
from apps.utils import normalize_contact


class Command(BaseCommand):
    """Idempotently provision the bootstrap superuser from ADMIN_USERNAME / ADMIN_PASSWORD.

    Safe to run on every boot: the account is created once, and subsequent runs only repair
    privilege flags that have drifted. The password is never touched after creation unless
    --update-password is passed, so an operator who rotates it in the admin does not get it
    silently reset by the next deploy.
    """

    help = 'Create the default admin account from ADMIN_USERNAME / ADMIN_PASSWORD if it is missing.'

    # The state a bootstrap superuser must be in. is_registered=True is the important one: it is
    # what the OTP flow sets for customers, and IsRegisteredUser gates the customer endpoints on
    # it — so setting it here is what exempts the admin from SMS verification.
    REQUIRED_FLAGS = {
        'is_staff': True,
        'is_superuser': True,
        'is_active': True,
        'is_registered': True,
        'role': User.UserRole.ADMIN,
    }

    def add_arguments(self, parser):
        parser.add_argument(
            '--update-password',
            action='store_true',
            help="Reset an existing admin's password to ADMIN_PASSWORD. Off by default.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        contact = normalize_contact(settings.ADMIN_USERNAME)
        password = settings.ADMIN_PASSWORD

        if not contact or not password:
            raise CommandError(
                'ADMIN_USERNAME and ADMIN_PASSWORD must both be set. Add them to env/.env '
                '(native runs) or env/.env.prod (docker compose) — see env/.env.example.'
            )

        # select_for_update so two workers booting at once cannot both pass the existence check.
        user = User.objects.select_for_update().filter(contact=contact).first()

        if user is None:
            self._warn_if_weak(password, contact)
            User.objects.create_superuser(contact=contact, password=password)
            self.stdout.write(self.style.SUCCESS(f'Created admin "{contact}".'))
            return

        self._repair(user, password, update_password=options['update_password'])

    def _repair(self, user, password, update_password):
        """Re-assert the required flags on an account that already exists."""
        drifted = [name for name, value in self.REQUIRED_FLAGS.items() if getattr(user, name) != value]

        for name in drifted:
            setattr(user, name, self.REQUIRED_FLAGS[name])

        if update_password:
            self._warn_if_weak(password, user.contact)
            user.set_password(password)

        if not drifted and not update_password:
            self.stdout.write(f'Admin "{user.contact}" already exists — nothing to do.')
            return

        user.save(update_fields=[*drifted, *(['password'] if update_password else [])])

        if drifted:
            self.stdout.write(self.style.WARNING(
                f'Admin "{user.contact}" existed with wrong {", ".join(drifted)} — repaired.'
            ))
        if update_password:
            self.stdout.write(self.style.SUCCESS(f'Admin "{user.contact}" password updated.'))

    def _warn_if_weak(self, password, contact):
        """Report a weak ADMIN_PASSWORD without blocking startup over it."""
        try:
            validate_password(password, User(contact=contact))
        except DjangoValidationError as exc:
            self.stderr.write(self.style.WARNING(
                'ADMIN_PASSWORD is weak: ' + ' '.join(exc.messages)
            ))
