from io import StringIO
import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from pipelines.aiml_chat import DocumentChat
from pipelines.context_builder import read_index
from .context_processors import UI_TEXT
from .models import Journey, LearnerProfile, Mission, MissionCompletion, Resource


INTERESTS = [
    ("people-development", "People development", "Rozvoj lidí"),
    ("strategy", "Strategy", "Strategie"),
    ("ai-digital-tools", "AI & digital tools", "AI a digitální nástroje"),
    ("finance", "Finance", "Finance"),
    ("culture", "Culture", "Kultura"),
    ("communication", "Communication", "Komunikace"),
]

INTEREST_LABELS = {
    slug: {"en": english, "cs": czech}
    for slug, english, czech in INTERESTS
}
DOCUMENT_CHAT = DocumentChat()


def _chat_index_path(language):
    collection = "CZ" if language == "cs" else "EN"
    return Path(settings.BASE_DIR) / "data" / "processed" / collection / "index.json"


def _competition_rows(current_user_id=None):
    rows = (
        get_user_model()
        .objects.filter(is_active=True, is_superuser=False)
        .annotate(
            total_xp=Sum("mission_completions__mission__xp", default=0),
            completed_missions=Count("mission_completions"),
        )
        .values(
            "id",
            "username",
            "first_name",
            "total_xp",
            "completed_missions",
        )
        .order_by("-total_xp", "username", "id")
    )
    leaderboard = []
    for rank, row in enumerate(rows, start=1):
        leaderboard.append(
            {
                **row,
                "rank": rank,
                "display_name": row["first_name"] or row["username"],
                "is_current": row["id"] == current_user_id,
            }
        )
    return leaderboard


def _user_journeys(user):
    return list(
        Journey.objects.filter(is_active=True)
        .filter(Q(created_by__isnull=True) | Q(created_by=user))
        .prefetch_related("missions")
        .order_by("position", "id")
    )


def _journey_is_unlocked(journeys, index, completed_ids):
    if index == 0:
        return True
    previous_missions = list(journeys[index - 1].missions.all())
    return bool(previous_missions) and all(
        mission.id in completed_ids for mission in previous_missions
    )


