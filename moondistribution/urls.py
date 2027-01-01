"""URL routes of Moon Distribution."""

from django.urls import path

from . import views

app_name = "moondistribution"

urlpatterns = [
    # Overview with open rounds and history
    path("", views.index, name="index"),
    # "How it works" guide for the corps (all AA languages)
    path("guide/", views.guide, name="guide"),
    path("my-moons/", views.my_moons, name="my_moons"),
    path("round/<int:round_id>/handover/<int:moon_id>/confirm/", views.handover_confirm, name="handover_confirm"),
    # Round details, results and applications
    path("round/<int:round_id>/", views.round_detail, name="round_detail"),
    path("round/<int:round_id>/progress/", views.round_progress, name="round_progress"),
    path("round/<int:round_id>/approve/", views.round_approve, name="round_approve"),
    # Apply / change wishlist for a corp
    path("round/<int:round_id>/apply/<int:corporation_id>/", views.apply, name="apply"),
    # Withdraw an application
    path("round/<int:round_id>/withdraw/<int:corporation_id>/", views.withdraw, name="withdraw"),
    # Officer: manual bonus points per corp
    path("round/<int:round_id>/bonus/", views.bonus_save, name="bonus_save"),
    path("round/<int:round_id>/bonus/<int:bonus_id>/delete/", views.bonus_delete, name="bonus_delete"),
    # Officer: apply on behalf of any alliance corp
    path("round/<int:round_id>/apply-for/", views.officer_apply, name="officer_apply"),
    # Officer: round management
    path("round/new/", views.round_create, name="round_create"),
    path("round/<int:round_id>/edit/", views.round_edit, name="round_edit"),
    path("round/<int:round_id>/open/", views.round_open, name="round_open"),
    path("round/<int:round_id>/close-now/", views.round_close_now, name="round_close_now"),
    path("round/<int:round_id>/redistribute/", views.round_redistribute, name="round_redistribute"),
    path("round/<int:round_id>/delete/", views.round_delete, name="round_delete"),
    # Officer: moons
    path("moons/", views.moons, name="moons"),
    path("moons/new/", views.moon_edit, name="moon_add"),
    path("moons/<int:moon_id>/edit/", views.moon_edit, name="moon_edit"),
    path("moons/<int:moon_id>/delete/", views.moon_delete, name="moon_delete"),
    path("moons/sync/", views.moon_sync, name="moon_sync"),
    # Officer: bulk edit and rarity import (moon scans / aa-moonmining)
    path("moons/bulk/", views.moon_bulk, name="moon_bulk"),
    path("moons/rarity-import/", views.moon_rarity_import, name="moon_rarity_import"),
    # Officer: settings
    path("settings/", views.settings_view, name="settings"),
    # Officer: value of one FAT per fleet type and point values of the manually entered report types
    path("settings/fleet-factor/", views.fleet_factor_save, name="fleet_factor_save"),
    path("settings/fleet-factor/<int:factor_id>/delete/", views.fleet_factor_delete, name="fleet_factor_delete"),
    path("settings/report-type/", views.activity_type_save, name="activity_type_save"),
    path("settings/report-type/<int:type_id>/delete/", views.activity_type_delete, name="activity_type_delete"),
    # Officer: intel / wormhole report entries per corp and round
    path("round/<int:round_id>/reports/", views.activity_save, name="activity_save"),
    path("round/<int:round_id>/reports/<int:entry_id>/delete/", views.activity_delete, name="activity_delete"),
    # officer: alliance corps, probation and exceptions
    # officer: Excel template for corps without Auth access
    path("round/<int:round_id>/export/", views.round_export, name="round_export"),
    path("round/<int:round_id>/import/", views.round_import, name="round_import"),
    path("round/<int:round_id>/pap/", views.round_pap_import, name="round_pap_import"),
    # SIGs: leaders claim moons per round, officers approve and manage SIGs
    path("sigs/", views.sigs, name="sigs"),
    path("sigs/save/", views.sig_save, name="sig_save"),
    path("sigs/<int:sig_id>/toggle/", views.sig_toggle, name="sig_toggle"),
    path("sigs/claim/<int:claim_id>/decide/", views.sig_claim_decide, name="sig_claim_decide"),
    path("round/<int:round_id>/sig/<int:sig_id>/", views.sig_claim, name="sig_claim"),
    path("round/<int:round_id>/sig/<int:sig_id>/approve-all/", views.sig_claims_approve_all, name="sig_claims_approve_all"),
    # Leftover moons: corps ask for moons a round did not distribute, officers approve or reject
    path("round/<int:round_id>/leftover/<int:moon_id>/request/", views.leftover_request, name="leftover_request"),
    path("leftover/<int:claim_id>/decide/", views.leftover_decide, name="leftover_decide"),
    path("corps/", views.corps, name="corps"),
    path("corps/refresh/", views.corps_refresh, name="corps_refresh"),
    path("corps/<int:corporation_id>/exempt/", views.corp_exempt, name="corp_exempt"),
]
