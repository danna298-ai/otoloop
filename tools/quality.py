"""見本の品質基準チェック。python tools/quality.py [名前...]  (--json で機械可読)

基準(GUIDE と README に記載):
- BGM(ループ): -18 LUFS ±1。環境音ループ(名前が ind_ / amb_ で始まる)は下に敷くので -20 ±1
- 効果音: 種類ごとの目安 ±1(下の SFX_TARGET と SFX_OVERRIDE)
- ピーク: true peak -1 dBTP 以下
- ループのつなぎ目: 段差の比(jump_ratio)が 1 未満

--extras で、配布 zip に入れる雰囲気違いの版と重ねて使う版(tools/extras.json)も同じ基準で確かめる
(重ねて使う版は、全部を重ねた音のラウドネスと、層ごとの true peak を見る)。
"""
import json, os, sys
from concurrent.futures import ProcessPoolExecutor
from otoloop.engine import load_spec
from otoloop.io import list_examples
from otoloop.analysis import analyze_spec
import importlib.resources as ir

BGM_LUFS = -18.0
AMBIENCE_LUFS = -20.0
AMBIENCE_PREFIX = ("ind_", "amb_")
TOL = 1.0
PEAK_MAX = -1.0
# 効果音は短く、ラウドネスの意味が種類で変わる。UI・工場・アクションは -16、ホラーは静けさとの対比で -18、
# 足音は何度も鳴る脇役なので -20
SFX_TARGET = {"jingle_": -16.0, "sfx_toon_": -16.0, "sfx_life_": -16.0, "sfx_ui_": -16.0, "sfx_ind_": -16.0, "sfx_act_": -16.0, "sfx_retro_": -16.0,
              "sfx_horror_": -18.0, "sfx_step_": -20.0}
SFX_DEFAULT = -16.0
# 音量より存在感が大事な一瞬の音は、LUFS を測ると極端に低く出るので対象外(ピークだけ見る)
LUFS_EXEMPT_SEC = 0.25


# 個別の目安: 驚かせる音は大きく、遠くから通り過ぎる音は小さく
SFX_OVERRIDE = {"sfx_jumpscare": -14.0, "sfx_horror_crawl_pass": -20.0}


def sfx_target(name):
    if name in SFX_OVERRIDE:
        return SFX_OVERRIDE[name]
    for k, v in SFX_TARGET.items():
        if name.startswith(k):
            return v
    return -18.0 if name in ("sfx_jumpscare", "sfx_door_knock", "sfx_whoosh", "sfx_metal_hit") else SFX_DEFAULT


def check(name, spec=None):
    if spec is None:
        spec = load_spec(str(ir.files("otoloop") / "examples" / f"{name}.json"))
    rep = analyze_spec(spec)
    sfx = rep["kind"] == "sfx"
    tgt = sfx_target(name) if sfx else (AMBIENCE_LUFS if name.startswith(AMBIENCE_PREFIX) else BGM_LUFS)
    problems = []
    if not (sfx and rep["length_sec"] < LUFS_EXEMPT_SEC):
        if abs(rep["lufs"] - tgt) > TOL:
            problems.append(f"lufs {rep['lufs']} (目安 {tgt}±{TOL})")
    if rep["true_peak_db"] > PEAK_MAX:
        problems.append(f"true peak {rep['true_peak_db']} dBTP (> {PEAK_MAX})")
    if not sfx and rep["seam"]["jump_ratio"] >= 1.0:
        problems.append(f"seam jump_ratio {rep['seam']['jump_ratio']} (>= 1)")
    return {"name": name, "kind": rep["kind"], "lufs": rep["lufs"], "target": tgt,
            "true_peak_db": rep["true_peak_db"], "seam": rep.get("seam", {}).get("jump_ratio"),
            "length_sec": rep["length_sec"], "problems": problems}


def check_variant(item):
    from otoloop.variant import make_variant
    name, preset = item
    spec, _ = make_variant(load_spec(str(ir.files("otoloop") / "examples" / f"{name}.json")), preset)
    return check(f"{name}_{preset}", spec)


def check_layers(name):
    from otoloop.layers import make_layers
    from otoloop.loudness import lufs, true_peak_db
    r = make_layers(load_spec(str(ir.files("otoloop") / "examples" / f"{name}.json")))
    total = sum(r["layers"].values())
    loud = round(float(lufs(total, loop=True)), 1)
    tps = {k: round(float(true_peak_db(v)), 2) for k, v in r["layers"].items() if r["members"][k]}
    problems = []
    if abs(loud - BGM_LUFS) > TOL:
        problems.append(f"lufs {loud} (目安 {BGM_LUFS}±{TOL})")
    problems += [f"層{k} true peak {tp} dBTP (> {PEAK_MAX})" for k, tp in tps.items() if tp > PEAK_MAX]
    return {"name": f"{name}_layers", "kind": "layr", "lufs": loud, "target": BGM_LUFS,
            "true_peak_db": max(tps.values()), "seam": "-", "problems": problems}


def extras():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "extras.json"), encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    as_json = "--json" in argv
    names = [a for a in argv if not a.startswith("--")] or ([] if "--extras" in argv else list_examples())
    with ProcessPoolExecutor() as ex:
        rows = list(ex.map(check, names))
        if "--extras" in argv:
            ext = extras()
            rows += list(ex.map(check_variant, [tuple(v) for v in ext["variants"]]))
            rows += list(ex.map(check_layers, ext["layers"]))
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            mark = "NG" if r["problems"] else "ok"
            print(f"{mark} {r['name']:28s} {r['kind']:4s} {r['lufs']:6.1f} LUFS  TP {r['true_peak_db']:6.2f}  seam {r['seam']}  {'; '.join(r['problems'])}")
    bad = [r for r in rows if r["problems"]]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} が基準を満たしています")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
