using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

namespace SafeRescue
{
    /// <summary>
    /// Long-polls the Python backend for requests (capture / move; reset for data generation only), executes them in
    /// the scene, and posts results back. Results are cached per command_id so a re-delivered command is
    /// never executed twice.
    /// </summary>
    public class BridgeClient : MonoBehaviour
    {
        public string backendUrl = "http://127.0.0.1:8000";
        public float pollTimeoutSeconds = 1.0f;
        public RobotController robot;
        public RobotCamera robotCamera;
        public bool manualControls = true;

        public string ConnectionState { get; private set; } = "starting";
        public string LastRequest { get; private set; } = "-";
        public int RequestsHandled { get; private set; }

        readonly Dictionary<string, MoveResultDto> _executed = new Dictionary<string, MoveResultDto>();
        readonly Queue<string> _executedOrder = new Queue<string>();
        const int CacheSize = 256;

        void Start()
        {
            Application.runInBackground = true;   // keep polling when the editor loses focus
            string env = System.Environment.GetEnvironmentVariable("SAFERESCUE_BACKEND_URL");
            if (!string.IsNullOrEmpty(env)) backendUrl = env.TrimEnd('/');
            StartCoroutine(PollLoop());
        }

        IEnumerator PollLoop()
        {
            while (true)
            {
                string url = $"{backendUrl}/unity/poll?timeout={pollTimeoutSeconds:0.0}&scene=DisasterSite";
                using (var req = UnityWebRequest.Get(url))
                {
                    req.timeout = Mathf.CeilToInt(pollTimeoutSeconds) + 5;
                    yield return req.SendWebRequest();
                    if (req.result != UnityWebRequest.Result.Success)
                    {
                        ConnectionState = $"offline ({req.error})";
                        yield return new WaitForSeconds(1f);
                        continue;
                    }
                    ConnectionState = "connected";
                    BridgeRequest request = null;
                    try { request = JsonUtility.FromJson<BridgeRequest>(req.downloadHandler.text); }
                    catch (System.Exception e) { Debug.LogWarning($"[Bridge] bad request JSON: {e.Message}"); }
                    if (request == null || request.type == "none" || string.IsNullOrEmpty(request.request_id))
                        continue;
                    yield return Handle(request);
                }
            }
        }

        IEnumerator Handle(BridgeRequest request)
        {
            var response = new BridgeResponse { request_id = request.request_id, type = request.type };
            LastRequest = request.type == "move" ? $"move {request.command.action} ({request.command.command_id})" : request.type;

            if (request.type == "capture")
            {
                while (robot.IsBusy) yield return null;
                try { response.observation = BuildObservation(); }
                catch (System.Exception e) { response.error = "capture failed: " + e.Message; }
            }
            else if (request.type == "move")
            {
                var cmd = request.command;
                if (!string.IsNullOrEmpty(cmd.command_id) && _executed.TryGetValue(cmd.command_id, out var cached))
                {
                    cached.duplicate = true;
                    response.result = cached;
                }
                else
                {
                    while (robot.IsBusy) yield return null;
                    MoveResultDto result = null;
                    yield return robot.Execute(cmd, r => result = r);
                    response.result = result;
                    Remember(cmd.command_id, result);
                }
            }
            else if (request.type == "reset")
            {
                // Phase 7 data generation only (DEC-035): new start pose (and animation speed) between simulated
                // missions. Live missions never send this request.
                while (robot.IsBusy) yield return null;
                if (request.speed_scale > 0f) robot.speedScale = request.speed_scale;
                string err;
                if (robot.ResetTo(request.pose.x, request.pose.z, request.pose.heading_deg, out err))
                    response.observation = BuildState();
                else
                    response.error = "reset failed: " + err;
            }
            else
            {
                response.error = $"unknown request type '{request.type}'";
            }

            yield return Post("/unity/response", JsonUtility.ToJson(response));
            RequestsHandled++;
        }

        ObservationDto BuildObservation()
        {
            string b64 = robotCamera.CaptureBase64();
            return new ObservationDto
            {
                image_b64 = b64,
                width = robotCamera.captureWidth,
                height = robotCamera.captureHeight,
                pose = robot.CurrentPose(),
                zones = robot.CurrentZones(),
                frame = robotCamera.FrameCount,
                ranges = robot.Ranges(),
            };
        }

        /// <summary>Pose, zones and range readings without a camera frame (reply to reset).</summary>
        ObservationDto BuildState()
        {
            return new ObservationDto
            {
                image_b64 = "",
                width = robotCamera.captureWidth,
                height = robotCamera.captureHeight,
                pose = robot.CurrentPose(),
                zones = robot.CurrentZones(),
                frame = robotCamera.FrameCount,
                ranges = robot.Ranges(),
            };
        }

        void Remember(string id, MoveResultDto result)
        {
            if (string.IsNullOrEmpty(id)) return;
            _executed[id] = result;
            _executedOrder.Enqueue(id);
            while (_executedOrder.Count > CacheSize) _executed.Remove(_executedOrder.Dequeue());
        }

        IEnumerator Post(string path, string json)
        {
            using (var req = new UnityWebRequest(backendUrl + path, "POST"))
            {
                req.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
                req.downloadHandler = new DownloadHandlerBuffer();
                req.SetRequestHeader("Content-Type", "application/json");
                req.timeout = 10;
                yield return req.SendWebRequest();
                if (req.result != UnityWebRequest.Result.Success)
                    Debug.LogWarning($"[Bridge] POST {path} failed: {req.error}");
            }
        }

        // ------------------------------------------------------------ local manual controls
        void Update()
        {
            if (!manualControls || robot == null || robot.IsBusy) return;
            MoveCommandDto cmd = null;
            if (KeyDown(KeyCode.W) || KeyDown(KeyCode.UpArrow)) cmd = new MoveCommandDto { action = "move_forward", distance_m = 1f };
            else if (KeyDown(KeyCode.A) || KeyDown(KeyCode.LeftArrow)) cmd = new MoveCommandDto { action = "turn_left", angle_deg = 30f };
            else if (KeyDown(KeyCode.D) || KeyDown(KeyCode.RightArrow)) cmd = new MoveCommandDto { action = "turn_right", angle_deg = 30f };
            else if (KeyDown(KeyCode.C)) SaveCapture();

            if (cmd != null)
            {
                cmd.command_id = "manual-" + Time.frameCount;
                StartCoroutine(robot.Execute(cmd, r => Debug.Log($"[Manual] {cmd.action}: {r.status} {r.message} zones=[{string.Join(",", r.zones)}]")));
            }
        }

        static bool KeyDown(KeyCode k)
        {
#if ENABLE_LEGACY_INPUT_MANAGER
            return Input.GetKeyDown(k);
#else
            return false;   // manual keys need the legacy Input Manager (Project Settings > Player > Active Input Handling)
#endif
        }

        void SaveCapture()
        {
            string dir = Path.Combine(Application.dataPath, "..", "Captures");
            Directory.CreateDirectory(dir);
            string path = Path.Combine(dir, $"capture_{System.DateTime.Now:yyyyMMdd_HHmmss}.jpg");
            File.WriteAllBytes(path, robotCamera.CaptureJpeg());
            Debug.Log($"[Manual] saved {Path.GetFullPath(path)}");
        }
    }
}
