from django.urls import path

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/me/", views.MeView.as_view()),
    path("locations/", views.LocationListView.as_view()),
    path("locations/<str:code>/", views.LocationDetailView.as_view()),
    path("locations/<str:code>/unload/", views.UnloadView.as_view()),
    path("pallets/", views.PalletListView.as_view()),
    path("pallets/load/", views.LoadView.as_view()),
    path("pallets/<int:pk>/", views.PalletDetailView.as_view()),
    path("shuttle/", views.ShuttleView.as_view()),
    path("dashboard/summary/", views.DashboardSummaryView.as_view()),
    path("dashboard/history/", views.DashboardHistoryView.as_view()),
    path("users/", views.UserListCreateView.as_view()),
    path("users/<int:pk>/", views.UserDetailView.as_view()),
    path("users/<int:pk>/reset-password/", views.UserResetPasswordView.as_view()),
]
