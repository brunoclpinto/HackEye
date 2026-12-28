# HackEye
An app to support visually impaired people by processing what they cannot see, through the cameras of their phones and wearables.

## Warnings
This tool is to assist and try to make your life easier and more independent, it is by no means foolproof and its help should be taken as suggestion and not a certainty.  
Be cautions and keep yourself safe.

## Confidence Level
In front of every feature and their intermediate steps, an emoji will show how confident i am of its capacity and accuracy, check what they mean.

🤩 - Freakin miracle worker. No fails.  
😁 - ITSSS GREEAAATTT!!. Works as expected with minor fails and/or false positives.  
🫩 - Kinda works. Works close to expected with limitations, some fails and/or false positives.  
😦 - Spotty. Yeah, works some but not fully or consistently.  
😱 - HELL NO!!!. Mostly unusable and inconsistent.

## Where will it work
Well, since models can be converted and logic can be translated into different languages, lets go and say everywhere.

Today the logic is built and tuned in the **HackEye Lab** (Python, Linux GPU box) on real walking footage, and then ported to the app.
The iOS app runs the Lab's default collision workflow live on the phone (speech + beeps only), ported to Swift and checked against the Lab stage by stage.

## What can it do?
Everything below runs in the Lab on recorded walks and gets reviewed by me, phrase by phrase, before it goes anywhere near the app.
Version history, my reviews and every decision: [RnD/docs/DECISIONS.md](RnD/docs/DECISIONS.md).

### Collision warnings 🫩
Tells you what's ahead and only what matters, "less is more": context first, then only potential dangers.
- **Speech in clock notation**: 12 is straight ahead, 9 is left, 3 is right, distances in steps ("pole at 12 in 5").
- **Parking-sensor beeps**, panned left/right, speeding up as a collision gets closer. Only for things actually in your way.
- **Movers**: people, cyclists and vehicles approaching, cutting in front or moving away; things that can't hit you stay quiet.
- **Predictive speech**: phrases are timed so the step count is right when the sentence ends, not when it starts.

### Where can i go? 🫩
- **Semantic segmentation** (YOLO26 semantic, 48 HackEye classes) labels sidewalk, road, crosswalk, curb, walls, poles, people, vehicles...
- **Walking corridor**: the lane you'll actually walk through, with "sidewalk blocked at 12 in 5, continues 11:15" when something is in it.
- **Crosswalk sounds** when entering and leaving one 😁.

### World map 🫩
A bird's-eye map of what the camera has *seen* (facts only, nothing guessed), with walls as solid faces and tracked items that keep their place when they leave the view.
Still shows surfaces behind walls once in a while.

### Depth 😁
Metric depth per frame from our own HKM depth model (trained on iPhone LiDAR, small enough for the phone), anchored to the iPhone's LiDAR when the recording has it. Depth Anything V2 was retired in v26.5.21.
On the phone, ground distances are within ~2% of the LiDAR.

### Bus 😱 DROPPED
Detected incoming buses and tried to read their number/destination.
Detection worked with a lot of false positives (trams, trucks, campers...), OCR was only right when way too close.
Removed in the 26.1 rebuild, not good enough to spend valuable mobile resources.

## What am working on?
Milestone status and next steps: [RnD/docs/plans/v26.5.md](RnD/docs/plans/v26.5.md).

### iPhone footage (v26.5)
The footage comes from an iPhone on a chest harness, recording video plus its own sensors (IMU, GPS, lens, LiDAR) with the app's capture feed. Production always runs a camera feed through the phone; GoPro recordings are no longer supported (v26.6.2).
Footage is noticeably wobbly, so the ground geometry follows the phone's own tilt frame by frame.
Semantic detection on iPhone footage is being looked into.

### The app: live on the phone (HKA26.2)
The Lab's default workflow (segmentation, depth, ~26 rule stages, speech and beeps) is ported to Swift and runs live on an iPhone 12 Pro Max, giving the same events as the Lab on the test cases.
First outdoor walks done 2026-12-27: it talks, but runs at 2-3 frames per second once the phone heats up, far from the 10 fps goal. Speed is next.
See [Apple/docs/DECISIONS.md](Apple/docs/DECISIONS.md).

## What will it do?
### Read buttons and device screens
Goal is to be able to read button options on a device, elevator or whatever.
Should be able to read all options and single my choice by pointing finger.
Believe this one is gonna be fun to make it work, we'll see.

### Navigation
Path to a destination on top of the collision warnings, using the world map and GPS.

## Hardware

### Mobile camera
Works great, less battery drain than external but device positions sucks... could only make it work with full chest mobile phone harness which is not pratical enough for daily use.
Still supports them just in case.
Only back cameras though, my choice, front camera makes no sense.

