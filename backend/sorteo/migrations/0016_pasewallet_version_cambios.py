from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sorteo", "0015_fecha_factura")]

    operations = [
        migrations.AddField(
            model_name="pasewallet",
            name="version_cambios",
            field=models.PositiveBigIntegerField(default=0, editable=False),
        ),
    ]
