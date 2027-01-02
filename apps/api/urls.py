from django.urls import path, include
from rest_framework import routers
from rest_framework_simplejwt.views import TokenRefreshView

from apps.api.views.catalogue import ProductViewSet, CategoryViewSet
from apps.api.views.misc import HealthView, ConfigView, ShippingMethodsView
from apps.api.views.basket import (
    BasketCreateView,
    BasketCurrentView,
    BasketLinesView,
    BasketLineDetailView,
    BasketApplyVoucherView,
    BasketMergeView,
)
from apps.api.views.orders import OrdersViewSet
from apps.api.views.refunds import RefundRequestCreateView, RefundRequestDetailView
from apps.api.views.events import EventsViewSet
from apps.api.views.registration_status import RegistrationStatusView
from apps.api.views.event_registrations import (
    EventRegistrationDetailView,
    EventRegistrationProofUploadView,
    EventRegistrationGroupDetailView,
    EventRegistrationGroupProofUploadView,
    EventRegistrationPayNowEmailCheckView,
    EventRegistrationGroupPayNowEmailCheckView,
)
from apps.api.views.auth import (
    RegisterView,
    MeView,
    EmailTokenObtainPairView,
    PasswordResetView,
    PasswordResetConfirmView,
    SessionTokenView,
)
from apps.api.views.contact import ContactFormAPIView
from apps.api.views.faq import FAQListView
from apps.api.views.checkout import (
    PayNowProofUploadView,
    PlaceOrderView,
    CheckoutEmailView,
    CheckoutAddressView,
    SavePendingCheckoutView,
)
from apps.api.views.payments import PayNowGmailCheckView, PayNowGmailTestEmailView
from apps.api.views.forms import FormSubmissionView, FormSchemaView
from apps.api.views.console_forms import (
    ConsoleFormsView,
    ConsoleFormDetailView,
    ConsoleFormResponsesView,
    ConsoleFormResponsesCsvView,
    ConsoleFormInvitesView,
)
from apps.api.views.banners import BannerListView, TextBannerView
from apps.api.views.bundles import BundleListView
from apps.api.views.analytics import AnalyticsDashboardView, SalesPeriodsListView
from apps.api.views.donations import DonationCreateView
from apps.api.views.onsite import OnsiteCalculateView, OnsitePendingView, OnsiteOrderView, OnsiteCashConfirmView
from apps.api.views.order_lookup import OrderSearchView, OrderCollectView
from apps.api.views.prizes import (
    PrizeStockView,
    PrizeOrderCreateView,
    PrizeOrderDispatchedView,
)
from apps.api.views import console_shop
from apps.bot import views as bot
from apps.api.views.console_activity import ConsoleActivityView
from apps.api.views.console_users import ConsoleUserBotLinkView, ConsoleUsersViewSet
from apps.api.views.console_events import (
    ConsoleEventsViewSet,
    ConsoleVerifyRegistrationView,
    ConsoleVerifyGroupView,
    ConsoleRegistrationToggleView,
    ConsoleEventTagsView,
    ConsoleEventGroupsView,
    ConsoleEventGroupDetailView,
    ConsoleEventGroupParticipantsView,
    ConsoleEventGroupExtraFieldView,
    ConsoleEventGroupGuideTokenView,
    ConsoleEventGroupCheckpointView,
    ConsoleEventGroupFollowupEmailView,
    ConsoleEventGroupFollowupEmailsView,
    GuideCheckpointView,
    GuideEventGroupView,
    GuideEventGroupParticipantsView,
    GuideEventGroupParticipantView,
    EventImageView,
    GuideEventView,
    GuideToggleAttendanceView,
    GuideUpdateNotesView,
)


router = routers.DefaultRouter(trailing_slash=False)
router.register(r"products", ProductViewSet, basename="products")
router.register(r"categories", CategoryViewSet, basename="categories")
router.register(r"orders", OrdersViewSet, basename="orders")
router.register(r"events", EventsViewSet, basename="events")
router.register(r"console/events", ConsoleEventsViewSet, basename="console-events")
router.register(r"console/users", ConsoleUsersViewSet, basename="console-users")


