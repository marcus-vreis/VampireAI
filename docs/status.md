# Status

## Fase atual
**Sensor determinístico, 2026-08-29.** A percepção geométrica saiu do VLM e foi
para OpenCV (`src/vision/`). O modelo ficou com semântica: ler carta nova,
escolher recompensa, decidir a jogada — esta última validada por código.

Meta corrente: **zerar a fase 1**.

## Decisão central
- Estado da tela, contagem de cartas, cursor e navegação: CV, ~19ms, sem alucinar.
- Combate: travessia da mão (não precisa saber o total antes) + cache de carta por
  hash + jogada do VLM validada contra mana e índices.
- Mapa: BFS sobre o minimapa. Sem chamada de modelo.
- Erros não acumulam — cada passo recaptura.

## Concluído

### Fundações (pré-2026-05-01)
- Setup Ollama + Qwen2.5-VL 7B
- Pipeline Python ↔ Ollama via SDK openai
- Detecção de cartas por VLM com prompt cirúrgico

### Sessão 2026-05-01 — esqueleto Fase 1 (mouse-based, depreciado)
- Estrutura inicial do repo, módulos, prompts em PT-BR, schemas, OCR auxiliar, detecção de estado por VLM
- (Mouse + coords de UI — substituído pelo gamepad)

### Sessão 2026-05-03 — contagem robusta + limpeza
- `src/perception.py` — `_count_cards` faz K-vote (default 3) sobre o mesmo crop. `enhance_for_count` aplica contraste+saturação+nitidez antes do VLM. Mesmo realce reaproveitado em `scan_combat_hand`.
- `src/config.py` — `PerceptionConfig` com `count_samples`, `enhance_contrast`, `enhance_saturation`, `enhance_sharpness`. Tudo via env `PERCEPTION_*`.
- `src/prompts/count_cards.txt` — reescrito com 3 passos explícitos (contar / conferir / identificar destacada), exemplos numéricos, instrução de "use null se houver dúvida".
- CLI: `python -m src.perception --frame F --crop hand_area --enhance` salva crop pré-processado em `frames/`.
- Cleanup `src/agent.py` — `import json` no topo (era 3× inline); removido import não usado `MapAction`, `ChestAction`.
- `tests/test_perception_vote.py` — 6 testes pra _vote_count + enhance_for_count. Suíte: 12 passing.
- ADR-019 em `docs/decisions.md`; seção "Multi-amostra para contagem" em `docs/prompts.md`.

### Sessão 2026-05-03 — memória persistente
- `src/memory.py` — implementado `Memory` com accordion: `append(event, state)`, `recent(n)`, `summary()`, `reset()`. Quando `> max_events` (default 40), colapsa eventos antigos via `summarize_fn` (LLM) e mantém os `keep_recent` (default 10) mais novos sob `## Eventos recentes`. Sem LLM, faz fallback concatenando os últimos 20 antigos.
- `src/agent.py` — wireado: registra transição de estado e falhas de percepção em `notes/notes.md`. `summarize_fn` aponta para `ask_vlm` em PT-BR.
- `tests/test_memory.py` — 5 testes (append/recent, accordion sem LLM, accordion com LLM mock, persistência roundtrip, reset). Suíte: 6 passing.

### Sessão 2026-05-03 — memória consumida + chest_card_target + housekeeping
- `src/agent.py` — `_memory_block(memory)` formata resumo accordion + últimos 8 eventos para injeção em prompts. Wireado em `_decide_combat` e `_decide_choice` (level_up, baú). Cada handler agora aceita `memory: Memory | None` e o loop passa via `handler(memory)`. Após cada decisão (combat/level_up/baú), o handler grava o resultado na memória — assim o próximo turno vê a justificativa anterior.
- `src/agent.py::handle_chest` — respeita `data["indice_selecionada"]` quando o estado é `chest_card_target` (a tela de aplicar bônus mostra o cursor sobre o deck do jogador). Fallback continua sendo `len(opcoes) - 1`.
- `src/prompts/chest_card_target.txt` — novo prompt dedicado à tela de "aplicar bônus em qual carta do deck?". Antes esse estado reusava `chest.txt` (que descreve a tela de recompensa), confundindo o VLM. Schema reusa `ChestState` mas força `tipo: "carta"`.
- `src/schemas.py::ChestState` — adicionado `indice_selecionada: int|null`.
- `src/perception.py` — `_PROMPT_BY_STATE[CHEST_CARD_TARGET]` agora aponta para `chest_card_target.txt`.
- `tests/test_input_exec.py` — 6 testes da `navigate_horizontal` + `select_and_confirm` com gamepad mockado.
- `tests/test_agent_memory.py` — 5 testes do `_memory_block` (None, vazio, recentes, cap, com resumo).
- `docs/prompts.md` — removida referência morta a `_reconcile_combat`; adicionada seção "Memória injetada nas decisões".
- `.gitignore` — adicionado (cobre `frames/`, `logs/`, `notes/`, `.env`, `.venv/`, `__pycache__/`, `image*.png` raiz, `teste.py`).
- Suíte: 23 passing.

