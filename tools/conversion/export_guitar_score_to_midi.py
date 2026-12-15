#!/usr/bin/env python3
"""
mscz_to_midi.py

Conversor nativo de partituras do MuseScore Studio 4.7 (.mscz / .mscx) para
MIDI articulado (.mid) otimizado para Sforzando (Metal GTX e bibliotecas SFZ
similares) no Tracktion Waveform.

Uso:
    python3 mscz_to_midi.py entrada.mscz mapeamento.txt saida.mid [--staff 1] [--seed 42]
    python3 mscz_to_midi.py entrada.mscx  mapeamento.txt saida.mid [--staff 1] [--seed 42]

Versão 2.0 – recursos completos:
  • Mapeamento de todas as articulações do Metal-GTX (Sustain, Palm Mute,
    Dead Notes, Harmonics, Slides, Legato/HO/PO, FX e Bends)
  • Alternância de palhetada Down / Up / Alt
  • Parser avançado de Notações do MuseScore 4 no .mscx:
      - Estado persistente via StaffText / PlayTechAnnotation: "surdina" -> Palm Mute, "abrir" -> Sustain
      - GuitarBend em notas normais e grace notes (pre-bends e release bends)
      - Vibrato (Spanner type="Vibrato", Trills, ornamentos ~, mordent, prall)
      - Articulações '+' (stringsMute/stopped/plus/brassMuteClosed) -> Palm Mute percussivo curto (45% dur)
      - Staccato ('.') -> 40-50% dur e palhetada alternada seca
      - Acento ('>') -> Boost de velocity (+15 a +25) e downstroke forçado
      - Head 'cross' -> Dead notes / fret noise (mute_fret_*)
      - Glissando -> Slide keyswitch ou rampa contínua de pitchwheel
  • Função mecânica de vibrato e bend em alta resolução (10-15 ms):
      - Onset delay natural de ~150 ms para preservar o ataque da palhetada
      - Modulação senoidal 5.0 - 6.5 Hz com amplitude em cents proporcional à dinâmica
      - CC1 proporcional e reset estrito para 0 no Note Off
  • ExpressiveArticulationEngine: inferência musical simbólica modular
"""

import argparse
import io
import math
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
import mido

# Importação condicional para biblioteca simbólica caso disponível
try:
    import pretty_midi
    HAS_PRETTY_MIDI = True
except ImportError:
    HAS_PRETTY_MIDI = False

try:
    import partitura
    HAS_PARTITURA = True
except ImportError:
    HAS_PARTITURA = False


# ---------------------------------------------------------------------------
# Constantes globais
# ---------------------------------------------------------------------------
TICKS_PER_BEAT = 480          # PPQN padrão
KEYSWITCH_LEAD_TICKS = 8      # antecipação do keyswitch (5-10 ticks)
KEYSWITCH_DURATION_TICKS = 6  # duração do keyswitch (termina antes da nota alvo)
KEYSWITCH_VELOCITY = 20       # velocity do keyswitch
SAFETY_GAP_TICKS = 3          # separação mínima entre note_off e próximo note_on do mesmo pitch
DEFAULT_PBR_SEMITONES = 2     # alcance padrão SFZ (±2 semitons = ±8192)
DEFAULT_BPM = 120.0

# Vibrato mecânico (parâmetros de áudio de alta precisão)
VIBRATO_ONSET_MS     = 150.0  # ~150 ms de delay natural antes do início da oscilação
VIBRATO_ATTACK_MS    = 120.0  # ~120 ms de rampa suave de amplitude
VIBRATO_FREQ_MIN_HZ  = 5.0    # frequência mínima da oscilação
VIBRATO_FREQ_MAX_HZ  = 6.5    # frequência máxima da oscilação
VIBRATO_AMP_MIN_CENTS = 35.0  # amplitude mínima em cents (~0.35 semitom)
VIBRATO_AMP_MAX_CENTS = 75.0  # amplitude máxima em cents (~0.75 semitom)
VIBRATO_UPDATE_MS    = 12.0   # passo de atualização de pitchwheel (10-15 ms)

# Glissando
GLISS_STEP_TICKS     = 24     # passo de interpolação do glissando

# Mapeamento de durationType -> fração de semínima
DURATION_TYPE_BEATS: Dict[str, float] = {
    "measure":   None,   # preenchido dinamicamente
    "whole":     4.0,
    "half":      2.0,
    "quarter":   1.0,
    "eighth":    0.5,
    "16th":      0.25,
    "32nd":      0.125,
    "64th":      0.0625,
}

STEP_TO_SEMITONE: Dict[str, int] = {
    "C": 0, "D": 2, "E": 4, "F": 5,
    "G": 7, "A": 9, "B": 11,
}

# Sinônimos de texto livre → chave canônica
TEXT_SYNONYMS: Dict[str, str] = {
    # Palm Mute (surdina em PT-BR)
    "surdina": "mute_down",
    "pm": "mute_down", "p_m": "mute_down",
    "palm_mute": "mute_down", "palmmute": "mute_down",
    # Retorno ao sustain normal (abrir em PT-BR)
    "abrir": "__open__",
    "open": "__open__", "let_ring": "__open__",
    "ord": "__open__", "normal": "__open__",
    "nat": "__open__", "natural": "__open__",
    # Harmônicos
    "pinch": "pinch_harmonics", "pinch_harmonic": "pinch_harmonics",
    "pinch_harmonics": "pinch_harmonics",
    "ah": "pinch_harmonics", "a_h": "pinch_harmonics",
    "artificial_harmonic": "pinch_harmonics",
    "artificial_harmonics": "pinch_harmonics",
    "nh": "natural_harmonics", "n_h": "natural_harmonics",
    "natural_harmonic": "natural_harmonics",
    "natural_harmonics": "natural_harmonics",
    "harm": "natural_harmonics", "harmonic": "natural_harmonics",
    # Dead notes / Fret noise
    "dead": "mute_fret_down", "dead_note": "mute_fret_down",
    "ghost": "mute_fret_down", "ghost_note": "mute_fret_down",
    "mute_fret": "mute_fret_down", "x": "mute_fret_down",
    # FX especiais
    "pick_scrape": "pick_scratch", "pick_scratch": "pick_scratch",
    "scrape": "pick_scratch", "scratch": "pick_scratch",
    "dive_bomb": "slide_fx_down", "divebomb": "slide_fx_down",
    "dive": "slide_fx_down", "slide_fx_down": "slide_fx_down",
    "slide_fx_up": "slide_fx_up", "rise": "slide_fx_up",
    "slide_fx_wow": "slide_fx_wow", "wow": "slide_fx_wow",
    "chromatic_run": "chromatic_run", "chromatic": "chromatic_run",
    "unison_bend_auto": "unison_bend_auto",
    "unison_auto": "unison_bend_auto",
    "unison_bend": "unison_bend_auto",
    "unison_bend_manual": "unison_bend_manual",
    "unison_manual": "unison_bend_manual",
    "portament": "portament", "portamento": "portament",
    # Legato / slides
    "hammer": "hammer_on", "hammer_on": "hammer_on", "ho": "hammer_on",
    "pull": "pull_off", "pull_off": "pull_off", "po": "pull_off",
    "slide_up": "slide_up", "slide_down": "slide_down",
    "slide_in": "slide_in", "slide_out": "slide_out",
    "brush_down": "brush_down", "brush_up": "brush_up",
    "strum_down": "brush_down", "strum_up": "brush_up",
    # Bends
    "bend_ht": "bending_ht", "bending_ht": "bending_ht",
    "bend_wt": "bending_wt", "bending_wt": "bending_wt",
    "bend_1ht": "bending_1ht", "bending_1ht": "bending_1ht",
    # Expressão
    "fade_in": "fade_in", "volume_swell": "volume_swell",
}

DYNAMICS_VELOCITY_MAP: Dict[str, int] = {
    "ppp": 48, "pp": 62, "p": 76, "mp": 90,
    "mf": 102, "f": 112, "ff": 120, "fff": 126,
}


# ---------------------------------------------------------------------------
# Utilitários XML
# ---------------------------------------------------------------------------

def _text(el: Optional[ET.Element], default: str = "") -> str:
    if el is None:
        return default
    txt = "".join(el.itertext()).strip()
    return txt if txt else default


def normalize_text(raw: str) -> str:
    """Normaliza texto livre removendo tags HTML, espaços e pontuação."""
    cleaned = re.sub(r"<[^>]+>", "", raw)  # remove tags HTML como <b>, <font>
    cleaned = cleaned.strip().lower()
    cleaned = re.sub(r"[\s\-\./]+", "_", cleaned)
    cleaned = re.sub(r"[^a-z0-9_]", "", cleaned)
    return re.sub(r"_+", "_", cleaned).strip("_")


# ---------------------------------------------------------------------------
# Carregamento do mapeamento .txt (SFZ Metal-GTX)
# ---------------------------------------------------------------------------

def parse_midi_note_value(raw_val: str) -> Optional[int]:
    """Converte valor do .txt para nota MIDI. None se vazio ou inválido."""
    val = raw_val.strip()
    if not val:
        return None
    if re.fullmatch(r"-?\d+", val):
        num = int(val)
        return num if 0 <= num <= 127 else None
    m = re.fullmatch(r"([A-Ga-g])([#b]?)(-?\d+)", val)
    if m:
        step = m.group(1).upper()
        acc  = m.group(2)
        oct_ = int(m.group(3))
        semi = STEP_TO_SEMITONE[step] + (1 if acc == "#" else -1 if acc == "b" else 0)
        midi = (oct_ + 1) * 12 + semi
        return midi if 0 <= midi <= 127 else None
    return None


