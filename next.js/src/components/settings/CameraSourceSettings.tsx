"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { faPlus, faRotateRight, faTrashCan, faVideoSlash } from "@fortawesome/free-solid-svg-icons";
import type { Camera } from "@/types";
import { Badge } from "@/components/ui/StatusBadge";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { Toggle } from "@/components/ui/Toggle";
import { SettingsSection } from "./SettingsSection";

interface CameraSource {
  camera_id: string;
  name: string;
  location: string | null;
  source_type: string;
  enabled: boolean;
  pipeline_id: number;
  instance_id: number;
  rtsp_configured: boolean;
  runtime_state: string | null;
  fps: number | null;
}

interface CameraDraft {
  camera_id: string;
  name: string;
  location: string;
  rtsp_url: string;
  enabled: boolean;
  pipeline_id: number;
  instance_id: number;
}

type RemoveTarget =
  | { scope: "one"; cameraId: string; name: string }
  | { scope: "all" };

const EMPTY_DRAFT: CameraDraft = {
  camera_id: "",
  name: "",
  location: "",
  rtsp_url: "",
  enabled: false,
  pipeline_id: 1,
  instance_id: 1,
};

async function responseError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { error?: string };
    return body.error ?? fallback;
  } catch {
    return fallback;
  }
}

