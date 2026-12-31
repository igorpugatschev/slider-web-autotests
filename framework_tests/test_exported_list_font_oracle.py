"""Контракт чтения PPTX: подмена семейства и потеря начертания различимы."""
from zipfile import ZipFile

import pytest
from pptx.oxml.ns import nsmap

from tests.ui.test_editor_pptx_text_fidelity import _assert_exported_list


@pytest.mark.parametrize("family,bold,italic", [
    ("DIN 2014", "1", "1"), ("DIN2014-Regular.ttf", "1", "1"),
    ("DIN 2014", "0", "1"), ("DIN 2014", "1", "0"),
])
def test_exported_font_matches_rendered_family_and_selected_styles(tmp_path, family, bold, italic):
    path = tmp_path / "reader-contract.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("ppt/slides/slide1.xml", f"""
          <a:p xmlns:a="{nsmap('a')['a']}">
            <a:pPr><a:buChar char="•"/></a:pPr>
            <a:r><a:rPr b="{bold}" i="{italic}"><a:latin typeface="{family}"/></a:rPr>
            <a:t>Пункт</a:t></a:r></a:p>""")
    if (family, bold, italic) == ("DIN 2014", "1", "1"):
        _assert_exported_list(path, ["Пункт"], 1, ["DIN 2014"])
    else:
        with pytest.raises(AssertionError):
            _assert_exported_list(path, ["Пункт"], 1, ["DIN 2014"])
