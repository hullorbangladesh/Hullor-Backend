from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0009_order_meta_purchase'),
    ]

    operations = [
        migrations.AddField(
            model_name='landingpage',
            name='purchase_on_confirm',
            field=models.BooleanField(default=False, help_text='চালু = অর্ডার দিলে Lead, অ্যাডমিনে কনফার্ম করলে Purchase যাবে। বন্ধ = অর্ডার দিলেই Purchase (আগের মতো)'),
        ),
    ]
