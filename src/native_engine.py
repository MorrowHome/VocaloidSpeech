"""Experimental Windows x64 interop with the *installed* VOCALOID engine.

No editor executable, plugin window or synthesized substitute is used.
The private ABI here is specific to the locally inspected 6.1.0.1 native modules.
The DSE (concatenative) track supports legacy voicebanks; no DNN track is created.
"""

from __future__ import annotations

import ctypes as C
from dataclasses import dataclass
import os
from pathlib import Path
import time


PTR = C.c_void_p
INT = C.c_int32
SIZE = C.c_size_t
BOOL = C.c_bool  # Native C++ bool, not Win32 BOOL.
WSTR = C.c_wchar_p


class SequenceData(C.Structure):
    _fields_ = [("sampling_rate", INT), ("max_tracks", C.c_uint64), ("max_undo", C.c_uint64)]


class NoteEvent(C.Structure):
    _fields_ = [("duration", INT), ("number", INT), ("velocity", INT)]


class NoteExpression(C.Structure):
    _fields_ = [
        ("accent", INT), ("decay", INT), ("bend_depth", INT),
        ("bend_length", INT), ("opening", INT),
        ("rise_port", BOOL), ("fall_port", BOOL),
    ]


class AiNoteExpression(C.Structure):
    # The ABI requires this argument even on a non-AI/DSE track.
    _fields_ = [(name, C.c_float) for name in (
        "pitch_fine", "pitch_drift_start", "pitch_drift_end", "pitch_scaling_center",
        "pitch_scaling_origin", "pitch_transition_start", "pitch_transition_end",
        "amplitude_whole", "amplitude_start", "amplitude_end",
        "formant_whole", "formant_start", "formant_end",
    )]


class EngineError(RuntimeError):
    pass


def verify_native_layouts():
    """Check the ABI against metadata captured from the installed vendor wrapper.

    Decompiled C# groups public fields ahead of auto-properties. Its printed
    order is NOT the CLR field order, so size checks alone cannot catch this.
    """
    import json
    from runtime_paths import resource_root
    source = resource_root() / "fixtures/native_abi_6_1.json"
    snapshot = json.loads(source.read_text(encoding="utf-8-sig"))
    structures = {
        "VSMSequenceData": (SequenceData, {"SamplingRate": "sampling_rate", "MaxNumTracks": "max_tracks", "MaxUndoCount": "max_undo"}),
        "VSMNoteEvent": (NoteEvent, {"Duration": "duration", "Number": "number", "Velocity": "velocity"}),
        "VSMNoteExpression": (NoteExpression, {"Accent": "accent", "Decay": "decay", "BendDepth": "bend_depth", "BendLength": "bend_length", "Opening": "opening", "RisePort": "rise_port", "FallPort": "fall_port"}),
        "VSMAiNoteExpression": (AiNoteExpression, {"".join(word.title() for word in name.split("_")): name for name, _ in AiNoteExpression._fields_}),
    }
    for layout in snapshot["structs"]:
        structure, names = structures[layout["name"]]
        if C.sizeof(structure) != layout["size"]:
            raise EngineError(f"Native ABI size mismatch: {layout['name']}")
        for field in layout["fields"]:
            name = field["name"].removeprefix("<").removesuffix(">k__BackingField")
            if getattr(structure, names[name]).offset != field["offset"]:
                raise EngineError(f"Native ABI field offset mismatch: {layout['name']}.{name}")


@dataclass(frozen=True)
class FixedNote:
    position: int
    duration: int
    number: int
    lyric: str
    phonemes: str
    velocity: int = 64
    expression: dict | None = None


CONTROLLER_TYPES = {"DYN": 1, "PBS": 2, "PIT": 4, "BRE": 6, "BRI": 7, "CLE": 8, "POR": 9}


@dataclass(frozen=True)
class ControlPoint:
    position: int
    controller: str
    value: int


