from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("journey", "0002_journey_unique_journey_slug_per_creator"),
    ]

    operations = [
        migrations.AddField(
            model_name="learnerprofile",
            name="preferred_name",
            field=models.CharField(blank=True, max_length=80),
        ),
    ]