### Sessão 2026-05-02 — pivot gamepad
- `src/gamepad.py` — wrapper vgamepad (DS4 virtual), primitivas `press`, `tap_left/right`, `confirm`, `cancel`, `turn_left/right`, `walk_*`. CLI `--test` e `--press`.
- `src/input_exec.py` — reescrito como ações de alto nível (`select_and_confirm(steps)`, `walk_forward`, etc.). Removido `click_at`, `click_card_slot`, `BUTTONS`, `HAND_AREA`.
- `src/config.py` — removido `BUTTONS`, `HAND_AREA`, `HAND_CLICK_Y_FRACTION`, `card_slot_center`, `is_coord_set`. Adicionado `GamepadConfig` com timing.
- `src/schemas.py` — adicionados `CardScanFrame`, `CombatAction`, `MapDirection`, `MapAction`, `ChoiceAction`, `ChestAction`. `Card` ganhou `selecionada`. `CombatState` ganhou `indice_selecionada`. `LevelUpOption` ganhou `e_bonus`. `ChestState` reformulado com `tipo` + `opcoes`.
- `src/states.py` — enum expandido: `CHEST_CARD_TARGET`, `BOSS_CHEST`, `STAGE_COMPLETE`, `GAME_COMPLETE`.
- `src/perception.py` — `scan_combat_hand(frame, total)` faz pipeline [print → ← → print → ←...]. Suporte aos novos estados (mapeados para mesmos prompts/schemas onde fizer sentido).
- `src/agent.py` — loop principal completo com handlers por estado. State machine, parse-fail counter, gamepad reset no finally.
- Prompts atualizados: `detect_state.txt` (12 estados), `combat.txt` (selecionada/indice), `map.txt` (pergunta de direção), `level_up.txt` (e_bonus + indice_selecionada), `chest.txt` (tipo: carta/bonus/evolucao/vazio). Novos: `card_scan.txt`, `combat_decide.txt`.
- `requirements.txt` — `vgamepad` substitui `pyautogui`.
- Docs atualizados: `states.md`, `coords.md`, `prompts.md`, `decisions.md`, `status.md`.

### Sessão 2026-08-29 — sensor determinístico (ADR-022 a ADR-027)

**Diagnóstico com evidência, antes de mexer em qualquer código:**
- `hand_area` `(380,460,480,260)` cobria menos da metade do leque real. Num frame
  de 6 cartas cortava a carta da ponta esquerda inteira e fatiava ao meio a
  selecionada — a posição inicial do cursor. `scan_combat_hand` usava o mesmo
  recorte, então a leitura de carta acontecia sobre um pedaço dela. **Causa raiz
  da contagem errada e da piora na leitura.**
- `card_scan.txt` pedia o custo no "canto superior direito"; ele está sempre no
  **esquerdo**.
- Detecção de estado errava nos dois sentidos. De 39 frames que são o mapa, ao
  menos 9 foram rotulados como outra coisa — incluindo um scan de cartas de 4
  passos rodado inteiro em cima do mapa.
- `agent.py` fixava `cursor_after_scan = 0`: com o total inflado, todo índice
  seguinte saía deslocado. Erro que acumulava.
- `llm.py` gravava só `raw_chars`, não a resposta — não havia como medir nada.
- Frames de sessões diferentes tinham geometrias distintas: a captura era um
  retângulo calculado, não a janela real.

**Módulos novos:**
- `src/window.py` — client area via Win32, com fallback pro retângulo de config.
- `src/vision/cards.py` — círculos de custo → contagem, cursor, bbox da carta.
  Cobre azul e magenta (o círculo da selecionada **pulsa** entre os dois) e
  descarta texto azul da descrição exigindo núcleo claro (o algarismo).
- `src/vision/screen.py` — classificação de tela por assinatura de cor.
- `src/vision/minimap.py` — posição, direção e BFS até a fronteira inexplorada.
- `src/vision/hud.py` — mana e HP por OCR, com fallback pro VLM.
- `src/vision/regions.py` — regiões em fração do client area.
- `src/carddb.py` — cache de carta por dHash. Limiar 60/256 bits, medido:
  mesma carta deslocada 1-3px dá 4-36; cartas diferentes, 112-131.
- `src/combat.py` — validação de jogada e regra de reserva.
- `src/label.py` — sessão de captura rotulada → `dataset/`.

**Reescritos:** `perception.py` (travessia + cache), `states.py` (híbrido
CV/VLM), `agent.py` (handlers usando CV, laço de validação da jogada),
`capture.py` (janela real).

**Prompts:** `detect_dialog.txt` e `detect_other.txt` novos (perguntas restritas
ao subgrupo que a CV já isolou). `card_scan.txt` corrigido.

**Medido:** classificação de tela 19ms contra ~1750ms (p50) do VLM. Zero erro em
mapa/combate/diálogo nos 118 frames existentes; os 4 restantes são 2 falhas reais
de captura (janela errada), 1 menu roteado ao VLM e 1 frame de layout antigo.