@login_required
def home(request):
    profile, _ = LearnerProfile.objects.get_or_create(user=request.user)
    journeys = _user_journeys(request.user)
    completed_ids = set(
        MissionCompletion.objects.filter(
            user=request.user,
            mission__journey__in=journeys,
        ).values_list("mission_id", flat=True)
    )
    unlocked = [
        _journey_is_unlocked(journeys, index, completed_ids)
        for index in range(len(journeys))
    ]

    requested_slug = request.GET.get("level")
    selected_index = next(
        (index for index, item in enumerate(journeys) if item.slug == requested_slug),
        None,
    )
    if selected_index is None or not unlocked[selected_index]:
        if selected_index is not None and not unlocked[selected_index]:
            messages.info(request, UI_TEXT[request.LANGUAGE_CODE.split("-")[0]]["locked"])
        selected_index = max((i for i, is_unlocked in enumerate(unlocked) if is_unlocked), default=0)

    active_journey = journeys[selected_index] if journeys else None
    mission_ids = [mission.id for journey in journeys for mission in journey.missions.all()]
    complete_count = len(completed_ids.intersection(mission_ids))
    mission_count = len(mission_ids)
    all_complete = bool(mission_count) and complete_count == mission_count
    last_missions = list(journeys[-1].missions.all()) if journeys else []
    last_complete = bool(last_missions) and all(
        mission.id in completed_ids for mission in last_missions
    )
    for journey in journeys:
        journey_missions = list(journey.missions.all())
        journey.mission_count = len(journey_missions)
        journey.completed_missions = sum(mission.id in completed_ids for mission in journey_missions)
    xp = (
        Mission.objects.filter(id__in=completed_ids).aggregate(total=Sum("xp"))["total"] or 0
    )
    leaderboard = _competition_rows(request.user.id)
    current_rank = next(
        (row["rank"] for row in leaderboard if row["is_current"]),
        None,
    )

    cs = request.LANGUAGE_CODE.startswith("cs")
    levels_done = sum(1 for j in journeys if j.mission_count and j.completed_missions == j.mission_count)
    badges = [
        {"icon": "★", "earned": complete_count >= 1, "name": "První krok" if cs else "First step",
         "hint": "Dokončete první misi" if cs else "Complete your first mission"},
        {"icon": "◆", "earned": levels_done >= 1, "name": "Úroveň hotova" if cs else "Level cleared",
         "hint": "Dokončete celou úroveň" if cs else "Finish a whole level"},
        {"icon": "▲", "earned": xp >= 500, "name": "500 XP", "hint": "Získejte 500 XP" if cs else "Earn 500 XP"},
        {"icon": "●", "earned": bool(all_complete), "name": "Lídr na startu" if cs else "Ready to lead",
         "hint": "Dokončete všechny mise" if cs else "Complete every mission"},
    ]

    context = {
        "journeys": journeys,
        "badges": badges,
        "journey_cards": [
            {"journey": journey, "index": index, "is_unlocked": unlocked[index]}
            for index, journey in enumerate(journeys)
        ],
        "active_journey": active_journey,
        "active_index": selected_index,
        "unlocked": unlocked,
        "completed_ids": completed_ids,
        "progress": round(complete_count * 100 / mission_count) if mission_count else 0,
        "complete_count": complete_count,
        "mission_count": mission_count,
        "all_complete": all_complete,
        "last_complete": last_complete,
        "xp": xp,
        "profile": profile,
        "interests": [
            {"slug": slug, "label": INTEREST_LABELS[slug][request.LANGUAGE_CODE.split("-")[0]]}
            for slug, _, _ in INTERESTS
        ],
        "selected_interest": profile.interest,
        "resources": Resource.objects.all()[:3],
        "leaderboard": leaderboard[:5],
        "leaderboard_rank": current_rank,
    }
    return render(request, "journey/home.html", context)


@login_required
@require_POST
def toggle_mission(request, mission_id):
    mission = get_object_or_404(
        Mission.objects.select_related("journey"),
        Q(journey__created_by__isnull=True) | Q(journey__created_by=request.user),
        id=mission_id,
        journey__is_active=True,
    )
    journeys = _user_journeys(request.user)
    journey_index = next(
        (index for index, item in enumerate(journeys) if item.id == mission.journey_id),
        None,
    )
    completed_ids = set(
        MissionCompletion.objects.filter(user=request.user).values_list("mission_id", flat=True)
    )
    if journey_index is None or not _journey_is_unlocked(journeys, journey_index, completed_ids):
        messages.error(request, UI_TEXT[request.LANGUAGE_CODE.split("-")[0]]["locked"])
        return redirect("journey:home")

    completion = MissionCompletion.objects.filter(
        user=request.user,
        mission=mission,
    ).first()
    if completion:
        completion.delete()
    else:
        answer = request.POST.get("reflection_answer", "").strip()
        if not answer:
            messages.error(
                request,
                UI_TEXT[request.LANGUAGE_CODE.split("-")[0]]["answer_required"],
            )
            return redirect(f"{reverse('journey:home')}?level={mission.journey.slug}")
        MissionCompletion.objects.get_or_create(user=request.user, mission=mission)
    return redirect(f"{reverse('journey:home')}?level={mission.journey.slug}")


