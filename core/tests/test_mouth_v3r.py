import json
import unittest
from itertools import product
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kit"))
from uc_mouth_v3r import compile_line, run_bounds


def fixture(s):
    return {"mouthCues": [{"start": i/10, "end": (i+1)/10, "value": v} for i,v in enumerate(s)]}


def track(s, **kw):
    return compile_line(fixture(s), 10, kw)


def mouth(s, **kw):
    return "".join(track(s, **kw)["mouth"])


class Timing(unittest.TestCase):
    def test_passthrough(self):
        for s in ["XABCDEFGHXXX","XEFCDX","DAX","XXA","XCCCCCCCX","F"*12+"XXX"]:
            self.assertEqual(mouth(s), s)
            self.assertEqual(track(s)["edits"], [])
    def test_no_hold(self):
        self.assertEqual(mouth("ACAX"),"ACAX")
    def test_offset(self):
        self.assertEqual(mouth("XACX", mouth_offset_frames=-1), "ACXX")
        self.assertEqual(mouth("XACX", mouth_offset_frames=1), "XXAC")
    def test_half_open(self):
        doc={"mouthCues":[{"start":0,"end":0.05,"value":"A"},{"start":0.05,"end":0.2,"value":"B"}]}
        self.assertEqual(compile_line(doc,10)["raw"], ["B","B"])
    def test_fractional_fps(self):
        self.assertEqual(compile_line(fixture("X"*10),"30000/1001")["frames"],30)
    def test_frame_count(self):
        self.assertEqual(compile_line(fixture("C"*4),24,frame_count=10)["frames"],10)
        with self.assertRaises(ValueError):
            compile_line(fixture("C"*4),24,frame_count=90)
    def test_emotion(self):
        x=track("ACX",emotion="sad")
        self.assertEqual((x["emotion"], x["raw"]),("sad",x["mouth"]))
    def test_stress(self):
        self.assertEqual(mouth("ACCCAX",stress_frames=[2]), "ADDDAX")
    def test_peak(self):
        self.assertEqual(mouth("XBBBBBBAX",peak_frames=[3,5]),"XBCCCCBAX")
        self.assertEqual(mouth("XBX",peak_frames=[1]),"XBX")
    def test_no_merged_hold(self):
        self.assertEqual(mouth("XCDX",stress_frames=[1]),"XCDX")
        self.assertEqual(mouth("XBBCX",peak_frames=[2]),"XBBCX")
    def test_override(self):
        opts=[dict(start=1,end=2,value="C",reason="direction")]
        x=track("XDX",overrides=opts)
        self.assertEqual(x["edits"][0]["rules"],["manual: direction"])
        self.assertEqual(x["mouth"],list("XCX"))
        with self.assertRaises(ValueError):
            track("XDX",overrides=opts*2)
    def test_obsolete_keys(self):
        for k in ("lead_frames","min_hold","cadence_target","phrase_end_hold","global_offset"):
            with self.assertRaises(ValueError):
                track("AX",**{k:1})
    def test_invalid_cues(self):
        for a in (0.05,0.15):
            bad=fixture("AX")
            bad["mouthCues"][1]["start"]=a
            with self.assertRaises(ValueError):
                compile_line(bad)
        for s in ("","ABCQ"):
            with self.assertRaises(ValueError):
                track(s)
    def test_private_path(self):
        doc=fixture("AX")
        doc["metadata"]={"soundFile":"some/private/path.wav","duration":0.2}
        self.assertNotIn("private",json.dumps(compile_line(doc)))
    def test_no_unexplained_edits_or_longer_automatic_holds(self):
        for letters in product("ABCDX",repeat=5):
            x=track(letters,stress_frames=list(range(5)),peak_frames=list(range(5)))
            edits={e["frame"] for e in x["edits"] if e["rules"]}
            self.assertEqual(edits,{i for i in range(5) if letters[i]!=x["mouth"][i]})
            for i,j in run_bounds(x["mouth"]):
                self.assertEqual(len(set(letters[i:j])),1)
            for i,v in enumerate(letters):
                if v in "AX":
                    self.assertEqual(v,x["mouth"][i])
    def test_example(self):
        def read(f):
            return json.loads((Path(__file__).parent / "fixtures" / "mouth_v3r" / ("example_"+f+".json")).read_text())
        for _ in range(2):
            self.assertEqual(compile_line(read("cues"),24,read("direction")),read("output"))

if __name__=="__main__":
    unittest.main()