@dataclass(frozen=True)
class FixedScore:
    notes: tuple[FixedNote, ...]
    duration: int
    tempo: int = 12000
    controls: tuple[ControlPoint, ...] = ()
    speech_mode: bool = False

    @classmethod
    def from_dict(cls, value):
        notes = tuple(FixedNote(**note) for note in value["notes"])
        duration, tempo = value["duration"], value.get("tempo", 12000)
        if type(duration) is not int or not 1 <= duration <= 480 * 120:
            raise EngineError("Fixed fixture duration must be 1..57600 ticks")
        if type(tempo) is not int or not 2000 <= tempo <= 30000:
            raise EngineError("Fixture tempo must be 2000..30000 (hundredths of BPM)")
        if not notes:
            raise EngineError("Fixture has no notes")
        previous_end = 0
        for note in notes:
            if any(type(v) is not int for v in (note.position, note.duration, note.number, note.velocity)):
                raise EngineError("Note positions, durations, pitches and velocities must be integers")
            if note.position < previous_end or note.duration <= 0 or note.position + note.duration > duration:
                raise EngineError("Fixture notes must be ordered, non-overlapping and contained in the part")
            if not 0 <= note.number <= 127 or not 1 <= note.velocity <= 127:
                raise EngineError("Invalid MIDI pitch or velocity")
            if not isinstance(note.lyric, str) or not note.lyric or not isinstance(note.phonemes, str) or not note.phonemes:
                raise EngineError("Each fixture note requires explicit lyrics and phonemes")
            if note.expression is not None:
                allowed = {name for name, _ in NoteExpression._fields_}
                if not isinstance(note.expression, dict) or set(note.expression) - allowed:
                    raise EngineError("Unknown note expression field")
                for name, expression_value in note.expression.items():
                    if name in ("rise_port", "fall_port"):
                        if type(expression_value) is not bool:
                            raise EngineError("Portamento flags must be boolean")
                    elif type(expression_value) is not int or not 0 <= expression_value <= 127:
                        raise EngineError("Note expression value must be an integer in 0..127")
            previous_end = note.position + note.duration
        controls = tuple(ControlPoint(**point) for point in value.get("controls", []))
        last_position = {}
        for point in controls:
            if point.controller not in CONTROLLER_TYPES:
                raise EngineError(f"Unknown controller: {point.controller}")
            if type(point.position) is not int or not 0 <= point.position < duration:
                raise EngineError("Controller position is outside the part")
            if point.position <= last_position.get(point.controller, -1):
                raise EngineError("Controller points must be strictly ordered for each controller")
            last_position[point.controller] = point.position
            low, high = (-8192, 8191) if point.controller == "PIT" else (0, 127)
            if point.controller == "PBS":
                low, high = 1, 24
            if type(point.value) is not int or not low <= point.value <= high:
                raise EngineError(f"Controller value out of range: {point.controller}")
        speech_mode = value.get("speech_mode", False)
        if type(speech_mode) is not bool:
            raise EngineError("speech_mode must be boolean")
        return cls(notes, duration, tempo, controls, speech_mode)


