import { NextResponse } from "next/server";
import { z } from "zod";
import { authorize } from "@/lib/auth-server";
import { query } from "@/lib/db";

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

const updateCameraSchema = z.object({
  name: z.string().trim().min(1).max(100).optional(),
  location: z.string().trim().max(160).optional(),
  rtsp_url: rtspUrlSchema.optional(),
  enabled: z.boolean().optional(),
  pipeline_id: z.number().int().positive().optional(),
  instance_id: z.number().int().positive().optional(),
}).refine((value) => Object.keys(value).length > 0, "Provide at least one setting to update.");

export async function PATCH(
  request: Request,
  context: { params: Promise<{ cameraId: string }> },
) {
  const auth = await authorize(request, { admin: true });
  if ("response" in auth) return auth.response;

  const { cameraId } = await context.params;
  if (!cameraIdSchema.safeParse(cameraId).success) {
    return NextResponse.json({ error: "Invalid camera ID." }, { status: 400 });
  }
  const parsed = updateCameraSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) {
    return NextResponse.json(
      { error: parsed.error.issues[0]?.message ?? "Invalid camera update." },
      { status: 400 },
    );
  }
  const update = parsed.data;
  try {
    const result = await query(
      `UPDATE public.cameras
       SET name = COALESCE($2, name),
           location = COALESCE($3, location),
           rtsp_url = COALESCE($4, rtsp_url),
           source_type = CASE WHEN $4::text IS NULL THEN source_type ELSE 'rtsp' END,
           file_name = CASE WHEN $4::text IS NULL THEN file_name ELSE NULL END,
           enabled = COALESCE($5, enabled),
           pipeline_id = COALESCE($6, pipeline_id),
           instance_id = COALESCE($7, instance_id),
           updated_at = now()
       WHERE camera_id = $1 AND is_active
       RETURNING camera_id`,
      [
        cameraId,
        update.name ?? null,
        update.location ?? null,
        update.rtsp_url ?? null,
        update.enabled ?? null,
        update.pipeline_id ?? null,
        update.instance_id ?? null,
      ],
    );
    if (result.rowCount !== 1) {
      return NextResponse.json({ error: "Camera not found." }, { status: 404 });
    }
    return NextResponse.json({ ok: true, camera_id: cameraId });
  } catch {
    return NextResponse.json({ error: "Could not update this camera in PostgreSQL." }, { status: 503 });
  }
}

export async function DELETE(
  request: Request,
  context: { params: Promise<{ cameraId: string }> },
) {
  const auth = await authorize(request, { admin: true });
  if ("response" in auth) return auth.response;

  const { cameraId } = await context.params;
  if (!cameraIdSchema.safeParse(cameraId).success) {
    return NextResponse.json({ error: "Invalid camera ID." }, { status: 400 });
  }

  try {
    const result = await query(
      `UPDATE public.cameras
       SET is_active = false, enabled = false
       WHERE camera_id = $1 AND is_active
       RETURNING camera_id`,
      [cameraId],
    );
    if (result.rowCount !== 1) {
      return NextResponse.json({ error: "Camera source not found." }, { status: 404 });
    }
    return NextResponse.json({ ok: true, camera_id: cameraId });
  } catch {
    return NextResponse.json({ error: "Could not remove this production camera source." }, { status: 503 });
  }
}
