import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from journey.models import Journey, LearnerProfile, Mission, MissionCompletion, Resource


JOURNEYS = [
    {
        "slug": "first-30",
        "title": "Find your bearings",
        "title_cs": "Zorientujte se",
        "summary": "Get clear on the role, the people around you, and what good looks like in your first 30 days.",
        "summary_cs": "Ujasněte si svou roli, lidi kolem sebe a to, jak vypadá úspěšných prvních 30 dní.",
        "missions": [
            {
                "slug": "role-map",
                "title": "Your role, decoded",
                "title_cs": "Vaše role přehledně",
                "detail": "A fictional guide to expectations, responsibilities, and decision-making.",
                "detail_cs": "Fiktivní průvodce očekáváními, odpovědnostmi a rozhodováním.",
                "kind": Mission.Kind.READ,
                "minutes": 8,
                "xp": 80,
            },
            {
                "slug": "team-meet",
                "title": "Meet your team",
                "title_cs": "Poznejte svůj tým",
                "detail": "Plan a listening session and prepare three open questions.",
                "detail_cs": "Naplánujte společné setkání a připravte si tři otevřené otázky.",
                "kind": Mission.Kind.ACTION,
                "minutes": 25,
                "xp": 150,
            },
            {
                "slug": "stakeholders",
                "title": "Map your stakeholders",
                "title_cs": "Zmapujte důležité vztahy",
                "detail": "Sketch an influence map and choose three first connections.",
                "detail_cs": "Nakreslete mapu vlivu a vyberte tři první důležité kontakty.",
                "kind": Mission.Kind.WATCH,
                "minutes": 12,
                "xp": 100,
            },
        ],
    },
    {
        "slug": "lead-team",
        "title": "Lead the team",
        "title_cs": "Veďte tým",
        "summary": "Build trust, give useful feedback, and establish a rhythm that helps people perform.",
        "summary_cs": "Budujte důvěru, dávejte užitečnou zpětnou vazbu a nastavte rytmus pro dobré výsledky.",
        "missions": [
            {
                "slug": "feedback",
                "title": "Feedback that lands",
                "title_cs": "Zpětná vazba, která pomáhá",
                "detail": "Practice a clear, specific feedback conversation.",
                "detail_cs": "Procvičte si jasný a konkrétní rozhovor se zpětnou vazbou.",
                "kind": Mission.Kind.LISTEN,
                "minutes": 14,
                "xp": 120,
            },
            {
                "slug": "one-to-one",
                "title": "Design your one-to-one",
                "title_cs": "Připravte individuální schůzku",
                "detail": "Choose a cadence, agenda, and three useful questions.",
                "detail_cs": "Vyberte četnost, program a tři užitečné otázky.",
                "kind": Mission.Kind.ACTION,
                "minutes": 18,
                "xp": 140,
            },
            {
                "slug": "team-health",
                "title": "Team health check",
                "title_cs": "Jak se daří týmu",
                "detail": "Spot early signals and choose one habit to strengthen.",
                "detail_cs": "Všímejte si prvních signálů a vyberte jeden návyk k posílení.",
                "kind": Mission.Kind.READ,
                "minutes": 10,
                "xp": 90,
            },
        ],
    },
    {
        "slug": "deliver",
        "title": "Turn strategy into action",
        "title_cs": "Proměňte strategii v činy",
        "summary": "Connect priorities to clear team goals, decisions, and measurable outcomes.",
        "summary_cs": "Propojte priority s jasnými cíli týmu, rozhodnutími a měřitelnými výsledky.",
        "missions": [
            {
                "slug": "priorities",
                "title": "Make priorities clear",
                "title_cs": "Ujasněte si priority",
                "detail": "Translate a fictional strategy into a one-page team view.",
                "detail_cs": "Převeďte fiktivní strategii na jednostránkový přehled pro tým.",
                "kind": Mission.Kind.READ,
                "minutes": 12,
                "xp": 110,
            },
            {
                "slug": "decisions",
                "title": "Make better decisions",
                "title_cs": "Rozhodujte se lépe",
                "detail": "Use a lightweight framework on a sample team decision.",
                "detail_cs": "Použijte jednoduchý rámec při ukázkovém týmovém rozhodnutí.",
                "kind": Mission.Kind.WATCH,
                "minutes": 15,
                "xp": 130,
            },
            {
                "slug": "goal-lab",
                "title": "Team goal lab",
                "title_cs": "Dílna týmových cílů",
                "detail": "Draft one outcome and plan how to review it with your team.",
                "detail_cs": "Navrhněte jeden výsledek a naplánujte jeho společné vyhodnocení.",
                "kind": Mission.Kind.ACTION,
                "minutes": 30,
                "xp": 180,
            },
        ],
    },
]