@login_required
@require_POST
def create_personalized_level(request):
    interest = request.POST.get("interest", "")
    if interest not in INTEREST_LABELS:
        messages.error(request, UI_TEXT[request.LANGUAGE_CODE.split("-")[0]]["invalid_interest"])
        return redirect("journey:home")

    profile, _ = LearnerProfile.objects.get_or_create(user=request.user)
    journeys = _user_journeys(request.user)
    last_missions = list(journeys[-1].missions.all()) if journeys else []
    if not last_missions or not all(
        MissionCompletion.objects.filter(user=request.user, mission=mission).exists()
        for mission in last_missions
    ):
        messages.error(request, UI_TEXT[request.LANGUAGE_CODE.split("-")[0]]["locked"])
        return redirect("journey:home")

    profile.interest = interest
    profile.save(update_fields=["interest"])
    english_interest = INTEREST_LABELS[interest]["en"]
    czech_interest = INTEREST_LABELS[interest]["cs"]
    slug = f"personal-{request.user.pk}-{slugify(interest)}"

    with transaction.atomic():
        journey, _ = Journey.objects.get_or_create(
            slug=slug,
            created_by=request.user,
            defaults={
                "title": f"Go deeper: {english_interest}",
                "title_cs": f"Do hloubky: {czech_interest}",
                "summary": f"Explore {english_interest.lower()} through a guide, a scenario, and a practical action.",
                "summary_cs": f"Prozkoumejte oblast {czech_interest.lower()} pomocí průvodce, situace a praktického úkolu.",
                "position": max(item.position for item in journeys) + 1,
                "is_personalized": True,
            },
        )
        missions = [
            {
                "slug": "essentials",
                "kind": Mission.Kind.READ,
                "title": f"{english_interest} essentials",
                "title_cs": f"Základy: {czech_interest.lower()}",
                "detail": "Read a short fictional guide and choose one idea to try.",
                "detail_cs": "Přečtěte si krátký fiktivní průvodce a vyberte jeden nápad k vyzkoušení.",
                "minutes": 9,
                "xp": 100,
            },
            {
                "slug": "scenario",
                "kind": Mission.Kind.WATCH,
                "title": "See it in practice",
                "title_cs": "Příklad z praxe",
                "detail": "Work through a sample situation with a new team.",
                "detail_cs": "Projděte si ukázkovou situaci s novým týmem.",
                "minutes": 13,
                "xp": 120,
            },
            {
                "slug": "team-action",
                "kind": Mission.Kind.ACTION,
                "title": "Try it with your team",
                "title_cs": "Vyzkoušejte to s týmem",
                "detail": "Apply one idea, note what happened, and ask for feedback.",
                "detail_cs": "Použijte jeden nápad, poznamenejte si výsledek a požádejte o zpětnou vazbu.",
                "minutes": 25,
                "xp": 180,
            },
        ]
        for position, mission in enumerate(missions):
            Mission.objects.update_or_create(
                journey=journey,
                slug=mission["slug"],
                defaults={**mission, "position": position},
            )

    return redirect(f"{redirect('journey:home').url}?level={journey.slug}")


@login_required
def library(request):
    language = request.LANGUAGE_CODE.split("-")[0]
    index = read_index(_chat_index_path(language))
    documents = [
        {
            **document,
            "passage_count": sum(
                passage.get("document_id") == document.get("id")
                for passage in index.get("passages", [])
            ),
        }
        for document in index.get("documents", [])
    ]
    return render(
        request,
        "journey/library.html",
        {
            "resources": Resource.objects.all(),
            "documents": documents,
            "collection_language": "CZ" if language == "cs" else "EN",
        },
    )


@login_required
def document_detail(request, document_id):
    language = request.LANGUAGE_CODE.split("-")[0]
    index = read_index(_chat_index_path(language))
    document = next(
        (
            item
            for item in index.get("documents", [])
            if item.get("id") == document_id
        ),
        None,
    )
    if document is None:
        raise Http404("Indexed document not found.")
    passages = [
        passage
        for passage in index.get("passages", [])
        if passage.get("document_id") == document_id
    ]
    return render(
        request,
        "journey/document_detail.html",
        {
            "document": document,
            "passages": passages,
            "download_url": reverse("journey:document_download", args=[document_id]),
            "collection_language": "CZ" if language == "cs" else "EN",
        },
    )


