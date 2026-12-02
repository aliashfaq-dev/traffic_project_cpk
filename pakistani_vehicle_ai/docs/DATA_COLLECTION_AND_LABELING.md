# Pakistan Vehicle Dataset: Collection and Annotation Standard

## A. Collection plan

Collect only footage/images that you own or are authorised to use. Document the permission basis, camera/source pseudonym, collection date range and allowed purpose. Keep raw footage private and access-controlled. Do not commit raw CCTV, database dumps, credentials, number plates, faces or location metadata to Git.

### Coverage matrix

For each target class, aim to capture independent vehicles (not hundreds of frames of one vehicle) across:

- Views: front, front-left/right 45°, side, rear-left/right 45°, rear.
- Conditions: bright sun, shade, overcast, dusk, night, rain/wet road, dusty/hazy conditions.
- Image quality: sharp, mild motion blur, partial occlusion, glare/reflections, distant/small vehicles.
- Context: Karachi urban roads, other Pakistani urban roads, highways and parking areas where authorised.
- Vehicle state: clean/undamaged, minor wear, clear damage, modified, factory-standard.
- Vehicle age/generation and locally common imported/reconditioned variants.

Start with a pilot for 10–20 classes and inspect class balance before expanding. A practical first target is 300–500 independent vehicles per common make/model class, not 300–500 near-identical frames. Rare/long-tail classes need more data and should remain `unknown` until sufficient verified examples exist. Dataset size targets are planning estimates, not guarantees of accuracy.

### Sampling video

Sample frames at intervals and across track IDs; do not keep every adjacent frame. A track's frames must all belong to one split. Keep `group_id` stable for the same physical vehicle across a clip/session where possible. If the same vehicle appears in multiple clips, group them together when identity can be established lawfully; otherwise split by source session to reduce leakage.

### Privacy and safety

- Blur number plates and faces in training copies unless retaining them is explicitly authorised and necessary.
- Never include exact plate text in public annotation exports.
- Remove GPS/EXIF and replace camera names with pseudonymous IDs.
- Keep raw footage, consent/authorisation records and any identity mapping outside the repository.
- Do not use images of private homes/interiors without permission.
- Do not label people, religion or personal identity. A visible religious ornament is an object label only, not a label about the driver/owner.

## B. Label taxonomy

### Vehicle type

`car`, `rickshaw`, `motorcycle`, `bus`, `truck`, `pickup`, `van`, `tractor`, `other_vehicle`.

Optionally map legacy labels (`bike` → `motorcycle`, `htv` → specific bus/truck only when clear) during import. Do not mix legacy aliases in the final class map.

### Pakistani make/model

Use canonical make/model/generation IDs, not free-text spellings. Initial examples (not an exhaustive list):

- Toyota: Corolla (E100/E120/E140/E160/E210 where visually distinguishable), Yaris, Vitz, Passo, Aqua, Prius, Hilux, Fortuner, Prado.
- Honda: Civic (generation-specific only when verified), City, BR-V, HR-V, Vezel.
- Suzuki: Alto (generation-specific), Cultus, Swift, Wagon R, Mehran, Bolan/Every, Ravi, APV.
- Kia: Sportage, Picanto, Stonic, Sorento.
- Hyundai: Tucson, Elantra, Sonata, Santro, Porter.
- Changan: Alsvin, Oshan X7, Karvaan.
- MG: HS, ZS.
- Haval: Jolion, H6.
- Proton: Saga, X70.
- Isuzu: D-Max, N-Series.
- Other/imported: use canonical make/model after human verification; otherwise `unknown`.

Do not force exact generation from a distant rear-only image. If make is visible but model is not, annotate make only and mark model `not_assessable`. Store market year/generation only when visually verified or supported by an authorised record.

### Colour

Use one dominant exterior body colour: `white`, `black`, `silver`, `grey`, `red`, `blue`, `brown`, `beige`, `green`, `maroon`, `gold`, `yellow`, `orange`, `other`. Record `not_assessable` for night lighting, strong reflections, wraps/graphics obscuring the base colour, severe blur or insufficient visible body area. Do not confuse silver with grey or beige with white; review colour disagreements.

### Damage (exterior)

- `dent`
- `scratch`
- `paint_peel`
- `rust`
- `bumper_crack`
- `bumper_detached`
- `broken_headlight`
- `broken_taillight`
- `cracked_windshield`
- `broken_side_mirror`
- `body_panel_crack`
- `missing_part`
- `other_damage`

Annotate each distinct visible damage region. Add severity only if the team defines a repeatable rubric (minor/moderate/severe); do not guess repair cost or structural safety from an image. Do not label normal panel gaps, reflections, dust or shadows as dents.

