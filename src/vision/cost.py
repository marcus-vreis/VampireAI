"""Custo de mana lido do círculo da carta LEVANTADA, por comparação com exemplares.

O custo é um algarismo dentro de um círculo que a CV já localiza: pela ADR-022 é
pergunta de pixel. Ele vinha do VLM, que com o recorte certo acerta 77 de 102
leituras (18 `None`, 7 erradas, medido em 2026-11-30) e devolve valores
diferentes pra mesma carta. Custo errado vira "jogada ilegal" e turno perdido.

Os exemplares em `templates/cost_digits.json` foram rotulados OLHANDO os
recortes, não pelo modelo. Algarismo que não está lá devolve None e o chamador
fica com o que tinha. Ver ADR-108.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.vision.cards import CostCircle
from src.vision.frame import check_frame

_TEMPLATES = Path(__file__).resolve().parent / "templates" / "cost_digits.json"
_SIDE = 16  # o glifo é normalizado pra 16x16 = 256 bits

# O algarismo é branco sobre o círculo azul e amarelo no pulso magenta. O que o
# separa nas duas fases é a COR, não só o brilho: no pulso o círculo inteiro
# passa de V=190.
_MIN_VALUE = 170
_MAX_WHITE_SATURATION = 90
_YELLOW_HUE = (10, 40)
# Fração do lado: fora deste raio fica a borda dourada da carta e o reflexo.
_DISC_RADIUS = 0.40
_MIN_AREA, _MIN_HEIGHT = 12, 8

# Bits diferentes até o exemplar mais próximo. Medido em 173 círculos da run 12
# deixando de fora TODOS os da mesma carta: com 30, 144 aceitos e 0 errados; com
# 40 entra o primeiro erro. O único "3" do conjunto, sem exemplar, ficou a 38 e
# 47 de um "0": é o caso que este corte precisa recusar.
_MAX_DISTANCE = 30


def glyph_bits(patch: np.ndarray) -> np.ndarray | None:
    """Máscara 16x16 do algarismo num recorte BGR do círculo. None se não há."""
    h, w = patch.shape[:2]
    if h < _MIN_HEIGHT or w < _MIN_HEIGHT:
        return None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    yellow = (hue >= _YELLOW_HUE[0]) & (hue <= _YELLOW_HUE[1])
    mask = ((val > _MIN_VALUE) & ((sat < _MAX_WHITE_SATURATION) | yellow)).astype(np.uint8)
    yy, xx = np.mgrid[:h, :w]
    radius = _DISC_RADIUS * max(h, w)
    mask[(xx - w / 2) ** 2 + (yy - h / 2) ** 2 > radius**2] = 0
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if n < 2:
        return None
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, bw, bh, area = (int(v) for v in stats[i])
    if area < _MIN_AREA or bh < _MIN_HEIGHT:
        return None
    glyph = (labels[y : y + bh, x : x + bw] == i).astype(np.uint8) * 255
    return cv2.resize(glyph, (_SIDE, _SIDE), interpolation=cv2.INTER_AREA) > 127


@lru_cache(maxsize=1)
def _exemplars() -> list[tuple[int, np.ndarray]]:
    raw = json.loads(_TEMPLATES.read_text(encoding="utf-8"))
    out: list[tuple[int, np.ndarray]] = []
    for digit, hexes in raw["digits"].items():
        for hx in hexes:
            bits = np.unpackbits(np.frombuffer(bytes.fromhex(hx), dtype=np.uint8))
            out.append((int(digit), bits.astype(bool)))
    return out


def read_cost(frame: np.ndarray, circle: CostCircle) -> int | None:
    """Custo da carta cujo círculo é `circle`, ou None se o algarismo é desconhecido."""
    check_frame(frame)
    patch = frame[max(0, circle.y) : circle.y + circle.h, max(0, circle.x) : circle.x + circle.w]
    if patch.size == 0:
        return None
    bits = glyph_bits(patch)
    if bits is None:
        return None
    flat = bits.flatten()
    distance, digit = min((int((flat ^ ex).sum()), d) for d, ex in _exemplars())
    return digit if distance <= _MAX_DISTANCE else None
