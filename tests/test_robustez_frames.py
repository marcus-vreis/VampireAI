"""Robustez da CV: frames degenerados e perturbados nao derrubam nem trocam o veredito.

Duas familias, sem imagem nova (so o que ja esta em `dataset/`):

1. Frames sinteticos do tamanho certo (1280x720): preto e ruido nao podem lancar
   excecao em nenhum detector, e o preto nao pode virar tela de jogo. Branco,
   cinza chapado e ruido saem UNKNOWN, nao COMBAT (ADR-110).
2. Frames reais com ruido gaussiano (sigma 2) ou recompressao JPEG q90: o veredito
   de tela e a direcao da seta do minimapa nao mudam. A CONTAGEM de cartas muda
   (medido: 9 a 28 de 75 frames mudam de contagem), mas isso so importa se a captura
   deixar de ser PNG sem perda, o que nao e o caso (`src/capture.py`). Causa medida
   em `docs/status.md` (sessao 2026-12-04).

3. Frames fora do formato (outro tamanho, tons de cinza, float, None): todo detector
   levanta `FrameFormatError` com a causa, nunca `cv2.error` cru nem leitura
   silenciosa das caixas no lugar errado (ADR-111).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from src.vision import hud
from src.vision.cardface import face_patch
from src.vision.cards import CostCircle, detect_card_slots, detect_choice_slots
from src.vision.cost import read_cost
from src.vision.digits import GlyphBook
from src.vision.frame import FrameFormatError, check_frame
from src.vision.minimap import locate, read_minimap
from src.vision.screen import Verdict, looks_like_game, signature

_DATASET = Path(__file__).resolve().parent.parent / "dataset"
_FRAMES = sorted(_DATASET.glob("*.png")) + sorted((_DATASET / "referencia").glob("*.png"))
_LARGURA, _ALTURA = 1280, 720


def _ids(caminhos: list[Path]) -> list[str]:
    return [c.name[:24] for c in caminhos]


@pytest.fixture
def book(tmp_path: Path) -> GlyphBook:
    return GlyphBook(tmp_path / "glyphs.json")


@pytest.fixture(params=["preto", "ruido"])
def sintetico(request: pytest.FixtureRequest) -> np.ndarray:
    if request.param == "preto":
        return np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    rng = np.random.default_rng(0)
    return rng.integers(0, 256, (_ALTURA, _LARGURA, 3), dtype=np.uint8)


def test_detectores_nao_lancam_em_frame_sintetico(sintetico: np.ndarray, book: GlyphBook):
    signature(sintetico)
    detect_card_slots(sintetico)
    detect_choice_slots(sintetico)
    locate(sintetico)
    read_minimap(sintetico)
    hud.read_mana(sintetico, book)
    hud.read_hp(sintetico, book)


def test_frame_preto_nao_e_tela_de_jogo(book: GlyphBook):
    preto = np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    assert signature(preto).verdict is Verdict.NOT_GAME
    assert detect_card_slots(preto).visible_total == 0
    assert detect_card_slots(preto).selected_idx is None
    assert read_minimap(preto) is None
    assert hud.read_mana(preto, book) is None
    assert hud.read_hp(preto, book) is None


@pytest.mark.parametrize("cor", [255, 128], ids=["branco", "cinza"])
def test_frame_chapado_claro_nao_e_combate(cor: int):
    """Era COMBAT: o cinza > 110 preenche as caixas das placas de turno."""
    chapado = np.full((_ALTURA, _LARGURA, 3), cor, np.uint8)
    assert signature(chapado).verdict is Verdict.UNKNOWN


def test_frame_de_ruido_nao_e_combate():
    rng = np.random.default_rng(0)
    ruido = rng.integers(0, 256, (_ALTURA, _LARGURA, 3), dtype=np.uint8)
    assert signature(ruido).verdict is Verdict.UNKNOWN


def test_guarda_de_tela_aceita_todo_frame_versionado_mesmo_perturbado():
    barrados = [
        f"{caminho.name}:{nome}"
        for caminho in _FRAMES
        for nome, frame in _variantes(cv2.imread(str(caminho)))
        if not looks_like_game(frame)
    ]
    assert not barrados


def _variantes(frame: np.ndarray) -> list[tuple[str, np.ndarray]]:
    return [("png", frame), ("ruido_s2", _ruido(frame)), ("jpeg_q90", _jpeg90(frame))]


def _ruido(frame: np.ndarray) -> np.ndarray:
    rng = np.random.default_rng(0)
    return np.clip(frame.astype(np.int16) + rng.normal(0, 2, frame.shape), 0, 255).astype(np.uint8)


def _jpeg90(frame: np.ndarray) -> np.ndarray:
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _direcao(frame: np.ndarray) -> str | None:
    mm = read_minimap(frame)
    return mm.facing.value if mm else None


@pytest.mark.parametrize("perturba", [_ruido, _jpeg90], ids=["ruido_s2", "jpeg_q90"])
@pytest.mark.parametrize("caminho", _FRAMES, ids=_ids(_FRAMES))
def test_veredito_e_direcao_sobrevivem_a_perturbacao_leve(caminho: Path, perturba):
    frame = cv2.imread(str(caminho))
    assert frame is not None
    perturbado = perturba(frame)
    assert signature(perturbado).verdict is signature(frame).verdict
    assert _direcao(perturbado) == _direcao(frame)


_COMBATE = _DATASET / "20260830T135106101_label_combat.png"
_CIRCULO = CostCircle(x=600, y=400, w=33, h=33)


def _fora_do_formato() -> dict[str, np.ndarray | None]:
    frame = cv2.imread(str(_COMBATE))
    assert frame is not None
    cinza = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return {
        "none": None,
        "cinza_2d": cinza,
        "cinza_1canal": cinza[..., None],
        "bgra": cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA),
        "640x360": cv2.resize(frame, (640, 360)),
        "1920x1080": cv2.resize(frame, (1920, 1080)),
        "1280x800": cv2.copyMakeBorder(frame, 0, 80, 0, 0, cv2.BORDER_CONSTANT),
        "float32": frame.astype(np.float32),
    }


_DETECTORES = {
    "signature": lambda f, _b: signature(f),
    "detect_card_slots": lambda f, _b: detect_card_slots(f),
    "detect_choice_slots": lambda f, _b: detect_choice_slots(f),
    "locate": lambda f, _b: locate(f),
    "read_minimap": lambda f, _b: read_minimap(f),
    "read_mana": hud.read_mana,
    "read_hp": hud.read_hp,
    "read_cost": lambda f, _b: read_cost(f, _CIRCULO),
    "face_patch": lambda f, _b: face_patch(f, _CIRCULO),
}


# O minimapa ancora a busca no pergaminho e le os prints de `jogo.md` (1260-1276 x
# 720-747, `tests/test_nav.py`): so recusa frame que nao contem a caixa de busca.
_ACEITOS = {(d, c) for d in ("locate", "read_minimap") for c in ("1280x800", "1920x1080")}


@pytest.mark.parametrize("detector", sorted(_DETECTORES))
@pytest.mark.parametrize("caso", sorted(_fora_do_formato()))
def test_frame_fora_do_formato_levanta_erro_do_projeto(caso: str, detector: str, book: GlyphBook):
    frame = _fora_do_formato()[caso]
    if (detector, caso) in _ACEITOS:
        _DETECTORES[detector](frame, book)
        return
    with pytest.raises(FrameFormatError, match="720x1280x3"):
        _DETECTORES[detector](frame, book)


def test_mensagem_diz_a_causa():
    frame = cv2.imread(str(_COMBATE))
    with pytest.raises(FrameFormatError, match="tons de cinza"):
        check_frame(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    with pytest.raises(FrameFormatError, match="1280x720"):
        check_frame(cv2.resize(frame, (640, 360)))
    with pytest.raises(FrameFormatError, match="None"):
        check_frame(None)


def test_frame_no_formato_passa_sem_copia():
    frame = cv2.imread(str(_COMBATE))
    assert check_frame(frame) is frame
