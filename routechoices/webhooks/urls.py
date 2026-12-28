from django.urls import path

from routechoices.webhooks import views

urlpatterns = [
    path("stripe", views.stripe_webhook, name="stripe_webhook"),
    path(
        "lemonsqueezy",
        views.lemonsqueezy_webhook,
        name="lemonsqueezy_webhook",
    ),
    path(
        "rastilippu",
        views.rastilippu_webhook,
        name="rastilippu_webhook",
    ),
]
