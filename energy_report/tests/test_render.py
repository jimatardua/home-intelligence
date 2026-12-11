"""Tests for render.py's chart-series wiring.

Minimal coverage of the new south-side/carport temperature series added
alongside the existing north-side one -- see test_generate_report.py's
module docstring for why this is scoped narrowly rather than backfilling
full coverage of the pre-existing chart code.
"""

from __future__ import annotations

from site_shared import favicon

from datetime import date, datetime, timezone

from energy_report.render import DailyBreakdown, ReportContext, RmpSyncHealth, _chart_series, render_report


def _day(d: date, avg_outdoor_temp_f=None, avg_carport_temp_f=None) -> DailyBreakdown:
    return DailyBreakdown(
        d=d,
        ac_kwh=1.0,
        ev_kwh=0.0,
        other_kwh=2.0,
        onpeak_kwh=1.0,
        offpeak_kwh=2.0,
        hours_present=24,
        hours_expected=24,
        avg_outdoor_temp_f=avg_outdoor_temp_f,
        avg_carport_temp_f=avg_carport_temp_f,
    )


def test_chart_series_includes_south_temperature_alongside_north():
    daily = [
        _day(date(2026, 7, 20), avg_outdoor_temp_f=91.234, avg_carport_temp_f=80.456),
    ]
    series = _chart_series(daily)
    assert series["temp_f"] == [91.2]
    assert series["temp_f_south"] == [80.5]


def test_chart_series_south_temperature_gap_day_is_none_not_zero():
    daily = [
        _day(date(2026, 7, 20), avg_outdoor_temp_f=91.0, avg_carport_temp_f=None),
    ]
    series = _chart_series(daily)
    assert series["temp_f"] == [91.0]
    assert series["temp_f_south"] == [None]


def _minimal_ctx(**overrides) -> ReportContext:
    defaults = dict(
        generated_at=datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc),
        data_as_of=datetime(2026, 8, 8, 11, 0, tzinfo=timezone.utc),
        day_count=5,
        date_range_start=date(2026, 8, 1),
        date_range_end=date(2026, 8, 5),
        hour_coverage_pct=95.0,
        seasons_observed=frozenset({"summer"}),
        maturity_tier="early",
        observed_schedule1_cost=100.0,
        observed_tou_cost=95.0,
        summer_monthly_projection=None,
        summer_annual_projection=None,
        winter_available=False,
        sensitivity_rows=[],
        daily_breakdown=[],
        tariff_effective_date=date(2026, 1, 1),
    )
    defaults.update(overrides)
    return ReportContext(**defaults)


def test_render_report_includes_shared_nav_linking_all_three_pages():
    html = render_report(_minimal_ctx())

    assert 'href="/dashboard/"' in html
    assert 'href="/cigars/"' in html
    assert 'href="/energy-report/" class="active"' in html


def test_render_report_includes_swipe_nav_to_both_neighbors():
    # energy-report used to be the last page; utilities and control follow it now.
    html = render_report(_minimal_ctx())

    assert 'prevHref = "/cigars/"' in html
    assert 'nextHref = "/utilities/"' in html


def test_render_report_excludes_theme_toggle():
    # No manual override anywhere -- the site always follows the OS.
    html = render_report(_minimal_ctx())

    assert 'id="theme-toggle"' not in html
    assert "data-theme-choice" not in html


def test_render_report_includes_shared_theme_css():
    html = render_report(_minimal_ctx())

    assert "@media (prefers-color-scheme: dark)" in html
    assert ':root[data-theme="dark"]' in html


def test_render_report_has_no_pwa_manifest_or_touch_icon_links():
    # energy_report explicitly should not become independently installable
    # -- only home_dashboard gets a manifest link.
    html = render_report(_minimal_ctx())

    assert 'rel="manifest"' not in html
    assert 'rel="apple-touch-icon"' not in html


def test_render_report_chart_instances_are_named_for_theme_redraw():
    html = render_report(_minimal_ctx())

    assert "const disaggChart = new Chart(" in html
    assert "const peakChart = new Chart(" in html
    assert "const tempChart = new Chart(" in html
    assert "document.addEventListener('themechange', applyChartTheme)" in html


def test_render_report_hides_rmp_health_banner_when_healthy():
    html = render_report(_minimal_ctx())

    # The banner's message/fix text is always baked into the static markup
    # (learned live-debugging cigar_dashboard's identical banner) -- the
    # actual signal is the inline display style, not presence of the text.
    assert 'class="health-banner" style="display:none"' in html


