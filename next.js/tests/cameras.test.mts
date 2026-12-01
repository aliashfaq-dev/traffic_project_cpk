import assert from "node:assert/strict";
import test from "node:test";
import { indexStreamsByCamera } from "../src/lib/cameras.ts";
import { streamIdSchema } from "../src/lib/pipeline.ts";

test("live camera stream index keeps one stream for each camera ID", () => {
  const streams = [
    { id: "old-stream", name: "Old", camera_id: "CAM-00001", loop: false, plate_format: "GENERAL" as const, source: { type: "file" as const } },
    { id: "active-stream", name: "Active", camera_id: "CAM-00001", loop: false, plate_format: "GENERAL" as const, source: { type: "rtsp" as const } },
  ];

  const indexed = indexStreamsByCamera(streams);

  assert.equal(indexed.size, 1);
  assert.equal(indexed.get("CAM-00001")?.id, "active-stream");
});

test("pipeline stream IDs accept real camera IDs but reject path separators", () => {
  assert.equal(streamIdSchema.safeParse("PAKISTAN-TEST-01").success, true);
  assert.equal(streamIdSchema.safeParse("CAM.WEST_01").success, true);
  assert.equal(streamIdSchema.safeParse("../other").success, false);
});