**Testes:** 61 passando. `tests/test_vision.py`, `test_combat_rules.py`,
`test_carddb.py` novos; `test_perception_vote.py` removido (testava o k-vote da
ADR-019, aposentada).


### Sessão 2026-08-29 (cont.) — navegação com alvo (ADR-028 a ADR-030)

O mapa passou de "explorar fronteira" para **mirar inimigo, depois chefe**, que é
o que a run precisa pra chegar ao fim da fase.

- `src/vision/icons.py` — caveira, chefe e `?` por template matching contra
  sprites recortados de frame real (`src/vision/templates/`). Segmentar por cor
  quase deu certo (os ícones têm tom único, cinza 136), mas as linhas de borda das
  salas usam o mesmo tom e grudam no crânio; abertura morfológica forte o bastante
  pra separá-las parte o crânio ao meio.
- `src/nav.py` — prioridade de alvo: inimigo alcançável mais próximo → chefe →
  fronteira. Segue `jogo.md`: limpar os menores fortalece pro chefe.
- `src/vision/debug.py` — anota um frame com tudo que a CV vê. Nasceu da lição
  mais cara desta sessão: olhar a máscara resolve em uma tentativa o que rodadas
  de ajuste de limiar às cegas não resolvem.
- `minimap.locate` — acha o minimapa por âncora de pergaminho **e exige ≥50% de
  pergaminho na caixa**. Sem essa prova, num frame de combate a arte das cartas
  passava por mapa e um círculo de custo azul virava seta do jogador (bug real,
  encontrado por teste).
- `minimap.read_minimap` — ícones entram na máscara andável. Eram cinza 136,
  abaixo do limiar de piso, então viravam buracos e o BFS não chegava no inimigo.

**Medido:** no frame de referência, 6 inimigos + 1 chefe, conferidos um a um na
imagem. Num frame anterior da mesma run aparecem 7 — o a mais é o inimigo que o
jogador derrotou no intervalo, o que valida a detecção contra a linha do tempo.
Zero minimapa falso em combate nos 118 frames. `find_icons` custa ~55ms; a mesma
pergunta ao VLM custava ~2.4s.

**Escala de template:** varrida em passo de 0.05 entre 0.80 e 1.60, absoluta.
Derivar do tamanho da seta engana — num frame a seta é 19px (razão 1.19) e os
ícones pedem 1.30.

**Testes:** 69 passando (`tests/test_nav.py` novo, 8 testes).


### Sessão 2026-08-29 (cont. 2) — dois modelos + baseline medida (ADR-031, ADR-032)

- `src/config.py::LLMConfig` — `vision_model` e `text_model`, com `pick(has_image)`.
  `TEXT_MODEL` vazio cai no VLM: instalação existente não muda.
- `src/llm.py` — roteamento automático pela presença de imagem; `model=` força um
  específico (usado pelo bench). `--ping` testa os dois e avisa quando `TEXT_MODEL`
  não está configurado.
- `src/bench.py` — comparação de modelos na decisão de combate, com gabarito
  **derivado**: a legalidade de uma jogada é regra que o código já conhece, então
  não precisa de rotulagem humana e roda hoje.
- `.env.example` — documenta a divisão dos dois modelos e o risco de VRAM.
- **Limpeza de config morta:** `PerceptionConfig` (tunable do k-vote, ADR-019
  aposentada), `UI_REGIONS`, `OCR_REGIONS`, `OCR_UPSCALE`, `OCR_THRESHOLD`,
  `is_region_set` — nada disso tinha uso restante. Importava remover: o
  `UI_REGIONS["hand_area"] = (380, 460, 480, 260)` era exatamente a região
  quebrada que causou o bug original, à mão pra ser reusada por engano.

**Baseline do modelo atual** (`qwen2.5vl:7b`, 25 cenários, seed 7):

| parse | legal | regra | mediana |
|---|---|---|---|
| 100% | 92% | 60% | 1.62s |

8% das jogadas são ilegais (o validador intercepta, ao custo de uma repergunta) e
40% divergem da estratégia de custo crescente. É o número a bater.

**Testes:** 74 passando (`tests/test_bench.py` novo, 5 testes).


### Sessão 2026-08-29 (cont. 3) — algarismos aprendidos (ADR-033, ADR-034)

Última chamada de modelo por turno eliminada, e sem depender do Tesseract.

- `src/vision/digits.py` — livro glifo→algarismo com votos, persistido em
  `notes/glyphs.json`. Ordem de leitura: glifo conhecido → Tesseract → modelo.
  O que Tesseract ou modelo respondem é ensinado ao livro, então a chamada some
  depois que cada algarismo aparece duas vezes. Mesmo padrão do `CardDB`.
- **Por que não embarcar templates prontos:** dos frames existentes só dá pra
  colher glifos limpos de 2, 3 e 4 — os demais vieram de capturas desalinhadas e
  estão cortados. Um leitor cobrindo 3 dos 10 algarismos leria 0, 1, 5 e 6 errado
  em silêncio, o que é pior que não ler.
