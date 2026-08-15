from datetime import date

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.models import User, UserProfile
from apps.utils import normalize_contact


class Command(BaseCommand):
    """Idempotently provision the bootstrap superuser from ADMIN_USERNAME / ADMIN_PASSWORD.

    Safe to run on every boot — `make run` and entrypoint.sh both do. The account is created
    once; subsequent runs only repair state that has drifted. The password is never touched
    after creation unless --update-password is passed, so an operator who rotates it in the
    admin does not get it silently reset by the next deploy.

    "Every permission, always" is carried by `is_superuser`, not by a list of granted rows.
    Django's ModelBackend short-circuits `has_perm` for a superuser, so the account also covers
    models and permissions that do not exist yet — an explicit grant list would go stale the
    next time someone adds a model. The command verifies that short-circuit rather than
    assuming it, and fails loudly if the account cannot resolve every registered permission.
    """

    help = 'Create or repair the default admin account from ADMIN_USERNAME / ADMIN_PASSWORD.'

    # The state a bootstrap superuser must be in. is_registered=True is the important one: it is
    # what the OTP flow sets for customers, and IsRegisteredUser gates the customer endpoints on
    # it — so setting it here is what exempts the admin from e-mail verification.
    REQUIRED_FLAGS = {
        'is_staff': True,
        'is_superuser': True,
        'is_active': True,
        'is_registered': True,
        'role': User.UserRole.ADMIN,
    }

    # Rental.user points at a UserProfile, and RentCarListCreateApiView refuses to create a
    # booking without one. The admin passes every permission check but would still be stopped
    # there, so it gets a profile too. These are obvious placeholders — the admin is not a real
    # licence holder, and nothing reads them except the foreign key.
    PROFILE_DEFAULTS = {
        'first_name': 'System',
        'last_name': 'Administrator',
        'data_of_birth': date(1990, 1, 1),
        'driver_licence_date_of_issue': date(2020, 1, 1),
        'driver_licence_number': 'ADMIN0001',
        'id_card_number': 'ADMIN0001',
        'personal_number': '00000000000001',
    }

    def add_arguments(self, parser):
        parser.add_argument(
            '--update-password',
            action='store_true',
            help="Reset an existing admin's password to ADMIN_PASSWORD. Off by default.",
        )
        parser.add_argument(
            '--no-profile',
            action='store_true',
            help='Skip the placeholder UserProfile. The admin will not be able to book a car.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        raw_username = (settings.ADMIN_USERNAME or '').strip()
        contact = normalize_contact(raw_username)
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
            user = User.objects.create_superuser(contact=contact, password=password)
            self.stdout.write(self.style.SUCCESS(f'Created admin "{contact}".'))
        else:
            self._repair(user, password, update_password=options['update_password'])

        self._ensure_username(user, raw_username)

        if not options['no_profile']:
            self._ensure_profile(user)

        self._verify_permissions(user)

    def _repair(self, user, password, update_password):
        """Re-assert the required flags on an account that already exists."""
        drifted = [name for name, value in self.REQUIRED_FLAGS.items() if getattr(user, name) != value]

        for name in drifted:
            setattr(user, name, self.REQUIRED_FLAGS[name])

        if update_password:
            self._warn_if_weak(password, user.contact)
            user.set_password(password)

        if not drifted and not update_password:
            self.stdout.write(f'Admin "{user.contact}" already exists — flags are correct.')
            return

        user.save(update_fields=[*drifted, *(['password'] if update_password else [])])

        if drifted:
            self.stdout.write(self.style.WARNING(
                f'Admin "{user.contact}" existed with wrong {", ".join(drifted)} — repaired.'
            ))
        if update_password:
            self.stdout.write(self.style.SUCCESS(f'Admin "{user.contact}" password updated.'))

    def _ensure_username(self, user, raw_username):
        """Give the admin the handle half of its identity as well as the contact half.

        Login resolves `contact` first and `username` second, so setting both means the operator
        can sign in with whatever they typed into ADMIN_USERNAME even when `normalize_contact`
        rewrote it — an e-mail gets lower-cased, a phone number loses its punctuation.
        """
        if user.username == raw_username or not raw_username:
            return

        taken = User.objects.filter(username=raw_username).exclude(pk=user.pk).exists()
        if taken:
            self.stderr.write(self.style.WARNING(
                f'Username "{raw_username}" belongs to another account — leaving the admin '
                f'username unset. Sign in with "{user.contact}" instead.'
            ))
            return

        user.username = raw_username
        user.save(update_fields=['username'])
        self.stdout.write(f'Admin username set to "{raw_username}".')

    def _ensure_profile(self, user):
        """Create the placeholder UserProfile that the rental endpoints insist on."""
        if UserProfile.objects.filter(user=user).exists():
            return

        UserProfile.objects.create(user=user, **self.PROFILE_DEFAULTS)
        self.stdout.write(self.style.SUCCESS(
            'Created a placeholder licence profile so the admin can also book a car. '
            'Pass --no-profile to skip it.'
        ))

    def _verify_permissions(self, user):
        """Confirm the account really does resolve every registered permission.

        `is_superuser` is supposed to make this unconditional, but a custom authentication
        backend or a stale flag can quietly break it, and the failure would only show up later
        as a confusing 403. Checking here turns that into a loud message at boot.
        """
        # Re-read through the manager: has_perm caches, and this instance has been mutated.
        user = User.objects.get(pk=user.pk)

        codenames = [
            f'{label}.{codename}'
            for label, codename in Permission.objects.values_list(
                'content_type__app_label', 'codename'
            )
        ]
        missing = [perm for perm in codenames if not user.has_perm(perm)]

        if missing:
            raise CommandError(
                f'Admin "{user.contact}" is missing {len(missing)} of {len(codenames)} '
                f'permissions, e.g. {", ".join(missing[:5])}. is_superuser is '
                f'{user.is_superuser} — check AUTHENTICATION_BACKENDS.'
            )

        self.stdout.write(self.style.SUCCESS(
            f'Admin "{user.contact}" resolves all {len(codenames)} permissions '
            f'(via is_superuser, so new models are covered automatically).'
        ))

    def _warn_if_weak(self, password, contact):
        """Report a weak ADMIN_PASSWORD without blocking startup over it."""
        try:
            validate_password(password, User(contact=contact))
        except DjangoValidationError as exc:
            self.stderr.write(self.style.WARNING(
                'ADMIN_PASSWORD is weak: ' + ' '.join(exc.messages)
            ))
