from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.models.cars import Car, CarBrand, CarCategory, CarColor, CarFeature, CarImage, CarPrice, Feature, Reviews
from apps.models.news import New
from apps.models.rentals import Rental
from apps.models.users import User, UserProfile
from apps.pricing import recommended_tier_price
from apps.utils import normalize_phone

COUNT = 20

CATEGORY_NAMES = [
    'Sedan', 'SUV', 'Hatchback', 'Coupe', 'Convertible', 'Minivan', 'Pickup',
    'Crossover', 'Sport', 'Luxury', 'Wagon', 'Van', 'Roadster', 'Compact',
    'Off-road', 'Electric', 'Hybrid', 'Business', 'Economy', 'Premium',
]

BRAND_NAMES = [
    'Chevrolet', 'Kia', 'BMW', 'Mercedes-Benz', 'Toyota', 'Hyundai', 'Nissan',
    'Honda', 'Ford', 'Volkswagen', 'Audi', 'Lexus', 'Mazda', 'Mitsubishi',
    'Skoda', 'Renault', 'Peugeot', 'Chery', 'GWM', 'Geely',
]

CAR_MODELS = [
    'Cruze', 'Sportage', 'X5', 'C-Class', 'Camry', 'Elantra', 'Qashqai',
    'Civic', 'Focus', 'Tiguan', 'A4', 'RX350', 'CX-5', 'Outlander',
    'Octavia', 'Duster', '3008', 'Tiggo 7', 'H6', 'Coolray',
]

COLOR_NAMES = [
    'White', 'Black', 'Silver', 'Gray', 'Red', 'Blue', 'Dark Blue', 'Green',
    'Yellow', 'Orange', 'Brown', 'Beige', 'Gold', 'Bronze', 'Purple', 'Pink',
    'Maroon', 'Navy', 'Turquoise', 'Charcoal',
]

FEATURE_NAMES = [
    'Air Conditioning', 'Bluetooth', 'Cruise Control', 'GPS Navigation',
    'Leather Seats', 'Sunroof', 'Parking Sensors', 'Rear Camera',
    'Heated Seats', 'Keyless Entry', 'USB Charging', 'Apple CarPlay',
    'Android Auto', 'Alloy Wheels', 'Fog Lights', 'Third Row Seats',
    'Child Seat', 'All Wheel Drive', 'Ventilated Seats', 'Wireless Charging',
]

FIRST_NAMES = [
    'Aziz', 'Dilnoza', 'Bekzod', 'Malika', 'Jasur', 'Nodira', 'Sardor',
    'Gulnora', 'Otabek', 'Feruza', 'Sherzod', 'Madina', 'Ravshan', 'Zarina',
    'Ulugbek', 'Nilufar', 'Jahongir', 'Shahnoza', 'Farrux', 'Kamola',
]

LAST_NAMES = [
    'Karimov', 'Yusupova', 'Rashidov', 'Tosheva', 'Alimov', 'Nazarova',
    'Ismoilov', 'Ergasheva', 'Sattorov', 'Yoqubova', 'Xolmatov', 'Saidova',
    'Neʻmatov', 'Qodirova', 'Tursunov', 'Abdullayeva', 'Mirzayev',
    'Rustamova', 'Xasanov', 'Yusupov',
]

DISTRICTS = [
    'Chilonzor', 'Yunusobod', 'Mirzo Ulugʻbek', 'Shayxontohur', 'Yakkasaroy',
    'Mirobod', 'Sergeli', 'Bektemir', 'Uchtepa', 'Olmazor', 'Yashnobod',
    'Toshkent shahar markazi', 'Buyuk Ipak Yoʻli', 'Amir Temur koʻchasi',
    'Islom Karimov koʻchasi', 'Sputnik', 'Qoʻyliq', 'Xadra', 'Beshyogʻoch',
    'Novza',
]