- `find_glyphs` ganhou filtro de **densidade**: no coração, a máscara de texto
  claro pegava o contorno branco do próprio coração, que passava nos filtros de
  tamanho e proporção. Medido: algarismos em 0.52-0.62, contorno em 0.09-0.10.
- `read_hp` passou a funcionar de verdade: agrupa glifos por **linha** usando a
  altura mediana como corte. A versão anterior partia a string de dígitos ao meio
  e só acertava por acidente com contagem par.

**Verificado:** no frame de referência o orbe dá 1 glifo e o coração dá 4 em 2
linhas (61/61). O portão de votos funciona: desconhecido → None, 1 voto → None,
2 votos → lê.

**Testes:** 83 passando (`tests/test_digits.py` novo, 9 testes).


### Sessão 2026-08-29 (cont. 4) — antitravamento e HP na decisão (ADR-035, ADR-036)

Levantamento do que ainda bloqueia zerar a fase 1 apontou o mesmo padrão nos dois
buracos achados: **o agente trava numa tela que nenhum handler cobre.**

`jogo.md` descreve que a evolução de carta abre duas telas de confirmação depois
de escolher as duas cartas. Nelas o `handle_chest` lê `opcoes=[]` e aperta □ em
vez de X — preso pra sempre. Não temos frame de evolução, e nunca teremos frame
de toda tela possível.

- `src/stall.py` — compara assinatura 16x16 entre iterações; tela parada por N
  passos dispara escalonamento X → □ → frente, e aborta se nada destravar.
  Ligado em `agent._step`, antes da percepção (não adianta perceber de novo uma
  tela que não mudou).
- **Limiar medido**, não chutado: tela parada com só animação de fundo fica em
  0.89-1.46; a menor mudança real que precisamos ver (cursor andando uma carta)
  é 4.44; girar no mapa, 17.62. Corte em 2.5. O primeiro palpite foi 4.0, colado
  demais na menor mudança real.
- `HandScan.hp` + `agent._hp_line` — HP entra no prompt de combate, com aviso
  quando cai a 35% ou menos. `read_hp` existia mas nada consumia; sem o dado o
  modelo escolhe dano por padrão mesmo à beira da morte e as cartas de armadura
  nunca são jogadas.

**Testes:** 93 passando (`tests/test_stall.py` novo, 7 testes; 3 novos para HP).


### Sessão 2026-08-29 (cont. 5) — validação contra o jogo aberto (ADR-037 a ADR-041)

Primeira vez que o sensor foi exercitado contra o jogo rodando, em modo de
observação (`python -m src.label --watch`), sem enviar input. Cada rodada de
observação achou defeito que a análise offline não achava.

**Validado ao vivo:**
- `src/window.py` localizou a janela em `x=320 y=191`. O retângulo calculado
  anterior teria errado a posição e deslocado todos os recortes.
- Mana lida corretamente (4) em 24 amostras; HP em (61, 61) depois da correção.
  O modelo é chamado uma vez por algarismo e a CV assume.

**Defeitos encontrados e corrigidos:**
- **Estado `deck`** (ADR-037): a tela "Baralho" passava por combate, porque as
  cartas do deck também têm círculo de custo. O agente tentaria jogar carta ali.
  Invisível nos 118 frames salvos.
- **HUD escurecido** (ADR-038): o jogo escurece o HUD quando um painel abre, e o
  limiar absoluto de brilho perdia TODOS os dígitos do coração. Trocado por Otsu
  com margem medida (faixa segura 0.45-0.60, escolhido 0.55).
- **Chaves de glifo instáveis** (ADR-039): o mesmo dígito produzia mapas de bits
  diferentes. Busca virou vizinho mais próximo; medido: mesmo dígito varia até
  57 bits, dígitos diferentes ficam a 92 no mínimo, corte em 72.
- **HP nunca era lido** (ADR-040): nada ensinava os dígitos do coração. O teste
  unitário não pegava porque ele mesmo ensinava o livro antes de ler.
- **Sleep fixo dominava a latência** (ADR-041): cronometrado contra o jogo, o
  `sleep` de 400ms era 81% do custo de cada passo da travessia. Trocado por
  espera até o cursor sair do lugar. Passo: ~824ms → ~424ms.

**Defeito meu, corrigido:** o replay tentava mockar o gamepad trocando
`agent.input_exec` e não funcionava — `_NUDGE_ACTION` liga as funções no import.
Saiu input real e desconectou o controle no jogo aberto. A trava agora mora em
`gamepad.set_dry_run`, antes do driver.

**Testes:** 111 passando. **GitHub:** branch `sensor-deterministico`, PR #1.


### Sessão 2026-10-19 — estabilização de combate, baús e escolhas (ADR-091 a ADR-095)

Diagnóstico sobre as 4 runs reais (`logs/runs.jsonl`, `logs/llm.jsonl`) e os 39
frames rotulados de `dataset/labels.jsonl`:

