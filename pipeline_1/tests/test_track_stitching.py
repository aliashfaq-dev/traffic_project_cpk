from types import SimpleNamespace

from tracker import TrackState, VehicleTrackerManager


def _track(track_id, first, last, boxes, vehicle_type="car", plate=None):
    return TrackState(
        track_id=track_id, global_id=f"CAM-00001:{track_id}",
        first_frame_idx=first, last_frame_idx=last,
        first_frame=first, last_frame=last,
        first_raw_box=boxes[min(boxes)], last_raw_box=boxes[max(boxes)],
        frame_boxes=boxes, vehicle_type=vehicle_type, best_plate_text=plate,
    )


def _manager(max_gap=45):
    manager = VehicleTrackerManager.__new__(VehicleTrackerManager)
    manager.config = SimpleNamespace(stitch_max_gap_frames=max_gap)
    return manager


def test_stitches_fragmented_ids_with_repeated_same_vehicle_overlap():
    first = _track(1, 10, 16, {
        10: [100, 100, 240, 220], 12: [108, 102, 248, 222],
        14: [116, 104, 256, 224], 16: [124, 106, 264, 226],
    })
    second = _track(2, 14, 20, {
        14: [117, 105, 257, 225], 16: [125, 107, 265, 227],
        18: [133, 109, 273, 229], 20: [141, 111, 281, 231],
    })
    can_stitch, iou, gap = _manager().evaluate_stitching(first, second)
    assert can_stitch and iou >= 0.72 and gap == 0


def test_does_not_stitch_two_vehicles_in_adjacent_lanes():
    first = _track(1, 10, 16, {
        10: [50, 100, 190, 220], 12: [55, 102, 195, 222],
        14: [60, 104, 200, 224], 16: [65, 106, 205, 226],
    })
    second = _track(2, 14, 20, {
        14: [230, 104, 370, 224], 16: [235, 106, 375, 226],
        18: [240, 108, 380, 228], 20: [245, 110, 385, 230],
    })
    assert not _manager().evaluate_stitching(first, second)[0]


def test_stitches_non_overlapping_tracks_with_gap_and_scale_change():
    first = _track(1, 10, 20, {
        10: [100, 100, 220, 200], 15: [108, 104, 228, 204],
        20: [116, 108, 236, 208],
    })
    second = _track(2, 35, 45, {
        35: [124, 110, 284, 243], 40: [130, 112, 290, 245],
        45: [136, 114, 296, 247],
    })
    can_stitch, _, gap = _manager().evaluate_stitching(first, second)
    assert can_stitch and gap == 15


def test_rejects_conflicting_plate_reads_even_when_boxes_are_close():
    first = _track(1, 10, 20, {
        10: [100, 100, 220, 200], 15: [108, 104, 228, 204],
        20: [116, 108, 236, 208],
    }, plate="ABC123")
    second = _track(2, 35, 45, {
        35: [124, 110, 244, 210], 40: [130, 112, 250, 212],
        45: [136, 114, 256, 214],
    }, plate="XYZ987")
    assert not _manager().evaluate_stitching(first, second)[0]
