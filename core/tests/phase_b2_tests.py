# Phase B2 regression tests (exec'd by tests/run_tests.py; shares its helpers). One test per review defect (P01-P04),
# evidence/purpose (P05), long-reference segment analysis (S01, S02) and the semantic slot layer (S03).
# Small synthetic fixtures only; nothing reference-derived.

def _card_prod(tmp, pid="b2card", bindings=True, cfg_extra=None):
    """Production-mode card project bound to a synthetic profile whose mandatory requirement is title_card."""
    from uc.knowledge import KnowledgeBase
    sys.path.insert(0, str(UC / "fixtures" / "knowledge")); import synthetic as SY
    cfg = env_for(tmp, cfg_extra)
    kb = KnowledgeBase(tmp / "knowledge")
    if 1 not in kb.versions("synthetic-test", "card-ref"):
        pr = SY.profile(profile_id="card-ref"); r = pr["mandatory_production_requirements"][0]
        r["required_capabilities"] = ["title_card"]; r["statement"] = "SYNTHETIC: title card required"
        pr["candidate_techniques_tools"][0]["capability_ids"] = ["title_card"]
        kb.write_profile(pr)
    mp = make_project(tmp, "card", pid)
    _mutate_project(mp, lambda m: m.update(mode="production", reference_profile="card-ref@v1",
                                           requirement_bindings=[{"requirement": "req1", "scope": "shots", "shots": ["C1"]}] if bindings else []))
    return cfg, mp


def _approve_plan(cfg, mp, tier="final", check=True):
    r = uc(cfg, "approve", "--kind", "execution_plan", "--project", str(mp), "--tier", tier, "--statement",
           "SYNTHETIC TEST: the user authorizes this render plan", "--user-decision", check=check)
    return r, (last_json(r.stdout) if r.stdout.strip() else {})


def _accept(cfg, mp, *extra):
    return uc(cfg, "approve", "--kind", "creative_acceptance", "--project", str(mp), "--statement",
              "SYNTHETIC TEST acceptance", "--user-decision", *extra, check=False)


