# UC kit narrate (from Eighth Server narr/narrate.py, unchanged logic). Run with cwd = output dir holding lines.json: narrate(lines, voice) -> narration.wav + words.json
import asyncio, json, os, subprocess, sys, edge_tts
VOICE=sys.argv[1] if len(sys.argv)>1 else "en-US-AndrewMultilingualNeural"
RATE=sys.argv[2] if len(sys.argv)>2 else "+10%"
FF=os.environ.get("UC_FFMPEG","ffmpeg")  # pinned ffmpeg on PATH (tools/gh_setup_ffmpeg.sh) unless overridden
lines=json.load(open("lines.json"))
async def one(i,l):
    for k in range(6):
        try: return await _one(i,l)
        except Exception as e: print('retry',i,k,type(e).__name__); await asyncio.sleep(3*(k+1))
    raise SystemExit('edge-tts failed 6x')
async def _one(i,l):
    c=edge_tts.Communicate(l["text"],VOICE,rate=RATE,boundary="WordBoundary")
    words=[];f=open(f"l{i}.mp3","wb")
    async for ch in c.stream():
        if ch["type"]=="audio": f.write(ch["data"])
        elif ch["type"]=="WordBoundary":
            words.append({"word":ch["text"],"start_s":ch["offset"]/1e7,"end_s":(ch["offset"]+ch["duration"])/1e7})
    f.close(); return words
async def main():
    t=0.0; allw=[]; parts=[]
    for i,l in enumerate(lines):
        w=await one(i,l)
        a=max(0,w[0]["start_s"]-0.05); b=w[-1]["end_s"]+0.18
        subprocess.run([FF,"-v","error","-y","-i",f"l{i}.mp3","-af",f"atrim={a}:{b},asetpts=N/SR/TB,afade=t=out:st={b-a-0.04}:d=0.04","-ar","48000","-ac","1",f"l{i}.wav"],check=True)
        d=b-a
        for x in w: allw.append({**x,"start_s":round(x["start_s"]-a+t,4),"end_s":round(x["end_s"]-a+t,4),"beat":l["beat"]})
        parts.append((f"l{i}.wav",t,d)); t+=d+l["gap_after"]
    flt="".join(f"[{k}]adelay={int(p[1]*1000)}:all=1[a{k}];" for k,p in enumerate(parts))+"".join(f"[a{k}]" for k in range(len(parts)))+f"amix=inputs={len(parts)}:normalize=0,apad=whole_dur={t}"
    cmd=[FF,"-v","error","-y"]+sum([["-i",p[0]] for p in parts],[])+["-filter_complex",flt,"-ar","48000","narration.wav"]
    subprocess.run(cmd,check=True)
    json.dump({"voice":VOICE,"total_s":round(t,4),"lines":[{"beat":l["beat"],"start_s":round(p[1],4),"dur_s":round(p[2],4)} for l,p in zip(lines,parts)],"words":allw},open("words.json","w"),indent=1)
    print("total",round(t,3),"words",len(allw))
asyncio.run(main())
