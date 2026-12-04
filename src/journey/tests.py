from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from pipelines.aiml_chat import DocumentChat
from pipelines.context_builder import ingest_language
from .models import Journey, LearnerProfile, Mission, MissionCompletion


class DocumentPipelineTests(SimpleTestCase):
    def test_ingestion_updates_adds_removes_and_reports_unsupported_files(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "raw" / "CZ"
            output = root / "processed" / "CZ"
            source.mkdir(parents=True)
            handbook = source / "handbook.md"
            handbook.write_text(
                "# Onboarding\n\nThe admission procedure begins with a role discussion.",
                encoding="utf-8",
            )
            (source / "recording.mp4").write_bytes(b"not parsed")

            first = ingest_language([("CZ", source)], output, "CZ")
            passage = first["passages"][0]
            self.assertEqual(passage["section"], "Onboarding")
            self.assertIn("admission procedure", passage["search_text"])
            self.assertEqual(first["warnings"][0]["path"], "CZ/recording.mp4")

            unchanged = ingest_language([("CZ", source)], output, "CZ")
            self.assertEqual(unchanged["documents"][0]["indexed_at"], first["documents"][0]["indexed_at"])

            handbook.write_text("# Onboarding\n\nThe team manager reviews the plan.", encoding="utf-8")
            updated = ingest_language([("CZ", source)], output, "CZ")
            self.assertNotEqual(updated["documents"][0]["content_hash"], first["documents"][0]["content_hash"])

            handbook.unlink()
            (source / "new-guide.txt").write_text("A new guide.", encoding="utf-8")
            final = ingest_language([("CZ", source)], output, "CZ")
            self.assertEqual([document["path"] for document in final["documents"]], ["CZ/new-guide.txt"])
            self.assertEqual(final["passages"][0]["text"], "A new guide.")

    def test_word_documents_keep_heading_and_body_text(self):
        from docx import Document

        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "raw"
            output = Path(temporary) / "processed"
            source.mkdir()
            document = Document()
            document.add_heading("Feedback", level=1)
            document.add_paragraph("Give specific feedback and agree on a next step.")
            document.save(source / "guide.docx")

            index = ingest_language([("EN", source)], output, "EN")

        self.assertEqual(index["documents"][0]["title"], "guide")
        self.assertEqual(index["passages"][0]["section"], "Feedback")
        self.assertIn("specific feedback", index["passages"][0]["text"])

    def test_corrupt_document_is_reported_without_stopping_other_files(self):
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "raw"
            source.mkdir()
            (source / "broken.docx").write_bytes(b"not a valid Office document")
            (source / "guide.txt").write_text("A readable guide.", encoding="utf-8")

            index = ingest_language(
                [("EN", source)],
                Path(temporary) / "processed",
                "EN",
            )

        self.assertEqual([document["path"] for document in index["documents"]], ["EN/guide.txt"])
        self.assertEqual(index["warnings"][0]["path"], "EN/broken.docx")

    def test_rebuild_recovers_a_corrupted_previous_index(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "raw"
            source.mkdir()
            (source / "guide.txt").write_text("A readable guide.", encoding="utf-8")
            output = root / "processed"
            output.mkdir()
            (output / "index.json").write_text("{ invalid", encoding="utf-8")

            index = ingest_language([("EN", source)], output, "EN", rebuild=True)

        self.assertEqual(index["documents"][0]["path"], "EN/guide.txt")

    def test_ingest_management_command_builds_both_language_indexes(self):
        with TemporaryDirectory() as temporary:
            data_dir = Path(temporary) / "data"
            for language in ("CZ", "EN"):
                source = data_dir / "raw" / language
                source.mkdir(parents=True)
                (source / "guide.txt").write_text(f"{language} guide.", encoding="utf-8")

            with override_settings(BASE_DIR=Path(temporary)):
                call_command(
                    "ingest_documents",
                    stdout=StringIO(),
                    stderr=StringIO(),
                )

            self.assertTrue((data_dir / "processed" / "CZ" / "index.json").exists())
            self.assertTrue((data_dir / "processed" / "EN" / "index.json").exists())

    def test_html_spreadsheets_slides_and_csv_are_ingested(self):
        from openpyxl import Workbook
        from pptx import Presentation
        from pptx.util import Inches

        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "raw"
            output = Path(temporary) / "processed"
            source.mkdir()
            (source / "guide.html").write_text(
                "<h1>Feedback</h1><p>Give clear feedback.</p><script>ignore me</script>",
                encoding="utf-8",
            )
            (source / "contacts.csv").write_text("role,action\nmanager,review plan\n", encoding="utf-8")

            workbook = Workbook()
            workbook.active.title = "Checklist"
            workbook.active.append(["Step", "Action"])
            workbook.active.append(["1", "Meet the team"])
            workbook.save(source / "checklist.xlsx")

            presentation = Presentation()
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            textbox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1))
            textbox.text = "Agree on priorities"
            presentation.save(source / "session.pptx")

            index = ingest_language([("EN", source)], output, "EN")

        self.assertEqual(len(index["documents"]), 4)
        indexed_text = "\n".join(passage["text"] for passage in index["passages"])
        self.assertIn("Give clear feedback.", indexed_text)
        self.assertIn("Meet the team", indexed_text)
        self.assertIn("Agree on priorities", indexed_text)
        self.assertNotIn("ignore me", indexed_text)


