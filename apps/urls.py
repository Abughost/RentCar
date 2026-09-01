from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from apps.views import (
    CarBrandListCreateAPIView, CarBrandUpdateDestroyAPIView, CarCategoryRetrieveUpdateDestroyAPIView,
    CarColorListCreateAPIView, CarModelViewSet, CarTypeListCreateAPIView, CheckUserLogin, ExtraListAPIView,
    HealthAPIView, HostRentalListAPIView, LoginAPIView, NewsModelViewSet, RentalQuoteAPIView, RentCarHistoryListAPIView,
    RentCarListCreateApiView, RentCarRetrieveDestroyAPIView, SendCodeAPIView, StationListAPIView,
    ThreadListCreateAPIView, ThreadMessageListCreateAPIView, UserDeleteAPIView, UserProfileCreateAPIView,
    UserUpdateAPIView, VerifyCodeAPIView,
)

router = DefaultRouter(trailing_slash=False)
router.register('news', NewsModelViewSet, basename='news')
router.register('cars', CarModelViewSet, basename='cars')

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
    path('auth/user/update', UserUpdateAPIView.as_view(), name='user_update'),
    path('auth/user/delete', UserDeleteAPIView.as_view(), name='user_delete'),
    path('user/rentals', RentCarListCreateApiView.as_view(), name='rent_car'),
    path('user/rentals/<uuid:pk>', RentCarRetrieveDestroyAPIView.as_view(), name='rent_user_cars'),
    path('cars/brand', CarBrandListCreateAPIView.as_view(), name='car_detail'),
    path('cars/brand/<str:name>', CarBrandUpdateDestroyAPIView.as_view(), name='car_brand_detail'),
    path('cars/category', CarTypeListCreateAPIView.as_view(), name='car_category'),
    path('cars/category/<str:name>', CarCategoryRetrieveUpdateDestroyAPIView.as_view(), name='car_category_detail'),
    path('cars/color', CarColorListCreateAPIView.as_view(), name='car_color'),
    path('rentals/quote', RentalQuoteAPIView.as_view(), name='rental_quote'),
    path('rentals/history', RentCarHistoryListAPIView.as_view(), name='rents_history'),
    path('host/rentals', HostRentalListAPIView.as_view(), name='host_rentals'),

    # places
    path('stations', StationListAPIView.as_view(), name='stations'),
    path('extras', ExtraListAPIView.as_view(), name='extras'),

    # messaging
    path('threads', ThreadListCreateAPIView.as_view(), name='threads'),
    path('threads/<uuid:pk>/messages', ThreadMessageListCreateAPIView.as_view(), name='thread_messages'),

    path('', include(router.urls)),
]