- **Recorte de carta invariante ao pulso (`src/vision/cards.py`, ADR-091):**
  `card_bbox` escalava pelo `side` instantâneo do círculo selecionado (29–40px),
  deslocando o dHash em 63–135 bits a cada pulso e fazendo `seek_card` falhar 22/24
  vezes na run 4. Agora usa escala fixa centrada no círculo (`33px` selecionada,
  `24px` normal), zerando a deriva de pulso (`dist = 0` de 29 a 40px).
- **`seek_card` resiliente (`src/perception.py`, ADR-091):** entra na mão via
  `_enter_hand` quando o cursor cai fora do leque após jogar uma carta, tolera
  pequenas variações de OCR no nome (`_NAME_MATCH_RATIO = 0.80`) e desempata cartas
  repetidas pela posição do cursor no leque.
- **Classificação de baú e game over (`src/vision/screen.py`, ADR-092):** `chest`,
  `boss_chest`, `chest_card_target` e `game_over` saíam como `COMBAT` porque mantêm
  o HUD visível sem painel slate. Medido nos 59 frames: as placas bege de turno
  (`_TURN_BUTTON_PRESENT = 0.50`) separam 100% dos frames de combate (0.734–0.997
  contra 0.000), e o botão vermelho inferior (`_CHEST_BUTTON_PRESENT = 0.50`)
  separa 100% das telas de baú/joia (0.801 contra <=0.195).
- **4ª carta de bônus, joias de baú e cursor inicial (`src/vision/cards.py`,
  `src/agent.py`, ADR-093):** `detect_choice_slots` agora detecta a 4ª carta de
  bônus com orbe laranja no level up e as 3 cartas holográficas de joia no baú
  (100% em `offered` e `cursor` nas 16 telas de escolha). Quando o cursor abre fora
  das cartas (`cur is None`), `_choose_and_confirm` move um passo à esquerda
  (`navigate_horizontal(-1)`) sem chutar.
- **Colisão de glifos no HUD (`src/vision/digits.py`, ADR-094):** reduzido
  `_MAX_GLYPH_DISTANCE` de 72 para 46 bits (mesmo dígito <=45, dígitos distintos
  >=49), eliminando a colisão do `3` do orbe com o `6` do coração e o `2` do orbe.
- **Higiene de testes e `label --summary` (`src/label.py`, ADR-095):** isolado
  `RUNS_LOG` nos testes de loop e atualizado `label.summary()` para recalcular
  `_observed` ao vivo sobre os PNGs de `dataset/`.

**Testes:** 325 passando.


### Sessão 2026-11-22 — primeiras runs ao vivo depois da formatação (ADR-096 a ADR-099)

Seis runs contra o jogo aberto, cada correção validada na run seguinte:

- **Boot (`src/agent.py`, ADR-099):** a run abortava no passo 0 no alerta de
  fotossensibilidade (brilho 12.8, `not_game`). Com o foco confirmado pelo
  sistema, a tela escura agora fica para o antitravamento, que aperta X.
- **Posicionamento do cursor (`src/perception.py`, ADR-096):** 14 de 22 jogadas
  falhavam em `seek_card`. O cache errava o mesmo sprite (até 113 bits entre
  turnos), e carta comprada depois da jogada abortava a busca. Agora o modelo lê
  e ensina o cache, a busca segue quando a carta é nova, e o cursor é localizado
  pelo hash **desta mão** (`HandScan.hashes`) antes do nome.
  Run de 40 passos: 8 → 11 cartas, falha 64% → 39% (antes do hash na mão).
- **Direção da seta (`src/vision/minimap.py`, ADR-097):** a seta para cima era
  lida como leste em 52 de 52 frames. Agora usa o 3º momento central.
- **Célula do jogador (`src/vision/minimap.py`, ADR-098):** a caixa escura em
  volta da seta isolava o jogador no BFS.
- **Saída do andar (`src/vision/minimap.py`, `src/nav.py`, ADR-100):** a caixa
  escura é a saída. Agora o agente a detecta, vira para o único lado sem piso e
  anda. Validada em 3 saídas (frames) e **ao vivo**: andar 1/4 → 2/4.
- **Laço de baú (`src/vision/screen.py`, ADR-101):** "Inserir joia" com uma carta
  só passava por combate. HUD sem placas de turno nem mão agora é diálogo.
- **Vaivém no mapa (`src/vision/minimap.py`, ADR-102):** a direção vinha do 1º
  passo de 3px do BFS. Agora vem de onde o caminho sai da célula. Ao vivo, o andar
  2 foi atravessado de ponta a ponta.

**Aberto:** em (63,146), no andar 2/4, o chefe está na célula ao norte e o plano
mira um inimigo comum ATRÁS dele, passando pela célula do chefe. Andar para lá
esbarra num portão de grade. Mecânica a confirmar.
- **Saída do chefe (`src/nav.py`, ADR-103):** sobre a saída sem lado único sem
  piso, segue em frente. Validado ao vivo: chefe do andar 2 morto, andar 3.
