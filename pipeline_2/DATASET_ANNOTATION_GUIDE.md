# Vehicle Model Dataset Annotation Guide

This guide prepares data for measuring and improving the current vehicle and plate models and for a future visual glass-darkness classifier. It does not create labels or train a model by itself. Use human-verified labels from authorized camera footage.

## Current model coverage

The default COCO detector has car, motorcycle, bus, and truck classes, but no rickshaw class; recognizing local rickshaws requires a custom detector trained and validated on labeled local footage. The current 196-class make/model checkpoint includes only a few Suzuki models (Aerio, Kizashi, and SX4 variants), so its Suzuki result is not reliable evidence for local models such as Alto, Cultus, Swift, WagonR, Mehran, Bolan, or Ravi. Color analysis now runs for every supported vehicle type, while make/model is limited to cars and damage analysis remains limited to car, van, and pickup. Add representative, verified examples for unsupported local classes before retraining or claiming improved accuracy.

## What to collect

Use representative frames from the actual cameras and deployment conditions: day and night, different weather and lighting, vehicle angles and distances, motion blur, glare, occlusion, and the vehicle types and makes/models seen locally. Avoid saving many near-identical adjacent video frames; sample across different vehicles, tracks, cameras, and times.

Keep the original image unchanged and store annotations separately. Use relative image paths and pseudonymous camera IDs in annotation records. Restrict access to source footage and plate text; only retain exact plate text when authorized and required.

## Labels

- **Vehicle box and type:** one bounding box per visible vehicle. `vehicle_type` must be one of `car`, `rickshaw`, `htv`, `van`, `pickup`, `bike`, `bus`, or `truck`. Use `htv` only to retain legacy labels; label new buses and trucks separately.
- **Make/model:** enter only when a human can verify it from the image or an authorized source. Otherwise set both to `null` and use `not_assessable`. Align final names to the model's supported label mapping before training; do not create new spellings for the same class.
- **Colour:** use one of `beige`, `black`, `blue`, `brown`, `gold`, `green`, `grey`, `orange`, `pink`, `purple`, `red`, `silver`, `white`, or `yellow`. Use `not_assessable` when lighting, blur, or occlusion prevents a reliable label.
- **Plate outcome:** `read` means the authorized ground-truth text is known; `detected_unreadable` means a plate region is visible but its characters cannot be reliably read; `no_plate_found` means no plate is visible in the reviewed frames; `not_assessable` means the view is too poor or obstructed to judge. `no_plate_found` is not proof that the vehicle has no plate.
- **Glass appearance:** annotate each visible window region as `dark`, `not_dark`, or `not_assessable`. Use `not_assessable` for reflections, night exposure, glare, blur, or occlusion that prevents a judgment. A visual `dark` label trains appearance only; it is not a measured tint percentage.
- **Image metadata:** `day_period` is `day`, `night`, or `dawn_dusk`; `split` is `train`, `validation`, or `test`. `image_quality.label` is `usable` or `not_assessable`; list issues such as `motion_blur`, `low_light`, `glare`, `occluded`, or `cropped`.

For `make_model_assessability` and `color_assessability`, use `assessable` or `not_assessable`. If not assessable, set the corresponding value(s) to `null`. Use stable window region names such as `front_windshield`, `rear_windshield`, `front_left`, `front_right`, `rear_left`, and `rear_right`.

The phrase "80% tint" is ambiguous: it may mean 80% light blocked or 80% visible-light transmission, which are very different. Do not enter a numeric tint value from appearance alone. Fill `measured_vlt_percent` only when measured with a suitable instrument; otherwise leave it `null`. The current app has no tint model.

## Annotation rules

1. Use normalized coordinates from 0 to 1, with `[x1, y1, x2, y2]` measured from the image's top-left. Window polygons use normalized `[x, y]` points.
2. Label only what is visible. Do not infer hidden windows, exact make/model, colour, or plate text.
3. Keep `null` for unknown values and set the corresponding assessability field to `not_assessable`; do not guess.
4. Have a second reviewer check a sample of annotations, especially plate outcomes, make/model, and dark-glass labels.
5. Split train/validation/test data by source video, time period, or vehicle track, not by adjacent frames. Keep the final test split untouched until evaluation to avoid near-duplicate leakage.
6. Measure each task separately (vehicle detection/type, make/model, colour, plate detection/OCR, and glass appearance). Report per-class precision/recall and confusion, and review low-confidence cases. Model scores are not accuracy guarantees; 100% accuracy cannot be promised.

## Template

Copy [`dataset/annotation-template.json`](./dataset/annotation-template.json) once per image and replace all placeholder values. Remove unused window entries and add one entry per visible window. The template is a human annotation format, not a direct training command; conversion to each model's training format comes after the labels and class mapping are reviewed.
