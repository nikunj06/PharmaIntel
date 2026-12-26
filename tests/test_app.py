import pytest
from streamlit.testing.v1 import AppTest

import config
from src.utils import rupees


@pytest.mark.parametrize("page", ["overview", "inventory", "forecasting",
                                  "procurement", "impact", "settings"])
def test_page_renders(page):
    script = f"from src import ui\nui.{page}()"
    app = AppTest.from_string(script, default_timeout=90).run()
    assert not app.exception


def test_optimise_button():
    app = AppTest.from_string("from src import ui\nui.procurement()",
                              default_timeout=90).run()
    app.button[0].click().run()
    assert not app.exception


def test_indian_grouping():
    assert rupees(123456700) == "₹12,34,567"
    assert rupees(-100000) == "-₹1,000"