@test("P01_creative_acceptance_needs_verified_master")
def p01(tmp):
    """Review defect 1: `uc approve --kind creative_acceptance` succeeded before any output existed."""
    from uc.approvals import Approvals
    cfg, mp = _card_prod(tmp)
    out = {}
    r = _accept(cfg, mp)
    assert r.returncode == 2 and "no authorized execution plan" in r.stderr, r.stderr
    out["chatgpt_case_no_output"] = "refused (no authorized plan, no master)"
    _approve_plan(cfg, mp)
    r = _accept(cfg, mp)
    assert r.returncode == 2 and "no verified final master" in r.stderr, r.stderr
    out["plan_but_no_master"] = "refused"
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode == 0 and j["complete"], r.stderr[-500:]
    r = _accept(cfg, mp)
    assert r.returncode == 2 and "--inspection" in r.stderr, r.stderr
    out["no_inspection"] = "refused"
    ins = tmp / "inspection"
    uc(cfg, "inspect", str(mp), "--out", str(ins), "--frames", "4")
    r = _accept(cfg, mp, "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 2 and "written_inspection is missing" in r.stderr and "inspected_by" in r.stderr, r.stderr
    out["unfilled_inspection"] = "refused"
    rec = json.loads((ins / "inspection.json").read_text())
    assert {a["kind"] for a in rec["artifacts"]} == {"frame", "contact_sheet"}
    rec["inspected_by"] = "SYNTHETIC test"; rec["written_inspection"] = "SYNTHETIC: four frames and the contact sheet show flat colour cards as specified."
    (ins / "inspection.json").write_text(json.dumps(rec))
    r = _accept(cfg, mp, "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 0, r.stderr
    aid = last_json(r.stdout)["approval_id"]
    a = Approvals.from_config(Config(cfg)).load(aid, kind="creative_acceptance")
    c, m, st, pl = plan_of(cfg, mp)
    v = read_json(st.tdir(pl["master"]["task_id"]) / "verified.json")
    ctx = a["context"]
    assert ctx["master"]["sha256"] == v["sha256"] and ctx["quality_tier"] == "final"
    assert ctx["reference_profile"] == {"id": "card-ref", "version": 1, "niche_id": "synthetic-test"}
    from uc import execplan as XP
    assert ctx["project_revision"]["manifest_hash"] == XP.manifest_hash(m) and len(ctx["inspection"]["artifacts"]) == 5
    assert (ctx["master"]["probe"]["width"], ctx["master"]["probe"]["frames"]) == (320, 60)
    out["verified_master"] = "accepted; record binds master sha256, manifest hash, plan, card-ref@v1, final tier, 5 inspection artifacts"
    f0 = ins / rec["artifacts"][0]["path"]; f0.write_bytes(f0.read_bytes() + b"x")
    r = _accept(cfg, mp, "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 2 and "sha256 mismatch" in r.stderr
    out["tampered_inspection_artifact"] = "refused"
    r = _accept(cfg, mp, "--tier", "proxy", "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 2 and "final tier" in r.stderr
    out["proxy_tier"] = "refused"
    master = st.output_path(pl["master"]["task_id"]); os.chmod(master, 0o644); master.write_bytes(master.read_bytes()[:-64])
    r = _accept(cfg, mp, "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 2 and "no verified final master" in r.stderr, r.stderr
    out["corrupted_master"] = "refused"
    _mutate_project(mp, lambda m: m.update(purpose="research_reconstruction"))
    r = _accept(cfg, mp, "--inspection", str(ins / "inspection.json"))
    assert r.returncode == 2 and "needs purpose 'production'" in r.stderr
    out["research_reconstruction_purpose"] = "refused"
    return out


@test("P02_production_dispatch_needs_authorized_plan")
def p02(tmp):
    """Review defect 2: a production project rejected by validate still rendered through run-tasks."""
    out = {}
    cfg, mp = _card_prod(tmp, "b2blocked", bindings=False)
    pl = plan_of(cfg, mp)[3]
    r = uc(cfg, "run-tasks", str(mp), "--task-ids", pl["render"][0]["task_id"], check=False)
    assert r.returncode == 5 and "PlanError" in r.stderr, (r.returncode, r.stderr)
    out["chatgpt_case_blocked_project_run_tasks"] = "refused (exit 5)"
    r, j = _approve_plan(cfg, mp, check=False)
    assert r.returncode == 2 and "blocking reference requirements" in r.stderr
    out["authorize_blocked_project"] = "refused"
    cfg, mp = _card_prod(tmp, "b2ok")
    pl = plan_of(cfg, mp)[3]; tid = pl["render"][0]["task_id"]
    for cmd in (("run-tasks", str(mp), "--task-ids", tid), ("run", str(mp)), ("github-prepare", str(mp))):
        r = uc(cfg, *cmd, check=False)
        assert r.returncode == 5 and "no authorized execution plan" in r.stderr, (cmd, r.stderr)
    out["no_plan"] = "run, run-tasks, github-prepare refused"
    r, j = _approve_plan(cfg, mp)
    plan_file = Path(j["plan_file"])
    r = uc(cfg, "run-tasks", str(mp), "--task-ids", tid)
    assert last_json(r.stdout)["complete"]
    out["authorized_local"] = "rendered"
    # remote worker: own data root, NO knowledge root (no reference data); gets manifest + plan only
    rem = tmp / "remote"; rem.mkdir(); (rem / "kb").mkdir()
    rcfg = json.loads(Path(cfg).read_text()); rcfg.update(data_root=str(rem / "data"), archive_root=str(rem / "ar"), knowledge_root=str(rem / "kb"))
    (rem / "c.json").write_text(json.dumps(rcfg))
    r = uc(rem / "c.json", "run-tasks", str(mp), "--task-ids", tid, check=False)
    assert r.returncode == 5 and "no authorized execution plan" in r.stderr
    r = uc(rem / "c.json", "run-tasks", str(mp), "--task-ids", tid, "--plan", str(plan_file))
    assert last_json(r.stdout)["complete"]
    out["remote_with_plan_no_reference_data"] = "rendered"
    forged = json.loads(plan_file.read_text()); forged["render_task_ids"].append("r_" + "0" * 24)
    (rem / "forged.json").write_text(json.dumps(forged))
    r = uc(rem / "c.json", "run-tasks", str(mp), "--task-ids", tid, "--plan", str(rem / "forged.json"), check=False)
    assert r.returncode == 5 and "modified after authorization" in r.stderr
    out["edited_plan"] = "refused"
    r = uc(cfg, "github-prepare", str(mp))
    gp = last_json(r.stdout)
    assert gp["execution_plan"] == j["plan_id"] and (Path(gp["prepared"]) / "execution_plan.json").exists()
    out["github_prepare"] = "bundles the plan file"
    _mutate_project(mp, lambda m: m["shots"][0]["card"].update(color="0x405060"))
    for c in (cfg, rem / "c.json"):
        r = uc(c, "run-tasks", str(mp), "--task-ids", plan_of(cfg, mp)[3]["render"][0]["task_id"], "--plan", str(plan_file), check=False)
        assert r.returncode == 5 and "manifest changed" in r.stderr, r.stderr
    out["manifest_changed_after_authorization"] = "refused (local and remote)"
    return out


@test("P03_waiver_bound_to_requirement_content")
def p03(tmp):
    """Review defect 3: a waiver issued for profile v1 was accepted for a changed requirement in v2."""
    from uc.knowledge import KnowledgeBase
    from uc.approvals import Approvals
    sys.path.insert(0, str(UC / "fixtures" / "knowledge")); import synthetic as SY
    cfg = env_for(tmp); kb = KnowledgeBase(tmp / "knowledge"); out = {}
    mp = make_project(tmp, "card", "waiver-test")
    _mutate_project(mp, lambda m: m.update(mode="production", requirement_bindings=[]))
    r = uc(cfg, "approve", "--kind", "requirement_waiver", "--project", str(mp), "--subject", "req1", "--statement",
           "SYNTHETIC TEST ONLY waiver for version 1", "--user-decision")
    aid = last_json(r.stdout)["approval_id"]
    _mutate_project(mp, lambda m: m.update(requirement_bindings=[{"requirement": "req1", "scope": "shots", "shots": ["C1"], "waived_by_approval": aid}]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 0 and j["requirements"]["bindings"][0]["status"] == "waived"
    out["same_version"] = "waived"
    pr = SY.profile(version=2, tag="B"); pr["mandatory_production_requirements"][0]["statement"] = "different requirement"
    pr["mandatory_production_requirements"][0]["required_capabilities"] = ["unsupported_new_capability"]; kb.write_profile(pr)
    _mutate_project(mp, lambda m: m.update(reference_profile="synthetic-ref@v2"))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "waiver is bound to different requirement content" in r.stderr and "requirement_sha256" in r.stderr, r.stderr
    out["chatgpt_case_changed_requirement"] = "blocking"
    kb.write_profile(SY.profile(version=3, tag="C"))                 # identical requirement content, new version
    _mutate_project(mp, lambda m: m.update(reference_profile="synthetic-ref@v3"))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "profile_version" in r.stderr, r.stderr
    out["unchanged_requirement_new_version"] = "blocking (profile version bound)"
    old = Approvals.from_config(Config(cfg)).write("requirement_waiver", "req1", "SYNTHETIC pre-B2 waiver", True, "waiver-test", "synthetic-test", "synthetic-ref@v3", {})
    _mutate_project(mp, lambda m: m["requirement_bindings"][0].update(waived_by_approval=old["approval_id"]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "pre-B2 waiver" in r.stderr
    out["unbound_waiver"] = "blocking"
    r = uc(cfg, "approve", "--kind", "requirement_waiver", "--project", str(mp), "--subject", "nope", "--statement", "SYNTHETIC", "--user-decision", check=False)
    assert r.returncode == 2 and "not a mandatory requirement" in r.stderr
    out["waiver_for_unknown_requirement"] = "refused"
    return out


@test("P04_keep_staging_never_deletes")
def p04(tmp):
    """Review defect 4: analyze --keep-staging deleted an existing directory's contents."""
    cfg = env_for(tmp); out = {}
    uc(cfg, "niche-init", "synthetic-example", "--title", "SYNTHETIC", "--synthetic")
    src = tmp / "invalid.mp4"; src.write_text("not a video")
    staging = tmp / "user-files"; staging.mkdir(); sentinel = staging / "sentinel.txt"; sentinel.write_text("test")
    r = uc(cfg, "analyze", str(src), "--niche", "synthetic-example", "--profile", "staging-test", "--label", "SYNTHETIC",
           "--keep-staging", str(staging), check=False)
    assert r.returncode != 0 and sentinel.read_text() == "test" and "not an empty directory" in r.stderr, r.stderr
    out["chatgpt_case_existing_dir"] = "refused; sentinel intact"
    clip, GT = _synth(tmp)
    empty = tmp / "empty"; empty.mkdir()
    j = _jsonout(uc(cfg, "analyze", str(clip), "--niche", "synthetic-example", "--profile", "keep", "--label", "SYNTHETIC",
                    "--synthetic", "--duration", "10", "--no-cv", "--keep-staging", str(empty)))
    assert j["cuts"] == GT["cuts"] and (empty / "measurements" / "shots.json").exists()
    out["existing_empty_dir"] = "used"
    r = uc(cfg, "analyze", str(src), "--niche", "synthetic-example", "--profile", "x", "--label", "SYNTHETIC",
           "--keep-staging", str(sentinel), check=False)
    assert r.returncode != 0 and sentinel.read_text() == "test"
    out["file_path"] = "refused; file intact"
    return out


@test("P05_evidence_names_demonstration_and_purpose")
def p05(tmp):
    """Evidence must NAME what the test demonstrated (adapter, version, recipe, capability); project purpose."""
    from uc.knowledge import KnowledgeBase, PromotionRejected
    from uc.evidence import EvidenceVerifier
    from uc.approvals import Approvals
    from uc.util import sha256_file
    out = {}
    cfg = env_for(tmp); c = Config(cfg); kb = KnowledgeBase(tmp / "knowledge")
    good, root = _promo(tmp, {"metric": "psnr", "drop_db": 6.0})
    wrong = _results_doc(tmp / "wrong.json", {"T01_correctness_and_assembly": {"pass": True, "artifacts": [
        {"path": "t13_result.json", "sha256": sha256_file(root / "t13_result.json")}],
        "demonstrates": [{"capability": "title_card", "adapter": "ffcard", "adapter_version": "1.1.0", "recipe": "ffcard:flat_color"}]}})
    good["approval_id"] = Approvals.from_config(c).write("promotion", "chunk-seam-psnr-check", "SYNTHETIC", True)["approval_id"]
    try:
        kb.promote(good, root, EvidenceVerifier(c, [str(wrong)])); raise AssertionError("promoted with a test that demonstrates something else")
    except PromotionRejected as e:
        assert "does not name" in str(e), str(e)
    out["promotion_test_demonstrates_other_adapter"] = "refused"
    # production eligibility: title_card evidence (T01) must be named by a recorded result
    for name, demo, ok in (("named", [{"capability": "title_card", "adapter": "ffcard", "adapter_version": "1.1.0", "recipe": "ffcard:flat_color"}], True),
                           ("other_recipe", [{"capability": "title_card", "adapter": "ffcard", "adapter_version": "1.1.0", "recipe": "ffcard:other"}], False),
                           ("unnamed", [], False)):
        d = tmp / name; d.mkdir()
        res = _results_doc(d / "r.json", {"T01_correctness_and_assembly": {"pass": True, "demonstrates": demo}})
        ccfg, mp = _card_prod(d, "elig", cfg_extra={"test_results": [str(res)]})
        r, j = _validate(ccfg, mp)
        if ok:
            assert r.returncode == 0, r.stderr
        else:
            assert r.returncode == 1 and "not confirmed by a passing recorded test result" in r.stderr, r.stderr
        out[f"eligibility_{name}"] = "satisfied" if ok else "blocking"
    for name, fn, needle in (("production_in_fixture_mode", lambda m: m.update(purpose="production"), "needs mode 'production'"),
                             ("infrastructure_in_production", lambda m: m.update(purpose="infrastructure", mode="production", requirement_bindings=[]), "fixture-mode"),
                             ("bad_value", lambda m: m.update(purpose="art"), "purpose must be one of")):
        d = tmp / f"pu_{name}"; d.mkdir(); ccfg, mp = card(d, fn)
        r = uc(ccfg, "validate", str(mp), check=False)
        assert r.returncode != 0 and needle in r.stderr, (name, r.stderr)
        out[f"purpose_{name}"] = "refused"
    d = tmp / "pu_rr"; d.mkdir(); ccfg, mp = _card_prod(d, "rr")
    _mutate_project(mp, lambda m: m.update(purpose="research_reconstruction"))
    r, j = _validate(ccfg, mp)
    assert r.returncode == 0
    out["research_reconstruction"] = "validates (cannot receive creative acceptance: P01)"
    return out


def _long_clip(tmp):
    sys.path.insert(0, str(UC / "fixtures" / "analyze")); import make_long_clip as ML
    return ML.make(tmp / "long.mp4"), ML.GROUND_TRUTH


def _segments(cfg, clip, cache, *extra, check=True):
    return uc(cfg, "analyze-segments", str(clip), "--cache", str(cache), "--segment-s", "4", "--width", "320",
              "--out", str(cache.parent / f"merged_{cache.name}.json"), *extra, check=check)


@test("S01_segment_analysis_long_reference")
def s01(tmp):
    cfg = env_for(tmp); clip, GT = _long_clip(tmp)
    cache = tmp / "cache"
    t0 = time.time(); _segments(cfg, clip, cache); first_s = time.time() - t0
    m = json.loads((tmp / "merged_cache.json").read_text())
    assert m["frames"] == GT["frames"] and [s["boundary"] for s in m["segments"]] == [0] + GT["boundaries"]
    assert m["cuts"] == GT["cuts"], m["cuts"]
    sh = {s["id"]: s for s in m["shots"]}
    assert len(sh) == 3 and sh["S02"]["spans_segments"] == [0, 1] and sh["S02"]["crosses_boundaries"] == [120], sh
    assert sh["S03"]["frame_start"] == 240 and sh["S03"]["t_end_s"] == 12.0
    cam = {c["shot"]: c for c in m["camera"]}
    e1 = abs(cam["S01"]["pan_pct_w_per_frame"] - GT["pan"]["S01"]) / abs(GT["pan"]["S01"])
    e2 = abs(cam["S02"]["pan_pct_w_per_frame"] - GT["pan"]["S02"]) / abs(GT["pan"]["S02"])
    assert e1 < 0.10 and e2 < 0.10, (cam["S01"]["pan_pct_w_per_frame"], cam["S02"]["pan_pct_w_per_frame"])
    cont = cam["S02"]["continuity"]
    assert len(cont) == 1 and cont[0]["boundary_frame"] == 120 and cont[0]["continuous"] is True, cont
    segs_of_track = {pairs for pairs in cam["S02"]["segments"]}
    assert segs_of_track == {0, 1}
    assert cam["S03"]["status"] == "insufficient_features" and any(q["shot"] == "S03" for q in m["residual_motion"])
    assert m["cache"] == {"hits": 0, "computed": 3, "redone_partial": 0}
    t0 = time.time(); _segments(cfg, clip, cache); second_s = time.time() - t0
    m2 = json.loads((tmp / "merged_cache.json").read_text())
    assert m2["cache"] == {"hits": 3, "computed": 0, "redone_partial": 0} and m2["cuts"] == m["cuts"] and m2["shots"] == m["shots"]
    return {"cuts": m["cuts"], "truth": GT["cuts"], "shots": [(s["id"], s["frame_start"], s["frame_end"], s["spans_segments"]) for s in m["shots"]],
            "pan": {"S01": cam["S01"]["pan_pct_w_per_frame"], "S02": cam["S02"]["pan_pct_w_per_frame"]}, "pan_rel_err": [round(e1, 4), round(e2, 4)],
            "continuity_S02": cont[0], "first_run_s": round(first_s, 1), "cached_rerun_s": round(second_s, 1)}


@test("S02_segment_resume_after_interruption")
def s02(tmp):
    cfg = env_for(tmp); clip, GT = _long_clip(tmp)
    cache = tmp / "cache"
    r = _segments(cfg, clip, cache, "--stop-after", "1", check=False)
    assert r.returncode != 0 and "simulated interruption" in r.stderr
    dirs = [d for d in cache.iterdir() if d.is_dir()]
    assert len(dirs) == 2 and sum((d / "done.json").exists() for d in dirs) == 1, dirs      # one complete, one interrupted
    _segments(cfg, clip, cache)
    m = json.loads((tmp / "merged_cache.json").read_text())
    assert m["cache"] == {"hits": 1, "computed": 2, "redone_partial": 1}, m["cache"]
    assert m["cuts"] == GT["cuts"] and [s["spans_segments"] for s in m["shots"]] == [[0], [0, 1], [2]]
    # a directory at a cache key that this tool did not create is refused, never deleted
    c2 = tmp / "cache2"; c2.mkdir()
    from uc.analyze import segments as SG
    from uc.util import sha256_file
    fps, n = SG._probe(clip)
    k0 = SG.seg_key(sha256_file(clip), SG.plan_segments(n, fps, 4.0)[0], fps, 320, False)
    (c2 / k0).mkdir(); (c2 / k0 / "mine.txt").write_text("user file")
    r = _segments(cfg, clip, c2, check=False)
    assert r.returncode != 0 and "not created by uc analyze-segments" in r.stderr and (c2 / k0 / "mine.txt").read_text() == "user file"
    return {"interrupted": "1 segment done, 1 partial", "resume": m["cache"], "cuts": m["cuts"], "foreign_dir": "refused, file intact"}


@test("S03_semantic_slot_file_validation")
def s03(tmp):
    from uc.analyze import semantic as SM
    cfg = env_for(tmp); clip, GT = _synth(tmp)
    uc(cfg, "niche-init", "synthetic-example", "--title", "SYNTHETIC", "--synthetic")
    stg = tmp / "stage"
    uc(cfg, "analyze", str(clip), "--niche", "synthetic-example", "--profile", "sem", "--label", "SYNTHETIC", "--synthetic",
       "--duration", "10", "--keep-staging", str(stg), "--dry-run")
    out_d = tmp / "sem"
    j = _jsonout(uc(cfg, "semantic", "select", "--profile-dir", str(stg), "--src", str(clip), "--out", str(out_d)))
    assert j["keyframe_triptychs"] == 2 and j["motion_strips"] >= 1, j
    slot = out_d / "semantic_observations.json"
    r = uc(cfg, "semantic", "validate", "--file", str(slot), check=False)
    assert r.returncode == 1 and "nothing was looked at" in r.stdout
    sel = json.loads((out_d / "selection.json").read_text())
    strip = next(i["id"] for i in sel["items"] if i["kind"] == "motion_strip" and i["shot"] == "S02")
    base = json.loads(slot.read_text())
    def filled(mut=None):
        o = json.loads(json.dumps(base)); o["observer"] = "SYNTHETIC test"; o["viewed_images"] = ["key_S01", "key_S02", strip]
        f = {s["shot"]: s["fields"] for s in o["shots"]}
        f["S02"]["independent_motion"] = {"status": "observed", "value": "a white square moves right", "pointers": [{"image": strip, "tile": 0}, {"image": strip, "tile": 7}], "reason": None}
        f["S01"]["camera"] = {"status": "inferred", "value": "pan right", "pointers": [{"image": "key_S01", "tile": 0}], "reason": "content shifts left between key frames"}
        if mut:
            mut(f, o)
        slot.write_text(json.dumps(o)); return SM.validate(slot, require_filled=True)[0]
    assert filled() == [], filled()
    cases = {"observed_without_pointer": (lambda f, o: f["S02"]["independent_motion"].update(pointers=[]), "observed needs >= 1"),
             "inferred_without_reason": (lambda f, o: f["S01"]["camera"].update(reason=None), "inferred needs a reason"),
             "pointer_not_viewed": (lambda f, o: o.update(viewed_images=["key_S01", "key_S02"]), "not in viewed_images"),
             "tile_out_of_range": (lambda f, o: f["S02"]["independent_motion"]["pointers"].append({"image": strip, "tile": 99}), "out of range"),
             "sound_from_frames": (lambda f, o: f["S01"].update(sound={"status": "observed", "value": "tone", "pointers": [{"image": "key_S01", "tile": 0}], "reason": None}), "sound cannot be observed"),
             "unknown_with_value": (lambda f, o: f["S01"]["lighting"].update(value="bright"), "unknown must not carry a value"),
             "missing_field": (lambda f, o: f["S01"].pop("materials"), "fields missing")}
    res = {}
    for name, (fn, needle) in cases.items():
        e = filled(fn)
        assert any(needle in x for x in e), (name, e)
        res[name] = "refused"
    filled()
    img = out_d / sel["items"][0]["path"]; img.write_bytes(img.read_bytes() + b"x")
    assert any("missing or modified" in x for x in SM.validate(slot)[0])
    res["modified_image"] = "refused"
    return {"selection": j, "valid_fill": "accepted", "rejections": res}


@test("G01_github_compat_runner_offline")
def g01(tmp):
    """The GitHub compatibility runner end to end against a LOCAL fake GitHub API (no network, nothing remote):
    push via Git Data API, workflow_dispatch, poll, artifact download through a cross-host redirect (token must be
    stripped), sha + decoded-frame verification, uc collect, timings; the token never appears in any output."""
    import http.server, threading, zipfile, io, re as _re
    cfg = env_for(tmp); out = tmp / "compat"
    r = subprocess.run([sys.executable, str(UC / "tools/github_compat_run.py"), "prepare", "--config", str(cfg), "--out", str(out),
                        "--frames", "10", "--local-reference"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-800:]
    plan = json.loads((out / "compat_plan.json").read_text()); tid = plan["task_id"]
    wf = (out / "repo/.github/workflows/uc_compat.yml").read_text()
    for blk in _re.findall(r"run: \|\n((?:          .*\n)+)", wf) + _re.findall(r"run: (.*)\n", wf):
        assert "${{" not in blk, blk
    assert not any(p.suffix in (".mp4", ".mkv") for p in (out / "repo").rglob("*"))
    exp = tmp / "exp"
    uc(cfg, "run-tasks", str(out / "project/project.json"), "--task-ids", tid, "--export", str(exp / "chunks"))
    (exp / "timings.json").write_text(json.dumps({"job_start": 100.0, "ffmpeg_start": 101, "ffmpeg_end": 120, "npm_ci_start": 120, "npm_ci_end": 135,
                                                  "browser_start": 135, "browser_end": 160, "render_start": 160, "render_end": 175, "upload_start": 175}))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in exp.rglob("*"):
            if p.is_file():
                z.write(p, str(p.relative_to(exp)))
    ZIP = buf.getvalue(); TOKEN = "ghp_FAKE_" + "x" * 30; state = {"blobs": 0, "auth_on_blob_host": None, "inputs": None, "base_tree": None,
                                                     "existing": [{"path": "README.md", "type": "blob", "sha": "r" * 40}]}
    class Blob(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            state["auth_on_blob_host"] = self.headers.get("Authorization")
            self.send_response(200); self.end_headers(); self.wfile.write(ZIP)
    bs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Blob); threading.Thread(target=bs.serve_forever, daemon=True).start()
    T = "2026-12-10T10:00:%02dZ"
    class Api(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _j(self, code, obj):
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps(obj).encode())
        def _auth(self):
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self._j(401, {"message": "bad credentials"}); return False
            return True
        def do_GET(self):
            if not self._auth(): return
            p = self.path
            if p == "/repos/u/r": return self._j(200, {"visibility": "public"})
            if "/git/ref/heads/" in p: return self._j(200, {"object": {"sha": "p" * 40}})
            if "/git/commits/" in p: return self._j(200, {"tree": {"sha": "b" * 40}})
            if "/git/trees/" in p: return self._j(200, {"truncated": False, "tree": state["existing"]})
            if "/runs?" in p: return self._j(200, {"workflow_runs": [{"id": 7, "status": "completed", "conclusion": "success", "display_title": f"uc-compat {state['inputs']['run_tag']}",
                                                                    "created_at": T % 1, "html_url": "http://fake/run/7"}]})
            if p.endswith("/runs/7/jobs"): return self._j(200, {"jobs": [{"started_at": T % 21, "completed_at": T % 59, "steps": [
                {"name": "Set up job", "started_at": T % 21, "completed_at": T % 23}, {"name": "Run actions/checkout@v4", "started_at": T % 23, "completed_at": T % 25},
                {"name": "npm ci", "started_at": T % 30, "completed_at": T % 40}, {"name": "Render", "started_at": T % 42, "completed_at": T % 55},
                {"name": "Run actions/upload-artifact@v4", "started_at": T % 55, "completed_at": T % 58}]}]})
            if p.endswith("/runs/7/artifacts"): return self._j(200, {"artifacts": [{"name": f"uc-compat-{state['inputs']['run_tag']}",
                                                                                   "archive_download_url": f"http://127.0.0.1:{api_port}/dl/1"}]})
            if p == "/dl/1":
                self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{bs.server_address[1]}/blob"); self.end_headers(); return
            self._j(404, {"message": p})
        def do_POST(self):
            if not self._auth(): return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            if self.path.endswith("/git/blobs"): state["blobs"] += 1; return self._j(201, {"sha": f"{state['blobs']:040x}"})
            if self.path.endswith("/git/trees"): state["base_tree"] = body.get("base_tree"); state["paths"] = [e["path"] for e in body["tree"]]; return self._j(201, {"sha": "t" * 40})
            if self.path.endswith("/git/commits"): return self._j(201, {"sha": "c" * 40})
            if self.path.endswith("/dispatches"): state["inputs"] = body["inputs"]; self.send_response(204); self.end_headers(); return
            self._j(404, {})
        def do_PATCH(self):
            if not self._auth(): return
            self.rfile.read(int(self.headers["Content-Length"])); self._j(200, {})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api); api_port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {**os.environ, "UC_GITHUB_TOKEN": TOKEN, "PYTHONPATH": str(UC), "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    base = [sys.executable, str(UC / "tools/github_compat_run.py"), "run", "--config", str(cfg), "--out", str(out), "--repo", "u/r",
            "--api", f"http://127.0.0.1:{api_port}", "--poll-s", "0.2", "--timeout-min", "1", "--require-visibility", "public"]
    r0 = subprocess.run(base, capture_output=True, text=True, env=env)
    assert r0.returncode == 2 and "--authorized" in r0.stderr
    r = subprocess.run(base + ["--authorized", "SYNTHETIC TEST: fake local API only"], capture_output=True, text=True, env=env, timeout=300)
    try:
        assert r.returncode == 0, r.stderr[-1500:]
        res = json.loads((out / "compat_result.json").read_text())
        assert res["passed"] is True and res["determinism"] == "identical" and res["verify"]["decoded_frames"], res
        assert state["auth_on_blob_host"] is None, "token forwarded to the blob host"
        assert state["inputs"]["task_ids"] == tid and state["blobs"] == res["push"]["files"]
        # added ON TOP of the existing tree: base_tree set, README untouched, every path under uc_compat/ or the workflow
        assert state["base_tree"] == "b" * 40 and "README.md" not in state["paths"], state["paths"][:3]
        assert all(x.startswith("uc_compat/") or x == ".github/workflows/uc_compat.yml" for x in state["paths"])
        # a path that already exists with DIFFERENT content stops the push before any blob is written
        state["existing"].append({"path": "uc_compat/uc/__init__.py", "type": "blob", "sha": "d" * 40}); nb = state["blobs"]
        cf = subprocess.run(base + ["--authorized", "SYNTHETIC TEST conflict"], capture_output=True, text=True, env=env, timeout=120)
        assert cf.returncode == 2 and "different content" in cf.stderr and state["blobs"] == nb, cf.stderr[-400:]
        state["existing"].pop()
        t = res["timings_s"]
        assert t["queue"] == 20 and t["npm_ci"] == 10 and t["render"] == 13 and t["upload"] == 3 and res["in_job_timings_s"]["npm_ci"] == 15, t
        blob = r.stdout + r.stderr + (out / "compat_result.json").read_text()
        assert TOKEN not in blob and TOKEN[9:] not in blob
        bad = subprocess.run(base + ["--authorized", "SYNTHETIC TEST bad token"], capture_output=True, text=True,
                             env={**env, "UC_GITHUB_TOKEN": "ghp_WRONG_" + "y" * 20}, timeout=60)
        assert bad.returncode == 2 and "401" in bad.stderr and "ghp_WRONG_" not in bad.stderr + bad.stdout
    finally:
        srv.shutdown(); bs.shutdown()
    return {"repo_files": res["push"]["files"], "timings_s": t, "verify": res["verify"], "determinism": res["determinism"],
            "token_leak": "none", "auth_on_redirect_host": "stripped", "unauthorized_run": "refused", "remote_contacted": False}
