from django.db import migrations, models


class Migration(migrations.Migration):
    """Adds the optional AI report guide consent. Only the list of choices
    changes, so nothing changes in the database itself."""

    dependencies = [
        ("identity", "0004_consent_purposes_for_customers"),
    ]

    operations = [
        migrations.AlterField(
            model_name="consentrecord",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("terms", "Terms of use and privacy (required)"),
                    ("research", "De-identified research use (optional)"),
                    ("pilot_research", "Pilot research (required, invite-only pilot)"),
                    ("recontact", "Contact me about follow-up (optional)"),
                    ("ai_advisor", "Send my report values to the AI report guide (optional)"),
                ],
                max_length=30,
            ),
        ),
    ]
