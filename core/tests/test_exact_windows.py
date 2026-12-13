"""Run from UC root: python /path/test_exact_windows.py /path/s01s02_repro
Tests supplied fixtures without generating new ones; no video rendering."""
import hashlib, json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from uc.analyze import segments as S, worker as W

def hashes(args):
    r=subprocess.run(['ffmpeg','-v','error','-nostdin',*args,'-f','framehash','-hash','sha256','-'],check=True,capture_output=True,text=True)
    return [l.split(',')[-1].strip() for l in r.stdout.splitlines() if l and not l.startswith('#')]

root=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix='uc-exact-regression-') as td:
    for version in ('7.1.6','8.1.4'):
        src=root/f'fixture_by_{version}/long.mp4'; start=time.monotonic(); cache=Path(td)/version
        fps,tb,pts=S._frame_index(src); assert len(pts)==360
        reference=hashes(['-i',str(src),'-map','0:v:0','-an','-vf','format=rgb24','-fps_mode','passthrough'])
        assert len(reference)==360
        for seg in S.plan_segments(len(pts),fps,4):
            a,b=seg['first'],seg['last']; ctx={'src':str(src),'frame_window':{'time_base':str(tb),'pts':pts[a:b+1]}}
            actual=hashes(W._video_args(ctx,'format=rgb24'))
            assert actual==reference[a:b+1],(version,seg,len(actual))
        try: S.analyze_segments(src,cache,4,320,False,stop_after=1)
        except S.SegmentError as e: assert 'simulated interruption' in str(e),str(e)
        else: raise AssertionError('interruption did not occur')
        r=S.analyze_segments(src,cache,4,320,False)
        assert r['frames']==360 and r['cuts']==[100,240]
        assert [s['spans_segments'] for s in r['shots']]==[[0],[0,1],[2]]
        assert r['cache']=={'hits':1,'computed':2,'redone_partial':1}
        cam={c['shot']:c for c in r['camera']}
        assert abs(cam['S01']['pan_pct_w_per_frame']-.46875)/.46875<.1
        assert abs(cam['S02']['pan_pct_w_per_frame']+.3125)/.3125<.1
        assert cam['S02']['continuity'][0]['continuous'] is True
        assert cam['S03']['status']=='insufficient_features' and any(q['shot']=='S03' for q in r['residual_motion'])
        rr=S.analyze_segments(src,cache,4,320,False)
        assert rr['cache']=={'hits':3,'computed':0,'redone_partial':0} and rr['cuts']==r['cuts'] and rr['shots']==r['shots']
        foreign=Path(td)/('foreign'+version); foreign.mkdir(); key=S.seg_key(S.sha256_file(src),S.plan_segments(len(pts),fps,4)[0],fps,320,False); d=foreign/key;d.mkdir(); (d/'mine.txt').write_text('user file')
        try: S.analyze_segments(src,foreign,4,320,False)
        except S.SegmentError as e: assert 'not created by uc analyze-segments' in str(e)
        else: raise AssertionError('foreign directory accepted')
        assert (d/'mine.txt').read_text()=='user file'
        print(json.dumps({'fixture_encoder':version,'decoder':subprocess.check_output(['ffmpeg','-version'],text=True).splitlines()[0], 'exact_frame_hashes':362,'unique_frames':360,'cuts':r['cuts'],'resume':r['cache'],'cached':rr['cache'],'pan':[cam['S01']['pan_pct_w_per_frame'],cam['S02']['pan_pct_w_per_frame']],'foreign_directory':'preserved','wall_s':round(time.monotonic()-start,2)}),flush=True)
