import { NextResponse } from "next/server";
import { z } from "zod";
import { authorize } from "@/lib/auth-server";
import { query } from "@/lib/db";
import { listStreamsWithStatus, pipelineFetch } from "@/lib/pipeline";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const cameraIdSchema = z.string().trim().regex(/^[A-Za-z0-9._-]{1,64}$/);
const rtspUrlSchema = z.string().trim().min(8).max(500).refine((value) => {
  try {
    const url = new URL(value);
    return (url.protocol === "rtsp:" || url.protocol === "rtsps:") && Boolean(url.hostname);
  } catch {
    return false;
  }
}, "Enter a valid rtsp:// or rtsps:// camera URL.");

const createCameraSchema = z.object({
  camera_id: cameraIdSchema,
  name: z.string().trim().min(1).max(100),
  location: z.string().trim().max(160).default(""),
  rtsp_url: rtspUrlSchema,
  enabled: z.boolean().default(false),
  pipeline_id: z.number().int().positive().default(1),
  instance_id: z.number().int().positive().default(1),
});

export async function GET(request: Request) {
  const auth = await authorize(request);
  if ("response" in auth) return auth.response;

  try {
    const result = await query(
      `SELECT c.camera_id, COALESCE(c.name, c.camera_id) AS name,
              COALESCE(c.location, '') AS location, c.source_type, c.enabled,
              c.pipeline_id, c.instance_id, c.is_active,
              (c.rtsp_url IS NOT NULL AND c.rtsp_url <> '') AS rtsp_configured,
              s.state AS runtime_state, s.fps, s.last_error
       FROM public.cameras c
       LEFT JOIN public.camera_status s ON s.camera_id = c.camera_id
       ORDER BY c.name, c.camera_id`,
    );
    const cameras = result.rows.filter((camera) => camera.is_active);
    const inactiveCameraIds = result.rows
      .filter((camera) => !camera.is_active)
      .map((camera) => camera.camera_id);
    return NextResponse.json({ cameras, inactive_camera_ids: inactiveCameraIds });
  } catch {
    return NextResponse.json({ error: "Could not load camera settings." }, { status: 503 });
  }
}

export async function POST(request: Request) {
  const auth = await authorize(request, { admin: true });
  if ("response" in auth) return auth.response;

  const parsed = createCameraSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) {
    return NextResponse.json(
      { error: parsed.error.issues[0]?.message ?? "Invalid camera configuration." },
      { status: 400 },
    );
  }

  const camera = parsed.data;
  try {
    await query(
      `INSERT INTO public.cameras
         (camera_id, name, location, pipeline_id, instance_id, source_type,
          rtsp_url, file_name, plate_format, enabled, is_active)
       VALUES ($1, $2, $3, $4, $5, 'rtsp', $6, NULL, 'GENERAL', $7, true)
       ON CONFLICT (camera_id) DO UPDATE SET
         name = EXCLUDED.name,
         location = EXCLUDED.location,
         pipeline_id = EXCLUDED.pipeline_id,
         instance_id = EXCLUDED.instance_id,
         source_type = 'rtsp',
         rtsp_url = EXCLUDED.rtsp_url,
         file_name = NULL,
         plate_format = 'GENERAL',
         enabled = EXCLUDED.enabled,
         is_active = true,
         updated_at = now()`,
      [
        camera.camera_id,
        camera.name,
        camera.location || null,
        camera.pipeline_id,
        camera.instance_id,
        camera.rtsp_url,
        camera.enabled,
      ],
    );
    return NextResponse.json({ ok: true, camera_id: camera.camera_id }, { status: 201 });
  } catch {
    return NextResponse.json({ error: "Could not save this camera to PostgreSQL." }, { status: 503 });
  }
}

export async function DELETE(request: Request) {
  const auth = await authorize(request, { admin: true });
  if ("response" in auth) return auth.response;

  let removedTestStreams = 0;
  let testStreamCleanupFailed = false;
  try {
    const streams = await listStreamsWithStatus();
    for (const stream of streams) {
      await pipelineFetch(`/streams/${encodeURIComponent(stream.id)}`, { method: "DELETE" });
      removedTestStreams += 1;
    }
  } catch {
    testStreamCleanupFailed = true;
  }

  try {
    const result = await query(
      `UPDATE public.cameras
       SET is_active = false, enabled = false
       WHERE is_active
       RETURNING camera_id`,
    );
    return NextResponse.json({
      ok: true,
      removed_camera_sources: result.rowCount ?? result.rows.length,
      removed_test_streams: removedTestStreams,
      ...(testStreamCleanupFailed
        ? { warning: "Production sources were removed, but some standalone test streams may remain. Retry after Pipeline 1 is reachable." }
        : {}),
    });
  } catch {
    return NextResponse.json(
      { error: "Could not remove production camera sources. Standalone test streams may already have been removed; retry to finish." },
      { status: 503 },
    );
  }
}
