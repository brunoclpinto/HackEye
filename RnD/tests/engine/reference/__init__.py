"""Red tests for ``engine.reference`` (v26.4.0, W1). Signatures W2 must implement (all pure numpy).

Conventions
-----------
* Pixel centres sit on integer coordinates (``cv2.remap`` convention); the optical centre is ``((w-1)/2, (h-1)/2)``
  in the source and in the rectified image. ``f_eq = (src_w/2)/radians(hfov/2)``; ``f_pin = (out_w/2)/tan(rect/2)``.
* Planes are ``n . x + d = 0`` with unit ``n``. The sign of the RANSAC normal is arbitrary.
* Poses are 4x4 camera-to-world, camera frame x right, y down, z forward.
* Kinds: ``1`` surface, ``2`` object, ``3`` mover, ``255`` unknown. Undefined statistics are ``None``.

``rectify_map.py``
    rectify_map(src_w: int, src_h: int, hfov_deg: float, rect_hfov_deg: float, out_w: int, out_h: int)
        -> tuple[NDArray[float32], NDArray[float32]]          # (map_x, map_y), each (out_h, out_w)
    Rectified pixel (u, v): x=(u-(out_w-1)/2)/f_pin, y=(v-(out_h-1)/2)/f_pin, theta=atan(hypot(x, y));
    source radius r=f_eq*theta along the direction (x, y) from the source centre.

``plane``
    fit_plane_ransac(points: (N,3), iterations: int, inlier_tol: float, seed: int)
        -> tuple[(3,) unit normal, float d, (N,) bool inlier_mask]
    window_scale(cam_centres: (n,3), normal: (3,), d: float, camera_height_m: float) -> float
        # camera_height_m / median(|n . c + d|)
    kabsch(A: (n,3), B: (n,3)) -> tuple[(3,3) R with det +1, (3,) t]      # B ~ A @ R.T + t
    chain_windows(window_c2w: list[(m_k,4,4)], window_keyframes: list[(m_k,) int])
        -> dict[int, (4,4) float64]
        # window 0 defines the global frame; window k is aligned to the already chained keyframes it
        # shares; a keyframe present in several windows keeps the EARLIEST window's pose.
    track_2d(c2w: (n,4,4), up: (3,), forward_axis=(0.0, 0.0, 1.0), plane_d: float = 0.0)
        -> tuple[(n,2) xy, (n,) heading_deg, (n,) height]
        # ground frame: z=up, x=first forward direction projected on the ground, y=up x x. xy are relative to
        # the first camera (xy[0]==(0,0)); heading CCW from +x in (-180, 180]; height = p . up + plane_d.

``hindsight``
    hindsight_map(frames: Iterable[Mapping[str, ndarray]], cell_m: float = 0.10, max_range_m: float = 6.0,
                  obj_min_h: float = 0.3, obj_max_h: float = 2.0, surf_tol_m: float = 0.15) -> dict
    frame keys: "points" (N,3) world (z up, ground plane z=0), "kinds" (N,) uint8, "conf" (N,), "camera_xy" (2,).
    result: "kind" (H,W) uint8, "rangeM" (H,W) float (NaN where unknown), "x0", "y0" (min corner of cell [0,0],
    row = y, col = x; cell (i,j) = [x0+j*cell, x0+(j+1)*cell) x [y0+i*cell, ...)), "cellM".
    Per point: range = hypot(xy - camera_xy); skip movers and range > max_range_m; object if kind==2 or
    obj_min_h <= z <= obj_max_h; surface if kind==1 and |z| <= surf_tol_m; else skipped. Cell takes the smallest
    range, ties -> higher conf.

``metrics``
    BANDS_M = (0.0, 5.0, 10.0, 15.0, 20.0)   # constant exported by engine.reference
    map_band_scores(lab_kind: (H,W) uint8, ref_kind: (H,W) uint8, ahead_m: (H,W) float, bands=BANDS_M)
        -> list[dict]   # one per band, half-open [lo, hi)
        keys: bandM [lo, hi], cells (known in both), objectPrecision, objectRecall, objectIoU (object = 2, over
        both-known cells), surfaceAgreement (both surface / ref surface, both-known cells), labUnknownShare
        (lab unknown / ref known, over cells with ref known).
    relative_pose_errors(t: (n,), ref_xy: (n,2), ref_heading_deg: (n,), lab_xy: (n,2), lab_heading_deg: (n,),
                         segment_s: float = 10.0, step_s: float = 5.0) -> dict
        # segments start at samples with t a multiple of step_s and need a sample at t+segment_s. Each pose pair
        # is expressed in its own start pose frame. Per segment: translation error = |d_lab - d_ref| (m),
        # heading error = |wrap((hl1-hl0) - (hr1-hr0))| (deg), speed ratio = lab path length / ref path length.
        keys: segments (int), transM, headingDeg, speedRatio (medians; None if no segment),
        transErrM, headingErrDeg, speedRatios (per-segment lists).
    depth_band_abs_rel(ref_range: ndarray, depth: ndarray, bands=BANDS_M) -> list[dict]
        # abs-rel = |depth-ref|/ref over finite cells with ref > 0, banded by ref, half-open; np.percentile linear.
        keys: bandM, count, median, p90 (None when count == 0).

``render``
    render_png(hindsight: dict, ref_xy: (n,2), lab_xy: (n,2) | None = None, px_per_m: float = 10.0,
               margin_m: float = 5.0) -> (H,W,3) uint8
    Crop = bbox of ref_xy (and lab_xy) + margin_m. Col = floor((x - xmin_crop)*ppm), row = floor((ymax_crop - y)*ppm)
    (x right, y up). Surface grey (r==g==b), object dark red, ref path green, lab path orange; lab_xy is already
    aligned by the caller.
"""
