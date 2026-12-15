from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("research", "0003_dnatest"),
    ]

    operations = [
        migrations.CreateModel(
            name="AdvisorNote",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider", models.CharField(help_text="gemini, vertex, local or stub", max_length=20)),
                ("model", models.CharField(max_length=60)),
                ("language", models.CharField(default="en", max_length=5)),
                ("body", models.JSONField(help_text="headline, summary, markers, going_well, to_watch, everyday_steps, ask_your_doctor, see_doctor_soon")),
                ("tokens_in", models.PositiveIntegerField(default=0)),
                ("tokens_out", models.PositiveIntegerField(default=0)),
                ("blood_test", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="advisor_note", to="research.bloodtest")),
            ],
        ),
    ]
