# Body ratios for the simple calibration (v26.5.12)

The user gives three plain answers: **height**, **gender** (Male / Female / Not set) and **step size** (Short / Medium / Long). Everything else (camera height, step length prior) is derived from averaged body ratios. This note records where the numbers come from. Config: `common/config/collision.json` `body.sex`, `body.stepSize`.

## 1. Camera height per body location (ANSUR II)

Source: ANSUR II public data, US Army 2012 anthropometric survey, 4,082 men and 1,986 women, measured standing in the lab ([Penn State OpenLab download](https://www.openlab.psu.edu/ansur2/), files `ANSUR_II_MALE_Public.csv` / `ANSUR_II_FEMALE_Public.csv`; documentation at [ph.health.mil](https://ph.health.mil/topics/workplacehealth/ergo/Pages/Anthropometric-Database.aspx)). The two files were downloaded to a scratch directory and each landmark height was divided by the same person's `stature`; the table is the mean over persons (SD in brackets). The sample is military (not the civilian population), so only ratios to height are used, never absolute heights.

| landmark (ANSUR column) | men | women | mean of the two | used for |
|---|---|---|---|---|
| acromion / shoulder (`acromialheight`) | 0.820 (0.010) | 0.820 (0.009) | 0.820 | not used (check) |
| suprasternale (`suprasternaleheight`, top of the sternum) | 0.819 (0.007) | 0.816 (0.007) | 0.818 | upper chest |
| **chest, nipple level (`chestheight`)** | **0.735** (0.011) | **0.719** (0.014) | **0.727** | chest |
| substernal / axilla (`axillaheight`) | 0.757 (0.009) | 0.761 (0.009) | 0.759 | not used |
| **waist, navel (`waistheightomphalion`)** | **0.601** (0.013) | **0.602** (0.013) | **0.601** | waist |
| iliac crest (`iliocristaleheight`) | 0.604 | 0.611 | 0.608 | not used |
| wrist (`wristheight`) | 0.483 | 0.488 | 0.486 | hand (check) |
| top of head to eye, derived: (sitting height - sitting eye height) / stature | 0.065 | 0.067 | 0.066 | eye |
| **standing eye height, derived: 1 - that** | **0.935** | **0.933** | **0.934** | eye |

ANSUR II has no standing eye height column; the head-top-to-eye distance is posture independent, so it is taken from the sitting values. It agrees with the DoD anthropometric guideline table quoted in the v26.5.12 research (eye 0.94 / 0.93, shoulder 0.82 / 0.81).

Findings:

* **Gender barely moves the camera height.** Eye, shoulder and waist ratios are the same within 0.3 percent for men and women. Only the chest differs: men 0.735, women 0.719 (a 2 percent spread, 2.8 cm on a 1.78 m person). The chest band is also where body shape (breast, belly) changes how a harness camera sits, so a larger real spread is expected than the standing landmark shows.
* **Shipped values keep the old calibrated constants for "Not set".** Waist 0.58, chest 0.72, eye 0.94, head 1.0 (+0.05 m) were chosen from the Lab recordings and are within 1 percent of ANSUR (chest 0.72 vs 0.727, waist 0.58 vs 0.601: a camera clipped on the belt sits a little below the navel; eye 0.94). Keeping them makes "Not set" + "Medium" reproduce v26.5.11 exactly. Male and female chest are the old 0.72 scaled by the ANSUR sex ratio (0.735 / 0.727 = 1.011 and 0.719 / 0.727 = 0.989): male **0.728**, female **0.712**. The phone-harness prior `heightRatioMobile` (0.79, measured with LiDAR on one 1.78 m man) is scaled the same way: 0.799 / 0.781. All other locations are equal for the three entries.
* **Hand** (iOS `MountLocation.hand`, a phone held in the hand): no survey landmark; the legacy Lab preset `handheld` is 1.10 m for the 1.78 m user (0.62), elbow height is about 0.63 and the nipple line 0.72. **0.65** was chosen (about 1.16 m for 1.78 m) with horizon 0.50 like the old handheld preset. It is a prior only; LiDAR runs measure their own height.

## 2. Step length

The step prior is `stepRatio x stepSize factor x height`; a step measured from the recording's GPS (`ego.stepLength`, 60 s of good moving GPS) replaces it.

Sources and what they say:

* **Sex difference at fixed height is tiny.** The rule used in pedometer and fitness texts (Hoeger and Hoeger, *Lifetime Physical Fitness and Wellness*) is step = 0.415 x height for men and 0.413 x height for women (0.413 / 0.415, a 0.5 percent difference). I could not open the textbook; the numbers were cross-checked only against secondary sources that give the same order: a Science Buddies / Scientific American activity ("step length is about 41 to 43 percent of height", [scientificamerican.com](https://www.scientificamerican.com/article/bring-science-home-estimating-height-walk/)) and a Malaysian newspaper explainer (41 to 43 percent, [thestar.com.my](https://www.thestar.com.my/lifestyle/health/two-fit/2026/10/23/step-length-vs-stride-length-what039s-the-difference)). The 2026 multivariable regression (n = 252, Taylor & Francis, DOI 10.1080/1091367X.2026.2634091) that found sex not significant once height and speed are known was **not verifiable**: the page returned 403 and a search found no copy. Treated as supporting but unconfirmed.
* **Between-person spread at fixed height is large.** Sensors 2025, 25(2):581, [PMC11768510](https://pmc.ncbi.nlm.nih.gov/articles/PMC11768510/), 313 healthy adults, 50 m preferred-speed walks with one chest IMU, step length in metres by height band (Table 6, all sexes, mean +- SD): 161-170 cm 0.67 +- 0.15; 171-180 cm 0.77 +- 0.12; 181-190 cm 0.79 +- 0.17. For men 171-180 cm (Table 8) 0.77 +- 0.13, for women 171-180 cm (Table 7) 0.80 +- 0.10. The SD is 13 to 17 percent of the mean, but that includes IMU estimation noise; a laboratory-grade spread is smaller (assumed about 8 to 10 percent; no source found, so this is a judgement, not a measured number). The same table also shows the sex effect inside a height band is smaller than the SD (and the female 171-180 row is based on few people).
* **Measured on the one user the Lab has**: GPS step of the 1.78 m man is 0.67 m on the iPhone walk 0014 (0.376 x H) and 0.81-0.85 m on the GoPro walks (0.46-0.48 x H); the prior 0.415 x 1.78 = 0.739 m sits between. The two measured values are 0.91x and 1.11-1.16x the prior, on the same person, on different days and devices.

Decision for the three choices (multipliers on the ratio, from a spread of about +-10 percent around the median):

| size | factor | 1.78 m, Not set | meaning |
|---|---|---|---|
| Short | **0.90** | 0.665 m | 0014 measured 0.67 m |
| Medium | **1.00** | 0.739 m | the previous prior (0.415) |
| Long | **1.11** | 0.820 m | GoPro walks 0.81-0.85 m |

Short / long are not "one SD": they are the typical step of a person who says "my steps are short / long", which must be about a tertile mean. For an assumed 10 percent SD, tertile means sit at +-1.09 x 10 percent, about +-11 percent: x0.90 and x1.11 (1/0.90). Because a GPS-measured step overrides the prior after 60 s of good GPS, a wrong choice costs only the start of a walk.

Gender sets the step ratio only by the small published difference: male 0.415, female 0.413, Not set 0.415 (the value in use since v26.2; the mean of 0.413 and 0.415 would be 0.414, a 0.2 percent change that is not worth a drift on every old recording).

## 3. What is not modelled

* Age, weight, leg length and walking speed (the 2025 and 2026 papers agree speed and height dominate; the app does not ask for them).
* Women's chest-mounted camera height is not corrected for the breast line; the gap to men (2 percent of height) is the survey value.
* "Not set" is not a third body type: it is the old calibrated constants, within 1 percent of the male / female mean.

## 4. Gait check in the reference stage

`reference.json` `gait.stepPerHeight` (0.46, "good-GPS corpus 0.44-0.47", the one user) is gone. The check now expects the user's own step prior (`stepRatio` of the run's `resolved` block = ratio x size factor; Not set + Medium = 0.415 when a run predates the block), so a user who said "long" is judged against 0.46. `okRatio` [0.75, 1.25] is unchanged.