urlpatterns = [
    # Auth
    path("auth/token/", EmailTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/session-token/", SessionTokenView.as_view(), name="auth-session-token"),
    path("auth/register/", RegisterView.as_view(), name="auth-register"),
    path("users/me/", MeView.as_view(), name="users-me"),
    path("auth/password/reset/", PasswordResetView.as_view(), name="password-reset"),
    path(
        "auth/password/reset/confirm/",
        PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    # Misc
    path("health", HealthView.as_view(), name="health"),
    path("config", ConfigView.as_view(), name="config"),
    path("contact", ContactFormAPIView.as_view(), name="contact"),
    path("faq", FAQListView.as_view(), name="faq-list"),
    path("banners", BannerListView.as_view(), name="banner-list"),
    path("banners/text", TextBannerView.as_view(), name="banner-text"),
    path("bundles", BundleListView.as_view(), name="bundle-list"),
    path("analytics/dashboard", AnalyticsDashboardView.as_view(), name="analytics-dashboard"),
    path("analytics/periods", SalesPeriodsListView.as_view(), name="analytics-periods"),
    path("onsite/calculate", OnsiteCalculateView.as_view(), name="onsite-calculate"),
    path("orders/search", OrderSearchView.as_view(), name="orders-search"),
    path("orders/<str:number>/collect", OrderCollectView.as_view(), name="orders-collect"),
    path("onsite/pending", OnsitePendingView.as_view(), name="onsite-pending"),
    path("onsite/order", OnsiteOrderView.as_view(), name="onsite-order"),
    path("onsite/confirm-cash", OnsiteCashConfirmView.as_view(), name="onsite-confirm-cash"),
    path("donations", DonationCreateView.as_view(), name="donation-create"),
    # Prize API (server-to-server, bearer PRIZE_API_TOKEN)
    path("prizes/stock", PrizeStockView.as_view(), name="prizes-stock"),
    path("prizes/orders", PrizeOrderCreateView.as_view(), name="prizes-orders"),
    path(
        "prizes/orders/<str:order_number>/dispatched",
        PrizeOrderDispatchedView.as_view(),
        name="prizes-order-dispatched",
    ),
    path("shipping/methods", ShippingMethodsView.as_view(), name="shipping-methods"),
    path(
        "checkout/payment/paynow-proof",
        PayNowProofUploadView.as_view(),
        name="checkout-paynow-proof",
    ),
    path(
        "checkout/payment/paynow-email-check",
        PayNowGmailCheckView.as_view(),
        name="checkout-paynow-email-check",
    ),
    path(
        "checkout/payment/paynow-email-test",
        PayNowGmailTestEmailView.as_view(),
        name="checkout-paynow-email-test",
    ),
    path("checkout/place-order", PlaceOrderView.as_view(), name="checkout-place-order"),
    path(
        "checkout/pending",
        SavePendingCheckoutView.as_view(),
        name="checkout-pending",
    ),
    path("checkout/email", CheckoutEmailView.as_view(), name="checkout-email"),
    path("checkout/address", CheckoutAddressView.as_view(), name="checkout-address"),
    # Forms: submission only
    path("forms/<slug:slug>/submit", FormSubmissionView.as_view(), name="form-submit"),
    # Forms: schema for rendering on frontend
    path("forms/<slug:slug>/schema", FormSchemaView.as_view(), name="form-schema"),
    # Basket
    path("baskets", BasketCreateView.as_view(), name="basket-create"),
    path("baskets/current", BasketCurrentView.as_view(), name="basket-current"),
    path(
        "baskets/<int:basket_id>/lines", BasketLinesView.as_view(), name="basket-lines"
    ),
    path(
        "baskets/<int:basket_id>/lines/<int:line_id>",
        BasketLineDetailView.as_view(),
        name="basket-line-detail",
    ),
    path(
        "baskets/<int:basket_id>/apply-voucher",
        BasketApplyVoucherView.as_view(),
        name="basket-apply-voucher",
    ),
    path("baskets/merge", BasketMergeView.as_view(), name="basket-merge"),
    # Refunds
    path("refunds", RefundRequestCreateView.as_view(), name="refunds-create"),
    path("refunds/<int:pk>", RefundRequestDetailView.as_view(), name="refunds-detail"),
    # Event registrations (paid events)
    path(
        "event-registrations/<int:reg_id>",
        EventRegistrationDetailView.as_view(),
        name="event-registration-detail",
    ),
    # Events: global registration status
    path(
        "events/registration-status",
        RegistrationStatusView.as_view(),
        name="events-registration-status",
    ),
    path(
        "event-registrations/<int:reg_id>/payment/paynow-proof",
        EventRegistrationProofUploadView.as_view(),
        name="event-registration-paynow-proof",
    ),
    path(
        "event-registration-groups/<int:group_id>",
        EventRegistrationGroupDetailView.as_view(),
        name="event-registration-group-detail",
    ),
    path(
        "event-registration-groups/<int:group_id>/payment/paynow-proof",
        EventRegistrationGroupProofUploadView.as_view(),
        name="event-registration-group-paynow-proof",
    ),
    path(
        "event-registrations/<int:reg_id>/payment/paynow-email-check",
        EventRegistrationPayNowEmailCheckView.as_view(),
        name="event-registration-paynow-email-check",
    ),
    path(
        "event-registration-groups/<int:group_id>/payment/paynow-email-check",
        EventRegistrationGroupPayNowEmailCheckView.as_view(),
        name="event-registration-group-paynow-email-check",
    ),
    path(
        "console/users/<int:user_id>/bot-link",
        ConsoleUserBotLinkView.as_view(),
        name="console-user-bot-link",
    ),
    # Console: who did what
    path("console/activity", ConsoleActivityView.as_view(), name="console-activity"),
    # Console: orders, refunds, products and the shop's settings
    path("console/orders", console_shop.ConsoleOrdersView.as_view(), name="console-orders"),
    path("console/orders/email", console_shop.ConsoleOrdersEmailView.as_view(), name="console-orders-email"),
    path("console/orders/<str:number>", console_shop.ConsoleOrderView.as_view(), name="console-order"),
    path("console/orders/<str:number>/status", console_shop.ConsoleOrderStatusView.as_view(), name="console-order-status"),
    path("console/orders/<str:number>/notes", console_shop.ConsoleOrderNotesView.as_view(), name="console-order-notes"),
    path("console/orders/<str:number>/notes/<int:note_id>", console_shop.ConsoleOrderNoteView.as_view(), name="console-order-note"),
    path("console/orders/<str:number>/confirmation", console_shop.ConsoleOrderConfirmationView.as_view(), name="console-order-confirmation"),
    path("console/pending-checkouts", console_shop.ConsolePendingCheckoutsView.as_view(), name="console-pending-checkouts"),
    path("console/pending-checkouts/<int:pending_id>", console_shop.ConsolePendingCheckoutView.as_view(), name="console-pending-checkout"),
    path("console/payments-waiting", console_shop.ConsolePaymentsWaitingView.as_view(), name="console-payments-waiting"),
    path("console/refunds", console_shop.ConsoleRefundsView.as_view(), name="console-refunds"),
    path("console/refunds/<int:refund_id>/decision", console_shop.ConsoleRefundDecisionView.as_view(), name="console-refund-decision"),
    path("console/refunds/<int:refund_id>/paid", console_shop.ConsoleRefundPaidView.as_view(), name="console-refund-paid"),
    path("console/products", console_shop.ConsoleProductsView.as_view(), name="console-products"),
    path("console/products/<int:product_id>", console_shop.ConsoleProductView.as_view(), name="console-product"),
    path("console/faqs", console_shop.ConsoleFAQsView.as_view(), name="console-faqs"),
    path("console/faqs/<int:faq_id>", console_shop.ConsoleFAQView.as_view(), name="console-faq"),
    path("console/shop-settings", console_shop.ConsoleShopSettingsView.as_view(), name="console-shop-settings"),
    # Console: event management
    path(
        "console/event-registrations/<int:reg_id>/verify",
        ConsoleVerifyRegistrationView.as_view(),
        name="console-verify-registration",
    ),
    path(
        "console/event-registration-groups/<int:group_id>/verify",
        ConsoleVerifyGroupView.as_view(),
        name="console-verify-group",
    ),
    path(
        "console/registration-toggle",
        ConsoleRegistrationToggleView.as_view(),
        name="console-registration-toggle",
    ),
    path(
        "console/event-images",
        EventImageView.as_view(),
        name="console-event-images",
    ),
    path(
        "console/event-tags",
        ConsoleEventTagsView.as_view(),
        name="console-event-tags",
    ),
    path(
        "console/event-groups",
        ConsoleEventGroupsView.as_view(),
        name="console-event-groups",
    ),
    path(
        "console/event-groups/<int:group_id>",
        ConsoleEventGroupDetailView.as_view(),
        name="console-event-group-detail",
    ),
    path(
        "console/event-groups/<int:group_id>/participants",
        ConsoleEventGroupParticipantsView.as_view(),
        name="console-event-group-participants",
    ),
    path(
        "console/event-groups/<int:group_id>/participants/<int:ep_id>/extra",
        ConsoleEventGroupExtraFieldView.as_view(),
        name="console-event-group-extra-field",
    ),
    path(
        "console/event-groups/<int:group_id>/participants/<int:ep_id>/checkpoint",
        ConsoleEventGroupCheckpointView.as_view(),
        name="console-event-group-checkpoint",
    ),
    path(
        "console/event-groups/<int:group_id>/regenerate-guide-token",
        ConsoleEventGroupGuideTokenView.as_view(),
        name="console-event-group-guide-token",
    ),
    path(
        "console/event-groups/<int:group_id>/send-followup-email",
        ConsoleEventGroupFollowupEmailView.as_view(),
        name="console-event-group-followup-email",
    ),
    path(
        "console/event-groups/<int:group_id>/followup-emails",
        ConsoleEventGroupFollowupEmailsView.as_view(),
        name="console-event-group-followup-emails",
    ),
    # Console: forms (feedback builder, responses, invites)
    path("console/forms", ConsoleFormsView.as_view(), name="console-forms"),
    path("console/forms/<int:form_id>", ConsoleFormDetailView.as_view(), name="console-form-detail"),
    path(
        "console/forms/<int:form_id>/responses",
        ConsoleFormResponsesView.as_view(),
        name="console-form-responses",
    ),
    path(
        "console/forms/<int:form_id>/responses.csv",
        ConsoleFormResponsesCsvView.as_view(),
        name="console-form-responses-csv",
    ),
    path(
        "console/forms/<int:form_id>/invites",
        ConsoleFormInvitesView.as_view(),
        name="console-form-invites",
    ),
    # The Telegram bot, for a member of staff (signed requests, see BOT_API.md)
    path("bot/actions", bot.CatalogueView.as_view(), name="bot-catalogue"),
    path("bot/lookups/<str:name>", bot.LookupView.as_view(), name="bot-lookup"),
    path("bot/actions/<str:name>/preview", bot.PreviewView.as_view(), name="bot-preview"),
    path("bot/actions/<str:name>/run", bot.RunView.as_view(), name="bot-run"),
    path("bot/undo", bot.UndoView.as_view(), name="bot-undo"),
    # Guide access (no auth — token-gated)
    path(
        "guide/group/<uuid:token>",
        GuideEventGroupView.as_view(),
        name="guide-event-group",
    ),
    path(
        "guide/group/<uuid:token>/participants",
        GuideEventGroupParticipantsView.as_view(),
        name="guide-event-group-participants",
    ),
    path(
        "guide/group/<uuid:token>/participants/<int:ep_id>",
        GuideEventGroupParticipantView.as_view(),
        name="guide-event-group-participant",
    ),
    path(
        "guide/<uuid:token>/event",
        GuideEventView.as_view(),
        name="guide-event",
    ),
    path(
        "guide/<uuid:token>/participants/<int:ep_id>/toggle-attendance",
        GuideToggleAttendanceView.as_view(),
        name="guide-toggle-attendance",
    ),
    path(
        "guide/<uuid:token>/participants/<int:ep_id>/checkpoint",
        GuideCheckpointView.as_view(),
        name="guide-checkpoint",
    ),
    path(
        "guide/<uuid:token>/participants/<int:ep_id>",
        GuideUpdateNotesView.as_view(),
        name="guide-participant",
    ),
    # Routers
    path("", include(router.urls)),
]
