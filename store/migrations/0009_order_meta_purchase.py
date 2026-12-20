from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0008_landing_pages'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='source_url',
            field=models.CharField(blank=True, max_length=500),
        ),
        # আগের সব অর্ডারে Purchase আগেই গেছে — তাই তাদের True; নতুন অর্ডারে ডিফল্ট False
        migrations.AddField(
            model_name='order',
            name='meta_purchase_sent',
            field=models.BooleanField(default=True),
        ),
        migrations.AlterField(
            model_name='order',
            name='meta_purchase_sent',
            field=models.BooleanField(default=False),
        ),
    ]