def test_render_report_shows_rmp_health_banner_when_stuck():
    ctx = _minimal_ctx(
        rmp_sync_health=RmpSyncHealth(is_problem=True, status="stuck", hours_since_last_sync=60.0)
    )
    html = render_report(ctx)

    assert 'class="health-banner" style="display:flex"' in html
    assert "hasn't succeeded in over 2 days" in html
    assert "Reload" in html


def test_render_report_shows_rmp_health_banner_message_when_stale():
    ctx = _minimal_ctx(
        rmp_sync_health=RmpSyncHealth(is_problem=True, status="stale", hours_since_last_sync=32.0)
    )
    html = render_report(ctx)

    assert 'class="health-banner" style="display:flex"' in html
    assert "No successful RMP sync in 32h" in html


def test_render_report_baked_in_message_is_accurate_when_ok_even_though_hidden():
    # The banner's markup is always present, just display:none-d when
    # healthy -- the baked-in text should still be true, not a leftover
    # "unknown" placeholder, since it's easy to go looking at raw HTML
    # while debugging (learned live while building this feature).
    ctx = _minimal_ctx(
        rmp_sync_health=RmpSyncHealth(is_problem=False, status="ok", hours_since_last_sync=0.1)
    )
    html = render_report(ctx)

    assert 'class="health-banner" style="display:none"' in html
    assert "RMP sync is healthy." in html


# --- cumulative/latest-month KPI toggle -----------------------------------


def test_render_report_includes_both_kpi_panels_with_correct_values():
    html = render_report(
        _minimal_ctx(
            current_month_schedule1_cost=42.0,
            current_month_tou_cost=50.0,
            current_month_label="August 2026",
            current_month_days_observed=5,
            current_month_days_in_calendar_month=31,
        )
    )

    assert "$42.00" in html
    assert "$50.00" in html
    assert "Standard plan (August 2026)" in html
    assert "Time-of-Use (August 2026)" in html
    assert "5 of 31 day(s) observed -- partial month, not scaled" in html


def test_render_report_cumulative_kpi_panel_is_active_by_default_and_month_panel_is_not():
    html = render_report(_minimal_ctx())

    assert 'id="tab-cost-cumulative" data-scope="cost"' in html
    assert 'class="kpi-row tabpanel active" id="tab-cost-cumulative"' in html
    assert 'class="kpi-row tabpanel" id="tab-cost-month"' in html


def test_render_report_kpi_toggle_buttons_present():
    html = render_report(_minimal_ctx())

    assert "onclick=\"setTab('cost','cumulative',this)\">Cumulative</button>" in html
    assert "onclick=\"setTab('cost','month',this)\">Latest month</button>" in html
    # "This month" implies wall-clock-current -- the label must stay
    # honest about possibly showing a lagged month instead (see
    # generate_report.py's _current_month_snapshot docstring).
    assert "This month" not in html


def test_render_report_projection_tabs_still_present_and_independently_scoped():
    # The pre-existing Observed/Monthly/Annual toggle must keep working
    # (and not collide with the new cost-window toggle's ids/scope) after
    # setTab() was generalized to take a scope argument.
    html = render_report(_minimal_ctx())

    assert "onclick=\"setTab('projection','observed',this)\">Observed</button>" in html
    assert "onclick=\"setTab('projection','monthly',this)\">Monthly projection</button>" in html
    assert "onclick=\"setTab('projection','annual',this)\">Annual projection</button>" in html
    assert 'id="tab-projection-observed" class="tabpanel active" data-scope="projection"' in html


def test_render_report_kpi_grid_css_override_present():
    html = render_report(_minimal_ctx())

    assert ".kpi-row.tabpanel.active{display:grid}" in html


def test_render_report_no_data_yet_shows_default_month_label():
    ctx = _minimal_ctx(
        day_count=0,
        date_range_start=None,
        date_range_end=None,
        observed_schedule1_cost=0.0,
        observed_tou_cost=0.0,
        current_month_schedule1_cost=0.0,
        current_month_tou_cost=0.0,
        current_month_label="No data yet",
        current_month_days_observed=0,
        current_month_days_in_calendar_month=0,
    )
    html = render_report(ctx)

    assert "Standard plan (No data yet)" in html
    assert "0 of 0 day(s) observed -- partial month, not scaled" in html


def test_render_report_setTab_is_scoped_not_global():
    html = render_report(_minimal_ctx())

    assert "function setTab(scope, name, btn)" in html
    assert "btn.closest('.tabs')" in html
    assert "data-scope=\"' + scope + '\"" in html


def test_render_report_links_the_shared_favicon():
    html = render_report(_minimal_ctx())

    assert 'rel="icon"' in html
    assert favicon.render_favicon_links() in html
