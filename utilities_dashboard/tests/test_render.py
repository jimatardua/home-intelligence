from __future__ import annotations

import json
from datetime import date

from utilities_dashboard.render import UTILITY_COLORS, DashboardContext, render_data_json, render_html
from utilities_dashboard.summary import Bar, Line, UtilitySummary
from utilities_dashboard.tests.conftest import local

NOW = local(2026, 12, 11, 9, 30)


def _summary(key="gas", notes=("note",)) -> UtilitySummary:
    return UtilitySummary(
        key=key,
        label="Gas",
        unit="CCF",
        level="ok",
        as_of_text="as of 9:25 am",
        problem=None,
        headline=Line("Yesterday", "5.20 CCF"),
        lines=[Line("Flowing now", "88 ft³/h", note="last 15 min")],
        month=[Line("Dec 1–10", "52.00 CCF")],
        notes=list(notes),
        bars=[Bar(date(2026, 12, 10), 5.2, False), Bar(date(2026, 12, 11), None, False)],
    )


def test_data_json_carries_display_text_and_bars():
    data = json.loads(render_data_json(DashboardContext(NOW, [_summary()])))

    [gas] = data["utilities"]
    assert data["generated_at"] == NOW.isoformat()
    assert gas["color"] == UTILITY_COLORS["gas"]
    assert gas["headline"] == {"label": "Yesterday", "value": "5.20 CCF", "note": None}
    assert gas["lines"][0]["note"] == "last 15 min"
    assert gas["bars"] == [
        {"day": "2026-12-10", "v": 5.2, "partial": False},
        {"day": "2026-12-11", "v": None, "partial": False},
    ]


def test_html_uses_the_shared_nav_theme_and_favicon():
    html = render_html(DashboardContext(NOW, [_summary()]))

    assert "<title>Utilities</title>" in html
    assert '<a href="/utilities/" class="active">Utilities</a>' in html
    assert 'href="favicon.svg"' in html
    assert "themechange" in html
    assert 'rel="manifest"' not in html  # only home_dashboard is installable


def test_initial_data_cannot_close_the_script_tag():
    html = render_html(DashboardContext(NOW, [_summary(notes=("</script><b>x</b>",))]))

    assert "</script><b>" not in html
    assert "<\\/script>" in html


def test_page_renders_with_no_utilities():
    html = render_html(DashboardContext(NOW, []))

    assert '"utilities": []' in html
