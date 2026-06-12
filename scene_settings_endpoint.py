"""
Add this endpoint to main.py
Applies predefined scene settings to all online cameras, then activates the scene.
"""

# Scene 1: Day settings
# Scene 2: IR settings (same but Day/Night = Night)

SCENE_COMMANDS = {
    "scene1": [
        # --- Brightness ---
        ("ORS:1",     "Iris Mode = Manual"),          # Iris Mode: Manual (ORS:1 = Manual)
        # Shutter Mode Off
        ("OSJ:03:0",  "Shutter Mode = Off"),
        # Gain = 0dB  (OGU hex: 08 = 0dB)
        ("OGU:08",    "Gain = 0dB"),
        # AGC Max Gain = 18dB (OSD:69:03 = 18dB)
        ("OSD:69:03", "AGC Max Gain = 18dB"),
        # ND Filter = Through (OFT:0 = Through)
        ("OFT:0",     "ND Filter = Through"),
        # Day/Night = Day (off)
        ("", ""),  # placeholder handled below via ptz endpoint

        # --- Picture ---
        # White Balance Mode = VAR (OAW:9 = VAR)
        ("OAW:9",     "White Balance Mode = VAR"),
        # Colour Temp = 4000K  -> OSI:20 uses hex value: 4000 = 0FA0
        ("OSI:20:00FA0:0", "Colour Temp = 4000K"),
        # AWB Gain Offset = OFF (OSJ:0C:0)
        ("OSJ:0C:0",  "AWB Gain Offset = OFF"),
        # Detail = OFF (ODT:0 = Off)  — "Graded Out" means Detail off
        ("ODT:0",     "Detail = Off (Graded Out)"),
        # Gamma Mode = HD (OSE:72:0 = HD)
        ("OSE:72:0",  "Gamma Mode = HD"),
        # DRS = OFF (OSE:33:0)
        ("OSE:33:0",  "DRS = OFF"),
        # HLG Knee = OFF (OSI:40:0)
        ("OSI:40:0",  "HLG Knee = OFF"),
        # White Clip = OFF (OSA:2E:0)
        ("OSA:2E:0",  "White Clip = OFF"),
        # DNR = Low (OSD:3A:01 = Low)
        ("OSD:3A:01", "DNR = Low"),
    ],
    "scene2": [
        # Same as scene1 but Day/Night = Night (IR mode)
        ("ORS:1",     "Iris Mode = Manual"),
        ("OSJ:03:0",  "Shutter Mode = Off"),
        ("OGU:08",    "Gain = 0dB"),
        ("OSD:69:03", "AGC Max Gain = 18dB"),
        ("OFT:0",     "ND Filter = Through"),
        # White Balance / picture (may be overridden by IR but send anyway)
        ("OAW:9",     "White Balance Mode = VAR"),
        ("OSI:20:00FA0:0", "Colour Temp = 4000K"),
        ("OSJ:0C:0",  "AWB Gain Offset = OFF"),
        ("ODT:0",     "Detail = Off"),
        ("OSE:72:0",  "Gamma Mode = HD"),
        ("OSE:33:0",  "DRS = OFF"),
        ("OSI:40:0",  "HLG Knee = OFF"),
        ("OSA:2E:0",  "White Clip = OFF"),
        ("OSD:3A:01", "DNR = Low"),
        # Day/Night = Night/IR (handled separately via ptz)
    ],
}


@app.post("/apply_scene_settings")
async def apply_scene_settings(data: dict):
    """
    Apply all image settings for a given scene to every online camera,
    then recall that scene slot.

    Body:
      {
        "scene": 1 | 2,
        "username": "admin",
        "password": "...",
        "save_to_slot": true   // optional: also save to scene slot after applying
      }
    """
    scene_num = data.get("scene", 1)
    username  = data.get("username", "")
    password  = data.get("password", "")
    save_slot = data.get("save_to_slot", True)

    if scene_num not in (1, 2, 3):
        raise HTTPException(status_code=400, detail="scene must be 1, 2, or 3")

    scene_key = f"scene{scene_num}"
    commands  = SCENE_COMMANDS[scene_key]

    results = {}

    async with aiohttp.ClientSession() as session:
        for loc, cams in location_map.items():
            for cam in cams:
                ip     = cam["url"]
                number = cam.get("number", "?")

                # Skip offline cameras
                status_info = camera_status_cache.get(ip, {})
                if isinstance(status_info, dict):
                    if status_info.get("status") != "online":
                        results[ip] = {"number": number, "status": "skipped (offline)"}
                        continue
                elif status_info != "online":
                    results[ip] = {"number": number, "status": "skipped (offline)"}
                    continue

                cam_results = []
                failed      = False

                # 1. Send all cam-type commands
                for cmd, label in commands:
                    if not cmd:
                        continue
                    url = f"http://{ip}/cgi-bin/aw_cam?cmd={cmd}&res=1"
                    try:
                        auth = aiohttp.BasicAuth(username, password) if username else None
                        async with session.get(url, auth=auth, timeout=aiohttp.ClientTimeout(total=3)) as r:
                            ok = r.status == 200
                            cam_results.append({"cmd": cmd, "label": label, "ok": ok, "status": r.status})
                            if not ok:
                                failed = True
                    except Exception as e:
                        cam_results.append({"cmd": cmd, "label": label, "ok": False, "error": str(e)})
                        failed = True

                # 2. Day/Night via ptz endpoint
                day_night_cmd = "%23D61" if scene_num == 2 else "%23D60"
                ptz_url = f"http://{ip}/cgi-bin/aw_ptz?cmd={day_night_cmd}&res=1"
                try:
                    auth = aiohttp.BasicAuth(username, password) if username else None
                    async with session.get(ptz_url, auth=auth, timeout=aiohttp.ClientTimeout(total=3)) as r:
                        ok = r.status == 200
                        label = "Day/Night = IR (Night)" if scene_num == 2 else "Day/Night = Day"
                        cam_results.append({"cmd": day_night_cmd, "label": label, "ok": ok, "status": r.status})
                        if not ok:
                            failed = True
                except Exception as e:
                    cam_results.append({"cmd": day_night_cmd, "label": "Day/Night", "ok": False, "error": str(e)})
                    failed = True

                # 3. Recall / activate scene slot  (XSF:1 or XSF:2)
                scene_url = f"http://{ip}/cgi-bin/aw_cam?cmd=XSF:{scene_num}&res=1"
                try:
                    auth = aiohttp.BasicAuth(username, password) if username else None
                    async with session.get(scene_url, auth=auth, timeout=aiohttp.ClientTimeout(total=3)) as r:
                        ok = r.status == 200
                        cam_results.append({"cmd": f"XSF:{scene_num}", "label": f"Activate scene {scene_num}", "ok": ok, "status": r.status})
                        if not ok:
                            failed = True
                except Exception as e:
                    cam_results.append({"cmd": f"XSF:{scene_num}", "label": f"Activate scene {scene_num}", "ok": False, "error": str(e)})
                    failed = True

                results[ip] = {
                    "number":   number,
                    "location": loc,
                    "status":   "partial" if failed else "ok",
                    "commands": cam_results,
                }

                log_event("APPLY_SCENE", f"Camera {ip} scene{scene_num} {'partial' if failed else 'ok'}")

    # Refresh model info after changes
    await update_models()

    all_ok = all(v.get("status") == "ok" for v in results.values() if v.get("status") != "skipped (offline)")
    return {
        "status":  "success" if all_ok else "partial",
        "scene":   scene_num,
        "cameras": results,
    }
