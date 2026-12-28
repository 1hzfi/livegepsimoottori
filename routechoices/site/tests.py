import datetime as dt
from unittest.mock import patch
from xml.etree import ElementTree

import arrow
from allauth.account.models import EmailAddress
from django.core import mail
from django.test import RequestFactory, SimpleTestCase, override_settings
from rest_framework import status

from routechoices.api.tests import EssentialApiBase
from routechoices.core.models import Club, Event, EventSet
from routechoices.site.views import pay_view
from routechoices.testing import APIClient


@override_settings(
    STRIPE_SECRET_KEY="sk_test",
    STRIPE_MONTHLY_PRICE_ID="price_monthly",
    STRIPE_YEARLY_PRICE_ID="price_yearly",
)
class StripeCheckoutTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    def test_monthly_checkout_uses_stripe_price_and_managed_payments(self):
        self.assert_checkout_params(
            form_data={"club": "kiilat"},
            expected_price="price_monthly",
        )

    def test_yearly_checkout_uses_stripe_price(self):
        self.assert_checkout_params(
            form_data={"club": "kiilat", "per-year": "on"},
            expected_price="price_yearly",
        )

    def assert_checkout_params(self, form_data, expected_price):
        with (
            patch("routechoices.site.views.stripe.StripeClient") as stripe_client,
            patch("routechoices.site.views.reverse", return_value="/pricing/"),
        ):
            stripe_client.return_value.v1.checkout.sessions.create.return_value.url = (
                "https://checkout.stripe.com/session"
            )
            request = self.request_factory.post(
                "/pay", form_data, HTTP_HOST="www.rtchs.localhost"
            )
            response = pay_view(request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://checkout.stripe.com/session")
        params = (
            stripe_client.return_value.v1.checkout.sessions.create.call_args.kwargs[
                "params"
            ]
        )
        self.assertEqual(params["mode"], "subscription")
        self.assertEqual(
            params["line_items"], [{"price": expected_price, "quantity": 1}]
        )
        self.assertTrue(params["managed_payments"]["enabled"])
        self.assertEqual(params["metadata"], {"club": "kiilat"})
        self.assertEqual(params["subscription_data"]["metadata"], {"club": "kiilat"})


class SiteViewsTestCase(EssentialApiBase):
    def setUp(self):
        super().setUp()
        self.club = Club.objects.create(
            name="Kemiön Kiilat", slug="kiilat", upgraded=True
        )
        self.club.admins.set([self.user])

    def test_events_page_loads(self):
        s = EventSet.objects.create(
            club=self.club,
            name="Killa Cup",
        )
        Event.objects.create(
            name="Kiila Cup 1",
            slug="kiila-cup-1",
            club=self.club,
            featured=True,
            start_date=arrow.now().shift(days=-112).datetime,
            end_date=arrow.now().shift(days=-111).datetime,
            event_set=s,
        )
        Event.objects.create(
            name="Kiila Cup 2",
            slug="kiila-cup-2",
            club=self.club,
            featured=True,
            start_date=arrow.now().shift(minutes=-2).datetime,
            end_date=arrow.now().shift(minutes=-1).datetime,
            event_set=s,
        )
        Event.objects.create(
            name="Training",
            slug="training-1",
            club=self.club,
            featured=True,
            start_date=arrow.now().shift(hours=-2).datetime,
            end_date=arrow.now().shift(hours=-1).datetime,
        )

        client = APIClient(HTTP_HOST="www.rtchs.localhost")

        url = self.reverse_and_check("site:public_events_view", "/events", host="www")
        response = client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = client.get(f"{url}?q=Kiila+Cup+2")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotContains(response, "Kiila Cup 1")
        self.assertContains(response, "Kiila Cup 2")
        response = client.get(f'{url}?q="Cup+2"')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotContains(response, "Kiila Cup 1")
        self.assertContains(response, "Kiila Cup 2")
        response = client.get(
            f"{url}?year={arrow.get().shift(minutes=-1).year}&month={arrow.get().shift(minutes=-1).month}"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotContains(response, "Kiila Cup 1")
        self.assertContains(response, "Kiila Cup 2")

        url = self.reverse_and_check("site:public_events_feed", "/feed", host="www")
        response = client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_opensearch_descriptor(self):
        client = APIClient(HTTP_HOST="www.rtchs.localhost")
        response = client.get("/opensearch.xml")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        opensearch_namespace = "http://a9.com/-/spec/opensearch/1.1/"
        firefox_namespace = "http://www.mozilla.org/2006/browser/search/"
        descriptor = ElementTree.fromstring(response.content)
        self.assertEqual(
            descriptor.tag,
            f"{{{opensearch_namespace}}}OpenSearchDescription",
        )
        self.assertIsNotNone(descriptor.find(f"{{{opensearch_namespace}}}Url"))
        self.assertIsNotNone(descriptor.find(f"{{{firefox_namespace}}}SearchForm"))

    def test_semi_static_pages_loads(self):
        client = APIClient(HTTP_HOST="www.rtchs.localhost")
        url = self.reverse_and_check("site:landing_page", "/", host="www")
        response = client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = client.get("/favicon.ico")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = client.get("/robots.txt")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        url = self.reverse_and_check("site:trackers_view", "/trackers", host="www")
        response = client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        url = self.reverse_and_check("site:pricing_view", "/pricing", host="www")
        response = client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = client.get("/sitemap.xml")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_send_message(self):
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, primary=True, verified=True
        )
        client = APIClient(HTTP_HOST="dashboard.rtchs.localhost")
        client.force_login(self.user)
        url = self.reverse_and_check("contact_view", "/contact/", host="dashboard")
        response = client.post(
            url, {"subject": "Hello, can I ask a question?", "message": "Does it work?"}
        )
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertTrue("Hello, can I ask a question?" in mail.outbox[0].subject)
        self.assertTrue(self.user.email in mail.outbox[0].subject)
        self.assertTrue(mail.outbox[0].body.startswith("Does it work?"))


class SecurityTxtTests(EssentialApiBase):
    """
    Test the security.txt file, per:
    https://adamj.eu/tech/2026/10/01/django-security-txt/
    """

    def test_success(self):
        self.client.defaults["HTTP_HOST"] = "www.rtchs.localhost"
        response = self.client.get(
            "https://www.rtchs.localhost/.well-known/security.txt", scheme="https"
        )
        assert response.status_code == status.HTTP_200_OK
        assert response["content-type"] == "text/plain; charset=utf-8"
        assert response["cache-control"] == "max-age=300, public"

        # Parse the security.txt format
        content = response.getvalue().decode()
        fields: dict[str, list[str]] = {}
        for line in content.splitlines():
            name, sep, value = line.partition(": ")
            if sep and not line.startswith("#"):
                fields.setdefault(name, []).append(value)

        assert fields["Contact"] == ["mailto:security@onehertz.fi"]
        assert len(fields["Expires"]) == 1
        expires = dt.datetime.fromisoformat(fields["Expires"][0])
        assert expires.tzinfo is not None

    def test_head(self):
        self.client.defaults["HTTP_HOST"] = "www.rtchs.localhost"
        response = self.client.head(
            "https://www.rtchs.localhost/.well-known/security.txt", scheme="https"
        )

        assert response.status_code == status.HTTP_200_OK

    def test_post_disallowed(self):
        self.client.defaults["HTTP_HOST"] = "www.rtchs.localhost"
        response = self.client.post(
            "https://www.rtchs.localhost/.well-known/security.txt", scheme="https"
        )

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
