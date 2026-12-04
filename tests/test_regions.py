"""Regiões em fração devem voltar exatamente ao pixel medido em 1280x720."""

import pytest

from src.vision import regions

# Pixels medidos em frames reais (os mesmos passados a `_from_px`).
MEASURED = {
    "hand": (250, 380, 1030, 720),
    "minimap": (705, 512, 1010, 720),
    "mana_orb": (1020, 460, 1140, 580),
    "hp_heart": (150, 455, 265, 570),
    "viewport": (258, 28, 1022, 512),
    "choice_area": (280, 140, 1010, 560),
}


def test_all_registry_is_covered() -> None:
    assert set(regions.ALL) == set(MEASURED)


@pytest.mark.parametrize("name", sorted(MEASURED))
def test_to_px_roundtrips_measured_pixels(name: str) -> None:
    assert regions.ALL[name].to_px() == MEASURED[name]


def test_mana_orb_top_is_460_not_truncated_459() -> None:
    assert regions.MANA_ORB.to_px()[1] == 460
