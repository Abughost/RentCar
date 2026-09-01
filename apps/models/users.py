from django.contrib.auth.models import AbstractUser
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.db.models import CASCADE, BooleanField, DateField, ImageField, OneToOneField, TextChoices
from django.db.models.fields import CharField

from apps.models.base import UUIDBaseModel
from apps.models.managers import CustomUserManager


class User(AbstractUser, UUIDBaseModel):
    class UserRole(TextChoices):
        ADMIN = 'admin', 'Admin',
        USER = 'user', 'User',
        MODERATOR = 'moderator', 'Moderator'

    class AccountType(TextChoices):
        CLIENT = 'client', 'Client'
        OWNER = 'owner', 'Owner'

    role = CharField(max_length=15, choices=UserRole.choices, default=UserRole.USER)
    account_type = CharField(max_length=10, choices=AccountType.choices, default=AccountType.CLIENT)
    contact = CharField(max_length=255, unique=True)
    is_registered = BooleanField(default=False, editable=False)
    photo = ImageField(upload_to='avatars/', null=True, blank=True)

    username = CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
        validators=[UnicodeUsernameValidator()],
        help_text='Letters, digits and @/./+/-/_ only.',
    )

    USERNAME_FIELD = 'contact'
    REQUIRED_FIELDS = []

    email = None
    objects = CustomUserManager()

    class Meta:
        verbose_name = 'Verified user'
        verbose_name_plural = 'Verified users'


class UserProfile(UUIDBaseModel):
    user = OneToOneField('apps.User', CASCADE, related_name='profile')
    first_name = CharField(max_length=255)
    last_name = CharField(max_length=255)
    data_of_birth = DateField()
    driver_licence_date_of_issue = DateField()
    id_card_number = CharField(max_length=9)
    personal_number = CharField(max_length=14)
    driver_licence_number = CharField(max_length=9)

    class Meta:
        verbose_name = 'Registered user'
        verbose_name_plural = 'Registered users'

    def save(self, *, force_insert=False, force_update=False, using=None, update_fields=None):
        self.user.is_registered = True
        self.user.save(update_fields=['is_registered'])
        super().save(force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields)

    def __str__(self):
        return self.first_name + " " + self.last_name