- **Cercas invisíveis (`src/agent.py`, `src/vision/minimap.py`, ADR-104):** andar
  sem sair da célula grava uma cerca, e o BFS contorna. Testado com frame real;
  ainda não exercitado ao vivo.

- **Custo ilegível (`src/agent.py`, ADR-105):** carta de custo ilegível é tentada
  antes de encerrar o turno. Ao vivo: 0 turnos encerrados por custo
  desconhecido (eram 2), 13 cartas jogadas em 80 passos (eram 9).

- **Cursor da mão (`src/vision/cards.py`, ADR-106):** o cursor é a carta levantada, não o maior blob. Recorte errado envenenava o `CardDB` e derrubava 43% dos posicionamentos. Cache antigo em backup. Candidato com matiz < 107 (cristal, arte da Armadura) é descartado. Validação ao vivo pendente.
- **Transição (`src/vision/screen.py`, `src/states.py`, ADR-107):** HUD sem mão e sem painel não vai mais ao VLM como diálogo; o agente espera. Eram as telas `shop` no meio do combate. Validação ao vivo pendente.
- **Cache de carta pela arte (`src/vision/cardface.py`, `src/carddb.py`, ADR-109):** a carta levantada é desinclinada e reconhecida pela arte. Offline, na run 12: 13 leituras do modelo para 12 cartas e 0 confusões (o dHash pedia 36 e confundia 3). Validação ao vivo pendente.

**Pendências (2026-11-30):**
- Validar ao vivo a ADR-109 (cache por arte) e contar as chamadas `CardScanFrame` da run.
- Correção do orçamento abaixo: das 89 chamadas sem imagem no log, 51 eram leitura de carta (79s; o log não marca a imagem quando ela vai em memória) e só 27 eram decisão de combate (29s). Planejar o turno numa chamada economizaria pouco.
- Gatti Amari fica fora do cache por ter custo ilegível (`_worth_caching`) e é relida toda vez, duas chamadas por travessia. Com o custo vindo da CV (ADR-108), dá para guardar a identidade sem o custo.
- Validar ao vivo as ADR-106 e ADR-107 (jogo fechado nesta sessão).
- Validar ao vivo a ADR-108 (custo por CV): offline, 144 de 173 lidos e 0
  errados; só há exemplares de 0 a 3, custo 4+ continua vindo do modelo.
- **Orçamento de tempo da run 12 (375s):** modelo 187s (50%: 89 chamadas de
  texto, 24 com imagem); toques de controle ~90s (24%), dos quais ~60s são a
  pausa fixa de 0.25s depois de cada toque. Em 214 de 280 toques de d-pad o
  cursor já tinha andado na primeira captura: a pausa esconde a latência real.
  Experimento pendente (precisa do jogo): pausa zero na travessia, esperando
  duas capturas iguais.
- A Gatti Amari tem um símbolo no lugar do custo, não um algarismo; o VLM leu
  9, 5, 1, 0 e `None`, e a CV devolve None. Falta saber o que o símbolo significa no jogo.

**Testes:** 388 passando.

### Sessão 2026-12-02 — limpeza de lint e testes
- `ruff format` aplicado; SIM108 e UP035 corrigidos. Restam 7 UP042: trocar
  `str, Enum` por `StrEnum` muda o `str()` dos enums de produto.
- Testes novos para `schemas`, `llm.ask_vlm`, `window`, `hud.read_mana` e
  `vision/debug`, sem jogo, GPU nem Ollama.
- Achado não corrigido: `regions.MANA_ORB.to_px()` devolve topo 459 em vez dos
  460 medidos (truncamento de float). Nenhum módulo importa `regions` hoje.

**Testes:** 428 passando; 451 depois de `tests/test_handlers.py`.

