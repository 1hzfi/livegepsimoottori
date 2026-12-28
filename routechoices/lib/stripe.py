import stripe
from django.conf import settings

STRIPE_PREFIX = "ST-"


def create_customer_portal_session(subscription_id, return_url):
    client = stripe.StripeClient(settings.STRIPE_SECRET_KEY)
    subscription = client.v1.subscriptions.retrieve(subscription_id)
    customer_id = subscription.customer
    if not isinstance(customer_id, str):
        customer_id = customer_id.id
    session = client.v1.billing_portal.sessions.create(
        params={"customer": customer_id, "return_url": return_url}
    )
    return session.url