class DocumentChatEngineTests(SimpleTestCase):
    def setUp(self):
        self.engine = DocumentChat()
        self.index = {
            "documents": [
                {"id": "guide", "path": "EN/guide.txt", "title": "New leader guide"}
            ],
            "passages": [
                {
                    "id": "p1",
                    "document_id": "guide",
                    "position": 0,
                    "section": "First steps",
                    "page": 2,
                    "text": (
                        "The onboarding procedure begins with a role discussion. "
                        "The team manager is responsible for setting priorities."
                    ),
                }
            ],
        }

    def test_answers_are_extractive_and_include_source_and_debug_details(self):
        result = self.engine.ask("What is the onboarding procedure?", self.index)

        self.assertEqual(result["status"], "ANSWER_FOUND")
        self.assertEqual(result["answer"], "The onboarding procedure begins with a role discussion.")
        self.assertEqual(result["sources"][0]["path"], "EN/guide.txt")
        self.assertEqual(result["sources"][0]["page"], 2)
        self.assertEqual(result["debug"]["question_type"], "definition")

    def test_contextual_follow_up_expands_topic_and_selects_relevant_sentence(self):
        first = self.engine.ask("What is the onboarding procedure?", self.index)
        follow_up = self.engine.ask(
            "Who is responsible for it?",
            self.index,
            first["state"],
        )

        self.assertIn("onboarding procedure", follow_up["debug"]["expanded_query"])
        self.assertIn("manager is responsible", follow_up["answer"])
        self.assertTrue(follow_up["sources"])

    def test_czech_question_uses_czech_document_and_response_rules(self):
        index = {
            "documents": [{"id": "guide-cs", "path": "CZ/guide.txt", "title": "Průvodce"}],
            "passages": [
                {
                    "id": "cs-1",
                    "document_id": "guide-cs",
                    "position": 0,
                    "section": "Zpětná vazba",
                    "page": None,
                    "text": "Vedoucí musí poskytnout zpětnou vazbu do pěti dní.",
                }
            ],
        }

        result = self.engine.ask(
            "Kdy musí vedoucí poskytnout zpětnou vazbu?",
            index,
            language="cs",
        )

        self.assertEqual(result["status"], "ANSWER_FOUND")
        self.assertIn("pěti dní", result["answer"])
        self.assertEqual(result["debug"]["question_type"], "time")

    def test_unknown_questions_abstain_without_fabricated_sources(self):
        result = self.engine.ask("Where is the unicorn policy?", self.index)

        self.assertEqual(result["status"], "NO_ANSWER")
        self.assertFalse(result["sources"])

    def test_conflicting_boolean_evidence_is_not_presented_as_a_yes_or_no(self):
        index = {
            "documents": [
                {"id": "a", "path": "EN/a.txt", "title": "Policy A"},
                {"id": "b", "path": "EN/b.txt", "title": "Policy B"},
            ],
            "passages": [
                {
                    "id": "a1",
                    "document_id": "a",
                    "position": 0,
                    "section": "",
                    "page": None,
                    "text": "Manager approval is required for travel expenses.",
                },
                {
                    "id": "b1",
                    "document_id": "b",
                    "position": 0,
                    "section": "",
                    "page": None,
                    "text": "Manager approval is not required for travel expenses.",
                },
            ],
        }
        result = self.engine.ask(
            "Is manager approval required for travel expenses?",
            index,
        )

        self.assertEqual(result["status"], "CONFLICTING_INFORMATION")
        self.assertEqual(len(result["sources"]), 2)

    def test_remembers_and_recalls_a_preferred_name(self):
        greeting = self.engine.ask("My name is Alex", self.index)
        recall = self.engine.ask(
            "What's my name?",
            self.index,
            greeting["state"],
        )

        self.assertIn("Nice to meet you, Alex", greeting["answer"])
        self.assertIn("Alex", recall["answer"])
        self.assertEqual(recall["state"]["preferred_name"], "Alex")

    def test_small_talk_and_support_are_conversational_without_fabricated_sources(self):
        greeting = self.engine.ask("Hello", self.index, user_name="Sam")
        support = self.engine.ask(
            "I'm nervous about my first day",
            self.index,
            greeting["state"],
        )

        self.assertEqual(greeting["status"], "CONVERSATION")
        self.assertIn("Sam", greeting["answer"])
        self.assertEqual(support["status"], "CONVERSATION")
        self.assertTrue(
            "new role" in support["answer"]
            or "specific situation" in support["answer"]
        )
        self.assertFalse(support["sources"])

    def test_forgets_a_previously_remembered_name(self):
        remembered = self.engine.ask("Call me Alex", self.index)
        forgotten = self.engine.ask(
            "Forget my name",
            self.index,
            remembered["state"],
        )
        recall = self.engine.ask(
            "What's my name?",
            self.index,
            forgotten["state"],
        )

        self.assertEqual(forgotten["state"]["preferred_name"], "")
        self.assertIn("don’t know your preferred name yet", recall["answer"])


class JourneyViewsTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="demo", password="demo-password")
        self.other_user = user_model.objects.create_user(username="other", password="other-password")
        self.profile = LearnerProfile.objects.create(user=self.user)
        self.first_journey = Journey.objects.create(
            slug="first",
            title="First level",
            title_cs="První úroveň",
            summary="First summary",
            summary_cs="První souhrn",
            position=0,
        )
        self.first_mission = Mission.objects.create(
            journey=self.first_journey,
            slug="first-mission",
            title="First mission",
            title_cs="První mise",
            detail="First detail",
            detail_cs="První detail",
            kind=Mission.Kind.READ,
            xp=25,
        )
        self.second_journey = Journey.objects.create(
            slug="second",
            title="Second level",
            summary="Second summary",
            position=1,
        )
        self.second_mission = Mission.objects.create(
            journey=self.second_journey,
            slug="second-mission",
            title="Second mission",
            detail="Second detail",
            kind=Mission.Kind.ACTION,
            xp=50,
        )
        self.client.login(username="demo", password="demo-password")

    def test_dashboard_redirects_to_login_when_signed_out(self):
        self.client.logout()

        response = self.client.get(reverse("journey:home"))

        self.assertRedirects(response, f"{reverse('login')}?next=/")

    def test_dashboard_shows_mission_and_locked_next_level(self):
        response = self.client.get(reverse("journey:home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "First mission")
        self.assertContains(response, "Second level")
        self.assertNotContains(response, 'href="/?level=second"')

    def test_completing_missions_unlocks_level_and_persists_xp(self):
        response = self.client.post(
            reverse("journey:toggle_mission", args=[self.first_mission.id]),
            {"reflection_answer": "It is sunny."},
            follow=True,
        )

        self.assertRedirects(response, f"{reverse('journey:home')}?level=first")
        self.assertTrue(
            MissionCompletion.objects.filter(user=self.user, mission=self.first_mission).exists()
        )
        self.assertContains(response, "25 XP")
        self.assertContains(response, 'href="/?level=second"')

    def test_completion_requires_a_nonblank_answer(self):
        response = self.client.post(
            reverse("journey:toggle_mission", args=[self.first_mission.id]),
            {"reflection_answer": "   "},
            follow=True,
        )

        self.assertRedirects(response, f"{reverse('journey:home')}?level=first")
        self.assertContains(response, "Please answer the question before completing this mission.")
        self.assertFalse(
            MissionCompletion.objects.filter(user=self.user, mission=self.first_mission).exists()
        )

    def test_dashboard_marks_uncompleted_missions_for_a_question_prompt(self):
        response = self.client.get(reverse("journey:home"))

        self.assertContains(response, 'data-completion-question="How is the weather today?"')
        self.assertContains(response, "journey/js/mission_prompt.js")

    def test_locked_mission_cannot_be_completed_directly(self):
        response = self.client.post(
            reverse("journey:toggle_mission", args=[self.second_mission.id]),
            follow=True,
        )

        self.assertRedirects(response, reverse("journey:home"))
        self.assertFalse(
            MissionCompletion.objects.filter(user=self.user, mission=self.second_mission).exists()
        )

    def test_personalized_level_is_created_after_final_mission(self):
        MissionCompletion.objects.create(user=self.user, mission=self.first_mission)
        MissionCompletion.objects.create(user=self.user, mission=self.second_mission)

        response = self.client.post(
            reverse("journey:create_level"),
            {"interest": "strategy"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        personalized = Journey.objects.get(created_by=self.user, is_personalized=True)
        self.assertEqual(personalized.title, "Go deeper: Strategy")
        self.assertEqual(personalized.missions.count(), 3)
        self.assertRedirects(
            response,
            f"{reverse('journey:home')}?level={personalized.slug}",
        )

    def test_user_cannot_toggle_another_users_personalized_mission(self):
        private_journey = Journey.objects.create(
            slug="private",
            title="Private level",
            summary="Private",
            created_by=self.other_user,
            is_personalized=True,
        )
        private_mission = Mission.objects.create(
            journey=private_journey,
            slug="private-mission",
            title="Private mission",
            detail="Private",
        )

        response = self.client.post(
            reverse("journey:toggle_mission", args=[private_mission.id])
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            MissionCompletion.objects.filter(user=self.user, mission=private_mission).exists()
        )

    def test_language_switch_displays_czech_copy(self):
        response = self.client.post(
            reverse("set_language"),
            {"language": "cs", "next": "/"},
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get("/")

        self.assertContains(response, "První úroveň")
        self.assertContains(response, "Cesta vedoucího")

    def test_ask_lea_answers_from_index_and_renders_source(self):
        index = {
            "documents": [
                {"id": "guide", "path": "EN/guide.txt", "title": "New leader guide"}
            ],
            "passages": [
                {
                    "id": "passage",
                    "document_id": "guide",
                    "position": 0,
                    "section": "First steps",
                    "page": None,
                    "text": "The onboarding procedure begins with a role discussion.",
                }
            ],
            "warnings": [],
            "indexed_at": "2026-12-03T10:00:00+00:00",
        }
        with patch("journey.views.read_index", return_value=index):
            response = self.client.post(
                reverse("journey:ask_lea"),
                {"question": "What is the onboarding procedure?"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The onboarding procedure begins with a role discussion.")
        self.assertContains(response, "New leader guide")
        self.assertContains(response, "EN/guide.txt")
        self.assertContains(response, "rule-based chat")

    def test_ask_lea_persists_and_can_forget_preferred_name(self):
        self.client.post(
            reverse("journey:ask_lea"),
            {"question": "My name is Alex"},
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.preferred_name, "Alex")

        self.client.post(
            reverse("journey:ask_lea"),
            {"question": "Forget my name"},
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.preferred_name, "")

    def test_library_links_to_indexed_document_content_and_original_download(self):
        index = {
            "documents": [
                {"id": "guide", "path": "EN/guide.txt", "title": "New leader guide"}
            ],
            "passages": [
                {
                    "id": "passage",
                    "document_id": "guide",
                    "section": "First steps",
                    "page": None,
                    "text": "Meet your team and agree on priorities.",
                }
            ],
        }
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "data" / "raw" / "EN" / "guide.txt"
            source.parent.mkdir(parents=True)
            source.write_text("Original guide contents.", encoding="utf-8")
            with override_settings(BASE_DIR=Path(temporary)), patch(
                "journey.views.read_index",
                return_value=index,
            ):
                library = self.client.get(reverse("journey:library"))
                detail = self.client.get(
                    reverse("journey:document_detail", args=["guide"])
                )
                download = self.client.get(
                    reverse("journey:document_download", args=["guide"])
                )

        self.assertContains(library, "New leader guide")
        self.assertContains(library, reverse("journey:document_detail", args=["guide"]))
        self.assertContains(detail, "Meet your team and agree on priorities.")
        self.assertEqual(download.status_code, 200)
        self.assertTrue(download["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(b"".join(download.streaming_content), b"Original guide contents.")

    def test_document_download_rejects_paths_outside_raw_directory(self):
        index = {
            "documents": [
                {"id": "unsafe", "path": "../../etc/passwd", "title": "Unsafe path"}
            ],
            "passages": [],
        }
        with patch("journey.views.read_index", return_value=index):
            response = self.client.get(
                reverse("journey:document_download", args=["unsafe"])
            )

        self.assertEqual(response.status_code, 404)

    def test_competition_orders_learners_by_xp_and_highlights_current_user(self):
        self.profile.preferred_name = "Alex"
        self.profile.save(update_fields=["preferred_name"])
        MissionCompletion.objects.create(user=self.user, mission=self.first_mission)
        MissionCompletion.objects.create(user=self.other_user, mission=self.second_mission)

        response = self.client.get(reverse("journey:competition"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [
                (row["display_name"], row["total_xp"])
                for row in response.context["leaderboard"]
            ],
            [("other", 50), ("demo", 25)],
        )
        self.assertNotContains(response, "Alex")
        self.assertContains(response, "Your rank")
        self.assertContains(response, "(you)")
        self.assertContains(response, "50 XP")
        self.assertContains(
            response,
            reverse("journey:competitor_profile", args=[self.other_user.id]),
        )

    def test_competitor_profile_shows_completed_missions(self):
        MissionCompletion.objects.create(user=self.other_user, mission=self.first_mission)

        response = self.client.get(
            reverse("journey:competitor_profile", args=[self.other_user.id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "First mission")
        self.assertContains(response, "25 XP")

    def test_competition_ties_are_deterministic_and_include_new_learners(self):
        new_user = get_user_model().objects.create_user(
            username="newcomer",
            password="new-password",
        )
        MissionCompletion.objects.create(user=self.user, mission=self.first_mission)
        MissionCompletion.objects.create(user=self.other_user, mission=self.first_mission)

        response = self.client.get(reverse("journey:competition"))

        ranking = [
            (row["rank"], row["display_name"], row["total_xp"])
            for row in response.context["leaderboard"]
        ]
        self.assertEqual(
            ranking,
            [(1, "demo", 25), (2, "other", 25), (3, "newcomer", 0)],
        )

    def test_seed_demo_creates_idempotent_fictional_leaderboard_learners(self):
        with patch.dict(
            "os.environ",
            {"DEMO_USERNAME": "demo", "DEMO_PASSWORD": "demo-password"},
        ):
            call_command("seed_demo", stdout=StringIO())
            call_command("seed_demo", stdout=StringIO())

        usernames = [
            "demo_alex",
            "demo_morgan",
            "demo_jordan",
            "demo_casey",
        ]
        self.assertEqual(
            get_user_model().objects.filter(username__in=usernames).count(),
            len(usernames),
        )
        alex = get_user_model().objects.get(username="demo_alex")
        self.assertFalse(alex.has_usable_password())
        self.assertEqual(
            MissionCompletion.objects.filter(user=alex).count(),
            5,
        )

    def test_mission_post_requires_csrf_token(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)

        response = csrf_client.post(
            reverse("journey:toggle_mission", args=[self.first_mission.id])
        )

        self.assertEqual(response.status_code, 403)