### Sessão 2026-12-04 — engenharia sem o jogo (634 testes)
- `tests/conftest.py`: sem `dataset/` a sessão aborta com mensagem clara (antes: 172 pulados em silêncio e 7 quebrando).
- `tests/test_dataset_labels.py`: catraca da CV sobre os 39 rótulos de `labels.jsonl` (veredito, mão, cursor, minimapa, escolha). Pisos = acerto de hoje; suba-os quando a CV melhorar. Lacunas registradas: menu 0/2, mão 6/13, cursor 5/12.
- Lacunas da catraca investigadas frame a frame, olhando cada PNG. **Pisos mantidos**: nenhuma correção de CV melhorou sem regredir outro frame. Rótulos NÃO alterados.
  - Rótulo errado (o frame não mostra o que o rótulo diz; a CV acerta):
    - `20260830T170628062_label_menu` e `20260901T193152929_label_menu`: são o mapa (minimapa, setas, pergaminho). Menu 0/2 vem daqui; já apontado no commit 3595181.
    - `20260901T173049900_label_combat`: é o mapa com um morcego chegando, sem mão. Conta como erro de mão e de cursor.
    - `20260830T170502990_label_combat`: 6 cartas e nenhuma levantada; o rótulo diz 5 e cursor na 1ª.
    - `20260830T170347897_label_combat`: a levantada é a 6ª (Osso); o rótulo diz a 1ª.
    - `20260830T170528772`, `20260901T191119868` e `20260901T191235401` (`_label_combat`): nenhuma carta levantada; os rótulos dizem 1ª, 4ª e 5ª. No `191235401` a mão visível também é 4, não 5.
  - Defeito de CV (rótulo certo), sem correção que não regrida:
    1. Círculo de custo com a metade direita dessaturada (Phiera Der Tuphello, custo 3): saturação mediana 87, abaixo do corte 150 de `_BLUE_LO`. A máscara pega um crescente de 13x22. Perde 1 carta em `170528772` (e em `191235401`). Baixar o corte para 80-130 recupera esse frame mas perde um círculo em `192921058` e `192944062` e muda as escolhas de 20-23 frames: mão 4-5/13.
    2. Selo "FREE" (estrela azul) colado no círculo: vira um blob 39x40 com preenchimento 0.358. Perde a Bíblia em `193006862` e `193033786` (neste, o cursor sai 1ª em vez de 2ª). Separar blobs grandes por erosão de 1px recupera o `193033786` (mão 7/13, cursor 6/12), mas cria círculo falso em outros 14 frames, entre eles `face_varinha_direita` (6 para 7) e três telas de baú; com 2-3px não ganha nada e ainda muda 4-25 frames.
  - Limite conhecido, não defeito: `20260901T194059381` tem 6 cartas, mas os balões "Briga"/"Grátis" cobrem os círculos das duas últimas e a levantada é a última visível. É o caso ambíguo de `hidden_idx`, que só a travessia resolve.
  - Com os rótulos conferidos, a CV erra 5 de 13 mãos (2 por "FREE", 2 pela Phiera, 1 ambígua) e 1 de 12 cursores ("FREE").
- `tests/test_robustez_frames.py`: frames sintéticos e ruído/JPEG leve sobre o dataset.
- ~~Frame todo branco ou ruído vira `COMBAT` em `signature`~~: sai `UNKNOWN` (ADR-110).
- ~~Frame fora de 1280x720 ou em cinza lança `cv2.error` nos detectores~~: `FrameFormatError` com a causa (ADR-111).
- Contagem de cartas oscila com ruído: causa medida, **não corrigida** (só importa se a captura deixar de ser PNG sem perda, `src/capture.py`). Mão, cursor ou círculos visíveis mudam em 9 dos 75 PNG de `dataset/` com ruído gaussiano sigma 2 e em 24 com JPEG q90.
  - Causa: `cards._candidates` é uma cadeia de cortes duros sobre a máscara HSV, e o ruído troca de lado os pixels na borda das faixas de cor. Duas famílias: círculo real perdido (o preenchimento cai para 0.32-0.36, abaixo de `_MIN_FILL` = 0.36, ou o círculo magenta se parte em pedaços < 16px) e blob falso de 16-29px que passa a cumprir os cortes (24 casos nas duas perturbações).
  - O limiar não é o problema sozinho: nos PNG, o maior preenchimento barrado só por ele é 0.358 e o menor aceito 0.376. Qualquer valor nessa folga deixa os 75 frames iguais e não muda a oscilação (medido de 0.360 a 0.375).
  - Pré-filtro antes da máscara muda os próprios PNG: mediana 3x3 baixa a oscilação para 5 (ruído) e 12 (JPEG) mas muda os círculos de 34 dos 75 frames; bilateral, 8 e 15 mudando 30; gaussiano 3x3 piora (16 e 26). Sem correção que preserve os PNG, fica como está.


## Próximo

### Depende de você jogar

1. **Sessão de rotulagem** — `python -m src.label --details`. **Não é o jogo
   todo**: a meta é ~41 frames, com peso em `combat` (12) e `map` (10), e a
   sessão mostra quanto falta a cada captura. Vira suíte de regressão e é o
   conjunto que a comparação entre modelos vai usar.
   As perguntas de detalhe só aparecem em combate, e são duas: quantas cartas na
   mão, e qual está levantada contando **a partir de 1**. Quando nenhuma está
   levantada — o cursor em "Finalizar turno", por exemplo — a resposta é `n`,
   que é gabarito válido e diferente de Enter ("não sei"). Ver ADR-078.
2. **Rodar no jogo** — `python -m src.agent --confirm --iters 10`. Nenhuma run
   aconteceu ainda; toda validação é sobre frames salvos e simulação. **O jogo
   precisa estar em primeiro plano** (ADR-052).
3. **Baú, obstáculo e saída de fase no minimapa** — faltam os sprites. Sem o de
   obstáculo o BFS pode tentar rota bloqueada; sem o de saída, o fim de fase
   depende do quarto degrau da navegação (ADR-059), que anda pro ponto conhecido
   mais distante em vez de mirar a saída.
4. **Confirmar o limiar do estado `deck`** — repousa sobre UMA observação
   (ADR-037), e já causou uma regressão (ADR-049).

### Depende de baixar um modelo

