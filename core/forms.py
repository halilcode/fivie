from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import Comment, Profile, Review, UserList

INPUT = (
    "w-full rounded-xl bg-white/5 border border-white/10 px-4 py-2.5 text-sm text-white "
    "placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-orange-500/60 focus:border-transparent"
)
CHECK = "h-4 w-4 rounded border-white/20 bg-white/5 text-orange-500 focus:ring-orange-500"


def style(form):
    for field in form.fields.values():
        css = CHECK if isinstance(field.widget, forms.CheckboxInput) else INPUT
        field.widget.attrs.setdefault("class", css)
    return form


class SignupForm(UserCreationForm):
    email = forms.EmailField(label="E-posta", required=False)

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")
        labels = {"username": "Kullanıcı adı"}
        help_texts = {"username": "Harf, rakam ve @ . + - _ kullanabilirsin."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ("display_name", "bio", "location")
        widgets = {"bio": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)


class ReviewForm(forms.ModelForm):
    rating = forms.IntegerField(min_value=0, max_value=10, required=False, widget=forms.HiddenInput)

    class Meta:
        model = Review
        fields = ("watched_on", "rating", "text", "spoiler", "rewatch")
        widgets = {
            "watched_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "text": forms.Textarea(attrs={"rows": 5, "placeholder": "Ne düşündün? Aklına ne geldiyse yaz…"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style(self)

    def clean_rating(self):
        return self.cleaned_data.get("rating") or None


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ("text",)
        widgets = {"text": forms.Textarea(attrs={"rows": 2, "placeholder": "Bir yorum yaz…"})}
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
