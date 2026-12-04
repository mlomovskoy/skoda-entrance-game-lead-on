from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipelines.context_builder import ingest_language


class Command(BaseCommand):
    help = "Index local documents from data/raw (Slack folders as downloaded, or CZ/EN) into data/processed."

    def add_arguments(self, parser):
        parser.add_argument(
            "--language",
            choices=("all", "CZ", "EN"),
            default="all",
            help="Language collection to index (default: all).",
        )
        parser.add_argument(
            "--rebuild",
            action="store_true",
            help="Reparse every supported document instead of reusing unchanged content.",
        )

    def handle(self, *args, **options):
        data_dir = Path(settings.BASE_DIR) / "data"
        requested = ("CZ", "EN") if options["language"] == "all" else (options["language"],)
        for language in requested:
            raw_dir = data_dir / "raw"
            # Accept the Slack folders exactly as downloaded ("Sample content" is the
            # Czech folder, "Sample content_EN" the English one) as well as CZ/EN.
            candidates = (
                [("CZ", raw_dir / "CZ"), ("Sample content", raw_dir / "Sample content")]
                if language == "CZ"
                else [
                    ("EN", raw_dir / "EN"),
                    ("ENG", raw_dir / "ENG"),
                    ("Sample content_EN", raw_dir / "Sample content_EN"),
                ]
            )
            roots = [(name, path) for name, path in candidates if path.is_dir()]
            if not roots:
                raise CommandError(
                    f"No source folder found for {language}; expected {raw_dir / language}."
                )
            try:
                index = ingest_language(
                    roots,
                    data_dir / "processed" / language,
                    language,
                    rebuild=options["rebuild"],
                )
            except (OSError, ValueError) as error:
                raise CommandError(f"Could not index {language} documents: {error}") from error

            self.stdout.write(
                self.style.SUCCESS(
                    f"{language}: indexed {len(index['documents'])} documents "
                    f"and {len(index['passages'])} passages; "
                    f"{len(index['warnings'])} warnings."
                )
            )
            for warning in index["warnings"]:
                self.stderr.write(f"{warning['path']}: {warning['reason']}")