NEWS_TITLES = [
    'Yangi Chevrolet Cruze autoparkimizga qoʻshildi',
    'Yozgi chegirmalar: 7 kunlik ijaraga 15% chegirma',
    'BMW X5 endi RentCar\'da ijaraga olish mumkin',
    'Yangi filial Yunusobod tumanida ochildi',
    'Mijozlar uchun mobil ilova yangilandi',
    'Elektromobillar autoparkimizga qoʻshilmoqda',
    'Bayram kunlari uchun maxsus takliflar',
    'Toshkent Xalqaro aeroportida yangi punkt',
    'RentCar 5 yillik faoliyatini nishonlamoqda',
    'Yangi Kia Sportage autoparkimizda',
    'Onlayn toʻlov endi barcha kartalar uchun mavjud',
    'Uzoq muddatli ijara narxlari yangilandi',
    'Mercedes-Benz C-Class biznes safarlar uchun',
    'Mijozlar sharhlari: nima uchun bizni tanlashadi',
    'Qishki mavsumga tayyorgarlik: shina almashtirish',
    'Yangi hamkorlik: aeroport transferi xizmati',
    'RentCar ilovasida yangi funksiyalar',
    'Oilaviy dam olish uchun minivenlar',
    'Sugʻurta shartlari yangilandi',
    'Top-10 eng koʻp ijaraga olingan avtomobillar',
]

FEATURE_ICON = 'car/icons/features/2025/10/18/{slug}.png'
BRAND_LOGO = 'car/icons/brand_logo/2025/10/18/{slug}-logo.png'
CAR_IMAGE = 'car/images/2025/10/18/{slug}-{i}.jpg'
NEWS_IMAGE = 'news/2025/10/18/news-{i}.jpg'


def slugify(name):
    return name.lower().replace(' ', '-').replace('.', '')


