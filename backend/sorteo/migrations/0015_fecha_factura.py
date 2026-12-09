import datetime

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sorteo", "0014_facturas_enviadas"),
    ]

    operations = [
        migrations.AddField(
            model_name="comprasorteo",
            name="fecha_factura",
            field=models.DateField(blank=True, null=True),
        ),
        # Las facturas subidas antes de este cambio (solo en pruebas) quedan con el inicio de la campaña navideña.
        migrations.AddField(
            model_name="facturaenviada",
            name="fecha_factura",
            field=models.DateField(default=datetime.date(2026, 12, 5)),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="eventocampania",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("CREADA", "Creada como borrador"), ("EDITADA", "Editada"), ("LANZADA", "Lanzada"),
                    ("PAUSADA", "Puesta en pausa"), ("REANUDADA", "Reanudada"), ("EXTENDIDA", "Fechas extendidas"),
                    ("CERRADA", "Cerrada"), ("CERRADA_AUTO", "Cerrada automáticamente al vencer"),
                    ("RANKING_CSV", "Ranking exportado a CSV"), ("COMPRAS_CSV", "Compras exportadas a CSV"),
                    ("REGLA_CAMBIADA", "Bs por ticket cambiados (con recálculo)"),
                ],
                max_length=15,
            ),
        ),
    ]
