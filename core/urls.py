from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .models import Title

urlpatterns = [
    path("", views.home, name="home"),
    path("filmler/", views.browse, {"kind": Title.FILM}, name="films"),
    path("diziler/", views.browse, {"kind": Title.SERIES}, name="series"),
    path("kesfet/", views.browse, name="browse"),
    path("ara/", views.search, name="search"),
    path("tmdb/<str:kind>/<int:tmdb_id>/", views.tmdb_open, name="tmdb_open"),

    path("y/<slug:slug>/", views.title_detail, name="title_detail"),
    path("y/<slug:slug>/puan/", views.rate, name="rate"),
    path("y/<slug:slug>/izledim/", views.toggle_watched, name="toggle_watched"),
    path("y/<slug:slug>/izleme-listesi/", views.toggle_watchlist, name="toggle_watchlist"),
    path("y/<slug:slug>/favori/", views.toggle_favorite, name="toggle_favorite"),
    path("y/<slug:slug>/kaydet/", views.review_create, name="review_create"),

    path("inceleme/<int:pk>/", views.review_detail, name="review_detail"),
    path("inceleme/<int:pk>/duzenle/", views.review_edit, name="review_edit"),
    path("inceleme/<int:pk>/sil/", views.review_delete, name="review_delete"),
    path("inceleme/<int:pk>/begen/", views.like_review, name="like_review"),
    path("yorum/<int:pk>/sil/", views.comment_delete, name="comment_delete"),

    path("listeler/", views.lists_index, name="lists"),
    path("listeler/yeni/", views.list_create, name="list_create"),
    path("listeler/<int:pk>/", views.list_detail, name="list_detail"),
    path("listeler/<int:pk>/duzenle/", views.list_edit, name="list_edit"),
    path("listeler/<int:pk>/sil/", views.list_delete, name="list_delete"),
    path("listeler/<int:pk>/ekle/", views.list_add, name="list_add"),
    path("listeler/<int:pk>/begen/", views.like_list, name="like_list"),

    path("kayit/", views.signup, name="signup"),
    path("giris/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("cikis/", auth_views.LogoutView.as_view(), name="logout"),
    path("ayarlar/", views.settings_view, name="settings"),
    path("hakkinda/", views.about, name="about"),

    path("@<str:username>/", views.profile, name="profile"),
    path("@<str:username>/takip/", views.toggle_follow, name="toggle_follow"),
    path("@<str:username>/<slug:tab>/", views.profile, name="profile_tab"),
]
