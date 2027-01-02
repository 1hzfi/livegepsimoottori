import hashlib
import hmac
import json
import logging
import math
import re

import arrow
import slugify
import stripe
from allauth.account.models import EmailAddress
from django.conf import settings
from django.core.exceptions import BadRequest
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.utils.timezone import now
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status

from routechoices.core.models import Club, Event, EventSet
from routechoices.lib.helpers import short_random_slug
from routechoices.lib.lemonsqueezy import LEMONSQUEEZY_PREFIX
from routechoices.lib.rastilippu import RASTILIPPU_PREFIX, sync_courses_data
from routechoices.lib.stripe import STRIPE_PREFIX

logger = logging.getLogger(__name__)


@csrf_exempt
def rastilippu_webhook(request):
    digest = hmac.new(
        settings.RASTILIPPU_SIGNATURE.encode("utf-8"),
        msg=request.body,
        digestmod=hashlib.sha256,
    ).hexdigest()

    if request.META.get("HTTP_X_SIGNATURE") != digest:
        return HttpResponseBadRequest("Invalid signature")

    data = json.loads(request.body, strict=False)

    action = data.get("action")
    data = data.get("data")

    if action == "retrieve_clubs":
        clubs = []
        try:
            email_raw = data["email"]
        except KeyError:
            raise BadRequest("Missing order_id")
        email = (
            EmailAddress.objects.prefetch_related("user")
            .filter(email__iexact=email_raw, verified=True)
            .first()
        )
        if email:
            user = email.user
            clubs = Club.objects.filter(admins=user)
        result = [
            {"slug": club.slug, "name": club.name, "is_upgraded": club.upgraded}
            for club in clubs
        ]
        return JsonResponse({"clubs": result, "count": len(result)})
    if action == "enable":
        try:
            order_id = data["order_id"]
        except KeyError:
            raise BadRequest("Missing order_id")

        try:
            slug = str(data["club_slug"])
        except KeyError:
            raise BadRequest("Missing club_slug")

        club = Club.objects.filter(slug__iexact=slug, upgraded=False).first()
        if not club:
            raise BadRequest("No club without subscriptions found")

        club.upgraded = True
        club.upgraded_date = now()
        club.order_id = f"{RASTILIPPU_PREFIX}{order_id}"
        club.save()
        return JsonResponse(
            {
                "order_id": order_id,
                "club_slug": club.slug,
            }
        )

    if action == "disable":
        try:
            order_id = data["order_id"]
        except KeyError:
            raise BadRequest("Missing order_id")

        club = Club.objects.filter(order_id=f"{RASTILIPPU_PREFIX}{order_id}").first()
        if not club:
            raise BadRequest("No matching club with this order_id")

        club.upgraded = False
        club.upgraded_date = None
        club.order_id = ""
        club.save()
        return HttpResponse(status=status.HTTP_204_NO_CONTENT)

    if action == "update_event":
        try:
            club_slug = data["club_slug"]
            name = data["name"][:255]
            irma_id = data["irma_id"]
            event_uuid = data["uuid"]
            start_date_raw = data["start_datetime"]
            course_id_set = set(data["courses"])
        except KeyError:
            raise BadRequest("Missing data")
        try:
            start_date = arrow.get(start_date_raw)
        except ValueError:
            raise BadRequest("Invalid start date")

        if end_date_raw := data.get("end_datetime"):
            try:
                end_date = arrow.get(end_date_raw).shift(hours=2)
            except ValueError:
                raise BadRequest("Invalid end date")
        else:
            end_date = start_date.shift(hours=5)

        # We shift the start datetime one hour before what is provided
        start_date = start_date.shift(hours=-1)

        if end_date <= start_date:
            raise BadRequest("End of event should be after its start")

        start_date = start_date.datetime
        end_date = end_date.datetime

        club = Club.objects.filter(
            slug=club_slug,
            upgraded=True,
            order_id__startswith=RASTILIPPU_PREFIX,
        ).first()
        if not club:
            raise BadRequest("No matching club")

        external_id = f"{RASTILIPPU_PREFIX}{irma_id}"

        # Check name colisions
        bundle_matching_names = EventSet.objects.filter(
            club=club, name__iexact=name
        ).exclude(external_id=external_id)
        if bundle_matching_names.exists():
            # we can try to happened the year
            year = start_date.isoformat()[:4]
            name = f"{name} {year}"
            bundle_matching_names = EventSet.objects.filter(
                club=club, name__iexact=name
            ).exclude(external_id=external_id)
            if bundle_matching_names.exists():
                # We start counting
                # TODO: improve algorhythm for very long names
                name_original = name
                name_safe = re.escape(name)
                pattern = rf"^{name_safe}-(\d+)$"
                bundle_matching_names = {
                    n.upper()
                    for n in EventSet.objects.filter(club=club, name__iregex=pattern)
                    .exclude(external_id=external_id)
                    .values_list("name", flat=True)
                }
                iteration = 2
                while True:
                    suffix_len = int(math.log10(iteration)) + 2
                    name = f"{name_original[:255 - suffix_len]}-{iteration}"
                    if name.upper() not in bundle_matching_names:
                        break
                    iteration += 1

        bundle, created = EventSet.objects.get_or_create(
            external_metadata__uuid=event_uuid,
            defaults={
                "club": club,
                "name": name,
                "slug": f"{slugify.slugify(name)[:43]}-{short_random_slug()}",
                "create_page": True,
                "external_id": external_id,
                "external_metadata": {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "uuid": event_uuid,
                },
            },
        )

        bundle.dirty = False
        if name != bundle.name:
            bundle.name = name
            bundle.dirty = True

        if bundle.external_id != external_id:
            bundle.external_id = external_id
            bundle.dirty = True

        if bundle.external_metadata and (
            bundle.external_metadata.get("start_date") != start_date.isoformat()
            or bundle.external_metadata.get("end_date") != end_date.isoformat()
        ):
            bundle.external_metadata = {
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "uuid": event_uuid,
            }
            bundle.dirty = True
            bundle.save()
            Event.objects.filter(event_set_id=bundle.id).update(
                start_date=start_date,
                end_date=end_date,
            )

        if bundle.dirty:
            bundle.save()

        if course_id_set:
            try:
                sync_courses_data(event_uuid)
            except Exception:
                logger.exception(
                    "Failed to sync Rastilippu courses data for event %s",
                    event_uuid,
                )
                return HttpResponse(
                    "Rastilippu did not answer",
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
        else:
            bundle.events.all().delete()

        courses_data = []
        for event in Event.objects.filter(event_set_id=bundle.id).select_related(
            "club"
        ):
            courses_data.append(
                {
                    "irma_id": event.external_id[len(RASTILIPPU_PREFIX) :],
                    "id": event.aid,
                    "map_upload_url": event.map_upload_url,
                }
            )
        return JsonResponse(
            {
                "name": bundle.name,
                "slug": bundle.slug,
                "url": bundle.url,
                "courses": courses_data,
            },
            status=status.HTTP_200_OK if not created else status.HTTP_201_CREATED,
        )
    return HttpResponse("Valid webhook call with no action taken")


def _activate_stripe_checkout_session(session):
    if session.get("mode") != "subscription" or session.get("payment_status") not in {
        "paid",
        "no_payment_required",
    }:
        return

    club_slug = session.get("metadata", {}).get("club")
    subscription_id = session.get("subscription")
    if not club_slug or not subscription_id:
        return

    club = Club.objects.filter(slug__iexact=club_slug).first()
    if club:
        club.upgraded = True
        club.upgraded_date = now()
        club.subscription_paused_at = None
        club.order_id = f"{STRIPE_PREFIX}{subscription_id}"
        club.save()


def _stripe_subscription_club(subscription):
    subscription_order_id = f"{STRIPE_PREFIX}{subscription['id']}"
    club = Club.objects.filter(order_id=subscription_order_id).first()
    if club:
        return club
    club_slug = subscription.get("metadata", {}).get("club")
    if club_slug:
        club = Club.objects.filter(slug__iexact=club_slug).first()
        if club and (
            not club.order_id or club.order_id.startswith(LEMONSQUEEZY_PREFIX)
        ):
            return club
    return None


@csrf_exempt
def stripe_webhook(request):
    try:
        event = stripe.Webhook.construct_event(
            request.body,
            request.META.get("HTTP_STRIPE_SIGNATURE", ""),
            settings.STRIPE_WEBHOOK_SECRET,
        )
    except ValueError, stripe.SignatureVerificationError:
        return HttpResponseBadRequest("Invalid signature")

    event_type = event["type"]
    data = event["data"]["object"].to_dict()

    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        _activate_stripe_checkout_session(data)
    elif event_type in {
        "customer.subscription.created",
        "customer.subscription.updated",
    }:
        club = _stripe_subscription_club(data)
        if club:
            subscription_status = data.get("status")
            if subscription_status in {"active", "trialing"}:
                club.upgraded = True
                club.upgraded_date = club.upgraded_date or now()
                club.order_id = f"{STRIPE_PREFIX}{data['id']}"
                club.subscription_paused_at = (
                    now() if data.get("pause_collection") else None
                )
            elif subscription_status == "paused":
                club.subscription_paused_at = now()
            elif subscription_status == "unpaid":
                club.upgraded = False
                club.upgraded_date = None
                club.subscription_paused_at = None
                club.order_id = ""
            club.save()
    elif event_type == "customer.subscription.deleted":
        club = _stripe_subscription_club(data)
        if club:
            club.upgraded = False
            club.upgraded_date = None
            club.subscription_paused_at = None
            club.order_id = ""
            club.save()

    return HttpResponse("Webhook received")


@csrf_exempt
def lemonsqueezy_webhook(request):
    digest = hmac.new(
        settings.LEMONSQUEEZY_SIGNATURE.encode("utf-8"),
        msg=request.body,
        digestmod=hashlib.sha256,
    ).hexdigest()

    if request.META.get("HTTP_X_SIGNATURE") != digest:
        return HttpResponseBadRequest("Invalid signature")

    data = json.loads(request.body, strict=False)

    variant_id = None
    try:
        variant_id = str(
            data["data"]["attributes"].get("variant_id")
            or data["data"]["attributes"].get("first_order_item", {}).get("variant_id")
        )
    except KeyError, ValueError:
        print("Invalid call on LemonSqueezy Webhook")

    # Club Upgrade
    if (
        "order_created" in request.META.get("HTTP_X_EVENT_NAME", "")
        and variant_id in settings.LEMONSQUEEZY_PRODUCTS_VARIANTS
    ):
        club = None
        try:
            order_id = str(data["data"]["attributes"]["first_order_item"]["order_id"])
        except KeyError:
            # Could not find order_id info
            raise BadRequest("Missing order id")
        try:
            slug = str(data["meta"]["custom_data"]["club"])
        except KeyError:
            pass
        else:
            club = Club.objects.filter(slug__iexact=slug).first()
        if not club:
            raise BadRequest("Missing attribute")

        club.upgraded = True
        club.upgraded_date = now()
        club.order_id = f"{LEMONSQUEEZY_PREFIX}{order_id}"
        club.save()
        return HttpResponse(f"Upgraded {club}")

    # Club Downgrade
    if (
        "subscription_expired" in request.META.get("HTTP_X_EVENT_NAME", "")
        and variant_id in settings.LEMONSQUEEZY_PRODUCTS_VARIANTS
    ):
        club = None
        try:
            order_id = str(data["data"]["attributes"]["order_id"])
        except KeyError:
            # Could not find order_id info
            raise BadRequest("Missing order id")
        club = Club.objects.filter(order_id=f"{LEMONSQUEEZY_PREFIX}{order_id}").first()
        if club:
            club.upgraded = False
            club.upgraded_date = None
            club.order_id = ""
            club.save()
            return HttpResponse(f"Downgraded {club}")

    # Club Pause
    if (
        "subscription_paused" in request.META.get("HTTP_X_EVENT_NAME", "")
        and variant_id in settings.LEMONSQUEEZY_PRODUCTS_VARIANTS
    ):
        club = None
        try:
            order_id = str(data["data"]["attributes"]["order_id"])
        except KeyError:
            # Could not find order_id info
            raise BadRequest("Missing order id")
        club = Club.objects.filter(order_id=f"{LEMONSQUEEZY_PREFIX}{order_id}").first()
        if club and data["data"]["attributes"]["pause"]["mode"] == "void":
            club.subscription_paused_at = now()
            club.save()
        return HttpResponse(f"Paused {club}")

    # Club UnPause
    if (
        "subscription_unpaused" in request.META.get("HTTP_X_EVENT_NAME", "")
        and variant_id in settings.LEMONSQUEEZY_PRODUCTS_VARIANTS
    ):
        club = None
        try:
            order_id = str(data["data"]["attributes"]["order_id"])
        except KeyError:
            # Could not find order_id info
            raise BadRequest("Missing order id")
        club = Club.objects.filter(order_id=f"{LEMONSQUEEZY_PREFIX}{order_id}").first()
        if club:
            club.subscription_paused_at = None
            club.save()
            return HttpResponse(f"Unpaused {club}")

    return HttpResponse("Valid webhook call with no action taken")
