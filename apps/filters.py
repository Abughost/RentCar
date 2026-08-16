from django_filters import CharFilter, FilterSet, NumberFilter

from apps.models import Car


class CarPriceFilter(FilterSet):
    """Query parameters the car list accepts.

    Every field name here is a real path from Car. The previous set traversed relations that do
    not exist — `type__name` (the category FK is `category`; `type` is only its related_name,
    which reads the other way) and `brand__brand_name` — so both raised FieldError and answered
    500 the moment a customer used them. `price` on its own resolved, but compared the CarPrice
    UUID against the number, which quietly matched everything instead of filtering.
    """

    min_price = NumberFilter(field_name='price__daily_price', lookup_expr='gte')
    max_price = NumberFilter(field_name='price__daily_price', lookup_expr='lte')

    # The brand drum on the home page hands its badge over as ?brand=<name>. Matched case
    # insensitively so the parameter survives a round trip through a URL the customer edited.
    brand = CharFilter(field_name='brand__name', lookup_expr='iexact')
    category = CharFilter(field_name='category__name', lookup_expr='iexact')

    class Meta:
        model = Car
        fields = 'model', 'brand', 'category', 'fuel_type', 'is_available'
