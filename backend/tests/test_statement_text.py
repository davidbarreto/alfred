import pytest

from app.shared.utils.statement_text import same_merchant


@pytest.mark.parametrize("left, right", [
    ("COMPRA 4681 SAMPLE 4456-901 MATO CONT", "COMPRA 4681 SAMPLE 4456901 MATOSINHO"),
    ("COMPRA 4681 SAMPLE SHOP 789-CENTRAL CONT", "COMPRA 4681 SAMPLE SHOP 789CENTRAL CONT"),
    ("COMPRA 4681 SAMPLE SHOP.   TOWN        CONT", "COMPRA 4681 SAMPLE SHOP TOWN CONT"),
    ("COMPRA 4681 Sample Shop", "COMPRA 4681 SAMPLE SHOP"),
])
def test_same_merchant_across_export_spellings(left, right):
    assert same_merchant(left, right)
    assert same_merchant(right, left)


@pytest.mark.parametrize("left, right", [
    ("COMPRA 4681 SAMPLE SHOP A", "COMPRA 4681 SAMPLE SHOP B"),
    ("COMPRA 4681", "COMPRA 4681 SAMPLE SHOP"),
    ("COMPRA 4681 SAMPLE SHOP", "COMPRA 4681 SAMPLE SHOP (00001/2)"),
])
def test_different_merchants_and_installment_rows_do_not_match(left, right):
    assert not same_merchant(left, right)
    assert not same_merchant(right, left)
