from datetime import timedelta

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import Comment, Profile, Review, UserList

INPUT = (
    "w-full rounded-xl bg-white/5 border border-white/10 px-4 py-2.5 text-sm text-white "
    "placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-purple-500/60 focus:border-transparent"
)
CHECK = "h-4 w-4 rounded border-white/20 bg-white/5 text-purple-500 focus:ring-purple-500"


def style(form):
    for field in form.fields.values():
        css = CHECK if isinstance(field.widget, forms.CheckboxInput) else INPUT
        field.widget.attrs.setdefault("class", css)
    return form


class LoginForm(AuthenticationForm):
    """Giriş e-posta ile (e-postası olmayan eski hesaplar aynı kutuya kullanıcı adını yazar)."""
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "E-posta ya da şifre yanlış.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "E-posta"
        self.fields["password"].label = "Şifre"
        self.fields["username"].max_length = 254
        self.fields["username"].widget.attrs.update(
            placeholder="ad@ornek.com", autocomplete="email", inputmode="email", maxlength=254, autocapitalize="none",
        )
        self.fields["password"].widget.attrs.update(placeholder="••••••••", autocomplete="current-password")
        style(self)


def email_taken(email, exclude_pk=None):
    qs = get_user_model()._default_manager.filter(email__iexact=email)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


class SignupForm(UserCreationForm):
    email = forms.EmailField(label="E-posta", help_text="Hesabını açmadan önce bu adrese 6 haneli bir kod göndereceğiz.")

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")
        labels = {"username": "Kullanıcı adı"}
        help_texts = {"username": "Harf, rakam ve @ . + - _ kullanabilirsin."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)
        if "password2" in self.fields:
            self.fields["password2"].label = "Parola (Tekrar)"
        self.fields["email"].widget.attrs.update(autocomplete="email", placeholder="ad@ornek.com")

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if email_taken(email):
            raise forms.ValidationError(format_html(
                'Bu e-posta başka bir hesapta kullanılıyor. <a href="{}" class="font-bold underline '
                'underline-offset-2 hover:text-white">Şifreni mi unuttun?</a>',
                reverse("password_reset"),
            ))
        return email


class ResetRequestForm(PasswordResetForm):
    """Şifremi unuttum: kullanıcı adı ya da e-posta ile; bağlantı hesaptaki e-postaya gider."""
    email = forms.CharField(label="Kullanıcı adı veya e-posta", max_length=254)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.update(placeholder="kullanici_adin ya da ad@ornek.com", autocomplete="username", autofocus=True)
        style(self)

    def clean_email(self):
        return self.cleaned_data["email"].strip()

    def get_users(self, value):
        return get_user_model()._default_manager.filter(
            Q(username__iexact=value) | Q(email__iexact=value), is_active=True,
        ).exclude(email="")


class NewPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Yeni parola"
        self.fields["new_password2"].label = "Yeni parola (Tekrar)"
        style(self)


class DeleteAccountForm(forms.Form):
    """Hesabı silmeden önce onay: parolası olan hesapta parola, yalnız Google ile girenlerde kullanıcı adı yazılır."""
    confirm = forms.CharField(max_length=150, strip=False)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.by_password = user.has_usable_password()
        f = self.fields["confirm"]
        if self.by_password:
            f.label = "Parolan"
            f.widget = forms.PasswordInput(attrs={"autocomplete": "current-password", "placeholder": "••••••••"})
        else:
            f.label = "Onaylamak için kullanıcı adını yaz"
            f.widget = forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "none", "placeholder": user.username})
        style(self)

    def clean_confirm(self):
        value = self.cleaned_data["confirm"]
        if self.by_password:
            if not self.user.check_password(value):
                raise forms.ValidationError("Parola yanlış.")
        elif value.strip().lower() != self.user.username.lower():
            raise forms.ValidationError("Kullanıcı adın bu değil.")
        return value