class NativeEngine:
    def __init__(self, engine_dir: Path, expression_dir: Path, log=None):
        if os.name != "nt" or C.sizeof(PTR) != 8:
            raise EngineError("This ABI requires Windows x64 Python.")
        self.log = log or (lambda event, **fields: None)
        verify_native_layouts()
        self.engine_dir = engine_dir.resolve(strict=True)
        self.expression_dir = expression_dir.resolve(strict=True)
        from win_evidence import file_version
        for name in ("vdm.dll", "vsm.dll", "dse.dll"):
            actual = file_version(self.engine_dir / name)
            if actual != [6, 1, 0, 1]:
                raise EngineError(f"Untested native ABI: {name} version {actual}; expected 6.1.0.1")
        self.db = self.dse = self.manager = self.sequence = None
        self._dse_initialized = False
        self._dll_dir = os.add_dll_directory(str(self.engine_dir))
        C.windll.kernel32.SetErrorMode(0x8003)  # No OS error/crash dialog.
        self.vdm = C.CDLL(str(self.engine_dir / "vdm.dll"))
        self.dse_lib = C.CDLL(str(self.engine_dir / "dse.dll"))
        self.vsm = C.CDLL(str(self.engine_dir / "vsm.dll"))
        self._bind_functions()

    def _bind(self, lib, name, result, *arguments):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, list(arguments)
        return fn

    def _bind_functions(self):
        b = self._bind
        self.create_db = b(self.vdm, "VDM_createDatabaseManager", PTR, WSTR, WSTR, C.POINTER(INT))
        self.destroy_db = b(self.vdm, "VDM_DatabaseManager_destroy", None, PTR)
        self.count_banks = b(self.vdm, "VDM_DatabaseManager_numVoiceBanks", SIZE, PTR, INT)
        self.bank_at = b(self.vdm, "VDM_DatabaseManager_voiceBankByIndex", PTR, PTR, SIZE, INT)
        self.bank_fields = {
            field: b(self.vdm, "VDM_VoiceBank_" + field, WSTR, PTR)
            for field in ("compID", "name", "path", "componentName")
        }
        self.bank_lang = b(self.vdm, "VDM_VoiceBank_nativeLangID", INT, PTR)
        self.bank_version = b(self.vdm, "VDM_VoiceBank_version", BOOL, PTR, C.POINTER(INT), C.POINTER(INT), C.POINTER(INT))
        self.create_dse = b(self.dse_lib, "VIS_DSE_CreateManager", PTR)
        self.initialize_dse = b(self.dse_lib, "VIS_DSE_InitializeManager", INT, PTR, PTR)
        self.terminate_dse = b(self.dse_lib, "VIS_DSE_TerminateManager", INT, PTR)
        self.destroy_dse = b(self.dse_lib, "VIS_DSE_DestroyManager", None, PTR)
        self.create_manager = b(self.vsm, "VIS_VSM_WVSMModuleIF_createManager", PTR, WSTR, WSTR)
        prefix = "VIS_VSM_WIVSMSequenceManager_"
        self.set_db = b(self.vsm, prefix + "setDatabaseManager", None, PTR, PTR)
        self.set_dse = b(self.vsm, prefix + "setDSEManager", None, PTR, PTR)
        self.new_sequence = b(self.vsm, prefix + "createSequence", PTR, PTR, C.POINTER(SequenceData))
        self.open_sequence = b(self.vsm, prefix + "openSequence", PTR, PTR, WSTR, WSTR, C.POINTER(SequenceData))
        self.parser_error = b(self.vsm, prefix + "lastErrorMessageVsqParser", WSTR, PTR)
        self.destroy_manager = b(self.vsm, prefix + "destroy", BOOL, PTR)
        self.manager_error = b(self.vsm, prefix + "lastError", INT, PTR)
        prefix = "VIS_VSM_WIVSMSequence_"
        self.seq_error = b(self.vsm, prefix + "lastError", INT, PTR)
        self.insert_tempo = b(self.vsm, prefix + "insertTempo", PTR, PTR, INT, INT)
        self.insert_track = b(self.vsm, prefix + "insertMidiTrack", PTR, PTR, SIZE, WSTR)
        self.track_at = b(self.vsm, prefix + "track", PTR, PTR, SIZE)
        self.commit = b(self.vsm, prefix + "commit", BOOL, PTR, BOOL)
        self.close_sequence = b(self.vsm, prefix + "close", BOOL, PTR)
        self.start_rendering = b(self.vsm, prefix + "startAsyncRendering", None, PTR)
        self.stop_rendering = b(self.vsm, prefix + "stopAsyncRendering", None, PTR)
        self.finished_rendering = b(self.vsm, prefix + "isFinishedRendering", BOOL, PTR)
        self.invoke_observers = b(self.vsm, prefix + "invokeRendererObservers", None, PTR)
        self.part_error = b(self.vsm, "VIS_VSM_WIVSMPart_lastError", INT, PTR)
        self.insert_part = b(self.vsm, "VIS_VSM_WIVSMMidiTrack_insertPart", PTR, PTR, INT, INT, WSTR)
        self.part_at = b(self.vsm, "VIS_VSM_WIVSMMidiTrack_part", PTR, PTR, SIZE)
        prefix = "VIS_VSM_WIVSMMidiPart_"
        self.set_voice = b(self.vsm, prefix + "setVoiceBankID", BOOL, PTR, WSTR)
        self.get_voice = b(self.vsm, prefix + "voiceBankID", WSTR, PTR)
        self.get_voice_name = b(self.vsm, prefix + "voiceName", WSTR, PTR)
        self.default_expression = b(self.vsm, prefix + "defaultNoteExpressionData", None, PTR, C.POINTER(NoteExpression))
        self.default_ai_expression = b(self.vsm, prefix + "defaultAiNoteExpressionData", None, PTR, C.POINTER(AiNoteExpression))
        self.insert_note = b(self.vsm, prefix + "insertNote", PTR, PTR, INT,
            C.POINTER(NoteEvent), C.POINTER(NoteExpression), C.POINTER(AiNoteExpression), WSTR, WSTR, BOOL, INT)
        self.insert_controller = b(self.vsm, prefix + "insertController", PTR, PTR, INT, INT, INT)
        self.count_controllers = b(self.vsm, prefix + "numController", SIZE, PTR, INT)
        self.note_at = b(self.vsm, prefix + "note", PTR, PTR, SIZE)
        self.count_notes = b(self.vsm, prefix + "numNotes", SIZE, PTR)
        self.set_vibrato_duration = b(self.vsm, "VIS_VSM_WIVSMNote_setVibratoDuration", BOOL, PTR, INT)
        self.get_note_expression = b(self.vsm, "VIS_VSM_WIVSMNote_expression", None, PTR, C.POINTER(NoteExpression))
        self.set_note_expression = b(self.vsm, "VIS_VSM_WIVSMNote_setExpression", BOOL, PTR, C.POINTER(NoteExpression))
        self.render_part = b(self.vsm, prefix + "render", INT, PTR, WSTR)
        self.valid_wave = b(self.vsm, prefix + "hasValidRenderedWave", BOOL, PTR)
        self.part_wave = b(self.vsm, prefix + "waveFilePath", WSTR, PTR)

    def initialize(self):
        self.log("database.create")
        result = INT(-1)
        self.db = self.create_db("VOCALOID6", str(self.expression_dir), C.byref(result))
        if not self.db or result.value != 0:
            raise EngineError(f"Database initialization failed: {result.value}")
        banks = []
        for index in range(self.count_banks(self.db, 0)):  # 0 = DSE, 1 = DNN.
            bank = self.bank_at(self.db, index, 0)
            item = {key: fn(bank) for key, fn in self.bank_fields.items()}
            version = [INT(), INT(), INT()]
            self.bank_version(bank, *(C.byref(v) for v in version))
            item.update(language_id=self.bank_lang(bank), version=[v.value for v in version])
            banks.append(item)
        self.banks = banks
        self.log("database.enumerated", banks=banks)
        self.log("dse.initialize")
        self.dse = self.create_dse()
        result_code = self.initialize_dse(self.dse, self.db) if self.dse else None
        if result_code != 0:
            raise EngineError(f"DSE initialization failed: {result_code}")
        self._dse_initialized = True
        self.manager = self.create_manager("VOCALOID6", "6.1.0.1")
        if not self.manager:
            raise EngineError("Sequence manager creation failed")
        self.set_db(self.manager, self.db)
        self.set_dse(self.manager, self.dse)
        self.log("engine.initialized")
        return banks

    def render_fixed(self, voice_id: str, output: Path, score: FixedScore):
        bank = next((b for b in self.banks if b["compID"] == voice_id), None)
        if bank is None:
            raise EngineError(f"Requested voice is not registered with this engine; no fallback: {voice_id}")
        if self.sequence:
            raise EngineError("Close the previous sequence before rendering another score")
        data = SequenceData(44100, 4, 0)
        self.sequence = self.new_sequence(self.manager, C.byref(data))
        if not self.sequence:
            raise EngineError(f"Sequence creation failed: {self.manager_error(self.manager)}")
        if not self.insert_tempo(self.sequence, 0, score.tempo):
            raise EngineError(f"Tempo insertion failed: {self.seq_error(self.sequence)}")
        track = self.insert_track(self.sequence, 0, "Headless DSE proof")
        if not track:
            raise EngineError(f"Track creation failed: {self.seq_error(self.sequence)}")
        part = self.insert_part(track, 1920, score.duration, "Explicit fixed lyrics and notes")
        if not part or not self.set_voice(part, voice_id):
            raise EngineError("Could not select requested voicebank")
        actual_voice = self.get_voice(part)
        if actual_voice != voice_id:
            raise EngineError(f"Voice mismatch: requested {voice_id}, actual {actual_voice}")
        self.log("voice.selected", requested=voice_id, actual=actual_voice, name=self.get_voice_name(part))
        expression, ai_expression = NoteExpression(), AiNoteExpression()
        self.default_expression(part, C.byref(expression))
        self.default_ai_expression(part, C.byref(ai_expression))
        if score.speech_mode:
            expression.rise_port = expression.fall_port = False
            expression.bend_depth = expression.bend_length = 0
            expression.accent = expression.decay = 0
            expression.opening = 127
        for note_index, fixed in enumerate(score.notes):
            note = NoteEvent(fixed.duration, fixed.number, fixed.velocity)
            current_expression = NoteExpression.from_buffer_copy(expression)
            for key, value in (fixed.expression or {}).items():
                setattr(current_expression, key, value)
            pointer = self.insert_note(part, fixed.position, C.byref(note), C.byref(current_expression),
                C.byref(ai_expression), fixed.lyric, fixed.phonemes, True, bank["language_id"])
            if not pointer:
                raise EngineError(f"Note insertion failed at tick {fixed.position}: {self.part_error(part)}")
            if score.speech_mode and not self.set_vibrato_duration(pointer, 0):
                raise EngineError(f"Could not disable singing vibrato: {self.part_error(part)}")
            if score.speech_mode and note_index == 0:
                actual_expression = NoteExpression()
                self.get_note_expression(pointer, C.byref(actual_expression))
                values = {name: getattr(actual_expression, name) for name, _ in NoteExpression._fields_}
                self.log("note.expression.readback", **values)
                if any(getattr(actual_expression, name) != getattr(current_expression, name)
                        for name, _ in NoteExpression._fields_):
                    raise EngineError("Native speech expression readback mismatch")
        for point in score.controls:
            pointer = self.insert_controller(part, point.position, CONTROLLER_TYPES[point.controller], point.value)
            if not pointer:
                raise EngineError(f"Controller insertion failed: {point.controller}@{point.position}: {self.part_error(part)}")
        if score.controls:
            self.log("controllers.inserted", count=len(score.controls),
                types=sorted({point.controller for point in score.controls}), speech_mode=score.speech_mode)
        self.start_rendering(self.sequence)
        started = time.perf_counter()
        if not self.commit(self.sequence, False):
            raise EngineError(f"Sequence commit failed: {self.seq_error(self.sequence)}")
        output = output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        self.log("render.begin", output=str(output))
        while not self.valid_wave(part) and time.perf_counter() - started < 30:
            self.invoke_observers(self.sequence)
            if self.finished_rendering(self.sequence) and time.perf_counter() - started > 0.2:
                break
            time.sleep(0.01)
        self.log("synthesis.returned", seconds=time.perf_counter() - started,
            sequence_error=self.seq_error(self.sequence), part_error=self.part_error(part),
            valid_wave=self.valid_wave(part), cache_wave=self.part_wave(part),
            voice_id=self.get_voice(part), voice_name=self.get_voice_name(part))
        if not self.valid_wave(part):
            raise EngineError("Native synthesis did not produce a valid rendered part")
        if self.get_voice(part) != voice_id:
            raise EngineError("Voice identity changed during synthesis")
        result = self.render_part(part, str(output))
        self.log("render.returned", result=result, seconds=time.perf_counter() - started,
            valid_wave=self.valid_wave(part), cache_wave=self.part_wave(part))
        if result != 0 or not output.is_file():
            raise EngineError(f"Render did not produce an output WAV; code {result}")
        return {"bank": bank, "render_seconds": time.perf_counter() - started, "output": str(output),
            "note_count": len(score.notes), "controller_count": len(score.controls)}

    def render_vsqx(self, voice_id: str, score_path: Path, output: Path | None, timeout_seconds=300, expression_policy="current"):
        """Import score data and explicitly apply the chosen note expression policy.

        This is file transport inside the worker, never an editor automation.
        The caller must still independently validate the exported PCM.
        """
        if self.sequence:
            raise EngineError("Close the previous sequence before importing another score")
        if not any(bank["compID"] == voice_id for bank in self.banks):
            raise EngineError(f"Requested voice is not registered; no fallback: {voice_id}")
        if not (self.engine_dir / "vsq4.xsd").is_file():
            raise EngineError("Native VSQX schema is missing from the runtime")
        started = time.perf_counter()
        data = SequenceData(44100, 4, 0)
        self.sequence = self.open_sequence(self.manager, str(score_path.resolve(strict=True)),
            str(self.engine_dir), C.byref(data))
        if not self.sequence:
            raise EngineError(f"Native score import failed: {self.manager_error(self.manager)}; {self.parser_error(self.manager)}")
        track = self.track_at(self.sequence, 0)
        part = self.part_at(track, 0) if track else None
        if not part or self.get_voice(part) != voice_id:
            raise EngineError("Imported score did not retain the requested voicebank")
        self.log("voice.selected", requested=voice_id, actual=self.get_voice(part), name=self.get_voice_name(part))
        # The V6 importer does not preserve all V4 nStyle fields. Read the
        # unmodified source's emitted values rather than inventing expressions.
        import xml.etree.ElementTree as ET
        tree = ET.parse(score_path)
        xml_notes = tree.findall(".//{*}note")
        if self.count_notes(part) != len(xml_notes):
            raise EngineError("Native importer changed the source note count")
        opening = sorted((int(cc.find("{*}t").text), int(cc.find("{*}v").text))
            for cc in tree.findall(".//{*}cc") if cc.find("{*}v").get("id") == "O")
        names = {"accent": "accent", "decay": "decay", "bendDep": "bend_depth", "bendLen": "bend_length",
            "opening": "opening", "risePort": "rise_port", "fallPort": "fall_port"}
        if expression_policy not in ("none", "source", "current"):
            raise ValueError("Unknown expression import policy")
        for index, xml_note in enumerate(xml_notes if expression_policy != "none" else []):
            note = self.note_at(part, index)
            current = NoteExpression()
            self.get_note_expression(note, C.byref(current))
            for value in xml_note.findall("{*}nStyle/{*}v"):
                if value.get("id") in names:
                    name = names[value.get("id")]
                    setattr(current, name, bool(int(value.text)) if name.endswith("port") else int(value.text))
            tick = int(xml_note.find("{*}t").text)
            if opening and expression_policy == "current":
                current.opening = next((value for t, value in reversed(opening) if t <= tick), opening[0][1])
            if not self.set_note_expression(note, C.byref(current)) or not self.set_vibrato_duration(note, 0):
                raise EngineError("Could not preserve source note expressions")
        first_note = self.note_at(part, 0)
        if not first_note:
            raise EngineError("Imported score has no notes")
        expression = NoteExpression()
        self.get_note_expression(first_note, C.byref(expression))
        self.log("note.expression.readback", **{name: getattr(expression, name) for name, _ in expression._fields_})
        self.log("native.imported", source=str(score_path), controller_counts={i: self.count_controllers(part, i) for i in range(14)})
        self.start_rendering(self.sequence)
        committed = self.commit(self.sequence, False)
        # A freshly imported, already committed score has no edit-history stage.
        if not committed and self.seq_error(self.sequence):
            raise EngineError(f"Imported sequence commit failed: {self.seq_error(self.sequence)}")
        while not self.valid_wave(part) and time.perf_counter() - started < timeout_seconds:
            self.invoke_observers(self.sequence)
            time.sleep(.01)
        if not self.valid_wave(part):
            raise EngineError(f"Native score produced no synthesized wave: {self.part_error(part)}")
        if self.get_voice(part) != voice_id:
            raise EngineError("Voice identity changed during imported synthesis")
        if output is None:
            # Preview reads the native renderer's own PCM cache into memory.
            # Do not call render_part, create an export WAV, or publish a file.
            cache = self.part_wave(part)
            if not cache or not Path(cache).is_file():
                raise EngineError("Native preview PCM cache is unavailable")
            audio = Path(cache).read_bytes()
            self.log("preview.returned", seconds=time.perf_counter() - started, bytes=len(audio),
                transport="native PCM cache to memory; no WAV export")
            return {"render_seconds": time.perf_counter() - started, "wave_bytes": audio,
                "bank": next(b for b in self.banks if b["compID"] == voice_id)}
        output = output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        result = self.render_part(part, str(output))
        if result != 0 or not output.is_file():
            raise EngineError(f"Native imported score did not export WAV: {result}")
        self.log("render.returned", result=result, seconds=time.perf_counter() - started, valid_wave=True, transport="native VSQX parser")
        return {"render_seconds": time.perf_counter() - started, "output": str(output), "bank": next(b for b in self.banks if b["compID"] == voice_id)}

    def release_sequence(self):
        if self.sequence:
            self.stop_rendering(self.sequence)
            self.close_sequence(self.sequence)
            self.sequence = None

    def close(self):
        self.release_sequence()
        if self.manager:
            self.destroy_manager(self.manager)
            self.manager = None
        if self.dse:
            if self._dse_initialized:
                self.terminate_dse(self.dse)
            self.destroy_dse(self.dse)
            self.dse = None
        if self.db:
            self.destroy_db(self.db)
            self.db = None