RESOURCES = [
    {
        "slug": "first-90-days",
        "title": "First 90 days playbook",
        "title_cs": "Průvodce prvními 90 dny",
        "tag": "Role transition",
        "tag_cs": "Změna role",
        "content": "A fictional guide to listening, aligning expectations, and choosing a first practical action. Start by meeting people, clarifying responsibilities, and agreeing on one achievable outcome.",
        "content_cs": "Fiktivní průvodce nasloucháním, sladěním očekávání a výběrem prvního praktického kroku. Začněte setkáním s lidmi, ujasněním odpovědností a dohodou na jednom dosažitelném výsledku.",
    },
    {
        "slug": "one-to-one-canvas",
        "title": "One-to-one conversation canvas",
        "title_cs": "Osnova individuální schůzky",
        "tag": "Team leadership",
        "tag_cs": "Vedení týmu",
        "content": "A sample conversation structure: check in, ask what is going well, surface one obstacle, agree on a next step, and close by asking what support would help.",
        "content_cs": "Ukázková struktura rozhovoru: začněte krátkým naladěním, zeptejte se, co se daří, pojmenujte jednu překážku, dohodněte další krok a zakončete otázkou, jaká podpora pomůže.",
    },
    {
        "slug": "feedback-practice",
        "title": "Feedback practice guide",
        "title_cs": "Průvodce procvičením zpětné vazby",
        "tag": "Communication",
        "tag_cs": "Komunikace",
        "content": "Use a concrete observation, explain its impact, invite the other person's perspective, and agree on a useful next step. Keep the example fictional and focus on behavior rather than personality.",
        "content_cs": "Popište konkrétní pozorování, vysvětlete jeho dopad, vyslechněte druhou stranu a dohodněte užitečný další krok. Používejte fiktivní příklady a zaměřte se na chování, nikoli osobnost.",
    },
]

LEADERBOARD_LEARNERS = [
    {
        "username": "demo_alex",
        "first_name": "Alex",
        "missions": [
            ("first-30", "role-map"),
            ("first-30", "team-meet"),
            ("first-30", "stakeholders"),
            ("lead-team", "feedback"),
            ("lead-team", "one-to-one"),
        ],
    },
    {
        "username": "demo_morgan",
        "first_name": "Morgan",
        "missions": [
            ("first-30", "role-map"),
            ("first-30", "team-meet"),
            ("first-30", "stakeholders"),
        ],
    },
    {
        "username": "demo_jordan",
        "first_name": "Jordan",
        "missions": [
            ("first-30", "role-map"),
            ("first-30", "stakeholders"),
        ],
    },
    {
        "username": "demo_casey",
        "first_name": "Casey",
        "missions": [("first-30", "role-map")],
    },
]


class Command(BaseCommand):
    help = "Create fictional sample journeys, resources, leaderboard learners, and an optional demo login."

    @transaction.atomic
    def handle(self, *args, **options):
        for journey_position, journey_data in enumerate(JOURNEYS):
            mission_data = journey_data["missions"]
            values = {key: value for key, value in journey_data.items() if key != "missions"}
            journey, _ = Journey.objects.update_or_create(
                slug=journey_data["slug"],
                created_by=None,
                defaults={**values, "position": journey_position},
            )
            for position, mission in enumerate(mission_data):
                Mission.objects.update_or_create(
                    journey=journey,
                    slug=mission["slug"],
                    defaults={**mission, "position": position},
                )

        for position, resource in enumerate(RESOURCES):
            Resource.objects.update_or_create(
                slug=resource["slug"],
                defaults={**resource, "position": position},
            )

        user_model = get_user_model()
        username = os.environ.get("DEMO_USERNAME", "demo").strip()
        password = os.environ.get("DEMO_PASSWORD", "")
        if not username:
            raise CommandError("DEMO_USERNAME cannot be empty.")
        if password:
            user, created = user_model.objects.get_or_create(username=username)
            user.set_password(password)
            user.is_active = True
            user.save(update_fields=["password", "is_active"])
            LearnerProfile.objects.get_or_create(user=user)
            first_mission = Mission.objects.get(journey__slug="first-30", slug="role-map")
            MissionCompletion.objects.get_or_create(user=user, mission=first_mission)
            self.stdout.write(self.style.SUCCESS(f"Seeded demo user '{username}'."))
        else:
            self.stdout.write("No demo login created; set DEMO_PASSWORD to enable it.")

        for learner_data in LEADERBOARD_LEARNERS:
            learner, created = user_model.objects.get_or_create(
                username=learner_data["username"],
                defaults={
                    "first_name": learner_data["first_name"],
                    "is_active": True,
                },
            )
            if created:
                learner.set_unusable_password()
                learner.save(update_fields=["password"])
            elif learner.first_name != learner_data["first_name"]:
                learner.first_name = learner_data["first_name"]
                learner.save(update_fields=["first_name"])

            LearnerProfile.objects.get_or_create(user=learner)
            for journey_slug, mission_slug in learner_data["missions"]:
                mission = Mission.objects.get(
                    journey__slug=journey_slug,
                    slug=mission_slug,
                )
                MissionCompletion.objects.get_or_create(
                    user=learner,
                    mission=mission,
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(LEADERBOARD_LEARNERS)} fictional leaderboard learners."
            )
        )
        self.stdout.write(self.style.SUCCESS("Seeded fictional journeys and resources."))
