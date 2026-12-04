from django.contrib import admin

from .models import Journey, LearnerProfile, Mission, MissionCompletion, Resource


class MissionInline(admin.TabularInline):
    model = Mission
    extra = 0
    ordering = ("position",)


@admin.register(Journey)
class JourneyAdmin(admin.ModelAdmin):
    list_display = ("title", "position", "is_active", "is_personalized", "created_by")
    list_filter = ("is_active", "is_personalized")
    search_fields = ("title", "title_cs", "summary", "summary_cs")
    ordering = ("position", "id")
    inlines = [MissionInline]


@admin.register(Mission)
class MissionAdmin(admin.ModelAdmin):
    list_display = ("title", "journey", "kind", "position", "xp")
    list_filter = ("kind", "journey")
    search_fields = ("title", "title_cs", "detail", "detail_cs")
    ordering = ("journey", "position")


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("title", "tag", "position")
    search_fields = ("title", "title_cs", "tag", "tag_cs", "content", "content_cs")
    ordering = ("position", "id")


@admin.register(LearnerProfile)
class LearnerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "preferred_name", "interest")
    search_fields = ("user__username", "preferred_name")


@admin.register(MissionCompletion)
class MissionCompletionAdmin(admin.ModelAdmin):
    list_display = ("user", "mission", "completed_at")
    list_filter = ("mission__journey",)
    search_fields = ("user__username", "mission__title")
    readonly_fields = ("completed_at",)
