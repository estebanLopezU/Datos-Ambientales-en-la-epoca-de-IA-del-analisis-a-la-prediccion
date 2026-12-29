import django.db.models.deletion
from django.db import migrations, models


def pasar_analisis(apps, schema_editor):
    """Los analisis ya guardados pasan a ser conversaciones."""
    Conversacion = apps.get_model("estaciones", "ConversacionIA")
    Mensaje = apps.get_model("estaciones", "MensajeIA")
    for a in apps.get_model("estaciones", "AnalisisIA").objects.order_by("creado"):
        r = a.respuesta
        texto = [r.get("resumen", ""), r.get("comparacion", "")]
        texto += [f"- {e['cuando']}: {e['que']}" for e in r.get("escenarios", [])]
        texto += [f"- {x}" for x in r.get("recomendaciones", [])]
        c = Conversacion.objects.create(
            titulo="Explícame esta predicción", actualizado=a.creado)
        Mensaje.objects.create(
            conversacion=c, tipo=a.tipo, pregunta="Explícame esta predicción",
            respuesta="\n".join(t for t in texto if t), enviado=a.enviado,
            cifras_dudosas=a.cifras_dudosas, modelo=a.modelo, creado=a.creado)


class Migration(migrations.Migration):

    dependencies = [
        ("estaciones", "0008_analisis_ia"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConversacionIA",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("titulo", models.CharField(max_length=80)),
                ("actualizado", models.DateTimeField(db_index=True)),
            ],
            options={
                "verbose_name": "conversacion con la IA",
                "verbose_name_plural": "conversaciones con la IA",
                "ordering": ["-actualizado"],
            },
        ),
        migrations.CreateModel(
            name="MensajeIA",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tipo", models.CharField(max_length=10)),
                ("consulta", models.JSONField(default=dict)),
                ("pregunta", models.TextField()),
                ("respuesta", models.TextField()),
                ("enviado", models.TextField()),
                ("cifras_dudosas", models.JSONField(default=list)),
                ("modelo", models.CharField(max_length=100)),
                ("creado", models.DateTimeField()),
                ("conversacion", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="mensajes", to="estaciones.conversacionia")),
            ],
            options={
                "verbose_name": "mensaje de la IA",
                "verbose_name_plural": "mensajes de la IA",
                "ordering": ["id"],
            },
        ),
        migrations.RunPython(pasar_analisis, migrations.RunPython.noop),
        migrations.DeleteModel(name="AnalisisIA"),
    ]
