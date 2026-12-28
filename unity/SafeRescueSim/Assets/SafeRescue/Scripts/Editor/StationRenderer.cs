using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SafeRescue.EditorTools
{
    /// <summary>
    /// Phase 6 (DEC-038): pictures from the robot's own camera, labelled with the first-aid station(s) in view, for a
    /// YOLO detector. Runs in the editor window (no batch-mode licence, FAIL-019) and exits by itself.
    ///
    /// Random poses (training and test renders), "layout:count:seed" items:
    ///   Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.StationRenderer.RenderFromCommandLine
    ///       -renderOut &lt;dir&gt; -renderPlan easy:1500:11,hard:1500:12,debris:400:13
    /// Given poses (the live frames; CSV header "id,layout,x,z,heading_deg"), with -renderImages to also save the render:
    ///   ... -renderOut &lt;dir&gt; -renderPoses &lt;file.csv&gt; [-renderImages]
    ///
    /// Output in &lt;dir&gt;: images/&lt;id&gt;.jpg (RobotCamera.CaptureJpeg: 640 x 480, JPEG quality 80, as live), labels/&lt;id&gt;.txt
    /// (YOLO, one line "0 cx cy w h" per labelled station, normalised; empty without one), meta.csv (pose, jitter, and per
    /// station: visible share of the grid, share in the frame, visible pixels, labelled or not).
    ///
    /// The station is its cabinet (with its cross, trim and handle) and the red-cross board on the wall above it: what a
    /// person, or the VLM, calls "the first-aid station" when either is in view. Label rule (DEC-038): a station is
    /// labelled when at least MinVisible (30%) of the grid of points on its cabinet front (7 x 6) or on its wall board
    /// (5 x 5) is visible, that is inside the frame and not hidden. Hidden is read from a mask render of the same view in
    /// which every object is drawn flat black and each station's parts in its own flat colour, so everything that is drawn
    /// hides it: walls, debris, and visual-only parts without colliders, which ray casts would miss. The box encloses the
    /// station's visible pixels in that mask. Random poses vary the camera height (+-3 cm), its pitch (+-3 deg), the sun's
    /// intensity (x0.75 - 1.25) and the ambient light (x0.85 - 1.15).
    /// </summary>
    public static class StationRenderer
    {
        public const float MinVisible = 0.30f;   // DEC-038: share of a part's grid that must be visible
        const int GridCols = 7, GridRows = 6;    // cabinet front
        const int BoardGrid = 5;                 // wall board: 5 x 5
        const int MinPixels = 16;                // a smaller visible patch is not labelled
        const float BodyRadius = 0.35f;          // the robot's capsule (SceneBuilder.BuildRobot)
        const int RobotLayer = 2;                // Ignore Raycast: the robot never blocks its own checks

        static readonly string[] Stations = { "FirstAid_A", "FirstAid_B" };   // A: hard layout only (superseded station)
        static readonly string[] StationParts =   // SceneBuilder.FirstAidStation: the cabinet and the wall board (not the label sign)
        {
            "_Cabinet", "_CrossV", "_CrossH", "_DoorTop", "_DoorBottom", "_DoorLeft", "_DoorRight", "_Handle", "_KickPlate",
            "_WallBoard", "_WallCrossV", "_WallCrossH",
        };
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        // free floor (x0, x1, z0, z1): each room's inner wall faces moved in by the body radius plus 0.1 m (SceneBuilder's plan)
        struct Region { public string name; public float x0, x1, z0, z1, weight; }
        static readonly Region[] Regions =
        {
            new Region { name = "lobby",    x0 = -9.45f, x1 = 9.45f,  z0 = 0.55f,  z1 = 7.45f,  weight = 0.15f },
            new Region { name = "corridor", x0 = -1.95f, x1 = 1.95f,  z0 = 8.55f,  z1 = 25.45f, weight = 0.30f },
            new Region { name = "room_a",   x0 = -9.45f, x1 = -3.05f, z0 = 8.55f,  z1 = 25.45f, weight = 0.20f },
            new Region { name = "room_b",   x0 = 3.05f,  x1 = 9.45f,  z0 = 16.55f, z1 = 25.45f, weight = 0.35f },
        };

        class View
        {
            public string layout;
            public Transform robot, camT;
            public Camera cam;
            public RobotCamera robotCam;
            public Light sun;
            public float sunIntensity;
            public Color ambient;
            public Vector3 robotPos, camLocalPos;
            public Quaternion robotRot, camLocalRot;
            public readonly List<Renderer> renderers = new List<Renderer>();
            public readonly Dictionary<Renderer, int> stationOf = new Dictionary<Renderer, int>();
            public readonly Transform[] cabinets = new Transform[2];   // null: the station is not in this layout
            public readonly Transform[] boards = new Transform[2];
        }

        // visible: the larger of the cabinet's and the board's visible grid shares
        struct StationLabel { public bool present, labelled; public float visible, cabinet, board, cx, cy, w, h; public int pixels; }

        static RenderTexture _rt;
        static Texture2D _tex;
        static Material _black;
        static Material[] _keys;

        // ================================================================ entry point
        public static void RenderFromCommandLine()
        {
            int code = 0;
            try
            {
                string outDir = Arg("-renderOut");
                if (string.IsNullOrEmpty(outDir)) throw new ArgumentException("-renderOut <dir> is required");
                Directory.CreateDirectory(Path.Combine(outDir, "images"));
                Directory.CreateDirectory(Path.Combine(outDir, "labels"));
                string poses = Arg("-renderPoses");
                if (!string.IsNullOrEmpty(poses)) RenderPoses(poses, outDir, HasFlag("-renderImages"));
                else RenderPlan(Arg("-renderPlan") ?? "easy:20:1", outDir);
            }
            catch (Exception e)
            {
                Debug.LogError("[StationRenderer] failed: " + e);
                code = 1;
            }
            Debug.Log($"[StationRenderer] exiting with code {code}");
            EditorApplication.Exit(code);
        }

        static void RenderPlan(string plan, string outDir)
        {
            using (var meta = Meta(outDir))
                foreach (string item in plan.Split(','))
                {
                    string[] p = item.Trim().Split(':');
                    var layout = ParseLayout(p[0]);
                    int count = int.Parse(p[1], Inv), seed = int.Parse(p[2], Inv);
                    var v = Open(layout);
                    var rng = new System.Random(seed);
                    int positives = 0;
                    for (int i = 0; i < count; i++)
                    {
                        float x = 0f, z = 0f;
                        Region reg = default;
                        bool free = false;
                        for (int t = 0; t < 400 && !free; t++)
                        {
                            reg = PickRegion(rng);
                            x = U(rng, reg.x0, reg.x1);
                            z = U(rng, reg.z0, reg.z1);
                            free = Free(x, z);
                        }
                        if (!free) throw new InvalidOperationException($"no free floor found for image {i} of {layout}");
                        float heading = Heading(rng, v, reg.name, x, z);
                        float dy = U(rng, -0.03f, 0.03f), dPitch = U(rng, -3f, 3f);
                        float light = U(rng, 0.75f, 1.25f), ambient = U(rng, 0.85f, 1.15f);
                        Place(v, x, z, heading, dy, dPitch);
                        if (v.sun != null) v.sun.intensity = v.sunIntensity * light;
                        RenderSettings.ambientLight = new Color(v.ambient.r * ambient, v.ambient.g * ambient, v.ambient.b * ambient, v.ambient.a);
                        string id = $"{v.layout}_s{seed}_{i:D5}";
                        File.WriteAllBytes(Path.Combine(outDir, "images", id + ".jpg"), v.robotCam.CaptureJpeg());
                        var labels = Label(v);
                        WriteLabels(outDir, id, labels);
                        WriteMeta(meta, id, v.layout, reg.name, x, z, heading, dy, dPitch, light, ambient, labels);
                        if (labels.Any(l => l.labelled)) positives++;
                        if ((i + 1) % 250 == 0 || i + 1 == count)
                            Debug.Log($"[StationRenderer] {v.layout}: {i + 1}/{count} rendered, {positives} with a station");
                    }
                    Restore(v);
                }
        }

        static void RenderPoses(string csvPath, string outDir, bool saveImages)
        {
            var rows = File.ReadAllLines(csvPath).Skip(1).Where(l => l.Trim().Length > 0).Select(l => l.Trim().Split(',')).ToList();
            using (var meta = Meta(outDir))
                foreach (var group in rows.GroupBy(r => r[1]))
                {
                    var v = Open(ParseLayout(group.Key));
                    int n = 0, positives = 0;
                    foreach (var r in group)
                    {
                        string id = r[0];
                        float x = F(r[2]), z = F(r[3]), heading = F(r[4]);
                        Place(v, x, z, heading, 0f, 0f);
                        if (saveImages) File.WriteAllBytes(Path.Combine(outDir, "images", id + ".jpg"), v.robotCam.CaptureJpeg());
                        var labels = Label(v);
                        WriteLabels(outDir, id, labels);
                        WriteMeta(meta, id, v.layout, "logged", x, z, heading, 0f, 0f, 1f, 1f, labels);
                        n++;
                        if (labels.Any(l => l.labelled)) positives++;
                    }
                    Debug.Log($"[StationRenderer] {v.layout}: {n} logged poses labelled, {positives} with a station");
                    Restore(v);
                }
        }

        // ================================================================ scene
        static View Open(SceneBuilder.Layout layout)
        {
            string path = SceneBuilder.PathFor(layout);
            if (!File.Exists(path)) SceneBuilder.Build(layout);
            EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            var v = new View { layout = layout.ToString().ToLowerInvariant() };
            var robotGo = GameObject.Find("RescueRobot");
            if (robotGo == null) throw new InvalidOperationException("RescueRobot not found in " + path);
            v.robot = robotGo.transform;
            v.robotPos = v.robot.position;
            v.robotRot = v.robot.rotation;
            v.robotCam = robotGo.GetComponentInChildren<RobotCamera>();
            v.cam = v.robotCam.GetComponent<Camera>();
            v.camT = v.cam.transform;
            v.camLocalPos = v.camT.localPosition;
            v.camLocalRot = v.camT.localRotation;
            var sunGo = GameObject.Find("Sun");
            v.sun = sunGo != null ? sunGo.GetComponent<Light>() : null;
            v.sunIntensity = v.sun != null ? v.sun.intensity : 0f;
            v.ambient = RenderSettings.ambientLight;
            foreach (var r in UnityEngine.Object.FindObjectsByType<Renderer>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (!r.enabled) continue;
                v.renderers.Add(r);
                for (int k = 0; k < Stations.Length; k++)
                    if (StationParts.Any(part => r.gameObject.name == Stations[k] + part)) v.stationOf[r] = k;
            }
            for (int k = 0; k < Stations.Length; k++)
            {
                var cab = GameObject.Find(Stations[k] + "_Cabinet");
                var board = GameObject.Find(Stations[k] + "_WallBoard");
                v.cabinets[k] = cab != null ? cab.transform : null;
                v.boards[k] = board != null ? board.transform : null;
            }
            Physics.SyncTransforms();
            string present = string.Join(", ", Stations.Where((s, k) => v.cabinets[k] != null));
            Debug.Log($"[StationRenderer] opened {path}: {v.renderers.Count} renderers, stations: {present}");
            return v;
        }

        static void Place(View v, float x, float z, float heading, float camDy, float dPitch)
        {
            v.robot.SetPositionAndRotation(new Vector3(x, 0f, z), Quaternion.Euler(0f, heading, 0f));
            v.camT.localPosition = v.camLocalPos + new Vector3(0f, camDy, 0f);
            v.camT.localRotation = Quaternion.Euler(dPitch, 0f, 0f) * v.camLocalRot;
            Physics.SyncTransforms();
        }

        static void Restore(View v)
        {
            v.robot.SetPositionAndRotation(v.robotPos, v.robotRot);
            v.camT.localPosition = v.camLocalPos;
            v.camT.localRotation = v.camLocalRot;
            if (v.sun != null) v.sun.intensity = v.sunIntensity;
            RenderSettings.ambientLight = v.ambient;
            Physics.SyncTransforms();
        }

        static bool Free(float x, float z) =>
            !Physics.CheckCapsule(new Vector3(x, 0.40f, z), new Vector3(x, 0.65f, z), BodyRadius, ~(1 << RobotLayer),
                                  QueryTriggerInteraction.Ignore);

        static Region PickRegion(System.Random rng)
        {
            double t = rng.NextDouble() * Regions.Sum(r => r.weight);
            foreach (var r in Regions)
            {
                if (t < r.weight) return r;
                t -= r.weight;
            }
            return Regions[Regions.Length - 1];
        }

        /// <summary>Half the time (rooms and corridor) roughly toward the station there (+-45 deg), otherwise any heading.</summary>
        static float Heading(System.Random rng, View v, string region, float x, float z)
        {
            int k = region == "room_a" ? 0 : region == "room_b" || region == "corridor" ? 1 : -1;
            float h;
            if (k >= 0 && v.cabinets[k] != null && rng.NextDouble() < 0.5)
            {
                Vector3 c = v.cabinets[k].position;
                h = Mathf.Atan2(c.x - x, c.z - z) * Mathf.Rad2Deg + U(rng, -45f, 45f);
            }
            else h = U(rng, 0f, 360f);
            return (h % 360f + 360f) % 360f;
        }

        // ================================================================ labels
        static StationLabel[] Label(View v)
        {
            int W = v.robotCam.captureWidth, H = v.robotCam.captureHeight;
            if (_rt == null || _rt.width != W || _rt.height != H)
            {
                _rt = new RenderTexture(W, H, 24, RenderTextureFormat.ARGB32) { antiAliasing = 1 };
                _tex = new Texture2D(W, H, TextureFormat.RGBA32, false);
            }
            if (_black == null)
            {
                var unlit = Shader.Find("Unlit/Color");
                _black = new Material(unlit) { color = Color.black, hideFlags = HideFlags.DontSave };
                _keys = new[] { new Material(unlit) { color = Color.red, hideFlags = HideFlags.DontSave },
                                new Material(unlit) { color = Color.green, hideFlags = HideFlags.DontSave } };
            }
            var res = new StationLabel[Stations.Length];
            var saved = new Material[v.renderers.Count][];
            var wasOn = new bool[v.renderers.Count];
            var prevTarget = v.cam.targetTexture;
            var prevRect = v.cam.rect;
            var prevClear = v.cam.clearFlags;
            var prevBg = v.cam.backgroundColor;
            var prevActive = RenderTexture.active;
            try
            {
                for (int i = 0; i < v.renderers.Count; i++)
                {
                    var r = v.renderers[i];
                    saved[i] = r.sharedMaterials;
                    wasOn[i] = r.enabled;
                    if (r.GetComponent<TextMesh>() != null) { r.enabled = false; continue; }   // text sits on its boards
                    var m = v.stationOf.TryGetValue(r, out int k) ? _keys[k] : _black;
                    r.sharedMaterials = Enumerable.Repeat(m, Math.Max(1, saved[i].Length)).ToArray();
                }
                v.cam.targetTexture = _rt;
                v.cam.rect = new Rect(0, 0, 1, 1);
                v.cam.clearFlags = CameraClearFlags.SolidColor;
                v.cam.backgroundColor = Color.black;
                v.cam.Render();
                RenderTexture.active = _rt;
                _tex.ReadPixels(new Rect(0, 0, W, H), 0, 0);
                _tex.Apply();
                var px = _tex.GetPixels32();   // row 0 is the bottom of the picture

                // visible pixels of each station's colour, and their extent
                var minX = new[] { W, W }; var minY = new[] { H, H }; var maxX = new[] { -1, -1 }; var maxY = new[] { -1, -1 };
                var count = new int[2];
                for (int y = 0; y < H; y++)
                    for (int x = 0; x < W; x++)
                    {
                        var c = px[y * W + x];
                        for (int k = 0; k < 2; k++)
                            if (IsKey(c, k))
                            {
                                count[k]++;
                                if (x < minX[k]) minX[k] = x;
                                if (x > maxX[k]) maxX[k] = x;
                                if (y < minY[k]) minY[k] = y;
                                if (y > maxY[k]) maxY[k] = y;
                            }
                    }

                for (int k = 0; k < Stations.Length; k++)
                {
                    if (v.cabinets[k] == null) continue;
                    var L = new StationLabel { present = true, pixels = count[k] };
                    L.cabinet = GridVisible(v, v.cabinets[k], GridCols, GridRows, px, W, H, k);
                    L.board = GridVisible(v, v.boards[k], BoardGrid, BoardGrid, px, W, H, k);
                    L.visible = Mathf.Max(L.cabinet, L.board);
                    L.labelled = L.visible >= MinVisible && count[k] >= MinPixels;
                    if (count[k] > 0)
                    {
                        float x0 = minX[k], x1 = maxX[k] + 1, yTop = H - (maxY[k] + 1), yBottom = H - minY[k];
                        L.cx = (x0 + x1) / 2f / W; L.cy = (yTop + yBottom) / 2f / H; L.w = (x1 - x0) / W; L.h = (yBottom - yTop) / H;
                    }
                    res[k] = L;
                }
            }
            finally
            {
                for (int i = 0; i < v.renderers.Count; i++)
                {
                    v.renderers[i].sharedMaterials = saved[i];
                    v.renderers[i].enabled = wasOn[i];
                }
                v.cam.targetTexture = prevTarget;
                v.cam.rect = prevRect;
                v.cam.clearFlags = prevClear;
                v.cam.backgroundColor = prevBg;
                RenderTexture.active = prevActive;
            }
            return res;
        }

        static bool IsKey(Color32 c, int k) =>
            k == 0 ? c.r > 127 && c.g < 64 && c.b < 64 : c.g > 127 && c.r < 64 && c.b < 64;

        /// <summary>Share of a grid of points on a part's front that is visible: inside the frame and showing the station's
        /// colour in the mask. Cabinet and board both look along -normal (into the wall), so their front is local z = -0.5.</summary>
        static float GridVisible(View v, Transform part, int cols, int rows, Color32[] px, int W, int H, int k)
        {
            if (part == null) return 0f;
            int seen = 0;
            for (int a = 0; a < cols; a++)
                for (int b = 0; b < rows; b++)
                {
                    float u = -0.45f + 0.9f * a / (cols - 1), w = -0.45f + 0.9f * b / (rows - 1);
                    Vector3 sp = v.cam.WorldToScreenPoint(part.TransformPoint(new Vector3(u, w, -0.5f)));
                    if (sp.z <= v.cam.nearClipPlane) continue;
                    int ix = Mathf.FloorToInt(sp.x), iy = Mathf.FloorToInt(sp.y);
                    if (ix < 0 || iy < 0 || ix >= W || iy >= H) continue;
                    if (IsKey(px[iy * W + ix], k)) seen++;
                }
            return seen / (float)(cols * rows);
        }

        // ================================================================ output
        static StreamWriter Meta(string outDir)
        {
            string path = Path.Combine(outDir, "meta.csv");
            bool header = !File.Exists(path);
            var w = new StreamWriter(path, append: true, encoding: new UTF8Encoding(false)) { NewLine = "\n" };
            if (header)
                w.WriteLine("id,layout,region,x,z,heading_deg,cam_dy,d_pitch,light,ambient," +
                            "a_present,a_visible,a_cabinet,a_board,a_pixels,a_labelled," +
                            "b_present,b_visible,b_cabinet,b_board,b_pixels,b_labelled,boxes");
            return w;
        }

        static void WriteMeta(StreamWriter w, string id, string layout, string region, float x, float z, float heading,
                              float dy, float dPitch, float light, float ambient, StationLabel[] L)
        {
            var sb = new StringBuilder();
            sb.Append(id).Append(',').Append(layout).Append(',').Append(region);
            foreach (float f in new[] { x, z, heading, dy, dPitch, light, ambient }) sb.Append(',').Append(f.ToString("0.####", Inv));
            foreach (var l in L)
                sb.Append(',').Append(l.present ? 1 : 0).Append(',').Append(l.visible.ToString("0.###", Inv))
                  .Append(',').Append(l.cabinet.ToString("0.###", Inv)).Append(',').Append(l.board.ToString("0.###", Inv))
                  .Append(',').Append(l.pixels).Append(',').Append(l.labelled ? 1 : 0);
            sb.Append(',').Append(L.Count(l => l.labelled));
            w.WriteLine(sb.ToString());
        }

        static void WriteLabels(string outDir, string id, StationLabel[] L)
        {
            var sb = new StringBuilder();
            foreach (var l in L.Where(l => l.labelled))
                sb.Append("0 ").Append(l.cx.ToString("0.######", Inv)).Append(' ').Append(l.cy.ToString("0.######", Inv))
                  .Append(' ').Append(l.w.ToString("0.######", Inv)).Append(' ').Append(l.h.ToString("0.######", Inv)).Append('\n');
            File.WriteAllText(Path.Combine(outDir, "labels", id + ".txt"), sb.ToString(), new UTF8Encoding(false));
        }

        // ================================================================ helpers
        static string Arg(string name)
        {
            var args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == name) return args[i + 1];
            return null;
        }

        static bool HasFlag(string name) => Environment.GetCommandLineArgs().Contains(name);

        static SceneBuilder.Layout ParseLayout(string s)
        {
            switch (s.Trim().ToLowerInvariant())
            {
                case "easy": return SceneBuilder.Layout.Easy;
                case "debris": return SceneBuilder.Layout.Debris;
                case "hard": return SceneBuilder.Layout.Hard;
                default: throw new ArgumentException("unknown layout: " + s);
            }
        }

        static float U(System.Random r, float a, float b) => a + (float)r.NextDouble() * (b - a);

        static float F(string s) => float.Parse(s, Inv);
    }
}
