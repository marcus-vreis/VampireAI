"""Localização da janela do jogo, com o Win32 substituído.

Só as chamadas ao sistema são falsas; a escolha da janela, o fallback e a
decisão de visibilidade são os de verdade. Roda também no Linux da CI.
"""

from __future__ import annotations

from unittest import mock

import pytest

from src import window
from src.config import WINDOW, WindowRect
from src.window import WindowLookup, find_game_window, game_is_visible

JOGO = 42
OUTRA = 7


def procurar(janelas: list[tuple[int, str]], rects: dict[int, WindowRect], ativa: int = 0):
    u32 = mock.Mock()
    u32.GetForegroundWindow.return_value = ativa
    with (
        mock.patch.object(window, "_user32", return_value=u32),
        mock.patch.object(window, "_iter_top_level", return_value=janelas),
        mock.patch.object(window, "_client_rect_on_screen", side_effect=lambda _, h: rects[h]),
    ):
        return find_game_window()


@pytest.mark.parametrize(("ativa", "em_primeiro_plano"), [(JOGO, True), (OUTRA, False)])
def test_acha_o_jogo_pelo_titulo_e_informa_o_foco(ativa: int, em_primeiro_plano: bool):
    rect = WindowRect(10, 20, 1280, 720)

    achado = procurar([(OUTRA, "Steam"), (JOGO, "VAMPIRE CRAWLERS")], {JOGO: rect}, ativa)

    assert achado == WindowLookup(rect, "win32", em_primeiro_plano, JOGO)


def test_janela_sem_area_e_ignorada():
    """Minimizada, a janela existe mas não tem client area pra capturar."""
    titulos = [(OUTRA, "Vampire Crawlers"), (JOGO, "Vampire Crawlers")]
    rects = {OUTRA: WindowRect(0, 0, 0, 0), JOGO: WindowRect(5, 5, 1280, 720)}

    assert procurar(titulos, rects).hwnd == JOGO


def test_sem_a_janela_cai_no_retangulo_de_config():
    achado = procurar([(OUTRA, "Steam")], {})

    assert (achado.source, achado.rect, achado.hwnd) == ("config", WINDOW, 0)


def test_sem_win32_cai_no_retangulo_de_config():
    with mock.patch.object(window, "_user32", side_effect=RuntimeError("fora do Windows")):
        achado = find_game_window()

    assert (achado.source, achado.rect) == ("config", WINDOW)


def visivel(topo_em) -> bool | None:
    """`topo_em(x, y)` diz qual janela o sistema vê no topo daquele ponto."""
    u32 = mock.Mock()
    u32.WindowFromPoint.side_effect = lambda p: topo_em(p.x, p.y)
    u32.GetAncestor.side_effect = lambda hwnd, _: hwnd
    lookup = WindowLookup(WindowRect(100, 200, 1280, 720), "win32", False, JOGO)
    with mock.patch.object(window, "_user32", return_value=u32):
        return game_is_visible(lookup)


def test_visivel_quando_o_jogo_e_o_topo_em_todos_os_pontos():
    def topo(x: int, y: int) -> int:
        dentro = 100 <= x < 100 + 1280 and 200 <= y < 200 + 720
        return JOGO if dentro else OUTRA

    assert visivel(topo) is True


def test_balao_num_canto_ja_reprova():
    """O centro sozinho não basta: uma notificação cobriria parte do frame."""

    def topo(x: int, y: int) -> int:
        return OUTRA if x > 1000 and y > 700 else JOGO

    assert visivel(topo) is False


def test_ponto_sem_janela_nenhuma_reprova():
    assert visivel(lambda x, y: 0) is False


def test_sem_janela_localizada_a_visibilidade_e_desconhecida():
    assert game_is_visible(WindowLookup(WINDOW, "config")) is None
