-- Backwards-compatible additions for the RF-DETR Medium pipeline.
-- Safe to re-run. Existing dashboard/pipeline_1/pipeline_2 ignore these.
ALTER TABLE events ADD COLUMN IF NOT EXISTS model_version TEXT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS track_id BIGINT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS plate_candidates JSONB;
ALTER TABLE events ADD COLUMN IF NOT EXISTS fine_vehicle_type TEXT;

CREATE INDEX IF NOT EXISTS idx_events_model_version
    ON events (model_version, event_time DESC) WHERE model_version IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_events_fine_type
    ON events (fine_vehicle_type, event_time DESC) WHERE fine_vehicle_type IS NOT NULL;

COMMENT ON COLUMN events.model_version IS
  'Pipeline/model version that produced the event, e.g. rfdetr-medium-v1';
COMMENT ON COLUMN events.plate_candidates IS
  'Raw plate OCR candidates with confidences for audit';
