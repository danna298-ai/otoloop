"""指示書から標準MIDIファイル(SMF タイプ1)を書き出す。外部ライブラリなし。

OtoLoop の音色は MIDI に入らないので、GM音色に近いものを割り当てる。
DAW で開いて好きな音源(SoundFont / VST)に差し替える前提。
"""
import struct

from .engine import track_events, part_volume, note_to_midi

TPQ = 480  # 4分音符あたりの tick 数

# OtoLoop の楽器 → GM 音色番号(0始まり)
GM_PROGRAM = {
    "pad": 89, "epiano": 4, "bass": 38, "bell": 9, "drone": 94, "metal": 14,
    "musicbox": 10, "riser": 101, "whoosh": 121, "crawl": 122, "tone": 80, "hiss": 121, "pluck": 24, "strings": 48, "choir": 52, "pulse": 80, "triangle": 38, "wave": 81,
    "sparkle": 98,
}
# 打楽器 → GM ドラムのノート番号(10ch)
GM_DRUM = {
    "kick": 36, "rim": 37, "hat": 42, "shaker": 70, "heartbeat": 35,
    "knock": 76, "impact": 49, "noise": 38, "click": 37, "clank": 56,
    "footstep": 41, "explosion": 57, "pipe": 53,
    "creak": 77, "glass": 81, "bird": 80, "drop": 75, "voice": 78,
}


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _chunk(kind, data):
    return kind + struct.pack(">I", len(data)) + data


def _track(events):
    """events: [(tick, 並び順, bytes)] → MTrk"""
    events.sort(key=lambda e: (e[0], e[1]))
    data = b""
    last = 0
    for tick, _, msg in events:
        data += _vlq(tick - last) + msg
        last = tick
    data += _vlq(0) + b"\xff\x2f\x00"
    return _chunk(b"MTrk", data)


def _meta_text(kind, text):
    b = text.encode("utf-8")
    return bytes([0xFF, kind]) + _vlq(len(b)) + b


def _clamp7(x):
    return int(max(0, min(127, round(x))))


def spec_to_midi(spec):
    """指示書を MIDI のバイト列にする(ループ曲・効果音どちらも可)"""
    from .arrange import expand
    spec = expand(spec)
    is_sfx = spec.get("type") == "sfx"
    bpm = 120 if is_sfx else spec["bpm"]
    bpb = 4 if is_sfx else spec.get("beats_per_bar", 4)
    tempo = int(60_000_000 / bpm)

    head = [(0, 0, b"\xff\x51\x03" + tempo.to_bytes(3, "big")),
            (0, 0, bytes([0xFF, 0x58, 0x04, bpb, 2, 24, 8])),
            (0, 0, _meta_text(0x03, spec.get("title", "OtoLoop")))]
    if not is_sfx:
        end_tick = int(round(spec["bars"] * bpb * TPQ))
        if spec.get("intro_bars"):
            head.append((int(round(spec["intro_bars"] * bpb * TPQ)), 0, _meta_text(0x06, "loop start")))
        head.append((end_tick, 0, _meta_text(0x06, "loop end")))
    tracks = [_track(head)]

    if is_sfx:
        parts = []
        for i, ev in enumerate(spec.get("events", [])):
            beat = ev.get("at", 0) * bpm / 60
            ln = ev.get("length", 0.5) * bpm / 60
            ps = ev.get("pitch", [])
            ps = ps if isinstance(ps, list) else [ps]
            midis = [] if ev["instrument"] in GM_DRUM else [note_to_midi(m) for m in ps]
            parts.append((ev.get("name", f"event{i}"), ev, [(beat, ln, midis, ev.get("vel", 0.8))]))
    else:
        parts = [(tr.get("name", f"track{i}"), tr, track_events(spec, tr)) for i, tr in enumerate(spec["tracks"])]

    ch_next = 0
    for name, item, events in parts:
        if item.get("mute"):
            continue
        kind = item["instrument"]
        drum = kind in GM_DRUM
        if drum:
            ch = 9
        else:
            if ch_next == 9:
                ch_next += 1
            ch = ch_next % 16
            ch_next += 1
        evs = [(0, 0, _meta_text(0x03, name))]
        if not drum:
            evs.append((0, 1, bytes([0xC0 | ch, GM_PROGRAM.get(kind, 0)])))
        vol = part_volume(item, 0.7 if is_sfx else 0.5)
        evs.append((0, 2, bytes([0xB0 | ch, 7, _clamp7(vol * 200)])))
        evs.append((0, 2, bytes([0xB0 | ch, 10, _clamp7(64 + item.get("pan", 0) * 63)])))
        for (sb, ln, midis, v) in events:
            on = int(round(sb * TPQ))
            vel = max(1, _clamp7(v * 127))
            notes = [GM_DRUM[kind]] if drum else [int(round(m)) for m in midis]
            off = on + max(1, int(round((0.25 if drum else ln) * TPQ)))
            for nt in notes:
                nt = _clamp7(nt)
                evs.append((on, 4, bytes([0x90 | ch, nt, vel])))
                evs.append((off, 3, bytes([0x80 | ch, nt, 0])))
        tracks.append(_track(evs))

    header = _chunk(b"MThd", struct.pack(">HHH", 1, len(tracks), TPQ))
    return header + b"".join(tracks)


def write_midi(spec, path):
    with open(path, "wb") as f:
        f.write(spec_to_midi(spec))
    return path
