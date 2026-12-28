"""Giriş: e-posta ile. E-postası olmayan eski hesaplar aynı kutuya kullanıcı adını yazarak girer
(o kısmı Django'nun kendi ModelBackend'i yapar; bu sınıf yalnız e-posta ile girişe bakar)."""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


def user_for_email(value):
    """Bu e-postanın sahibi tek bir hesapsa onu döndürür; yoksa ya da birden fazlaysa None."""
    value = (value or "").strip()
    if "@" not in value:
        return None
    users = list(get_user_model()._default_manager.filter(email__iexact=value)[:2])
    return users[0] if len(users) == 1 else None


class EmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user = user_for_email(username)
        if user and password and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None  # sıradaki backend (ModelBackend) kullanıcı adıyla dener
