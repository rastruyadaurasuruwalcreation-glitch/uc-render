# HyperFrames renders

This folder contains the reference scene and the reusable GitHub Actions renderer.

## What runs where

An AI agent does the creative planning: inspect the supplied reference, describe the visual rules, prepare a shot plan, choose or create assets, write the composition, and save a versioned style profile. The profile records what is visibly observed separately from what is inferred.

GitHub Actions does the repeatable production work: validate the profile, render frame chunks on up to 20 runners, join the chunks, interpolate to 24 fps, check the frame count and dimensions, and upload the MP4 and preview as an Actions artifact. Rendering is deterministic code and assets; the workflow does not call an image or video model.

A style profile is a reusable description, not a complete scene generator. Each new project still needs its own composition and assets. Reuse the profile for visual consistency and the workflow for rendering.

## Add a composition

Create a folder such as `hyperframes/my_project/` with:

- `index.html` as the HyperFrames entry point.
- `assets/scene.js` implementing the scene and its time-based draw function.
- `style_profile.v1.json` describing the reference style.
- Any licensed models, textures, audio, fonts, or other required assets. Record asset sources and licenses in `CREDITS.md`.

Use the shared style validator with the profile path:

```sh
python3 hyperframes/validate_style_profile.py hyperframes/my_project/style_profile.v1.json
```

Keep the scene's canvas size aligned with the render workflow's `output_width` and `output_height` values.

## Call the reusable workflow

Add a small workflow under `.github/workflows/` that calls `hyperframes_render.yml`:

```yaml
name: render_my_project
on:
  push:
    paths:
      - hyperframes/my_project/**
      - .github/workflows/render_my_project.yml
  workflow_dispatch:
permissions:
  contents: read
jobs:
  render:
    uses: ./.github/workflows/hyperframes_render.yml
    with:
      composition_dir: hyperframes/my_project
      style_profile_path: hyperframes/my_project/style_profile.v1.json
      duration_seconds: 10
      source_fps: 12
      max_parallel: 20
      artifact_name: my_project_video
      output_width: 1920
      output_height: 1080
```

The renderer divides source frames across at most 20 GitHub Actions runner jobs. Short clips use only as many capture jobs as there are source frames. Longer clips split into chunks. The assembly job checks the finished MP4 before uploading it.

Choose the source frame rate for the motion. Six frames per second can suit slow movement and reduces render work; use 12 or 24 for faster action and finer timing. Interpolation can smooth slow motion, but it cannot restore detail that was never captured.

After a run succeeds, open its page in the repository's **Actions** tab and download the named artifact. Artifacts expire after 14 days.

## Reference-analysis workflow for agents

For each new reference:

1. Sample frames across the reference video, not just its opening frame. Note shot boundaries, camera movement, pacing, lighting changes, recurring characters, and transitions.
2. Record visible observations, measurable facts, and creative inferences as separate fields in the style profile. Do not treat one still as evidence for temporal behavior.
3. Turn the script into a shot list with duration, framing, action, audio, and asset requirements for each shot.
4. Build a small representative scene and render it first. Compare its output with the reference and revise the profile or scene before rendering a batch.
5. Render the full sequence in Actions, inspect the artifact, and keep the prompt, profile, scene, and output version together in Git.

GitHub can parallelize rendering and produce artifacts. The AI agent remains responsible for the creative decisions, reference interpretation, scene code, and visual review.
