from django.contrib import admin

from .models import (
    Comment, Favorite, Follow, Genre, ListItem, Profile, Review, Title,
    TitleState, UserList, WatchlistItem,
)


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Title)
class TitleAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "year", "director", "country")
    list_filter = ("kind", "genres", "country")
    search_fields = ("name", "original_name", "director", "cast")
    filter_horizontal = ("genres",)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("user", "title", "rating", "spoiler", "created_at")
    list_filter = ("spoiler",)
    search_fields = ("text", "title__name", "user__username")


class ListItemInline(admin.TabularInline):
    model = ListItem
    extra = 0
    autocomplete_fields = ("title",)


@admin.register(UserList)
class UserListAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "ranked", "updated_at")
    inlines = [ListItemInline]


admin.site.register([Profile, Follow, TitleState, WatchlistItem, Favorite, Comment])
admin.site.site_header = "Perde Yönetim"
admin.site.site_title = "Perde"
