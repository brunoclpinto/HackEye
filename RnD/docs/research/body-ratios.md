# Body ratios for the simple calibration (v26.5.12, gender dropped v26.5.14)

The user gives one plain answer: **height** (default from the device region, see the last section); the camera location and side complete the body model. Two further answers were dropped in v26.5.14: gender, because an A/B against the LiDAR run showed no improvement (see [plans/v26.5.14.md](../plans/v26.5.14.md)); the gender discussion below is kept as the reasoning behind that test; and the step size (Short / Medium / Long), because the user wants the step prior simply calculated from the height (`body.stepRatio` 0.415 x height). Everything else (camera height, step length prior) is derived from averaged body ratios. This note records where the numbers come from. Config: `common/config/collision.json` `body.cameraLocations[loc].heightRatio` / `heightRatioMobile`, `body.stepRatio`.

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
* **Shipped values keep the old calibrated constants (no gender split).** Waist 0.58, chest 0.72, eye 0.94, head 1.0 (+0.05 m) were chosen from the Lab recordings and are within 1 percent of ANSUR (chest 0.72 vs 0.727, waist 0.58 vs 0.601: a camera clipped on the belt sits a little below the navel; eye 0.94). Keeping them reproduces v26.5.11 exactly. The v26.5.12 gender-specific chest ratios (male 0.728, female 0.712; mobile 0.799 / 0.781) were removed in v26.5.14 after the A/B; the phone-harness prior `heightRatioMobile` stays 0.79 (measured with LiDAR on one 1.78 m man).
* **Hand** (iOS `MountLocation.hand`, a phone held in the hand): no survey landmark; the legacy Lab preset `handheld` is 1.10 m for the 1.78 m user (0.62), elbow height is about 0.63 and the nipple line 0.72. **0.65** was chosen (about 1.16 m for 1.78 m) with horizon 0.50 like the old handheld preset. It is a prior only; LiDAR runs measure their own height.

## 2. Step length

The step prior is `stepRatio x height` (v26.5.14; the v26.5.12 step size factor was dropped); a step measured from the recording's GPS (`ego.stepLength`, 60 s of good moving GPS) replaces it.

Sources and what they say:

* **Sex difference at fixed height is tiny.** The rule used in pedometer and fitness texts (Hoeger and Hoeger, *Lifetime Physical Fitness and Wellness*) is step = 0.415 x height for men and 0.413 x height for women (0.413 / 0.415, a 0.5 percent difference). I could not open the textbook; the numbers were cross-checked only against secondary sources that give the same order: a Science Buddies / Scientific American activity ("step length is about 41 to 43 percent of height", [scientificamerican.com](https://www.scientificamerican.com/article/bring-science-home-estimating-height-walk/)) and a Malaysian newspaper explainer (41 to 43 percent, [thestar.com.my](https://www.thestar.com.my/lifestyle/health/two-fit/2026/10/23/step-length-vs-stride-length-what039s-the-difference)). The 2026 multivariable regression (n = 252, Taylor & Francis, DOI 10.1080/1091367X.2026.2634091) that found sex not significant once height and speed are known was **not verifiable**: the page returned 403 and a search found no copy. Treated as supporting but unconfirmed.
* **Between-person spread at fixed height is large.** Sensors 2025, 25(2):581, [PMC11768510](https://pmc.ncbi.nlm.nih.gov/articles/PMC11768510/), 313 healthy adults, 50 m preferred-speed walks with one chest IMU, step length in metres by height band (Table 6, all sexes, mean +- SD): 161-170 cm 0.67 +- 0.15; 171-180 cm 0.77 +- 0.12; 181-190 cm 0.79 +- 0.17. For men 171-180 cm (Table 8) 0.77 +- 0.13, for women 171-180 cm (Table 7) 0.80 +- 0.10. The SD is 13 to 17 percent of the mean, but that includes IMU estimation noise; a laboratory-grade spread is smaller (assumed about 8 to 10 percent; no source found, so this is a judgement, not a measured number). The same table also shows the sex effect inside a height band is smaller than the SD (and the female 171-180 row is based on few people).
* **Measured on the one user the Lab has**: GPS step of the 1.78 m man is 0.67 m on the iPhone walk 0014 (0.376 x H) and 0.81-0.85 m on the GoPro walks (0.46-0.48 x H); the prior 0.415 x 1.78 = 0.739 m sits between. The two measured values are 0.91x and 1.11-1.16x the prior, on the same person, on different days and devices.

Step size (dropped in v26.5.14): v26.5.12 offered Short / Medium / Long as multipliers 0.90 / 1.00 / 1.11 on the ratio (about +-10 percent around the median, tertile means of a 10 percent SD). The user chose a plain calculation from the height instead; the measured notes above stay as the evidence for the single 0.415 and for why a GPS-measured step overrides the prior.

The step ratio is one value, 0.415 (the value in use since v26.2). The published male / female difference (0.415 / 0.413) is 0.5 percent and is not used (gender dropped, v26.5.14).

## 3. What is not modelled

* Age, weight, leg length and walking speed (the 2025 and 2026 papers agree speed and height dominate; the app does not ask for them).
* Women's chest-mounted camera height is not corrected for the breast line; the gap to men (2 percent of height) is the survey value.
* Gender (v26.5.14): the ratios are the old calibrated constants, within 1 percent of the male / female mean.

## 4. Gait check in the reference stage

`reference.json` `gait.stepPerHeight` (0.46, "good-GPS corpus 0.44-0.47", the one user) is gone. The check now expects the user's own step prior (`stepRatio` of the run's `resolved` block = 0.415 when a run predates the block). `okRatio` [0.75, 1.25] is unchanged.

## Default height by country (v26.5.14)

The iPhone app's default user height is the average adult height of the device region (ISO 3166-1 alpha-2); unknown regions use the world row. Gender is not asked (the A/B of [plans/v26.5.14.md](../plans/v26.5.14.md) showed that gender-specific ratios do not improve the distances), so the value is the mean of the NCD-RisC male and female means. The user can still change the height.

- Source: NCD Risk Factor Collaboration (NCD-RisC), "A century of trends in adult human height", eLife 2016;5:e13410. Data: https://www.ncdrisc.org/downloads/height/NCD_RisC_eLife_2016_height_age18_countries.csv (linked from https://www.ncdrisc.org/archives.html).
- Cohort: mean height at age 18, people born in 1996 (the most recent cohort). 200 countries and territories, all mapped to ISO alpha-2 via the dataset's alpha-3 column. Kosovo is not in the dataset, so it falls back to world.
- World: the dataset has no global row, so world is the unweighted mean of the 200 country values (not population weighted): 1.654 m.
- Table: `common/config/stature.json`, `{name, heightM}` per country (metres, rounded to 0.001).

| Region | heightM |
|---|---|
| PT | 1.680 |
| US | 1.703 |
| NL | 1.756 |
| GB | 1.710 |
| ES | 1.700 |
| BR | 1.673 |
| IN | 1.588 |
| CN | 1.658 |
| JP | 1.646 |
| world | 1.654 |

The Lab's own default stays 1.78 m (the one user); this table only affects the phone apps.