### Decorations and modifications

Exterior:
- `sticker_decal`, `windshield_sticker`, `rear_glass_sticker`
- `spoiler`, `body_kit`, `roof_rack`, `modified_wheel`
- `window_tint_visual` (appearance only; not a measured VLT value)
- `bumper_accessory`, `mud_flap`, `other_exterior_accessory`

Visible cabin/interior objects (only when image quality permits):
- `rear_view_mirror_hanger` (parent class)
  - `mashallah_calligraphy` (e.g. visible “MashaAllah / ما شاء الله” ornament; only label text subtype if legible)
  - `dua_or_ayat_card` (visible prayer/verse card; do not infer exact text)
  - `tasbeeh_prayer_beads`
  - `tassel_or_thread`
  - `air_freshener_hanging`
  - `plush_toy_or_charm`
  - `other_mirror_hanger`
- `dashboard_ornament`
- `dashboard_tasbeeh_or_beads`
- `dashboard_sticker_or_calligraphy`
- `seat_cover`
- `steering_wheel_cover`
- `interior_led_or_ambient_light`
- `other_interior_accessory`

The annotation should record object location (mirror, dashboard, windshield, rear glass, wheel, roof, body panel, cabin) and whether text is visible/readable. OCR transcription is a separate optional task and must be human-verified. Never infer religious beliefs or attributes of the vehicle owner from an ornament.

## C. Small-object rules (important for mirror hangers)

1. A hanger is only labelable if at least a few pixels/shape details are genuinely visible; do not hallucinate a tiny shape behind a tinted/reflected windshield.
2. Use a dedicated high-resolution cabin crop from an authorised front-facing camera when available. Keep the original frame and record crop coordinates so the crop can be traced back.
3. Annotate a tight box around the full visible object. Use a polygon for thin/irregular objects only if the annotation tool supports it consistently.
4. Label parent `rear_view_mirror_hanger` and a child subtype only when the subtype is visually distinguishable. Otherwise use `other_mirror_hanger` or `not_assessable`.
5. Record visibility: `clear`, `partial`, `occluded`, `too_small`, `not_visible`. Do not treat `not_visible` as absence; it may simply be outside the camera view.
6. Do not upscale a tiny blurred object and then claim its text is readable. Super-resolution can make attractive images but cannot recover reliable ground truth that was not captured.
7. Use hard negatives: clean mirror, mirror stem, windshield reflections, hanging wires, tree leaves/reflections, dashboard glare and unrelated objects.
8. Keep a separate small-object test report. Report recall by object pixel area and visibility, not only aggregate mAP.

## D. Annotation format and quality

Use one JSON object per image in JSONL; see `configs/annotation.schema.json`. Coordinates are normalized to 0–1 using `[x1,y1,x2,y2]` from the top-left. Polygons use normalized `[x,y]` points.

For each task, use:
- `assessable`: sufficient visible evidence exists.
- `not_assessable`: image does not support a reliable label.
- `unknown`: class cannot be established.
- `not_visible`: object is outside/hidden from this view; this is not a negative label.

Have a second annotator review at least 10% of each class and all rare classes. Resolve disagreements before training. Keep a label-change log and taxonomy version.

## E. Train/validation/test

Recommended initial split: 70% train, 15% validation, 15% test, grouped by physical vehicle/source video/session. Do not randomly split individual video frames. The final test set is locked and must not be used to tune thresholds or choose checkpoints. Keep an external city/camera/time-period holdout if possible.

## F. Evaluation

Classification: top-1 accuracy, macro-F1, per-class precision/recall, confusion matrix and calibration. Report make and model separately; generation-level scores only for adequately represented classes.

Detection/segmentation: mAP50, mAP50-95, per-class precision/recall, false positives per image, and recall by object size. For damage, report false positives on undamaged panels. For hangers, report performance separately for clear/partial/too-small and by object pixel area.

Operational: CPU latency per crop, memory use, throughput, failure/unknown rate. A high-confidence wrong prediction is worse than an honest unknown. Set per-task confidence thresholds from validation data, not guesses.

## G. Release checklist

- [ ] Permission and privacy review completed.
- [ ] Taxonomy version recorded.
- [ ] No duplicate/near-duplicate leakage across splits.
- [ ] All rare classes double-reviewed.
- [ ] Test set locked and metrics reported.
- [ ] Confusion examples reviewed.
- [ ] Unknown/not-assessable behaviour tested.
- [ ] Model checkpoint, class map, preprocessing and dataset version linked.
- [ ] Production integration reviewed separately; current live camera pipeline remains unchanged until acceptance.
