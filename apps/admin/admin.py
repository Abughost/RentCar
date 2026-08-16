from django.contrib import admin
from django.contrib.admin import ModelAdmin, StackedInline
from django.utils.safestring import mark_safe

from apps.forms import CarImageForm
from apps.models import Car, CarBrand, CarCategory, CarFeature, CarImage, CarPrice, Feature, Rental, User, UserProfile
from apps.models.cars import CarColor
from apps.models.news import New


class CarImageStackedInline(StackedInline):
    model = CarImage
    extra = 1


@admin.register(Car)
class CarAdminModel(ModelAdmin):
    list_display = ('model', 'brand', 'category',
                    'daily_price', 'deposit',
                    'transmission_type', 'fuel_type',
                    'is_available', "car_image")
    list_filter = 'model', 'brand', 'category'
    readonly_fields = ['car_image']
    list_select_related = 'brand', 'category', 'color'
    inlines = [CarImageStackedInline,]

    def get_queryset(self, request):
        # daily_price and car_image both walk a reverse relation; without these the changelist
        # cost two extra queries per row.
        return super().get_queryset(request).select_related('price').prefetch_related('images')

    def daily_price(self, obj):
        rows = obj.price.all()
        return rows[0].daily_price if rows else "_"

    def car_image(self, obj):
        thumb = '<img src="{}" width="50" height="50" style="margin:2px;"/>'
        # Read through the prefetched relation so the changelist does not fire one query per row.
        photos = obj.images.all()
        urls = [photo.image.url for photo in photos] or ['/media/car/noimage.png']
        return mark_safe("".join(thumb.format(url) for url in urls))


@admin.register(User)
class UserModelAdmin(ModelAdmin):
    list_display = 'id', 'username', 'contact', 'role', 'is_registered'
    search_fields = 'username', 'contact'


@admin.register(UserProfile)
class UserProfileModelAdmin(admin.ModelAdmin):
    list_display = 'id', 'user_id', 'first_name'


@admin.register(CarBrand)
class CarBrandModelAdmin(ModelAdmin):
    list_display = 'name',


@admin.register(CarColor)
class CarColorModelAdmin(ModelAdmin):
    list_display = 'name',


@admin.register(CarCategory)
class CarTypeModelAdmin(ModelAdmin):
    list_display = 'name',


@admin.register(Feature)
class FeatureModelAdmin(ModelAdmin):
    list_display = 'id', 'name', 'icon'


@admin.register(CarImage)
class CarImageModelAdmin(ModelAdmin):
    class Media:
        css = {
            'all': (
                'https://cdnjs.cloudflare.com/ajax/libs/dropzone/5.9.3/dropzone.min.css',
                'css/custom_uploader.css',
            )
        }
        js = (
            'https://cdnjs.cloudflare.com/ajax/libs/dropzone/5.9.3/dropzone.min.js',
            'custom_uploader.js',
        )

    form = CarImageForm
    list_display = 'id', 'car', 'image'


@admin.register(CarPrice)
class CarPriceModelAdmin(ModelAdmin):
    list_display = 'id', 'car__model', 'daily_price'


@admin.register(CarFeature)
class CarFeatureModelAdmin(ModelAdmin):
    list_display = 'car', 'feature'


@admin.register(New)
class NewModelAdmin(ModelAdmin):
    list_display = 'id', 'title'


@admin.register(Rental)
class RentalModelAdmin(admin.ModelAdmin):
    list_display = 'id',