class Command(BaseCommand):
    """Seed 20 interconnected test records for every model.

    Idempotent: every row is created with `get_or_create` keyed on a natural (or
    deterministic) identifier, so running this command again does not duplicate data —
    it just confirms everything is still there. Safe to run on a fresh database or on
    top of the fixtures already loaded via `make loaddata`.
    """

    help = f'Seed {COUNT} interconnected test records for every model.'

    @transaction.atomic
    def handle(self, *args, **options):
        categories = self._seed_categories()
        brands = self._seed_brands()
        colors = self._seed_colors()
        features = self._seed_features()
        users = self._seed_users()
        profiles = self._seed_profiles(users)
        cars = self._seed_cars(brands, categories, colors, users)
        self._seed_car_prices(cars)
        self._seed_car_images(cars)
        self._seed_car_features(cars, features)
        self._seed_news(users)
        self._seed_rentals(cars, profiles)
        self._seed_reviews(cars, users)

        self.stdout.write(self.style.SUCCESS(
            f'Done — {COUNT} rows in each of 13 models, all cross-linked. '
            'Test users log in with contact "998900000000".."998900000019", '
            'password "TestPass123!".'
        ))

    def _seed_categories(self):
        return [
            CarCategory.objects.get_or_create(name=name)[0]
            for name in CATEGORY_NAMES
        ]

    def _seed_brands(self):
        return [
            CarBrand.objects.get_or_create(
                name=name,
                defaults={'logo': BRAND_LOGO.format(slug=slugify(name))},
            )[0]
            for name in BRAND_NAMES
        ]

    def _seed_colors(self):
        return [
            CarColor.objects.get_or_create(name=name)[0]
            for name in COLOR_NAMES
        ]

    def _seed_features(self):
        return [
            Feature.objects.get_or_create(
                name=name,
                defaults={
                    'icon': FEATURE_ICON.format(slug=slugify(name)),
                    'description': f'{name} available in this car.',
                },
            )[0]
            for name in FEATURE_NAMES
        ]

    def _seed_users(self):
        users = []
        for i in range(COUNT):
            user, created = User.objects.get_or_create(
                # Stored the same way `normalize_phone` canonicalises every other contact
                # (country code stripped) — login normalizes the typed number the same way
                # before the lookup, so the two have to agree or authenticate() never matches.
                contact=normalize_phone(f'998900000{i:03d}'),
                defaults={
                    'username': f'testuser{i + 1:02d}',
                    'role': User.UserRole.MODERATOR if i % 10 == 0 else User.UserRole.USER,
                    'is_registered': True,
                },
            )
            if created:
                user.set_password('TestPass123!')
                user.save(update_fields=['password'])
            users.append(user)
        return users

    def _seed_profiles(self, users):
        profiles = []
        for i, user in enumerate(users):
            profile, _ = UserProfile.objects.get_or_create(
                user=user,
                defaults={
                    'first_name': FIRST_NAMES[i],
                    'last_name': LAST_NAMES[i],
                    'data_of_birth': date(1985 + i % 20, (i % 12) + 1, (i % 28) + 1),
                    'driver_licence_date_of_issue': date(2012 + i % 10, (i % 12) + 1, (i % 28) + 1),
                    'id_card_number': f'AD{1000000 + i}',
                    'personal_number': f'{30000000000000 + i}',
                    'driver_licence_number': f'AD{100000 + i}',
                },
            )
            profiles.append(profile)
        return profiles

    def _seed_cars(self, brands, categories, colors, users):
        cars = []
        for i in range(COUNT):
            car, _ = Car.objects.get_or_create(
                model=CAR_MODELS[i],
                brand=brands[i],
                defaults={
                    'category': categories[i],
                    'color': colors[i],
                    'year': date(2015 + i % 10, 1, 1),
                    'deposit': 500000 + i * 50000,
                    'limit_km': 200 + i * 10,
                    'fuel_type': [Car.FuelType.GAS, Car.FuelType.ELECTRIC, Car.FuelType.HYBRID][i % 3],
                    'transmission_type': Car.TransmissionType.AUTOMATIC if i % 2 == 0 else Car.TransmissionType.MANUAL,
                    'is_available': i % 5 != 0,
                    'author': users[i],
                },
            )
            cars.append(car)
        return cars

    def _seed_car_prices(self, cars):
        for i, car in enumerate(cars):
            daily = 200000 + i * 10000
            CarPrice.objects.get_or_create(
                car=car,
                defaults={
                    'daily_price': daily,
                    'one_to_three_day': recommended_tier_price(daily, 'one_to_three_day'),
                    'three_to_seven_day': recommended_tier_price(daily, 'three_to_seven_day'),
                    'seven_to_thirty_day': recommended_tier_price(daily, 'seven_to_thirty_day'),
                    'over_thirty_day': recommended_tier_price(daily, 'over_thirty_day'),
                },
            )

    def _seed_car_images(self, cars):
        for i, car in enumerate(cars):
            CarImage.objects.get_or_create(
                car=car,
                image=CAR_IMAGE.format(slug=slugify(car.model), i=i),
            )

    def _seed_car_features(self, cars, features):
        for i, car in enumerate(cars):
            CarFeature.objects.get_or_create(car=car, feature=features[i])

    def _seed_news(self, users):
        for i in range(COUNT):
            New.objects.get_or_create(
                title=NEWS_TITLES[i],
                defaults={
                    'description': f'<p>{NEWS_TITLES[i]}</p>',
                    'image': NEWS_IMAGE.format(i=i),
                    'author': users[i],
                },
            )

    def _seed_rentals(self, cars, profiles):
        base = timezone.now()
        for i in range(COUNT):
            pick_up = base + timedelta(days=i)
            Rental.objects.get_or_create(
                car=cars[i],
                user=profiles[i],
                defaults={
                    'pick_up_location': DISTRICTS[i],
                    'pick_up_data_time': pick_up,
                    'drop_of_location': DISTRICTS[(i + 1) % COUNT],
                    'drop_of_data_time': pick_up + timedelta(days=3 + i % 5),
                    'payment_method': Rental.PaymentMethod.CARD if i % 2 == 0 else Rental.PaymentMethod.CASH,
                },
            )

    def _seed_reviews(self, cars, users):
        for i in range(COUNT):
            Reviews.objects.get_or_create(
                car=cars[i],
                user=users[i],
                defaults={
                    'stars': (i % 5) + 1,
                    'comment': f'<p>{CAR_MODELS[i]} bilan tajribam aʻlo boʻldi.</p>',
                },
            )
