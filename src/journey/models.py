from django.conf import settings
from django.db import models
from django.utils.translation import get_language


class LocalizedContent(models.Model):
    class Meta:
        abstract = True

    def localized(self, field: str) -> str:
        language = (get_language() or "en").split("-")[0]
        translated = getattr(self, f"{field}_cs", "") if language == "cs" else ""
        return translated or getattr(self, field)

    @property
    def localized_title(self) -> str:
        return self.localized("title")

    @property
    def localized_summary(self) -> str:
        return self.localized("summary")

    @property
    def localized_detail(self) -> str:
        return self.localized("detail")

    @property
    def localized_tag(self) -> str:
        return self.localized("tag")

    @property
    def localized_content(self) -> str:
        return self.localized("content")


class Journey(LocalizedContent):
    slug = models.SlugField(max_length=100)
    title = models.CharField(max_length=120)
    title_cs = models.CharField(max_length=120, blank=True)
    summary = models.TextField()
    summary_cs = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="created_journeys",
    )
    is_personalized = models.BooleanField(default=False)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["created_by", "slug"],
                name="unique_journey_slug_per_creator",
            )
        ]

    def __str__(self) -> str:
        return self.title


class Mission(LocalizedContent):
    class Kind(models.TextChoices):
        READ = "read", "Read"
        WATCH = "watch", "Watch"
        LISTEN = "listen", "Listen"
        ACTION = "action", "Action"

    journey = models.ForeignKey(Journey, on_delete=models.CASCADE, related_name="missions")
    slug = models.SlugField(max_length=100)
    title = models.CharField(max_length=140)
    title_cs = models.CharField(max_length=140, blank=True)
    detail = models.TextField()
    detail_cs = models.TextField(blank=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.READ)
    minutes = models.PositiveSmallIntegerField(default=10)
    xp = models.PositiveSmallIntegerField(default=50)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["journey", "slug"], name="unique_mission_slug_per_journey")
        ]

    def __str__(self) -> str:
        return self.title


class LearnerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="learner_profile",
    )
    interest = models.CharField(max_length=40, default="people-development")
    preferred_name = models.CharField(max_length=80, blank=True)

    def __str__(self) -> str:
        return f"Progress for {self.user.username}"


class MissionCompletion(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mission_completions",
    )
    mission = models.ForeignKey(
        Mission,
        on_delete=models.CASCADE,
        related_name="completions",
    )
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "mission"], name="unique_user_mission_completion")
        ]
        ordering = ["completed_at"]

    def __str__(self) -> str:
        return f"{self.user.username}: {self.mission.title}"


class Resource(LocalizedContent):
    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=140)
    title_cs = models.CharField(max_length=140, blank=True)
    tag = models.CharField(max_length=80)
    tag_cs = models.CharField(max_length=80, blank=True)
    content = models.TextField()
    content_cs = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return self.title
