import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ipi_persona as P  # noqa: E402

SCHLUESSEL = ['nil', 'hafen', 'steinbruch', 'transport', 'rampe', 'spitze', 'pyramide', 'bauzeit',
              'verwaltung', 'personal', 'arbeiterstadt', 'versorgung', 'werkstatt']


def test_fakten_aus_dem_diorama_vollstaendig():
    assert [k for k, _, _ in P.FAKTEN] == SCHLUESSEL


def test_text_prompt_enthaelt_rolle_regeln_und_wissen():
    s = P.ipi_system('text')
    assert 'Ipi' in s
    assert 'Sklave' in s                       # Regel gegen den Sklaven-Mythos
    assert 'Lehrkraft' in s                    # Notfall-Satz
    assert 'Feuchter Sand ist fester' in s     # Faktentext aus der Infobox „transport“
    assert 'Markdown' in s                     # Text-Modus: keine Formatierung


def test_sprach_prompt_hat_eigenen_zusatz():
    s = P.ipi_system('sprache')
    assert 'vorgelesen' in s
    assert s != P.ipi_system('text')


def test_keine_heutigen_funde_im_wissen():
    s = P.ipi_system('text')
    assert '2013' not in s          # Merer-Fund (steht nur im „Wusstest du?“-Feld, das nicht übernommen wird)
    assert 'Hatnub' not in s


def test_unbekannter_modus():
    with pytest.raises(ValueError):
        P.ipi_system('video')