@login_required
def document_download(request, document_id):
    language = request.LANGUAGE_CODE.split("-")[0]
    index = read_index(_chat_index_path(language))
    document = next(
        (
            item
            for item in index.get("documents", [])
            if item.get("id") == document_id
        ),
        None,
    )
    if document is None or not document.get("path"):
        raise Http404("Indexed document not found.")

    raw_root = (Path(settings.BASE_DIR) / "data" / "raw").resolve()
    source_path = (raw_root / document["path"]).resolve()
    if not source_path.is_relative_to(raw_root) or not source_path.is_file():
        raise Http404("Source document not found.")
    return FileResponse(
        source_path.open("rb"),
        as_attachment=not request.GET.get("inline"),
        filename=source_path.name,
        content_type=mimetypes.guess_type(source_path.name)[0],
    )


@login_required
def resource_detail(request, slug):
    resource = get_object_or_404(Resource, slug=slug)
    return render(request, "journey/resource_detail.html", {"resource": resource})


@login_required
def competition(request):
    leaderboard = _competition_rows(request.user.id)
    return render(
        request,
        "journey/competition.html",
        {
            "leaderboard": leaderboard,
            "current_rank": next(
                (row["rank"] for row in leaderboard if row["is_current"]),
                None,
            ),
        },
    )


@login_required
def competitor_profile(request, user_id):
    user = get_object_or_404(
        get_user_model(),
        id=user_id,
        is_active=True,
        is_superuser=False,
    )
    leaderboard = _competition_rows(request.user.id)
    competitor = next(
        (row for row in leaderboard if row["id"] == user.id),
        None,
    )
    if competitor is None:
        raise Http404("Learner not found.")
    completions = (
        MissionCompletion.objects.filter(user=user)
        .select_related("mission", "mission__journey")
        .order_by("-completed_at")
    )
    return render(
        request,
        "journey/competitor_profile.html",
        {"competitor": competitor, "completions": completions},
    )


@login_required
def ask_lea(request):
    language = request.LANGUAGE_CODE.split("-")[0]
    profile, _ = LearnerProfile.objects.get_or_create(user=request.user)
    index_path = _chat_index_path(language)
    conversation_key = f"lea_conversation_{language}"
    state_key = f"lea_state_{language}"
    conversation = request.session.get(conversation_key, [])
    state = request.session.get(state_key) or DOCUMENT_CHAT.create_session()
    state.setdefault("preferred_name", profile.preferred_name)

    if request.method == "POST":
        action = request.POST.get("action", "ask")
        if action == "reset":
            state = DOCUMENT_CHAT.reset_session()
            conversation = []
            messages.success(
                request,
                "Conversation cleared." if language == "en" else "Konverzace byla vymazána.",
            )
        elif action == "reindex":
            output = StringIO()
            errors = StringIO()
            try:
                call_command("ingest_documents", stdout=output, stderr=errors)
            except (CommandError, OSError, ValueError) as error:
                messages.error(
                    request,
                    f"Document indexing failed: {error}"
                    if language == "en"
                    else f"Indexování dokumentů selhalo: {error}",
                )
            else:
                messages.success(
                    request,
                    output.getvalue().strip()
                    or ("Document index refreshed." if language == "en" else "Index dokumentů byl aktualizován."),
                )
        else:
            question = request.POST.get("question", "").strip()[:500]
            if question:
                index = read_index(index_path)
                result = DOCUMENT_CHAT.ask(
                    question,
                    index,
                    state,
                    language,
                    user_name=profile.preferred_name,
                )
                state = result.pop("state")
                preferred_name = state.get("preferred_name")
                if preferred_name is not None and preferred_name != profile.preferred_name:
                    profile.preferred_name = preferred_name
                    profile.save(update_fields=["preferred_name"])
                conversation.append({"question": question, **result})
                conversation = conversation[-20:]
            else:
                messages.error(
                    request,
                    "Please enter a question." if language == "en" else "Zadejte prosím otázku.",
                )
        request.session[state_key] = state
        request.session[conversation_key] = conversation

    index = read_index(index_path)
    collection = DOCUMENT_CHAT.get_index_status(index)
    return render(
        request,
        "journey/ask_lea.html",
        {
            "conversation": conversation,
            "collection": collection,
            "collection_language": "CZ" if language == "cs" else "EN",
        },
    )


def health(request):
    return HttpResponse("ok", content_type="text/plain")