export function CameraSourceSettings({ initialCameras, isAdmin }: { initialCameras: Camera[]; isAdmin: boolean }) {
  const router = useRouter();
  const [cameras, setCameras] = useState<CameraSource[]>([]);
  const [inactiveCameraIds, setInactiveCameraIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [editing, setEditing] = useState<CameraSource | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [draft, setDraft] = useState<CameraDraft>(EMPTY_DRAFT);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);

  const loadCameras = useCallback(async () => {
    try {
      const response = await fetch("/api/cameras", { cache: "no-store" });
      if (!response.ok) throw new Error(await responseError(response, "Could not load camera settings."));
      const body = (await response.json()) as { cameras?: CameraSource[]; inactive_camera_ids?: string[] };
      setCameras(body.cameras ?? []);
      setInactiveCameraIds(body.inactive_camera_ids ?? []);
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load camera settings.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const openNew = () => {
    setEditing(null);
    setDraft(EMPTY_DRAFT);
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (camera: CameraSource) => {
    setEditing(camera);
    setDraft({
      camera_id: camera.camera_id,
      name: camera.name,
      location: camera.location ?? "",
      rtsp_url: "",
      enabled: camera.enabled,
      pipeline_id: camera.pipeline_id,
      instance_id: camera.instance_id,
    });
    setFormError(null);
    setModalOpen(true);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload: Record<string, unknown> = {
        name: draft.name.trim(),
        location: draft.location.trim(),
        enabled: draft.enabled,
        pipeline_id: draft.pipeline_id,
        instance_id: draft.instance_id,
      };
      if (draft.rtsp_url.trim()) payload.rtsp_url = draft.rtsp_url.trim();
      const response = await fetch(
        editing ? `/api/cameras/${encodeURIComponent(editing.camera_id)}` : "/api/cameras",
        {
          method: editing ? "PATCH" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(editing ? payload : { ...payload, camera_id: draft.camera_id.trim() }),
        },
      );
      if (!response.ok) {
        setFormError(await responseError(response, "Could not save camera settings."));
        return;
      }
      setEditing(null);
      setModalOpen(false);
      await loadCameras();
    } catch {
      setFormError("Could not save camera settings.");
    } finally {
      setSaving(false);
    }
  };

  const confirmRemove = async () => {
    if (!removeTarget || removing) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      const response = await fetch(
        removeTarget.scope === "all"
          ? "/api/cameras"
          : `/api/cameras/${encodeURIComponent(removeTarget.cameraId)}`,
        { method: "DELETE" },
      );
      if (!response.ok) {
        setRemoveError(await responseError(response, "Could not remove camera source."));
        return;
      }
      const body = (await response.json()) as { warning?: string };
      setRemoveTarget(null);
      await loadCameras();
      if (removeTarget.scope === "all") {
        window.dispatchEvent(new Event("cpk:cameras-removed"));
        router.refresh();
      }
      if (body.warning) setRemoveError(body.warning);
    } catch {
      setRemoveError("Could not remove camera source.");
    } finally {
      setRemoving(false);
    }
  };

  const registeredIds = new Set(cameras.map((camera) => camera.camera_id));
  const inactiveIds = new Set(inactiveCameraIds);
  const unconfiguredCameras = initialCameras.filter(
    (camera) => !registeredIds.has(camera.id) && !inactiveIds.has(camera.id),
  );

  return (
    <SettingsSection
      title="Production camera sources"
      description="PostgreSQL is the source of truth. In Docker, enter a camera's reachable LAN IP or hostname (localhost points to the container); internal service URLs are generated automatically. Saving an RTSP URL notifies Pipeline 1, which reconnects the assigned camera. Credentials are never sent back to the browser."
    >
      {isAdmin && (
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            variant="danger"
            icon={faTrashCan}
            onClick={() => {
              setRemoveError(null);
              setRemoveTarget({ scope: "all" });
            }}
          >
            Remove all cameras
          </Button>
          <Button variant="primary" icon={faPlus} onClick={openNew}>Add camera source</Button>
        </div>
      )}
      {loadError && <p role="alert" className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger-strong">{loadError}</p>}
      {removeError && !removeTarget && <p role="alert" className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger-strong">{removeError}</p>}
      {loading ? (
        <LoadingState label="Loading camera sources…" />
      ) : cameras.length === 0 && unconfiguredCameras.length === 0 ? (
        <div className="rounded-lg border border-line">
          <EmptyState icon={faVideoSlash} title="No camera sources configured" description="Add an RTSP URL to assign a camera to the Pipeline 1 supervisor." />
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full min-w-[780px] text-left text-sm">
            <thead>
              <tr className="border-b border-line bg-subtle text-xs text-muted">
                <th scope="col" className="px-4 py-3 font-medium">Camera</th>
                <th scope="col" className="px-4 py-3 font-medium">Assignment</th>
                <th scope="col" className="px-4 py-3 font-medium">RTSP source</th>
                <th scope="col" className="px-4 py-3 font-medium">Production runtime</th>
                {isAdmin && <th scope="col" className="px-4 py-3 text-right font-medium">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {cameras.map((camera) => (
                <tr key={camera.camera_id}>
                  <td className="px-4 py-3">
                    <span className="block font-medium">{camera.name}</span>
                    <span className="block font-mono text-xs text-muted">{camera.camera_id}</span>
                  </td>
                  <td className="px-4 py-3 text-xs text-muted">{camera.pipeline_id}/{camera.instance_id}</td>
                  <td className="px-4 py-3">
                    <Badge tone={camera.rtsp_configured ? "success" : "warning"} dot>
                      {camera.rtsp_configured ? "Configured" : "Missing URL"}
                    </Badge>
                    <span className="ml-2 text-xs text-muted">{camera.enabled ? "Enabled" : "Disabled"}</span>
                  </td>
                  <td className="px-4 py-3 text-xs text-muted">
                    {camera.runtime_state ?? "stopped"}{camera.fps ? ` · ${Number(camera.fps).toFixed(1)} FPS` : ""}
                  </td>
                  {isAdmin && (
                    <td className="space-x-2 px-4 py-3 text-right">
                      <Button size="sm" variant="secondary" icon={faRotateRight} onClick={() => openEdit(camera)}>Configure</Button>
                      <Button
                        size="sm"
                        variant="danger"
                        icon={faTrashCan}
                        aria-label={`Remove ${camera.name}`}
                        onClick={() => {
                          setRemoveError(null);
                          setRemoveTarget({ scope: "one", cameraId: camera.camera_id, name: camera.name });
                        }}
                      >
                        Remove
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
              {unconfiguredCameras.map((camera) => (
                <tr key={camera.id}>
                  <td className="px-4 py-3">
                    <span className="block font-medium">{camera.name}</span>
                    <span className="block font-mono text-xs text-muted">{camera.id}</span>
                  </td>
                  <td className="px-4 py-3 text-xs text-muted">1/1</td>
                  <td className="px-4 py-3"><Badge tone="warning" dot>Missing URL</Badge></td>
                  <td className="px-4 py-3 text-xs text-muted">stopped</td>
                  {isAdmin && <td className="px-4 py-3 text-right"><Button size="sm" variant="secondary" onClick={() => {
                    setEditing(null);
                    setDraft({ ...EMPTY_DRAFT, camera_id: camera.id, name: camera.name, location: camera.location });
                    setModalOpen(true);
                  }}>Configure</Button></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={modalOpen}
        onClose={() => { setEditing(null); setDraft(EMPTY_DRAFT); setModalOpen(false); }}
        title={editing ? `Configure ${editing.camera_id}` : "Add camera source"}
        footer={
          <>
            <Button onClick={() => { setEditing(null); setDraft(EMPTY_DRAFT); setModalOpen(false); }}>Cancel</Button>
            <Button variant="primary" type="submit" form="camera-source-form" disabled={saving}>
              {saving ? "Saving…" : "Save camera"}
            </Button>
          </>
        }
      >
        <form id="camera-source-form" onSubmit={submit} className="space-y-4">
          {!editing && (
            <Input label="Camera ID" placeholder="CAM-00001" value={draft.camera_id} onChange={(event) => setDraft({ ...draft, camera_id: event.target.value })} required />
          )}
          <Input label="Camera name" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} required />
          <Input label="Location" value={draft.location} onChange={(event) => setDraft({ ...draft, location: event.target.value })} />
          <Input
            label="RTSP URL"
            placeholder={editing?.rtsp_configured ? "Leave blank to keep current URL" : "rtsps://user:password@camera/stream"}
            value={draft.rtsp_url}
            onChange={(event) => setDraft({ ...draft, rtsp_url: event.target.value })}
            required={!editing || !editing.rtsp_configured}
            autoComplete="new-password"
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="Pipeline ID" type="number" min={1} value={draft.pipeline_id} onChange={(event) => setDraft({ ...draft, pipeline_id: Number(event.target.value) })} required />
            <Input label="Instance ID" type="number" min={1} value={draft.instance_id} onChange={(event) => setDraft({ ...draft, instance_id: Number(event.target.value) })} required />
          </div>
          <Toggle
            label="Enable camera worker"
            description="When enabled, Pipeline 1 starts or reconnects the worker for this assignment."
            checked={draft.enabled}
            onChange={(enabled) => setDraft({ ...draft, enabled })}
          />
          {formError && <p role="alert" className="text-sm text-danger-strong">{formError}</p>}
        </form>
      </Modal>

      <Modal
        open={removeTarget !== null}
        onClose={() => {
          if (!removing) {
            setRemoveTarget(null);
            setRemoveError(null);
          }
        }}
        title={removeTarget?.scope === "all" ? "Remove all cameras?" : "Remove camera source?"}
        footer={
          <>
            <Button
              onClick={() => {
                setRemoveTarget(null);
                setRemoveError(null);
              }}
              disabled={removing}
            >
              Cancel
            </Button>
            <Button variant="danger" icon={faTrashCan} onClick={() => void confirmRemove()} disabled={removing}>
              {removing ? "Removing…" : removeTarget?.scope === "all" ? "Remove all cameras" : "Remove source"}
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">
          {removeTarget?.scope === "all"
            ? "Deactivate all production camera sources and delete all standalone test streams?"
            : <>Deactivate <strong className="text-fg">{removeTarget?.name}</strong> ({removeTarget?.scope === "one" ? removeTarget.cameraId : ""})?</>}
          {" "}Workers will stop. Recorded detections and camera history will be kept.
        </p>
        {removeError && <p role="alert" className="mt-3 text-sm text-danger-strong">{removeError}</p>}
      </Modal>
    </SettingsSection>
  );
}
