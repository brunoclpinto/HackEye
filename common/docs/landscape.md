# Landscape: where HackEye stands (2026-12-20)

This document covers why HackEye exists, who else works on the same problem, what is missing in the field, and what HackEye must prove. The goal is a more independent daily life for visually impaired people (VIPs): continuous, hands-free obstacle warnings that run on a phone people already own, free and open source.

## Closest work

| Project | Kind | What it does | Status / evidence | Relation to HackEye |
|---|---|---|---|---|
| **Mobilio** (Harvard SEAS, *Nature Biomedical Engineering*, Aug 2026) | research prototype | On-phone navigation: camera + GPS + motion sensors + LiDAR when available, with directional audio cues | 14-person study: about 13 % faster than Google Maps + cane and about 41 % fewer collisions; on the obstacle course it took longer. **Not released.** Store release only "maybe one day"; the lead researcher does not plan commercial app work; Harvard Grid Accelerator supports translation | Closest match and the main reference for any HackEye paper. It has the user study HackEye lacks |
| **Apple Magnifier Detection Mode** (iOS built-in) | product | Detects people, doors and furniture and gives their distance | Shipping, **Pro iPhones with LiDAR only** | No detection without LiDAR; HackEye's no-LiDAR depth work (HKM26.1) targets that gap |
| **EyeGuide Vision** (iOS) | app | Free, offline, LiDAR proximity warnings | Shipping, LiDAR iPhones only | Distance only; no scene understanding or speech about what the obstacle is |
| **Obstacle Detector – For Blind** (iOS) | app | LiDAR / TrueDepth distance up to about 5 m, sound and vibration | Last updated 2023 | Short range, apparently unmaintained |
| **AI-Powered Virtual White Cane** (CVC 2026) | research | YOLOv11 + LiDAR depth, offline | Prototype | Similar stack, no deployment |
| **Seeing AI, Google Lookout, Be My Eyes, Envision** | products | Scene description on demand, AI or volunteers | Shipping | Not continuous obstacle warning; they complement HackEye |
| **.lumen glasses, Glidance Glide, Biped, WeWALK** | dedicated hardware | Haptic headset, wheeled guide, shoulder camera, smart cane | Shipping or pilot | Need extra, often expensive devices; HackEye needs only the phone |
| **Google Project Guideline** | research / product | Follows a painted line for running | Open source (its depth.tflite was tested in HKM26.1 D1: weak beyond 6 m) | Narrow use case |

## What the field is missing

1. **Hands-free, continuous warnings on ordinary phones.** Everything that ships and detects obstacles needs LiDAR (Pro iPhones) or dedicated hardware. Nothing released gives continuous, hands-free obstacle warnings with scene understanding on regular phones.
2. **Free and open.** The research prototypes are not released, and the products are closed or paid.
3. **Evaluation that matches the user's need.** Papers report depth or segmentation scores, or task time. Few measure whether each warning came, was on time, and was correct. HackEye's Lab does: warning timing, missed or late warnings, sensor-loss A/B tests, ship rule with confidence intervals.
4. **Robustness to missing sensors.** Real phones lose LiDAR (non-Pro), GPS (indoors, cities) and IMU quality. HackEye tests every sensor-loss case (L / LG / LI / LGI).

## Where HackEye stands

| | HackEye now |
|---|---|
| Stage | Proof-of-concept iPhone app (6-7 fps, target 10 fps) plus the Lab for footage analysis and review |
| Strengths | Chest-mounted and hands-free; depth + segmentation + speech; on-device; free and open source; sensor-loss and warning-timing evaluation |
| In progress | Phone depth model for phones without LiDAR (HackEye-Models HKM26.1) |
| Gaps | **No user study with VIPs**; small data (4 iPhone walks, one walker, one city); no head-to-head comparison with Mobilio or Apple Detection Mode; nothing published |

## What is needed to move the field forward
- **Ship the no-LiDAR depth model.** That opens HackEye to non-Pro iPhones and later Android. This is the biggest reach gain.
- **More recordings:** many places, light conditions, walkers, head mount. See HackEye-Models `learned/docs/plans/HKM26.1-depth.md`, "Recording guidance".
- **A user study with blind and low-vision participants,** about 8-12 people, measuring warning usefulness, timing, false alarms, trust and independence. Compare against the cane alone, and against Apple Detection Mode where possible.
- **Release.** Keep the app free and open source. Consider releasing the egocentric iPhone LiDAR + IMU + GPS dataset, with faces and plates blurred, to complement SANPO (stereo, no phone).
- **Publish when the evidence is there.** Workshop paper first (assistive CV workshop at CVPR/ECCV/ICCV) on the depth-label recipe and the sensor-loss evaluation. Then ASSETS / CHI / WACV with the user study, or a datasets track with the released data.

## Sources
- Mobilio:
  - [Harvard SEAS](https://seas.harvard.edu/news/smartphone-navigation-app-people-blindness-and-low-vision)
  - [EurekAlert](https://www.eurekalert.org/news-releases/1140973)
  - [Digital Trends](https://www.digitaltrends.com/cool-tech/harvard-developers-have-made-an-ai-app-to-help-visually-impaired-users-navigate/)
  - [Scimex](https://www.scimex.org/newsfeed/ai-app-can-help-blind-people-navigate-outdoors)
  - [New Atlas](https://newatlas.com/good-thinking/mobilio-blind-smartphone-app/)
  - [AppleVis](https://applevis.com/comment/213928)
- Apps:
  - [EyeGuide Vision](https://apps.apple.com/us/app/eyeguide-vision/id6752293641)
  - [Obstacle Detector (AppleVis)](https://www.applevis.com/apps/ios/navigation/obstacle-detector-blind)
- Research:
  - [AI-Powered Virtual White Cane](https://link.springer.com/chapter/10.1007/978-3-032-26214-1_4)
  - [Survey: White Canes to Edge AI (arXiv 2611.00671)](https://arxiv.org/pdf/2611.00671)
- Data:
  - [SANPO (arXiv 2309.12172)](https://arxiv.org/html/2309.12172)
  - [NavAble (arXiv 2610.19330)](https://arxiv.org/pdf/2610.19330)