class AccountForm(forms.ModelForm):
    """Ayarlar: hesabın e-postası (şifre sıfırlama için)."""
    class Meta:
        model = get_user_model()
        fields = ("email",)
        labels = {"email": "E-posta"}
        help_texts = {"email": "Şifreni unutursan sıfırlama bağlantısı buraya gelir. Kimseye gösterilmez."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if email and email_taken(email, exclude_pk=self.instance.pk):
            raise forms.ValidationError("Bu e-posta başka bir hesapta kullanılıyor.")
        return email


AVATAR_MAX_BYTES = 5 * 1024 * 1024
AVATAR_SIZE = 400  # kare, piksel


def process_avatar(upload):
    """Yüklenen resmi doğrular, kare kırpar, 400x400 JPEG'e çevirir (EXIF/konum bilgisi atılır). Hatalıysa ValidationError."""
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps, UnidentifiedImageError

    if upload.size > AVATAR_MAX_BYTES:
        raise forms.ValidationError("Fotoğraf en fazla 5 MB olabilir.")
    try:
        img = Image.open(upload)
        if img.format not in ("JPEG", "PNG", "WEBP", "GIF"):
            raise forms.ValidationError("Yalnız JPG, PNG, WEBP ya da GIF yükleyebilirsin.")
        if img.width * img.height > 40_000_000:
            raise forms.ValidationError("Fotoğraf çok büyük; daha küçük bir fotoğraf seç.")
        img.seek(0)  # GIF'te ilk kare
        img = ImageOps.exif_transpose(img)  # telefondan gelen yan dönmüş fotoğrafları düzelt
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (24, 24, 32))
            bg.paste(img, mask=img.getchannel("A"))
            img = bg
        else:
            img = img.convert("RGB")
        img = ImageOps.fit(img, (AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise forms.ValidationError("Bu dosya okunamadı; geçerli bir fotoğraf seç.")
    out = BytesIO()
    img.save(out, "JPEG", quality=86, optimize=True)  # yeniden kaydetmek EXIF'i de siler
    return ContentFile(out.getvalue(), name="avatar.jpg")


class ProfileForm(forms.ModelForm):
    PRIVACY_FIELDS = tuple(f"{s}_visibility" for s in Profile.SECTIONS)

    photo = forms.FileField(label="Profil fotoğrafı", required=False,
                            widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}))
    remove_photo = forms.BooleanField(label="Fotoğrafı kaldır", required=False)

    class Meta:
        model = Profile
        fields = ("display_name", "bio", "is_private", "private_level", *(f"{s}_visibility" for s in Profile.SECTIONS))
        widgets = {"bio": forms.Textarea(attrs={"rows": 3}), "private_level": forms.RadioSelect,
                   **{f"{s}_visibility": forms.RadioSelect for s in Profile.SECTIONS}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)
        for name in (*self.PRIVACY_FIELDS, "private_level"):  # seçenek düğmeleri şablonda elle çizilir
            self.fields[name].widget.attrs.pop("class", None)
            self.fields[name].required = False

    def clean(self):
        data = super().clean()
        # Gizli profil açıkken bölüm seçimleri değişmez: kapatınca eski ayarların geri gelir
        for name in self.PRIVACY_FIELDS:
            if data.get("is_private") or not data.get(name):
                data[name] = getattr(self.instance, name)
        if not data.get("private_level"):
            data["private_level"] = self.instance.private_level
        return data

    @property
    def about_fields(self):
        return [self["display_name"], self["bio"]]

    @property
    def privacy_fields(self):
        return [self[name] for name in self.PRIVACY_FIELDS]

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        return process_avatar(upload) if upload else None

    def save(self, commit=True):
        profile = super().save(commit=False)
        old = profile.avatar.name if profile.avatar else ""
        if self.cleaned_data.get("photo"):
            profile.avatar.save("avatar.jpg", self.cleaned_data["photo"], save=False)
        elif self.cleaned_data.get("remove_photo"):
            profile.avatar = ""
        if commit:
            profile.save()
        new = profile.avatar.name if profile.avatar else ""
        if old and old != new:
            profile.avatar.storage.delete(old)  # eski dosya diskte kalmasın
        return profile


class ReviewForm(forms.ModelForm):
    rating = forms.IntegerField(min_value=0, max_value=10, required=False, widget=forms.HiddenInput)

    class Meta:
        model = Review
        fields = ("watched_on", "rating", "text", "spoiler", "rewatch")
        widgets = {
            "watched_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "text": forms.Textarea(attrs={"rows": 5, "placeholder": "Ne düşündün? Aklına ne geldiyse yaz…"}),
        }

    def __init__(self, *args, user=None, title=None, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)
        # "Tekrar izledim" ancak daha önce bir izleme varsa seçilebilir; yoksa kutu kapalı ve gönderilen değer yok sayılır
        self.can_rewatch = self.has_earlier_viewing(user, title)
        if not self.can_rewatch:
            self.fields["rewatch"].disabled = True
            self.initial["rewatch"] = False

    def has_earlier_viewing(self, user, title):
        if self.instance.pk:  # düzenleme: bu kayıttan önce aynı yapım için bir kayıt olmalı
            return Review.objects.filter(user_id=self.instance.user_id, title_id=self.instance.title_id,
                                         pk__lt=self.instance.pk).exists()
        if user is None or not user.is_authenticated or title is None:
            return False
        return Review.objects.filter(user=user, title=title).exists()

    def clean_rating(self):
        return self.cleaned_data.get("rating") or None

    def clean_watched_on(self):
        day = self.cleaned_data.get("watched_on")
        if day and day > timezone.localdate() + timedelta(days=1):
            raise forms.ValidationError("İzleme tarihi gelecekte olamaz.")
        if day and day.year < 1888:
            raise forms.ValidationError("Bu tarih çok eski görünüyor.")
        return day



class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ("text",)
        widgets = {"text": forms.Textarea(attrs={
            "rows": 1, "placeholder": "Bir yanıt yaz…",
            # Yanıt kutusu kendi çerçevesini sayfadan alır; alan çerçevesiz, yazdıkça uzar
            "class": "block w-full resize-none bg-transparent px-1 py-2 text-[15px] text-white placeholder-zinc-500 focus:outline-none",
        })}
        labels = {"text": ""}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)


class ListForm(forms.ModelForm):
    class Meta:
        model = UserList
        fields = ("name", "description", "ranked")
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Örn. En İyi 10 Bilim Kurgu"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Bu liste ne anlatıyor?"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)