5. **Testar um `TEXT_MODEL` dedicado.** Infraestrutura pronta (ADR-031), baseline
   medida com margem (ADR-057): `legal 92±7%`, `regra 55±13%` em 60 cenários.
   Rodar `python -m src.bench --models qwen2.5vl:7b,candidato --scenarios 60`.
   **Diferença menor que a margem não é diferença.**

### Dá pra fazer agora

6. **Ligar a suíte de regressão ao `dataset/`** — hoje `tests/test_vision.py` usa
   frames rotulados à mão de `frames/`, que é gitignored. Depende do item 1.
7. **Features de aresta no mapa** — bônus e baús encostados em parede são
   desenhados deslocados pra borda da célula (visível nos losangos ao lado das
   caveiras). Hoje entram na área andável mas não são alvos.

### Resolvidos desde a última revisão desta lista

- ~~Testes dos handlers de uma linha~~ — `tests/test_handlers.py` (15 testes): botão
  de cada estado, memória dos handlers de fim e um handler por `GameState`.
- ~~Fluxo de evolução de carta~~ — o estado `notice` (ADR-046) cobre as duas telas
  de confirmação que `jogo.md` descreve. Não precisava de frames, precisava de uma
  saída no prompt.
- ~~Fim de fase devolvendo `None`~~ — ADR-059, testado por simulação (apagar os
  ícones de um mapa real reproduz o estado).
- ~~Popular o livro de glifos~~ — funciona; validado ao vivo lendo mana=4 em 24
  amostras e HP=(61,61) em 6.

## Decisões abertas
- Trocar o VLM de visão: medir antes de baixar. O bench agora declara margem.
- `dataset/` versionado (é a suíte de regressão) vs. peso no repo.

## Bloqueios
- Driver ViGEm Bus precisa ser instalado manualmente no Windows (uma vez). vgamepad não instala sozinho.

## Aprendizados a preservar

### Sobre o jogo
- UI em PT-BR — manter prompts em PT-BR.
- O círculo de custo da carta **selecionada pulsa** entre azul e magenta.
- A carta selecionada sobe e **cobre o círculo da vizinha à direita**.
- Nas telas de escolha a selecionada é a mais **ALTA**, não a maior: cartas de
  bônus trazem um orbe decorativo maior que qualquer círculo de custo.
- Ícones do minimapa são cinza 136, **abaixo** do limiar de piso — precisam ser
  somados à área andável ou viram buracos no BFS.
- O jogo **escurece o HUD inteiro** quando um painel abre.
- O minimapa mostra salas reveladas mas ainda **sem corredor aberto**: 15
  componentes conexas no frame de referência.
- Telas de level up podem ter **4 opções**, não só 3.

### Sobre o modelo
- Qwen2.5-VL 7B alucina nomes "corrigindo" — o prompt força transcrição literal.
  O ruído é inofensivo: a identidade só precisa ser consistente, e o hash do
  `CardDB` não depende do texto.
- **13% das leituras de carta voltam com custo ilegível.** Ampliar a imagem não
  ajuda (ADR-056, resultado negativo). O caminho é outro modelo.
- **Lista fechada de opções num prompt precisa de saída.** Sem ela, "não sei"
  vira resposta errada com cara de certeza — `detect_dialog` sem `notice`
  respondia "level_up" para um painel de aviso.

### Sobre método, que custou caro aprender
- **Olhar a máscara antes de afinar limiar.** Iterar em número às cegas não
  converge; renderizar o overlay resolveu na primeira tentativa.
- **Medir antes de otimizar.** O gargalo da travessia era um `sleep` fixo (81%
  do custo), não a visão computacional (3.3ms).
- **Testar o caminho, não só a peça.** `_hp_line` tinha teste verde e o HP não
  chegava ao prompt.
- **Contar o que entra no prompt.** A memória injetava ~63 mil tokens por
  decisão; ninguém tinha medido em cinco sessões.
- **Declarar a margem de erro.** A baseline do bench foi publicada com n=25 e
  precisão que não tinha; duas execuções idênticas deram 60% e 48%.
- **Observar o jogo rodando acha o que frame salvo não acha** — o estado `deck`,
  o HUD escurecido e a captura pegando a Steam saíram todos daí.
- **Nem toda lacuna de dados precisa esperar por dados.** Apagar ícones de um
  mapa real simulou o fim de fase e expôs uma falha dada como bloqueada.
- **Escrever o primeiro teste de um caminho tem achado bug na primeira leitura.**
  Aconteceu em baú, level up e no loop principal.
- **Refatoração larga sem teste no consumidor gera regressão.** Três correções
  desta sessão foram regressões introduzidas nela mesma.

### Riscos vivos
- Sem `pyautogui.FAILSAFE` global. Mitigado por: gamepad só afeta a janela
  focada, `set_dry_run` corta antes do driver, e `reset()` no `finally`.
- Driver ViGEm Bus precisa ser instalado manualmente no Windows (uma vez).
- `mss` captura uma REGIÃO DA TELA: overlay sempre-no-topo ainda entra no frame.
  O foco (ADR-052) cobre o caso comum, não todos.