def load_mapping(path: str) -> Dict[str, Optional[int]]:
    """Lê arquivo .txt (chave = valor_midi). Ignora # e campos vazios."""
    mapping: Dict[str, Optional[int]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            no_comment = line.split("#", 1)[0].strip()
            if not no_comment or "=" not in no_comment:
                continue
            key, val = no_comment.split("=", 1)
            norm_key = normalize_text(key)
            if norm_key:
                mapping[norm_key] = parse_midi_note_value(val)
    return mapping


def get_keyswitch(mapping: Dict[str, Optional[int]], key: Optional[str]) -> Optional[int]:
    if not key:
        return None
    val = mapping.get(key)
    return val if isinstance(val, int) else None


def resolve_picking_key(
    mapping: Dict[str, Optional[int]],
    family: str,
    pick_dir: str,
    alt_counter: int = 0,
) -> Optional[str]:
    """
    Resolve a chave de keyswitch baseada na família (sus, mute, mute_fret, brush)
    e direção de palhetada (down, up, alt).
    """
    # Alternância musical: se alt_counter indica tercina ou passagem alternada
    if alt_counter % 3 == 2 and get_keyswitch(mapping, f"{family}_alt") is not None:
        chosen = "alt"
    else:
        chosen = pick_dir

    for d in [chosen, pick_dir, "down", "up", "alt"]:
        key = f"{family}_{d}"
        if get_keyswitch(mapping, key) is not None:
            return key
    return None


def open_mscx_tree(path: str) -> ET.ElementTree:
    """Abre .mscx diretamente ou extrai de .mscz (zip)."""
    if path.lower().endswith(".mscz"):
        with zipfile.ZipFile(path, "r") as z:
            names = z.namelist()
            mscx_names = [n for n in names if n.endswith(".mscx")]
            if not mscx_names:
                raise FileNotFoundError("Nenhum .mscx dentro do .mscz.")
            with z.open(mscx_names[0]) as f:
                return ET.parse(io.BytesIO(f.read()))
    else:
        return ET.parse(path)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class BendPoint:
    """Ponto de bend legado do MuseScore (<Bend><point time pitch vibrato/>)."""
    time: int        # 0-100 (percentual da duração da nota)
    pitch: float     # semitons (já convertidos de centésimos)
    vibrato: int = 0


@dataclass
class GuitarBendInfo:
    """Informação de GuitarBend (MS4 spanner) associada a uma nota."""
    bend_type: int          # 0 = bend up, 1 = release bend / pre-bend
    start_time_frac: float  # bendStartTimeFactor (0.0–1.0)
    end_time_frac: float    # bendEndTimeFactor   (0.0–1.0)
    is_start: bool          # nota de origem do bend
    is_end: bool            # nota de destino do bend
    is_grace: bool = False  # se está em uma grace note (appoggiatura/acciaccatura)
    target_pitch: Optional[int] = None  # pitch MIDI da nota de destino
    bend_semitones: float = 2.0         # extensão do bend em semitons
    origin_dur: int = 0                 # duração da nota de origem até o destino
    extended_end_tick: int = 0          # tick final da nota somada


@dataclass
class NoteEvent:
    pitch: int
    start_tick: int
    end_tick: int
    beat_pos: float       # posição em beats dentro do compasso
    voice: int
    measure_idx: int = 0
    # Articulações
    palm_mute: bool = False
    dead_note: bool = False
    harmonic_type: Optional[str] = None      # "natural" | "pinch"
    hammer_on: bool = False                  # nota de destino do HO
    pull_off: bool = False                   # nota de destino do PO
    slur: bool = False                       # dentro de slur
    let_ring: bool = False                   # let ring spanner ativo
    slide_in_up: bool = False
    slide_in_down: bool = False
    slide_out_up: bool = False
    slide_out_down: bool = False
    vibrato_spanner: bool = False
    accent: bool = False
    staccato: bool = False
    tenuto: bool = False
    marcato: bool = False
    is_grace_note: bool = False              # appoggiatura / acciaccatura
    # Continuidade GuitarBend
    is_bend_origin: bool = False
    is_bend_target: bool = False
    # Bend legado (<Bend><point>)
    bend_points: List[BendPoint] = field(default_factory=list)
    # GuitarBend MS4 spanner
    guitar_bend: Optional[GuitarBendInfo] = None
    # Glissando
    glissando_start: bool = False
    glissando_end: bool = False
    gliss_target_pitch: Optional[int] = None
    # Chord
    is_chord: bool = False
    chord_group_id: int = 0
    # Ties
    tie_start: bool = False
    tie_stop: bool = False
    # Textos livres vinculados
    custom_words_keys: List[str] = field(default_factory=list)
    dynamic_base_vel: Optional[int] = None
    # Picking explícito
    pick_dir_explicit: Optional[str] = None  # "down" | "up"
    slide_legato: bool = False


@dataclass
class TempoEvent:
    tick: int
    bpm: float


@dataclass
class TimeSigEvent:
    tick: int
    numerator: int
    denominator: int


@dataclass
class MidiScheduledEvent:
    tick: int
    priority: int   # menor = primeiro no mesmo tick
    msg: "mido.Message | mido.MetaMessage"


# ---------------------------------------------------------------------------
# Cálculo de ticks a partir de durationType + dots + tuplet
# ---------------------------------------------------------------------------

def duration_to_ticks(
    dtype: str,
    dots: int,
    tuplet_actual: int,
    tuplet_normal: int,
    measure_ticks: int,
) -> int:
    """Converte durationType do MuseScore para ticks absolutos (480 PPQN)."""
    if dtype == "measure":
        base_ticks = measure_ticks
    else:
        beats = DURATION_TYPE_BEATS.get(dtype)
        if beats is None:
            beats = 1.0
        base_ticks = int(round(beats * TICKS_PER_BEAT))

    # Pontinhos
    dot_add = base_ticks
    total = base_ticks
    for _ in range(dots):
        dot_add = dot_add // 2
        total += dot_add

    # Tuplet
    if tuplet_actual > 0 and tuplet_normal > 0 and tuplet_actual != tuplet_normal:
        total = int(round(total * tuplet_normal / tuplet_actual))

    return max(1, total)


# ---------------------------------------------------------------------------
# Parser principal do .mscx (MuseScore 4)
# ---------------------------------------------------------------------------

class MscxParser:
    """Lê o XML nativo do MuseScore 4 e extrai eventos musicais."""

    def __init__(self, tree: ET.ElementTree, staff_num: int, mapping: Dict[str, Optional[int]]):
        self.root = tree.getroot()
        self.staff_num = staff_num
        self.mapping = mapping

        self.notes: List[NoteEvent] = []
        self.tempo_events: List[TempoEvent] = []
        self.time_sig_events: List[TimeSigEvent] = []
        self.total_score_ticks: int = 0
        self.total_measures: int = 0

        # Estado global de spans contínuos
        self._palm_mute_active = False
        self._let_ring_active = False
        self._vibrato_active = False
        self._slur_active = False
        self._ho_po_active = False
        self._glissando_active = False
        self._current_dynamic_vel: Optional[int] = None
        self._chord_counter = 0

        # Stacking de tuplets: lista de (actual, normal)
        self._tuplet_stack: List[Tuple[int, int]] = []

    def parse(self) -> Tuple[List[NoteEvent], List[TempoEvent], List[TimeSigEvent]]:
        """Percorre Score > Staff[n] > Measure > * e extrai tudo."""
        score_el = self.root.find("Score")
        if score_el is None:
            score_el = self.root

        measure_staves = [s for s in score_el.findall("Staff") if s.find("Measure") is not None]
        if not measure_staves:
            measure_staves = [s for s in score_el.findall("Part/Staff") if s.find("Measure") is not None]

        if not measure_staves:
            raise ValueError("Nenhum <Staff> com <Measure> encontrado no arquivo.")

        idx = self.staff_num - 1
        if idx < 0 or idx >= len(measure_staves):
            raise ValueError(
                f"Staff {self.staff_num} não encontrado. Disponíveis: 1–{len(measure_staves)}."
            )
        target_staff = measure_staves[idx]

        current_tick = 0
        current_beats = 4
        current_beat_type = 4
        total_measures = 0

        for measure_el in target_staff.findall("Measure"):
            total_measures += 1
            m_ticks = int(round(current_beats * (4.0 / current_beat_type) * TICKS_PER_BEAT))
            current_tick, current_beats, current_beat_type = self._parse_measure(
                measure_el, current_tick, current_beats, current_beat_type, m_ticks
            )

        self.total_measures = total_measures
        self.total_score_ticks = current_tick
        self.notes = _merge_tied_notes(self.notes)
        return self.notes, self.tempo_events, self.time_sig_events

    def _handle_tempo_element(self, el: ET.Element, cursor: int) -> None:
        """Extrai BPM de um elemento <Tempo>."""
        bpm_el = el.find("tempo")
        if bpm_el is not None and bpm_el.text:
            try:
                hz = float(bpm_el.text.strip())
                bpm = hz * 60.0
                if bpm > 0:
                    self.tempo_events.append(TempoEvent(tick=cursor, bpm=bpm))
            except ValueError:
                pass

    def _parse_measure(
        self,
        measure_el: ET.Element,
        measure_start: int,
        cur_beats: int,
        cur_beat_type: int,
        measure_ticks: int,
    ) -> Tuple[int, int, int]:
        cursor = measure_start
        last_chord_start = measure_start
        self._tuplet_stack = []

        pending_texts: Dict[int, List[str]] = {}

        # Detecção de TimeSig antecipada (inclusive dentro de voice) para calibração exata de measure_ticks
        ts_el = measure_el.find(".//TimeSig")
        if ts_el is not None:
            sig_n = ts_el.find("sigN")
            sig_d = ts_el.find("sigD")
            if sig_n is not None and sig_d is not None:
                try:
                    cur_beats = int(_text(sig_n))
                    cur_beat_type = int(_text(sig_d))
                    measure_ticks = int(round(cur_beats * (4.0 / cur_beat_type) * TICKS_PER_BEAT))
                    self.time_sig_events.append(
                        TimeSigEvent(tick=measure_start, numerator=cur_beats, denominator=cur_beat_type)
                    )
                except (ValueError, ZeroDivisionError):
                    pass

        len_str = measure_el.attrib.get("len", "").strip()
        if not len_str:
            len_el = measure_el.find("len")
            if len_el is not None and len_el.text:
                len_str = len_el.text.strip()
        if len_str:
            try:
                parts = len_str.split("/")
                num, den = int(parts[0]), int(parts[1])
                measure_ticks = int(round(num * (4.0 / den) * TICKS_PER_BEAT))
            except Exception:
                pass

        voice_idx = 0
        for child in measure_el:
            tag = child.tag

            if tag == "Tempo":
                self._handle_tempo_element(child, cursor)

            elif tag == "TimeSig":
                pass  # Já processado acima no início do compasso

            elif tag == "irregular":
                pass  # Já processado acima

            elif tag == "Tuplet":
                actual_el = child.find("actualNotes")
                normal_el = child.find("normalNotes")
                try:
                    actual = int(_text(actual_el)) if actual_el is not None else 0
                    normal = int(_text(normal_el)) if normal_el is not None else 0
                    if actual > 0 and normal > 0:
                        self._tuplet_stack.append((actual, normal))
                except ValueError:
                    pass

            elif tag == "endTuplet":
                if self._tuplet_stack:
                    self._tuplet_stack.pop()

            elif tag == "Spanner":
                self._handle_spanner(child, cursor)

            elif tag in ("PlayTechAnnotation", "StaffText", "Expression", "SystemText"):
                text_el = child.find("text")
                raw = _text(text_el) if text_el is not None else _text(child)
                if not raw and tag == "PlayTechAnnotation":
                    pt_el = child.find("playTechType")
                    raw = _text(pt_el)
                if raw:
                    norm = normalize_text(raw)
                    mapped = TEXT_SYNONYMS.get(norm, norm)
                    self._handle_annotation_text(mapped, norm, cursor, pending_texts)

            elif tag == "Dynamic":
                dyn_el = child.find("subtype")
                dyn_text = _text(dyn_el).lower() if dyn_el is not None else ""
                if dyn_text in DYNAMICS_VELOCITY_MAP:
                    self._current_dynamic_vel = DYNAMICS_VELOCITY_MAP[dyn_text]

            elif tag == "voice":
                voice_num = voice_idx + 1
                if "n" in child.attrib:
                    try:
                        voice_num = int(child.attrib["n"]) + 1
                    except ValueError:
                        pass
                voice_idx += 1
                self._tuplet_stack = []
                v_cursor = measure_start
                for v_child in child:
                    v_cursor, last_chord_start = self._parse_voice_element(
                        v_child, v_cursor, last_chord_start, voice_num,
                        cur_beats, cur_beat_type, measure_ticks, measure_start, pending_texts
                    )
                cursor = max(cursor, v_cursor)

            elif tag in ("Chord", "Rest"):
                cursor, last_chord_start = self._parse_voice_element(
                    child, cursor, last_chord_start, 1,
                    cur_beats, cur_beat_type, measure_ticks, measure_start, pending_texts
                )

        measure_end = measure_start + measure_ticks
        return measure_end, cur_beats, cur_beat_type

    def _parse_voice_element(
        self,
        child: ET.Element,
        cursor: int,
        last_chord_start: int,
        voice_num: int,
        cur_beats: int,
        cur_beat_type: int,
        measure_ticks: int,
        measure_start: int,
        pending_texts: Dict[int, List[str]],
    ) -> Tuple[int, int]:
        tag = child.tag

        if tag == "Tempo":
            self._handle_tempo_element(child, cursor)
            return cursor, last_chord_start

        if tag == "tick":
            try:
                return int(_text(child, str(cursor))), last_chord_start
            except ValueError:
                return cursor, last_chord_start

        if tag == "Tuplet":
            actual_el = child.find("actualNotes")
            normal_el = child.find("normalNotes")
            try:
                actual = int(_text(actual_el)) if actual_el is not None else 0
                normal = int(_text(normal_el)) if normal_el is not None else 0
                if actual > 0 and normal > 0:
                    self._tuplet_stack.append((actual, normal))
            except ValueError:
                pass
            return cursor, last_chord_start

        if tag == "endTuplet":
            if self._tuplet_stack:
                self._tuplet_stack.pop()
            return cursor, last_chord_start

        if tag == "Spanner":
            self._handle_spanner(child, cursor)
            return cursor, last_chord_start

        if tag in ("PlayTechAnnotation", "StaffText", "Expression", "SystemText"):
            text_el = child.find("text")
            raw = _text(text_el) if text_el is not None else _text(child)
            if not raw and tag == "PlayTechAnnotation":
                pt_el = child.find("playTechType")
                raw = _text(pt_el)
            if raw:
                norm = normalize_text(raw)
                mapped = TEXT_SYNONYMS.get(norm, norm)
                self._handle_annotation_text(mapped, norm, cursor, pending_texts)
            return cursor, last_chord_start

        if tag == "Dynamic":
            dyn_el = child.find("subtype")
            dyn_text = _text(dyn_el).lower() if dyn_el is not None else ""
            if dyn_text in DYNAMICS_VELOCITY_MAP:
                self._current_dynamic_vel = DYNAMICS_VELOCITY_MAP[dyn_text]
            return cursor, last_chord_start

        if tag == "location":
            frac_el = child.find("fractions")
            if frac_el is not None and frac_el.text:
                try:
                    parts = frac_el.text.strip().split("/")
                    num, den = int(parts[0]), int(parts[1])
                    delta_ticks = int(round((num / den) * 4 * TICKS_PER_BEAT))
                    cursor += delta_ticks
                except Exception:
                    pass
            return cursor, last_chord_start

        if tag == "Rest":
            dtype = _text(child.find("durationType"), "quarter")
            dots_el = child.find("dots")
            if dots_el is not None and dots_el.text:
                try:
                    dots = int(dots_el.text.strip())
                except ValueError:
                    dots = 0
            else:
                dots = len(child.findall("dot"))
            tup_a, tup_n = self._current_tuplet()
            dur = duration_to_ticks(dtype, dots, tup_a, tup_n, measure_ticks)
            return cursor + dur, last_chord_start

        if tag == "Chord":
            return self._parse_chord(
                child, cursor, voice_num, cur_beats, cur_beat_type,
                measure_ticks, measure_start, pending_texts
            )

        return cursor, last_chord_start

    def _parse_chord(
        self,
        chord_el: ET.Element,
        cursor: int,
        voice_num: int,
        cur_beats: int,
        cur_beat_type: int,
        measure_ticks: int,
        measure_start: int,
        pending_texts: Dict[int, List[str]],
    ) -> Tuple[int, int]:
        # Verificação se é grace note (appoggiatura / acciaccatura / graceNotes)
        is_grace = (
            chord_el.find("appoggiatura") is not None or
            chord_el.find("acciaccatura") is not None or
            chord_el.find("graceNotes") is not None
        )

        dtype = _text(chord_el.find("durationType"), "quarter")
        dots_el = chord_el.find("dots")
        if dots_el is not None and dots_el.text:
            try:
                dots = int(dots_el.text.strip())
            except ValueError:
                dots = 0
        else:
            dots = len(chord_el.findall("dot"))
        tup_a, tup_n = self._current_tuplet()
        nominal_dur = duration_to_ticks(dtype, dots, tup_a, tup_n, measure_ticks)

        if is_grace:
            # Grace notes não consomem tempo métrico da medida:
            # Duram ~60 ticks imediatamente antes da nota principal
            grace_dur = min(60, int(TICKS_PER_BEAT * 0.125))
            start_tick = cursor
            end_tick   = cursor + grace_dur
            beat_pos   = (start_tick - measure_start) / float(TICKS_PER_BEAT)
            next_cursor = cursor  # Não incrementa o cursor da métrica!
        else:
            start_tick = cursor
            end_tick   = cursor + nominal_dur
            beat_pos   = (start_tick - measure_start) / float(TICKS_PER_BEAT)
            next_cursor = end_tick

        self._chord_counter += 1
        group_id = self._chord_counter

        # Articulações do Chord
        chord_palm_mute   = self._palm_mute_active
        chord_dead        = False
        chord_accent      = False
        chord_staccato    = False
        chord_tenuto      = False
        chord_marcato     = False
        chord_slide_in    = False
        chord_slide_out   = False

        # ChordLine -> slide_in / slide_out
        chordline_el = chord_el.find("ChordLine")
        if chordline_el is not None:
            cl_type = _text(chordline_el.find("subtype"), "").lower()
            if any(k in cl_type for k in ("fall", "doit", "plop")):
                chord_slide_out = True
            if any(k in cl_type for k in ("scoop", "slide_in", "slide")):
                chord_slide_in = True

        # Articulações explícitas
        for artic_el in chord_el.findall("Articulation"):
            sub = _text(artic_el.find("subtype"), "").lower()
            if "staccato" in sub:
                chord_staccato = True
            if "accent" in sub or "sforzato" in sub:
                chord_accent = True
            if "tenuto" in sub:
                chord_tenuto = True
            if "marcato" in sub:
                chord_marcato = True
            # '+' como stopped / stringsMute / plus
            if any(k in sub for k in ("plus", "stopped", "stringsmute", "brassmuteclosed")):
                chord_palm_mute = True
                chord_staccato = True  # duração reduzida a ~45%

        # Ornamentos: brassMuteClosed (+), mordent, prall, trill
        chord_ornament_vibrato = False
        for orn_el in chord_el.findall("Ornament"):
            sub = _text(orn_el.find("subtype"), "").lower()
            if any(k in sub for k in ("brassmuteclosed", "brass_mute_closed", "mute_closed", "plus", "stopped")):
                chord_palm_mute = True
                chord_staccato = True
            if any(k in sub for k in ("mordent", "prall", "trill", "turn", "vibrato", "tilde", "tremblement", "wavy")):
                chord_ornament_vibrato = True

        # Textos livres no tick
        words_here: List[str] = []
        for w_tick, w_keys in list(pending_texts.items()):
            if abs(w_tick - start_tick) <= 4:
                words_here.extend(w_keys)

        chord_ho  = self._ho_po_active
        chord_slur = self._slur_active
        chord_let_ring = self._let_ring_active
        chord_vibrato  = self._vibrato_active or chord_ornament_vibrato
        chord_glissando = self._glissando_active

        for note_el in chord_el.findall("Note"):
            ne = self._parse_note(
                note_el,
                start_tick, end_tick,
                beat_pos, voice_num, group_id,
                chord_palm_mute, chord_dead, chord_accent,
                chord_staccato, chord_tenuto, chord_marcato,
                chord_slide_in, chord_slide_out,
                chord_ho, chord_slur, chord_let_ring, chord_vibrato,
                chord_glissando,
                words_here,
                is_grace,
            )
            if ne is not None:
                self.notes.append(ne)

        return next_cursor, start_tick

    def _parse_note(
        self,
        note_el: ET.Element,
        start_tick: int,
        end_tick: int,
        beat_pos: float,
        voice: int,
        group_id: int,
        palm_mute: bool,
        chord_dead: bool,
        chord_accent: bool,
        chord_staccato: bool,
        chord_tenuto: bool,
        chord_marcato: bool,
        chord_slide_in: bool,
        chord_slide_out: bool,
        chord_ho: bool,
        chord_slur: bool,
        chord_let_ring: bool,
        chord_vibrato: bool,
        chord_glissando: bool,
        words_here: List[str],
        is_grace: bool,
    ) -> Optional[NoteEvent]:
        pitch_el = note_el.find("pitch")
        if pitch_el is None or pitch_el.text is None:
            return None
        try:
            midi_pitch = int(pitch_el.text.strip())
        except ValueError:
            return None
        midi_pitch = max(0, min(127, midi_pitch))

        # Dead note por notehead (cross, x, ghost)
        dead_note = chord_dead
        head_el = note_el.find("head")
        if head_el is not None and head_el.text:
            nh = head_el.text.strip().lower()
            if nh in ("cross", "x", "slash"):
                dead_note = True
        head_type_el = note_el.find("headType")
        if head_type_el is not None and head_type_el.text:
            if "cross" in head_type_el.text.lower():
                dead_note = True

        # Tie
        tie_start = False
        tie_stop  = False
        for spanner in note_el.findall("Spanner"):
            if spanner.attrib.get("type") == "Tie":
                if spanner.find("next") is not None:
                    tie_start = True
                if spanner.find("prev") is not None:
                    tie_stop = True

        # Bend legado (<Bend><point>)
        bend_points: List[BendPoint] = []
        bend_el = note_el.find("Bend")
        if bend_el is not None:
            for pt in bend_el.findall("point"):
                try:
                    t = int(pt.attrib.get("time", "0"))
                    p = float(pt.attrib.get("pitch", "0")) / 100.0
                    v = int(pt.attrib.get("vibrato", "0"))
                    bend_points.append(BendPoint(time=t, pitch=p, vibrato=v))
                except (ValueError, KeyError):
                    pass

        # GuitarBend MS4 spanner
        guitar_bend: Optional[GuitarBendInfo] = None
        for spanner in note_el.findall("Spanner"):
            if spanner.attrib.get("type") == "GuitarBend":
                gb_el = spanner.find("GuitarBend")
                prev_el = spanner.find("prev")
                if gb_el is not None:
                    # É nó de início de bend
                    bt_el = gb_el.find("guitarBendType")
                    sf_el = gb_el.find("bendStartTimeFactor")
                    ef_el = gb_el.find("bendEndTimeFactor")
                    b_type = int(_text(bt_el, "0"))
                    guitar_bend = GuitarBendInfo(
                        bend_type=b_type,
                        start_time_frac=float(_text(sf_el, "0")),
                        end_time_frac=float(_text(ef_el, "1")),
                        is_start=True,
                        is_end=False,
                        is_grace=is_grace,
                        target_pitch=None,
                    )
                elif prev_el is not None:
                    # É nó de destino de bend
                    guitar_bend = GuitarBendInfo(
                        bend_type=-1,
                        start_time_frac=0.0,
                        end_time_frac=1.0,
                        is_start=False,
                        is_end=True,
                        is_grace=is_grace,
                        target_pitch=None,
                    )
                break

        # Glissando spanner
        glissando_start = False
        glissando_end   = False
        for spanner in note_el.findall("Spanner"):
            if spanner.attrib.get("type") == "Glissando":
                if spanner.find("next") is not None:
                    glissando_start = True
                if spanner.find("prev") is not None:
                    glissando_end = True

        return NoteEvent(
            pitch=midi_pitch,
            start_tick=start_tick,
            end_tick=end_tick,
            beat_pos=beat_pos,
            voice=voice,
            chord_group_id=group_id,
            is_chord=False,
            tie_start=tie_start,
            tie_stop=tie_stop,
            palm_mute=palm_mute,
            dead_note=dead_note,
            hammer_on=chord_ho,
            slur=chord_slur,
            let_ring=chord_let_ring,
            vibrato_spanner=chord_vibrato,
            glissando_start=glissando_start or chord_glissando,
            glissando_end=glissando_end,
            slide_in_up=chord_slide_in,
            slide_out_up=chord_slide_out,
            accent=chord_accent,
            staccato=chord_staccato,
            tenuto=chord_tenuto,
            marcato=chord_marcato,
            is_grace_note=is_grace,
            bend_points=bend_points,
            guitar_bend=guitar_bend,
            custom_words_keys=list(words_here),
            dynamic_base_vel=self._current_dynamic_vel,
        )

    def _handle_spanner(self, spanner_el: ET.Element, cursor: int) -> None:
        stype = spanner_el.attrib.get("type", "")
        next_el = spanner_el.find("next")
        prev_el = spanner_el.find("prev")
        is_start = next_el is not None
        is_stop  = prev_el is not None

        if stype == "PalmMute":
            self._palm_mute_active = is_start and not is_stop
        elif stype in ("Slur",):
            if is_start:
                self._slur_active = True
            if is_stop:
                self._slur_active = False
        elif stype in ("HammerOnPullOff", "HammerOn", "PullOff"):
            if is_start:
                self._ho_po_active = True
            if is_stop:
                self._ho_po_active = False
        elif stype in ("Vibrato", "Trill"):
            if is_start:
                self._vibrato_active = True
            if is_stop:
                self._vibrato_active = False
        elif stype == "LetRing":
            if is_start:
                self._let_ring_active = True
            if is_stop:
                self._let_ring_active = False
        elif stype == "Glissando":
            if is_start:
                self._glissando_active = True
            if is_stop:
                self._glissando_active = False

    def _handle_annotation_text(
        self,
        mapped: str,
        norm: str,
        cursor: int,
        pending_texts: Dict[int, List[str]],
    ) -> None:
        # Estado persistente via StaffText
        if mapped == "mute_down" or norm == "surdina":
            self._palm_mute_active = True
        elif mapped == "__open__" or norm == "abrir":
            self._palm_mute_active = False
        elif mapped in self.mapping or norm in self.mapping:
            chosen = mapped if mapped in self.mapping else norm
            pending_texts.setdefault(cursor, []).append(chosen)
        elif mapped != norm:
            pending_texts.setdefault(cursor, []).append(mapped)

    def _current_tuplet(self) -> Tuple[int, int]:
        if self._tuplet_stack:
            return self._tuplet_stack[-1]
        return 0, 0


# ---------------------------------------------------------------------------
# Merge de notas ligadas (ties)
# ---------------------------------------------------------------------------

def _merge_tied_notes(raw: List[NoteEvent]) -> List[NoteEvent]:
    raw.sort(key=lambda n: (n.start_tick, n.voice, n.pitch))
    active: Dict[Tuple[int, int], NoteEvent] = {}
    result: List[NoteEvent] = []

    for n in raw:
        key = (n.voice, n.pitch)
        if n.tie_stop and key in active:
            head = active[key]
            head.end_tick = max(head.end_tick, n.end_tick)
            if n.vibrato_spanner:
                head.vibrato_spanner = True
            if n.bend_points:
                head.bend_points.extend(n.bend_points)
            if n.tie_start:
                active[key] = head
            else:
                del active[key]
        else:
            result.append(n)
            if n.tie_start:
                active[key] = n

    return result


# ---------------------------------------------------------------------------
# Resolução de target pitch para GuitarBend e Glissando
# ---------------------------------------------------------------------------

def _resolve_bend_and_gliss_targets(notes: List[NoteEvent]) -> None:
    """
    Segunda passagem: associa target_pitch para GuitarBend e Glissando.
    Suporta notas normais e grace notes (pre-bends e release bends).
    Aplica a regra crítica de continuidade:
    - Suprime completamente o Note On da nota de destino (is_bend_target = True)
    - Estende a nota de origem para cobrir toda a duração somada (origem + destino)
    - Registra a duração da subida e o patamar alvo para o pitchwheel
    """
    bend_starts = [n for n in notes if n.guitar_bend is not None and n.guitar_bend.is_start]
    bend_ends   = [n for n in notes if n.guitar_bend is not None and n.guitar_bend.is_end]

    for src in bend_starts:
        # Busca a nota de destino no mesmo voice
        candidates = [
            e for e in bend_ends
            if e.voice == src.voice and e.start_tick >= src.start_tick and e is not src
        ]
        closest = None
        if candidates:
            closest = min(candidates, key=lambda e: e.start_tick)
        else:
            # Fallback para próxima nota do voice
            next_notes = [
                e for e in notes
                if e.voice == src.voice and e.start_tick >= src.start_tick and e is not src
            ]
            if next_notes:
                closest = min(next_notes, key=lambda e: e.start_tick)

        if closest is not None:
            src.guitar_bend.target_pitch = closest.pitch
            src.guitar_bend.bend_semitones = float(closest.pitch - src.pitch)
            src.is_bend_origin = True
            closest.is_bend_target = True
            orig_dur = max(1, closest.start_tick - src.start_tick) if closest.start_tick > src.start_tick else (src.end_tick - src.start_tick)
            src.guitar_bend.origin_dur = orig_dur
            src.end_tick = max(src.end_tick, closest.end_tick)
            src.guitar_bend.extended_end_tick = src.end_tick

    # Glissando
    gliss_starts = [n for n in notes if n.glissando_start]
    gliss_ends   = [n for n in notes if n.glissando_end]

    for src in gliss_starts:
        candidates = [
            e for e in gliss_ends
            if e.voice == src.voice and e.start_tick > src.start_tick
        ]
        if candidates:
            closest = min(candidates, key=lambda e: e.start_tick)
            src.gliss_target_pitch = closest.pitch
        else:
            next_notes = [
                e for e in notes
                if e.voice == src.voice and e.start_tick > src.start_tick
            ]
            if next_notes:
                closest = min(next_notes, key=lambda e: e.start_tick)
                src.gliss_target_pitch = closest.pitch


# ---------------------------------------------------------------------------
# Motor de humanização com numpy
# ---------------------------------------------------------------------------

class HumanizationEngine:
    """Aplica micro-timing, dinâmica e strum physics usando numpy."""

    TIMING_STD_MS = 3.5
    TIMING_STD_TICKS_AT_120BPM = int(round(TIMING_STD_MS / 1000.0 * 120.0 / 60.0 * TICKS_PER_BEAT))
    STRUM_MIN_MS = 8.0
    STRUM_MAX_MS = 16.0

    def __init__(self, seed: int = 42):
        self.rng = np.random.default_rng(seed)

    def timing_jitter(self, tick: int, is_downbeat: bool) -> int:
        sigma = self.TIMING_STD_TICKS_AT_120BPM * (0.35 if is_downbeat else 1.0)
        jitter = int(round(self.rng.normal(0, sigma)))
        return max(0, tick + jitter)

    def velocity(
        self,
        pick_dir: str,
        beat_pos: float,
        is_accent: bool,
        is_staccato: bool,
        is_palm_mute: bool,
        is_dead: bool,
        dynamic_vel: Optional[int],
        is_chord_inner: bool,
    ) -> int:
        if is_dead:
            base = int(self.rng.integers(70, 95))
        elif is_palm_mute:
            base = int(self.rng.integers(84, 108))
        elif pick_dir == "down":
            base = int(self.rng.integers(102, 120))
        else:
            base = int(self.rng.integers(92, 110))

        beat_int = int(round(beat_pos))
        if beat_int % 2 == 0 and abs(beat_pos - beat_int) < 0.08:
            base = min(127, base + 4)

        if is_accent:
            # Boost proporcional de velocity (+15 a +25)
            base = min(127, base + int(self.rng.integers(15, 26)))
        if is_staccato:
            base = min(127, base + 3)
        if is_chord_inner:
            base = max(1, base - int(self.rng.integers(5, 12)))
        if dynamic_vel is not None:
            base = int(round(0.6 * base + 0.4 * dynamic_vel))

        return max(1, min(127, base))

    def strum_delays_ticks(self, n_strings: int, pick_dir: str, bpm: float) -> List[int]:
        step = float(self.rng.uniform(self.STRUM_MIN_MS, self.STRUM_MAX_MS))
        delays_ms = [i * step for i in range(n_strings)]
        ticks_per_ms = bpm / 60.0 * TICKS_PER_BEAT / 1000.0
        return [int(round(d * ticks_per_ms)) for d in delays_ms]

    def articulate_duration(
        self,
        dur: int,
        is_staccato: bool,
        is_palm_mute: bool,
        is_legato: bool,
        is_let_ring: bool,
        is_accent: bool,
    ) -> int:
        if is_let_ring:
            return dur
        if is_staccato:
            factor = float(self.rng.uniform(0.42, 0.48))  # ~45% do valor nominal
            return max(10, int(round(dur * factor)))
        if is_palm_mute:
            factor = float(self.rng.uniform(0.72, 0.82))
            return max(10, int(round(dur * factor)))
        if is_legato:
            return dur + int(self.rng.integers(6, 12))
        if is_accent:
            return max(10, int(round(dur * 0.94)))
        return dur


# ---------------------------------------------------------------------------
# Função mecânica de vibrato e bend de alta resolução
# ---------------------------------------------------------------------------

def generate_mechanical_vibrato(
    start_tick: int,
    end_tick: int,
    bend_offset_semitones: float,
    bpm: float,
    events: List[MidiScheduledEvent],
    rng: np.random.Generator,
    pbr_semitones: int = DEFAULT_PBR_SEMITONES,
    dynamic_vel: Optional[int] = None,
) -> None:
    """
    Gera curva senoidal contínua de pitchwheel para vibrato mecânico de alta fidelidade.
    - Atraso natural (onset delay) de ~150 ms para não desafinar o ataque da palhetada.
    - Modulação senoidal entre 5.0 Hz e 6.5 Hz controlada por seed.
    - Amplitude proporcional (~35 a 75 cents em pitchwheel), somada ao offset de bend.
    - Atualização a cada ~12 ms (alta resolução).
    - pitchwheel = 0 estritamente garantido no Note Off.
    """
    dur_ticks = end_tick - start_tick
    ticks_per_ms = (bpm / 60.0) * TICKS_PER_BEAT / 1000.0

    # Conversão de tempos físicos (ms) para ticks
    onset_ticks  = int(round(VIBRATO_ONSET_MS * ticks_per_ms))
    attack_ticks = int(round(VIBRATO_ATTACK_MS * ticks_per_ms))
    step_ticks   = max(4, int(round(VIBRATO_UPDATE_MS * ticks_per_ms)))

    # Nota muito curta para ter vibrato (não cabe o onset delay)
    if dur_ticks <= onset_ticks + step_ticks:
        return

    # Escala MIDI pitchwheel: ±8192 = ±pbr_semitones semitons
    pw_scale = 8192.0 / float(pbr_semitones)
    bend_offset_pw = int(round(bend_offset_semitones * pw_scale))

    # Frequência entre 5.0 Hz e 6.5 Hz com variação controlada
    freq_hz = float(rng.uniform(VIBRATO_FREQ_MIN_HZ, VIBRATO_FREQ_MAX_HZ))

    # Amplitude proporcional à dinâmica (35 a 75 cents)
    dyn_factor = 1.0
    if dynamic_vel is not None:
        dyn_factor = 0.75 + 0.5 * (dynamic_vel / 127.0)
    amp_cents = float(rng.uniform(VIBRATO_AMP_MIN_CENTS, VIBRATO_AMP_MAX_CENTS)) * dyn_factor
    amp_semitones = amp_cents / 100.0
    amp_pw = amp_semitones * pw_scale

    # Início do vibrato após o onset delay
    vibrato_start_tick = start_tick + onset_ticks
    phase_offset = float(rng.uniform(0.0, 2.0 * math.pi))

    curr_tick = vibrato_start_tick
    last_pw: Optional[int] = None

    while curr_tick < end_tick:
        # Tempo transcorrido em segundos a partir do início da oscilação
        elapsed_ticks = curr_tick - vibrato_start_tick
        t_sec = elapsed_ticks / (ticks_per_ms * 1000.0)

        # Rampa suave de ataque (envelope de amplitude)
        envelope = min(1.0, elapsed_ticks / max(1.0, float(attack_ticks)))

        # Modulação senoidal
        osc = math.sin(phase_offset + 2.0 * math.pi * freq_hz * t_sec)
        pw_vib = int(round(osc * amp_pw * envelope))
        pw_total = max(-8192, min(8191, bend_offset_pw + pw_vib))

        if pw_total != last_pw:
            events.append(MidiScheduledEvent(
                tick=curr_tick, priority=4,
                msg=mido.Message("pitchwheel", pitch=pw_total, time=0)
            ))
            last_pw = pw_total

        curr_tick += step_ticks

    # Reset estrito para 0 no Note Off
    events.append(MidiScheduledEvent(
        tick=end_tick, priority=2,
        msg=mido.Message("pitchwheel", pitch=0, time=0)
    ))


def vibrato_cc1_curve(
    start_tick: int,
    end_tick: int,
    bpm: float,
    events: List[MidiScheduledEvent],
    rng: np.random.Generator,
) -> None:
    """Gera curva orgânica de CC#1 para modulação/timbre da biblioteca SFZ."""
    dur_ticks = end_tick - start_tick
    ticks_per_ms = (bpm / 60.0) * TICKS_PER_BEAT / 1000.0
    onset_ticks = int(round(VIBRATO_ONSET_MS * ticks_per_ms))

    if dur_ticks <= onset_ticks + 20:
        return

    attack_ticks = int(round(VIBRATO_ATTACK_MS * ticks_per_ms))
    step_ticks = max(8, int(round(25.0 * ticks_per_ms)))

    curr_tick = start_tick + onset_ticks
    while curr_tick < end_tick:
        elapsed = curr_tick - (start_tick + onset_ticks)
        envelope = min(1.0, elapsed / max(1.0, float(attack_ticks)))
        val = int(round(envelope * rng.uniform(45.0, 75.0)))
        val = max(0, min(127, val))
        events.append(MidiScheduledEvent(
            tick=curr_tick, priority=6,
            msg=mido.Message("control_change", control=1, value=val, time=0)
        ))
        curr_tick += step_ticks

    events.append(MidiScheduledEvent(
        tick=end_tick, priority=2,
        msg=mido.Message("control_change", control=1, value=0, time=0)
    ))


def _build_guitar_bend_curve(
    guitar_bend: GuitarBendInfo,
    note_start: int,
    note_end: int,
    pbr_semitones: int,
    events: List[MidiScheduledEvent],
) -> float:
    """
    Gera curva suave de pitchwheel calibrada pelo bend range do SFZ (sus_pbr12 ou sus_pbr24).
    - bend_type=0: bend normal (sobe do unbend até target_pitch)
    - bend_type=1: release bend / pre-bend (começa no pitch bendado e desce suavemente)
    - Intervalo negativo entre origem e destino: desce continuamente até a nota de chegada.
    Regra crítica de continuidade:
    - O pitchwheel sobe continuamente pela curva calculada e permanece estacionado
      no patamar da nota alvo até o final da sustentação (sem palhetar/tocar no topo).
    - Resete pitchwheel = 0 somente após o Note Off final (tick = note_end + 1).
    """
    orig_dur = getattr(guitar_bend, "origin_dur", 0)
    if orig_dur <= 0:
        orig_dur = max(1, note_end - note_start)

    scale = 8192.0 / float(pbr_semitones)
    bend_semi = getattr(guitar_bend, "bend_semitones", 2.0)

    t0 = note_start + int(round(guitar_bend.start_time_frac * orig_dur))
    t1 = note_start + int(round(guitar_bend.end_time_frac * orig_dur))
    t1 = min(max(t0 + 8, t1), max(t0 + 1, note_end - 1))

    t_fine = np.arange(t0, t1 + 1, 8)
    if len(t_fine) == 0:
        t_fine = np.array([t0, t1])
    progress = np.linspace(0.0, 1.0, len(t_fine))

    if bend_semi < 0:
        # A nota de chegada está abaixo da origem: a curva deve descer da nota tocada.
        s_vals = bend_semi * (progress ** 2 * (3.0 - 2.0 * progress))
    elif guitar_bend.bend_type == 0:
        # Bend up: curva sigmoide suave
        s_vals = bend_semi * (progress ** 2 * (3.0 - 2.0 * progress))
    else:
        # Release bend: começa esticado e relaxa para 0 (alvo)
        s_vals = bend_semi * (1.0 - progress ** 2 * (3.0 - 2.0 * progress))

    last_pw: Optional[int] = None
    for t, s in zip(t_fine, s_vals):
        pw = int(round(float(s) * scale))
        pw = max(-8192, min(8191, pw))
        if pw != last_pw:
            events.append(MidiScheduledEvent(
                tick=int(t), priority=4,
                msg=mido.Message("pitchwheel", pitch=pw, time=0)
            ))
            last_pw = pw

    final_s = float(s_vals[-1]) if len(s_vals) > 0 else (bend_semi if guitar_bend.bend_type == 0 else 0.0)
    final_pw = max(-8192, min(8191, int(round(final_s * scale))))
    if last_pw != final_pw:
        events.append(MidiScheduledEvent(
            tick=int(t1), priority=4,
            msg=mido.Message("pitchwheel", pitch=final_pw, time=0)
        ))

    # Permanece estacionado no patamar alvo e reseta para 0 somente após o Note Off final (priority=2 vem após note_off de priority=1)
    events.append(MidiScheduledEvent(
        tick=note_end, priority=2,
        msg=mido.Message("pitchwheel", pitch=0, time=0)
    ))

    return final_s


def _build_glissando_curve(
    src_pitch: int,
    tgt_pitch: int,
    note_start: int,
    note_end: int,
    pbr_semitones: int,
    events: List[MidiScheduledEvent],
) -> None:
    """Gera rampa contínua de pitchwheel entre nota de origem e destino para Glissando."""
    if src_pitch == tgt_pitch:
        return

    dur = max(1, note_end - note_start)
    semitones = tgt_pitch - src_pitch
    scale = 8192.0 / float(pbr_semitones)

    bend_end = note_start + int(round(dur * 0.75))
    t_fine = np.arange(note_start, bend_end, GLISS_STEP_TICKS)
    if len(t_fine) == 0:
        t_fine = np.array([note_start])

    progress = np.linspace(0.0, 1.0, len(t_fine))
    s_vals = semitones * progress

    last_pw: Optional[int] = None
    for t, s in zip(t_fine, s_vals):
        pw = int(round(float(s) * scale))
        pw = max(-8192, min(8191, pw))
        if pw != last_pw:
            events.append(MidiScheduledEvent(
                tick=int(t), priority=4,
                msg=mido.Message("pitchwheel", pitch=pw, time=0)
            ))
            last_pw = pw

    events.append(MidiScheduledEvent(
        tick=note_end, priority=2,
        msg=mido.Message("pitchwheel", pitch=0, time=0)
    ))


# ---------------------------------------------------------------------------
# Determinação de articulação e keyswitch
# ---------------------------------------------------------------------------

def _resolve_keyswitch(
    group: List[NoteEvent],
    mapping: Dict[str, Optional[int]],
    pick_dir: str,
    next_pitch: Optional[int],
    in_ho: bool,
    in_po: bool,
    in_slur: bool,
    prev_pitch: Optional[int],
    alt_counter: int = 0,
) -> Tuple[Optional[str], bool, int, bool]:
    lead = group[0]
    grp_dead   = any(n.dead_note for n in group)
    grp_harm   = next((n.harmonic_type for n in group if n.harmonic_type), None)
    grp_palm   = any(n.palm_mute for n in group)
    grp_words  = [wk for n in group for wk in n.custom_words_keys]
    grp_slide_in = any(n.slide_in_up or n.slide_in_down for n in group)
    grp_slide_out = any(n.slide_out_up or n.slide_out_down for n in group)
    grp_gliss  = any(n.glissando_start for n in group)

    # GuitarBend do MuseScore 4
    grp_guitar_bends = [n.guitar_bend for n in group if n.guitar_bend is not None and n.guitar_bend.is_start]
    use_guitar_bend = len(grp_guitar_bends) > 0

    if use_guitar_bend:
        gb = grp_guitar_bends[0]
        diff = abs(gb.bend_semitones)
        pbr_range = 24 if diff > 12.0 else 12
        ks_name = "sus_pbr24" if pbr_range == 24 else "sus_pbr12"
        return ks_name, True, pbr_range, True

    # Bend legado
    all_bends = [bp for n in group for bp in n.bend_points]
    if all_bends:
        max_pitch = max(abs(bp.pitch) for bp in all_bends)
        pbr_range = 24 if max_pitch > 12.0 else 12
        ks_name = "sus_pbr24" if pbr_range == 24 else "sus_pbr12"
        return ks_name, True, pbr_range, False

    # Textos livres explícitos no .mscx
    explicit = [wk for wk in grp_words
                if wk not in ("mute_down", "__open__") and get_keyswitch(mapping, wk) is not None]
    if explicit:
        pbr = 24 if explicit[0] == "sus_pbr24" else (12 if explicit[0] == "sus_pbr12" else DEFAULT_PBR_SEMITONES)
        return explicit[0], False, pbr, False

    # Dead notes / fret noise (x notehead)
    if grp_dead:
        return resolve_picking_key(mapping, "mute_fret", pick_dir, alt_counter), False, DEFAULT_PBR_SEMITONES, False

    # Harmônicos
    if grp_harm == "pinch" and get_keyswitch(mapping, "pinch_harmonics") is not None:
        return "pinch_harmonics", False, DEFAULT_PBR_SEMITONES, False
    if grp_harm == "natural" and get_keyswitch(mapping, "natural_harmonics") is not None:
        return "natural_harmonics", False, DEFAULT_PBR_SEMITONES, False

    # Slide in / out
    if grp_slide_in and get_keyswitch(mapping, "slide_in") is not None:
        return "slide_in", False, DEFAULT_PBR_SEMITONES, False
    if grp_slide_out and get_keyswitch(mapping, "slide_out") is not None:
        return "slide_out", False, DEFAULT_PBR_SEMITONES, False

    # Glissando
    if grp_gliss and lead.gliss_target_pitch is not None:
        s_key = "slide_up" if lead.gliss_target_pitch > lead.pitch else "slide_down"
        if get_keyswitch(mapping, s_key) is not None:
            return s_key, False, DEFAULT_PBR_SEMITONES, False

    # Hammer-on / Pull-off
    if (in_ho or in_po or in_slur) and prev_pitch is not None:
        if in_ho or lead.pitch > prev_pitch:
            if get_keyswitch(mapping, "hammer_on") is not None:
                return "hammer_on", False, DEFAULT_PBR_SEMITONES, False
            if get_keyswitch(mapping, "hammer_pull") is not None:
                return "hammer_pull", False, DEFAULT_PBR_SEMITONES, False
        else:
            if get_keyswitch(mapping, "pull_off") is not None:
                return "pull_off", False, DEFAULT_PBR_SEMITONES, False
            if get_keyswitch(mapping, "hammer_pull") is not None:
                return "hammer_pull", False, DEFAULT_PBR_SEMITONES, False

    # Palm Mute ou Sustain (padrão)
    family = "mute" if grp_palm or "mute_down" in grp_words else "sus"
    return resolve_picking_key(mapping, family, pick_dir, alt_counter), False, DEFAULT_PBR_SEMITONES, False


# ---------------------------------------------------------------------------
# Camada inteligente de predição de articulação (ExpressiveArticulationEngine)
# ---------------------------------------------------------------------------

class ExpressiveArticulationEngine:
    """
    Motor modular com duas prioridades:
    1. Explícita (100% prioritária): qualquer notação gravada no arquivo
       (surdina, abrir, GuitarBend, Vibrato, ~, +, gliss., x, ., >).
    2. Inferência Simbólica Automática (apenas em notas sem marcação):
       análise métrica e de contorno (com partitura quando disponível) para
       alternate picking em passagens rápidas, HO/PO em slurs, vibrato sutil
       em notas longas (>= 1.5 tempos) e humanização leve controlada por --seed.
    """

    MIN_TICKS_AUTO_VIBRATO = int(1.5 * TICKS_PER_BEAT)  # >= 1.5 tempos
    MAX_TICKS_HO_PO = int(0.75 * TICKS_PER_BEAT)        # passagens rápidas
    MAX_SEMITONES_HO_PO = 4

    def __init__(self, seed: int = 42):
        self.rng = np.random.default_rng(seed + 500)
        self._contour_by_group: Dict[int, int] = {}

    @staticmethod
    def has_explicit_articulation(group: List[NoteEvent]) -> bool:
        """Retorna True se o grupo possuir qualquer articulação explícita no .mscx."""
        for n in group:
            if (
                n.palm_mute or n.dead_note or n.harmonic_type is not None
                or n.vibrato_spanner or n.accent or n.staccato or n.marcato
                or n.glissando_start or n.slide_in_up or n.slide_in_down
                or n.slide_out_up or n.slide_out_down or n.pick_dir_explicit
                or n.guitar_bend is not None or bool(n.bend_points)
                or any(wk not in ("mute_down", "__open__") for wk in n.custom_words_keys)
            ):
                return True
        return False

    def analyze_score_contour(self, ordered_groups: List[List[NoteEvent]]) -> None:
        """
        Analisa contorno melódico e densidade rítmica usando estrutura NoteArray
        compatível com `partitura` (quando disponível).
        """
        self._contour_by_group.clear()
        if not ordered_groups:
            return

        if HAS_PARTITURA:
            dtype = [
                ("onset_beat", "f4"),
                ("duration_beat", "f4"),
                ("pitch", "i4"),
                ("id", "U16"),
            ]
            rows = []
            for idx, grp in enumerate(ordered_groups):
                lead = grp[0]
                rows.append((
                    lead.start_tick / float(TICKS_PER_BEAT),
                    max(1, lead.end_tick - lead.start_tick) / float(TICKS_PER_BEAT),
                    lead.pitch,
                    str(idx),
                ))
            note_array = np.array(rows, dtype=dtype)
            if hasattr(partitura.utils, "ensure_notearray"):
                note_array = partitura.utils.ensure_notearray(note_array)
            pitches = note_array["pitch"]
        else:
            pitches = np.array([g[0].pitch for g in ordered_groups], dtype=np.int32)

        for idx in range(len(pitches)):
            if idx == 0:
                self._contour_by_group[idx] = 0
            else:
                diff = int(pitches[idx]) - int(pitches[idx - 1])
                self._contour_by_group[idx] = 1 if diff > 0 else (-1 if diff < 0 else 0)

    def infer_ho_po(
        self,
        group: List[NoteEvent],
        prev_group: Optional[List[NoteEvent]],
        in_slur: bool,
    ) -> Tuple[bool, bool]:
        """Inferência automática de Legato (Hammer-on / Pull-off) sob Slur."""
        if not in_slur or prev_group is None:
            return False, False
        lead = group[0]
        prev_lead = prev_group[0]
        dur = lead.end_tick - lead.start_tick
        interval = abs(lead.pitch - prev_lead.pitch)
        if dur <= self.MAX_TICKS_HO_PO and 0 < interval <= self.MAX_SEMITONES_HO_PO:
            if lead.pitch > prev_lead.pitch:
                return True, False   # Hammer-on
            else:
                return False, True   # Pull-off
        return False, False

    def should_auto_vibrato(
        self,
        group: List[NoteEvent],
        has_explicit_vibrato: bool,
        has_explicit_bend: bool,
    ) -> bool:
        """Aplica vibrato sutil em notas longas sem marcação (>= 1.5 tempos, registro médio/agudo)."""
        if has_explicit_vibrato or has_explicit_bend:
            return False
        if any(n.dead_note or n.staccato or n.palm_mute for n in group):
            return False
        lead = group[0]
        dur = lead.end_tick - lead.start_tick
        if dur < self.MIN_TICKS_AUTO_VIBRATO:
            return False
        if lead.pitch < 50:  # Registro mais agudo (acima de D3)
            return False
        return True

    def infer_pick_direction(
        self,
        group: List[NoteEvent],
        prev_pick_dir: str,
        dur: int,
        is_downbeat: bool,
    ) -> str:
        """Alternate Picking rigoroso em passagens rápidas (semicolcheias e tercinas)."""
        is_fast = dur <= (TICKS_PER_BEAT // 2)
        if is_downbeat and not is_fast:
            return "down"
        return "up" if prev_pick_dir == "down" else "down"

    def humanize_micro_timing(self, tick: int) -> int:
        delta = int(self.rng.normal(0, 1.5))
        return max(0, tick + delta)

    def humanize_micro_velocity(self, vel: int) -> int:
        delta = int(self.rng.integers(-3, 4))
        return max(1, min(127, vel + delta))


# ---------------------------------------------------------------------------
# Build MIDI
# ---------------------------------------------------------------------------

def build_midi(
    notes: List[NoteEvent],
    tempo_events: List[TempoEvent],
    time_sig_events: List[TimeSigEvent],
    mapping: Dict[str, Optional[int]],
    output_path: str,
    seed: int = 42,
    total_score_ticks: int = 0,
) -> None:
    humanizer = HumanizationEngine(seed=seed)
    engine    = ExpressiveArticulationEngine(seed=seed)
    rng       = np.random.default_rng(seed)
    scheduled: List[MidiScheduledEvent] = []

    _resolve_bend_and_gliss_targets(notes)

    # Tempo e Time Signature
    if not tempo_events or min(t.tick for t in tempo_events) > 0:
        scheduled.append(MidiScheduledEvent(
            tick=0, priority=0,
            msg=mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(DEFAULT_BPM), time=0)
        ))
    for te in tempo_events:
        scheduled.append(MidiScheduledEvent(
            tick=te.tick, priority=0,
            msg=mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(te.bpm), time=0)
        ))
    for ts in time_sig_events:
        denom = ts.denominator if ts.denominator in (1, 2, 4, 8, 16, 32) else 4
        scheduled.append(MidiScheduledEvent(
            tick=ts.tick, priority=0,
            msg=mido.MetaMessage(
                "time_signature",
                numerator=ts.numerator,
                denominator=denom,
                clocks_per_click=24,
                notated_32nd_notes_per_beat=8,
                time=0,
            )
        ))

    tempo_sorted = sorted(tempo_events, key=lambda t: t.tick)

    def bpm_at(tick: int) -> float:
        bpm = DEFAULT_BPM
        for te in tempo_sorted:
            if te.tick <= tick:
                bpm = te.bpm
            else:
                break
        return bpm

    # Prevenir sobreposição de notas com mesmo pitch (ignorando notas destino de bend que foram suprimidas)
    notes.sort(key=lambda n: (n.start_tick, n.chord_group_id, n.pitch))
    last_by_pitch: Dict[int, NoteEvent] = {}
    for n in notes:
        if n.is_bend_target:
            continue
        prev = last_by_pitch.get(n.pitch)
        if prev is not None and prev.end_tick > n.start_tick - SAFETY_GAP_TICKS:
            prev.end_tick = max(prev.start_tick + 1, n.start_tick - SAFETY_GAP_TICKS)
        last_by_pitch[n.pitch] = n

    chord_groups: Dict[int, List[NoteEvent]] = {}
    for n in notes:
        chord_groups.setdefault(n.chord_group_id, []).append(n)

    ordered_groups = sorted(chord_groups.values(),
                            key=lambda g: (g[0].start_tick, g[0].chord_group_id))
    engine.analyze_score_contour(ordered_groups)

    active_ks: Optional[int] = None
    last_pick_dir = "up"
    in_ho = False
    in_po = False
    in_slur = False
    prev_pitch: Optional[int] = None
    last_pitch_ended: Dict[int, int] = {}
    alt_counter = 0
    prev_group: Optional[List[NoteEvent]] = None

    for g_idx, group in enumerate(ordered_groups):
        # Suprime notas de destino de GuitarBend (não re-ataca no topo do bend)
        playable_notes = [n for n in group if not n.is_bend_target]
        if not playable_notes:
            continue

        lead = playable_notes[0]
        bpm = bpm_at(lead.start_tick)
        is_downbeat = abs(lead.beat_pos - round(lead.beat_pos)) < 0.08 and int(round(lead.beat_pos)) % 2 == 0
        dur = max(n.end_tick - n.start_tick for n in playable_notes)

        next_pitch = None
        for ng in ordered_groups[g_idx + 1:]:
            ng_play = [n for n in ng if not n.is_bend_target]
            if ng_play:
                next_pitch = ng_play[0].pitch
                break

        # Inferência expressiva de HO/PO
        auto_ho, auto_po = engine.infer_ho_po(playable_notes, prev_group, in_slur)
        effective_in_ho = in_ho or auto_ho
        effective_in_po = in_po or auto_po

        # Direção de palhetada
        pick_explicit = next((n.pick_dir_explicit for n in playable_notes if n.pick_dir_explicit), None)
        if pick_explicit:
            pick_dir = pick_explicit
        elif any(n.accent or n.marcato for n in playable_notes):
            pick_dir = "down"  # Acento sempre downstroke
        else:
            pick_dir = engine.infer_pick_direction(playable_notes, last_pick_dir, dur, is_downbeat)
        last_pick_dir = pick_dir
        alt_counter += 1

        # Resolução do Keyswitch (utilizando group com todas as informações)
        ks_key, use_pitchbend, pbr_range, use_guitar_bend = _resolve_keyswitch(
            group, mapping, pick_dir, next_pitch,
            effective_in_ho, effective_in_po, in_slur, prev_pitch,
            alt_counter
        )

        in_ho   = any(n.hammer_on for n in playable_notes)
        in_po   = any(n.pull_off  for n in playable_notes)
        in_slur = any(n.slur      for n in playable_notes)
        prev_pitch = lead.pitch

        # Strum physics em acordes e cálculo prévio de micro-timing
        is_chord = len(playable_notes) > 1
        if is_chord:
            sorted_notes = sorted(playable_notes, key=lambda n: n.pitch, reverse=(pick_dir == "up"))
            strum_ticks = humanizer.strum_delays_ticks(len(sorted_notes), pick_dir, bpm)
        else:
            sorted_notes = list(playable_notes)
            strum_ticks = [0]

        note_on_ticks: List[int] = []
        for idx, note in enumerate(sorted_notes):
            strum_offset = strum_ticks[idx] if idx < len(strum_ticks) else 0
            raw_on_tick = note.start_tick + strum_offset
            note_on_tick = humanizer.timing_jitter(raw_on_tick, is_downbeat and idx == 0)
            if not (is_downbeat and idx == 0):
                note_on_tick = engine.humanize_micro_timing(note_on_tick)
            note_on_ticks.append(note_on_tick)

        min_note_on_tick = min(note_on_ticks)

        # Emissão de Keyswitch (antecipação garantida de 5-10 ticks antes da nota principal)
        ks_midi = get_keyswitch(mapping, ks_key)
        if ks_midi is not None and ks_midi != active_ks:
            ks_on = max(0, min_note_on_tick - KEYSWITCH_LEAD_TICKS)
            ks_off = min(max(ks_on + 1, min_note_on_tick - 1), ks_on + KEYSWITCH_DURATION_TICKS)

            prev_end = last_pitch_ended.get(ks_midi, -1)
            if ks_on < prev_end + SAFETY_GAP_TICKS:
                ks_on = max(0, min(min_note_on_tick - 2, prev_end + SAFETY_GAP_TICKS))
                ks_off = min(max(ks_on + 1, min_note_on_tick - 1), ks_on + KEYSWITCH_DURATION_TICKS)

            scheduled.append(MidiScheduledEvent(
                tick=ks_on, priority=3,
                msg=mido.Message("note_on", channel=0, note=ks_midi, velocity=KEYSWITCH_VELOCITY, time=0)
            ))
            scheduled.append(MidiScheduledEvent(
                tick=ks_off, priority=2,
                msg=mido.Message("note_off", channel=0, note=ks_midi, velocity=0, time=0)
            ))
            last_pitch_ended[ks_midi] = ks_off
            active_ks = ks_midi

        # Emissão de notas
        all_bends_legacy = [bp for n in playable_notes for bp in n.bend_points]
        guitar_bends_start = [n.guitar_bend for n in group if n.guitar_bend is not None and n.guitar_bend.is_start]
        grp_gliss = any(n.glissando_start for n in playable_notes)
        has_explicit_bend = use_pitchbend or use_guitar_bend or grp_gliss

        # Forçar pitchwheel(0) antes de qualquer nota sem bend/glissando ativo
        if not has_explicit_bend:
            scheduled.append(MidiScheduledEvent(
                tick=min_note_on_tick, priority=4,
                msg=mido.Message("pitchwheel", channel=0, pitch=0, time=0)
            ))

        note_off_ticks: List[int] = []
        for idx, note in enumerate(sorted_notes):
            is_inner = is_chord and 0 < idx < len(sorted_notes) - 1
            note_on_tick = note_on_ticks[idx]

            # Duração articulada (preserva sustentação integral da corda somada se for origem de bend)
            raw_dur = note.end_tick - note.start_tick
            if note.is_bend_origin:
                art_dur = max(10, int(round(raw_dur * 0.98)))
            else:
                art_dur = humanizer.articulate_duration(
                    raw_dur,
                    note.staccato,
                    note.palm_mute,
                    note.hammer_on or note.slur or note.pull_off or auto_ho or auto_po,
                    note.let_ring,
                    note.accent or note.marcato,
                )
            note_off_tick = max(note_on_tick + 10, note_on_tick + art_dur)
            if total_score_ticks > 0:
                note_off_tick = min(total_score_ticks, note_off_tick)
            note_off_ticks.append(note_off_tick)

            # Velocity humanizada com boost em acentos
            vel = humanizer.velocity(
                pick_dir,
                note.beat_pos,
                note.accent or note.marcato,
                note.staccato,
                note.palm_mute,
                note.dead_note,
                note.dynamic_base_vel,
                is_inner,
            )
            vel = engine.humanize_micro_velocity(vel)

            scheduled.append(MidiScheduledEvent(
                tick=note_on_tick, priority=5,
                msg=mido.Message("note_on", channel=0, note=note.pitch, velocity=vel, time=0)
            ))
            scheduled.append(MidiScheduledEvent(
                tick=note_off_tick, priority=1,
                msg=mido.Message("note_off", channel=0, note=note.pitch, velocity=0, time=0)
            ))
            last_pitch_ended[note.pitch] = note_off_tick

        actual_note_start = min(note_on_ticks)
        actual_note_end   = max(note_off_ticks)

        next_grp_start: Optional[int] = None
        for ng in ordered_groups[g_idx + 1:]:
            ng_play = [n for n in ng if not n.is_bend_target]
            if ng_play:
                next_grp_start = min(n.start_tick for n in ng_play)
                break
        curve_end = actual_note_end
        if next_grp_start is not None:
            curve_end = min(curve_end, max(actual_note_start + 1, next_grp_start - KEYSWITCH_LEAD_TICKS - 4))

        # Bends contínuos por pitchwheel
        bend_offset_semitones = 0.0
        if use_guitar_bend and guitar_bends_start:
            bend_offset_semitones = _build_guitar_bend_curve(
                guitar_bends_start[0], actual_note_start, curve_end, pbr_range, scheduled
            )

        if grp_gliss and lead.gliss_target_pitch is not None:
            _build_glissando_curve(
                lead.pitch, lead.gliss_target_pitch,
                actual_note_start, curve_end, pbr_range, scheduled
            )

        # Vibrato mecânico e CC1 (nunca sobrepõe GuitarBend/Bend/Glissando nem ultrapassa note_off ou próxima nota)
        grp_vibrato = any(n.vibrato_spanner for n in playable_notes)
        auto_vib = engine.should_auto_vibrato(playable_notes, grp_vibrato, has_explicit_bend)

        if (grp_vibrato or auto_vib) and not has_explicit_bend:
            generate_mechanical_vibrato(
                actual_note_start, curve_end,
                bend_offset_semitones,
                bpm,
                scheduled,
                rng,
                pbr_range,
                lead.dynamic_base_vel,
            )
            vibrato_cc1_curve(actual_note_start, curve_end, bpm, scheduled, rng)

        prev_group = playable_notes

    if total_score_ticks > 0:
        for ev in scheduled:
            if ev.tick > total_score_ticks:
                ev.tick = total_score_ticks

    # Garantir separação mínima de segurança (SAFETY_GAP_TICKS) entre note_off e próximo note_on do mesmo pitch
    scheduled.sort(key=lambda e: (e.tick, e.priority))
    active_on_by_pitch: Dict[int, List[MidiScheduledEvent]] = {}
    pairs_by_pitch: Dict[int, List[Tuple[MidiScheduledEvent, MidiScheduledEvent]]] = {}
    for ev in scheduled:
        if ev.msg.type == "note_on" and ev.msg.velocity > 0:
            active_on_by_pitch.setdefault(ev.msg.note, []).append(ev)
        elif ev.msg.type == "note_off" or (ev.msg.type == "note_on" and ev.msg.velocity == 0):
            stack = active_on_by_pitch.get(ev.msg.note)
            if stack:
                on_ev = stack.pop(0)
                pairs_by_pitch.setdefault(ev.msg.note, []).append((on_ev, ev))

    for pitch, pairs in pairs_by_pitch.items():
        for i in range(len(pairs) - 1):
            cur_on, cur_off = pairs[i]
            nxt_on, nxt_off = pairs[i + 1]
            if cur_off.tick > nxt_on.tick - SAFETY_GAP_TICKS:
                cur_off.tick = max(cur_on.tick + 1, nxt_on.tick - SAFETY_GAP_TICKS)
                if nxt_on.tick < cur_off.tick + SAFETY_GAP_TICKS:
                    nxt_on.tick = cur_off.tick + SAFETY_GAP_TICKS
                    nxt_off.tick = max(nxt_on.tick + 1, nxt_off.tick)

    # Escrita MIDI com ordenação temporal estrita
    scheduled.sort(key=lambda e: (e.tick, e.priority))

    mid = mido.MidiFile(ticks_per_beat=TICKS_PER_BEAT)
    track = mido.MidiTrack()
    mid.tracks.append(track)

    last_tick = 0
    for ev in scheduled:
        delta = max(0, ev.tick - last_tick)
        ev.msg.time = delta
        track.append(ev.msg)
        last_tick = ev.tick

    eot_delta = max(0, total_score_ticks - last_tick) if total_score_ticks > 0 else 0
    track.append(mido.MetaMessage("end_of_track", time=eot_delta))
    mid.save(output_path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Conversor MuseScore 4 (.mscz/.mscx) para MIDI articulado SFZ Metal-GTX v2.0."
    )
    parser.add_argument("entrada",    help="Arquivo de entrada .mscz ou .mscx")
    parser.add_argument("mapeamento", help="Arquivo .txt de mapeamento (chave = valor_midi)")
    parser.add_argument("saida",      help="Arquivo MIDI de saída .mid")
    parser.add_argument(
        "--staff", type=int, default=1,
        help="Número da pauta a converter (1 = primeira, padrão)."
    )
    parser.add_argument(
        "--seed", type=int, default=42,
        help="Semente aleatória para humanização (padrão: 42)."
    )
    args = parser.parse_args()

    mapping = load_mapping(args.mapeamento)
    tree    = open_mscx_tree(args.entrada)

    mscx_parser = MscxParser(tree, staff_num=args.staff, mapping=mapping)
    notes, tempo_events, time_sig_events = mscx_parser.parse()

    if not notes:
        print(
            f"[AVISO] Nenhuma nota encontrada no Staff {args.staff}. "
            "Verifique --staff e o arquivo de entrada.",
            file=sys.stderr,
        )

    build_midi(
        notes, tempo_events, time_sig_events, mapping, args.saida,
        seed=args.seed,
        total_score_ticks=mscx_parser.total_score_ticks,
    )
    print(
        f"Conversão concluída: {len(notes)} notas no Staff {args.staff} → '{args.saida}'"
    )


if __name__ == "__main__":
    main()
