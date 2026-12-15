"""見本の品質基準チェック。python tools/quality.py [名前...]  (--json で機械可読)

基準(GUIDE と README に記載):
- BGM(ループ): -18 LUFS ±1。環境音ループ(名前が ind_ / amb_ で始まる)は下に敷くので -20 ±1
- 効果音: 種類ごとの目安 ±1(下の SFX_TARGET と SFX_OVERRIDE)
- ピーク: true peak -1 dBTP 以下
- ループのつなぎ目: 段差の比(jump_ratio)が 1 未満
"""
import json, sys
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


def check(name):
    path = ir.files("otoloop") / "examples" / f"{name}.json"
    spec = load_spec(str(path))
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


def main(argv):
    as_json = "--json" in argv
    names = [a for a in argv if not a.startswith("--")] or list_examples()
    with ProcessPoolExecutor() as ex:
        rows = list(ex.map(check, names))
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
