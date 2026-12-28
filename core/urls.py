from django.contrib.auth import views as auth_views
from django.urls import path

from . import accounts, views
from .models import Title

urlpatterns = [
    path("", views.home, name="home"),
    path("paylas/<str:size>/<str:name>", views.share_image, name="share_image"),
    path("filmler/", views.browse, {"kind": Title.FILM}, name="films"),
    path("diziler/", views.browse, {"kind": Title.SERIES}, name="series"),
    path("animeler/", views.browse, {"kind": "anime"}, name="anime"),
    path("kesfet/", views.browse, name="browse"),
    path("ara/", views.search, name="search"),
    path("kisi-oner/", views.mention_search, name="mention_search"),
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
    path("inceleme/<int:pk>/yorumu-sil/", views.review_clear, name="review_clear"),
    path("inceleme/<int:pk>/begen/", views.like_review, name="like_review"),
    path("inceleme/<int:pk>/yanitlar/", views.review_replies, name="review_replies"),
    path("yorum/<int:pk>/sil/", views.comment_delete, name="comment_delete"),

    path("izleme-ikizi/", views.twin, name="twin"),
    path("izleme-ikizi/bul/", views.twin_find, name="twin_find"),
    path("izleme-ikizi/kaydet/", views.twin_save, name="twin_save"),

    path("listeler/", views.lists_index, name="lists"),
    path("listeler/yeni/", views.list_create, name="list_create"),
    path("listeler/<int:pk>/", views.list_detail, name="list_detail"),
    path("listeler/<int:pk>/duzenle/", views.list_edit, name="list_edit"),
    path("listeler/<int:pk>/sil/", views.list_delete, name="list_delete"),
    path("listeler/<int:pk>/ekle/", views.list_add, name="list_add"),
    path("listeler/<int:pk>/begen/", views.like_list, name="like_list"),

    path("kayit/", accounts.signup, name="signup"),
    path("kayit/dogrula/", accounts.signup_verify, name="signup_verify"),
    path("giris/", views.LoginView.as_view(), name="login"),
    path("giris/google/", accounts.google_start, name="google_start"),
    path("giris/google/geri/", accounts.google_callback, name="google_callback"),
    path("ayarlar/google-kaldir/", accounts.google_unlink, name="google_unlink"),
    path("sifremi-unuttum/", accounts.PasswordResetView.as_view(), name="password_reset"),
    path("sifremi-unuttum/gonderildi/", accounts.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path("sifre-yenile/<uidb64>/<token>/", accounts.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("sifre-yenile/tamam/", accounts.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("cikis/", auth_views.LogoutView.as_view(), name="logout"),
    path("ayarlar/", views.settings_view, name="settings"),
    path("ayarlar/hesabi-sil/", views.delete_account, name="delete_account"),
    path("hakkinda/", views.about, name="about"),
    path("kullanim-kosullari/", views.legal, {"page": "legal_terms"}, name="legal_terms"),
    path("gizlilik/", views.legal, {"page": "legal_privacy"}, name="legal_privacy"),
    path("kvkk/", views.legal, {"page": "legal_kvkk"}, name="legal_kvkk"),
    path("cerezler/", views.legal, {"page": "legal_cookies"}, name="legal_cookies"),
    path("kisi/", views.person, name="person"),
    path("kisi/<int:tmdb_id>/", views.person_detail, name="person_detail"),

    path("@<str:username>/", views.profile, name="profile"),
    path("@<str:username>/takip/", views.toggle_follow, name="toggle_follow"),
    path("@<str:username>/<slug:tab>/", views.profile, name="profile_tab"),
]