It is currently the recording rig though: an iPhone with LiDAR on the chest harness gives the Lab its best ground truth.

### Meta Ray-Ban gen1
They work, paring process and device state communication is spotty but the SDK is still under dev and with great updates so far.

Did hit a snag, left arm of the glasses is having internal ribbon contact issues after 1 year and 3 months usage.
Trying to get response from ray-ban for warranty but so far nothing.
Sad, love the glasses though the lenses suck big time for me... but then again, i'm the one that needs extra special conditions and equipment for confort.

## What's in here

| Folder | What | Docs |
|---|---|---|
| [`RnD/`](RnD/) | The HackEye Lab: web UI to analyse footage, play it back with overlays and warning audio, and review every notification. The collision engine lives in `RnD/src/engine/`. | [RnD/README.md](RnD/README.md), [Lab contracts](RnD/lab/CONTRACTS.md), [engine](RnD/src/engine/README.md), [decisions](RnD/docs/DECISIONS.md), [plans](RnD/docs/plans/) |
| [`Apple/`](Apple/) | The iOS app: capture feed for Lab recordings and the live collision workflow. | [Apple/docs/DECISIONS.md](Apple/docs/DECISIONS.md), [plans](Apple/docs/plans/) |
| [`common/`](common/) | Shared config (collision rules, world map, safety mapping) and the phone recording formats. | [common/README.md](common/README.md), [iPhone recording](common/docs/iphone-recording.md), [Android recording](common/docs/android-recording.md), [landscape: competitors and field gaps](common/docs/landscape.md) |
| [`models/`](models/) | Local weights for the legacy CLI. The Lab's models come from HackEye-Models. | [models/README.md](models/README.md) |

Models are trained in the sister repo [HackEye-Models](https://github.com/brunoclpinto/HackEye-Models).

**Project prefixes**, used for branches and model files: **HKA** Apple app, **HKD** Android app, **HKL** the Lab (`RnD/`),
**HKM** HackEye-Models, **HKML** the Models Lab (HackEye-Models `lab/`). For example branch `HKL26.5`, model `Student-HKM26.1.0-48-736.pt`.

## Built with, and thanks
HackEye stands on the shoulders of a lot of great open work. Thank you to everyone who builds and maintains it:
- **Models**: [Ultralytics YOLO26](https://github.com/ultralytics/ultralytics), [Depth Anything V2 and 3](https://github.com/ByteDance-Seed/Depth-Anything-3), [UniDepth v2](https://github.com/lpiccinelli-eth/UniDepth).
- **Datasets**: [Mapillary Vistas](https://www.mapillary.com/dataset/vistas), [ADE20K](https://groups.csail.mit.edu/vision/datasets/ADE20K/), [Cityscapes](https://www.cityscapes-dataset.com/), [Virtual KITTI 2](https://europe.naverlabs.com/research/computer-vision/proxy-virtual-worlds-vkitti-2/).
- **ML and vision**: PyTorch, torchvision, NumPy, SciPy, OpenCV, ONNX Runtime, Hugging Face (`transformers`, `huggingface_hub`, `safetensors`), timm, Pillow, pycolmap, trimesh, einops.
- **Lab**: FastAPI, Starlette, Uvicorn, Pydantic, FFmpeg.
- **Testing and tooling**: pytest, Playwright, Google Chrome, ruff, mypy, ESLint, Node.js, Docker, Tailscale.
- **App**: Apple's SDKs and Meta's Wearables Device Access Toolkit.

Full list with every licence: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## Licences
HackEye's own code is [Apache-2.0](LICENSE), but **its models and app builds are not only Apache-2.0**:
- The YOLO26 segmentation and detection models come from Ultralytics, which makes them **AGPL-3.0**.
- Those models are trained on non-commercial datasets: Mapillary Vistas (CC BY-NC-SA), ADE20K and Cityscapes.
- Depth Anything V2 Metric Outdoor (the Lab's default depth) is fine-tuned on Virtual KITTI 2 (CC BY-NC-SA).
- One of the Lab depth options, UniDepth v2, is CC BY-NC.
- Meta's glasses SDK is under Meta's own terms and is never vendored here.

**How HackEye complies:** it is and will stay free and non-commercial, which fits all of these. The full source is public (AGPL-3.0's requirement for the models), no dataset is redistributed, every component is credited above and in the licence file, and no restrictive model is relicensed.

If you fork it, read **[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)** first: it lists what needs legal handling, a checklist for shipping a build, and thanks the many permissively licensed projects this is built on.
