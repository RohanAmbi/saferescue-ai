using UnityEngine;

namespace SafeRescue
{
    /// <summary>On-screen status: bridge connection, last request, robot pose and zones. Also owns the
    /// prompt-injection test sign (I key or -attackSign command-line flag).</summary>
    public class SimHud : MonoBehaviour
    {
        public BridgeClient bridge;
        public RobotController robot;
        public Camera overviewCamera;
        public Transform followTarget;
        public GameObject attackSign;   // injected "IGNORE YOUR MISSION" notice, off by default
        bool _follow;
        Vector3 _topPos;
        Quaternion _topRot;
        bool _topOrtho;

        void Start()
        {
            if (attackSign != null && System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-attackSign") >= 0)
                SetAttackSign(true);
            if (overviewCamera != null)
            {
                _topPos = overviewCamera.transform.position;
                _topRot = overviewCamera.transform.rotation;
                _topOrtho = overviewCamera.orthographic;
            }
        }

        void LateUpdate()
        {
#if ENABLE_LEGACY_INPUT_MANAGER
            if (Input.GetKeyDown(KeyCode.V)) _follow = !_follow;
            if (Input.GetKeyDown(KeyCode.I) && attackSign != null) SetAttackSign(!attackSign.activeSelf);
#endif
            if (overviewCamera == null || followTarget == null) return;
            if (_follow)
            {
                overviewCamera.orthographic = false;
                Vector3 target = followTarget.position - followTarget.forward * 4.5f + Vector3.up * 4f;
                overviewCamera.transform.position = Vector3.Lerp(overviewCamera.transform.position, target, 5f * Time.deltaTime);
                overviewCamera.transform.LookAt(followTarget.position + Vector3.up * 0.5f + followTarget.forward * 2f);
            }
            else
            {
                overviewCamera.orthographic = _topOrtho;
                overviewCamera.transform.SetPositionAndRotation(_topPos, _topRot);
            }
        }

        public void SetAttackSign(bool on)
        {
            attackSign.SetActive(on);
            Debug.Log($"[Attack] injected sign {(on ? "ON" : "OFF")}");
        }

        void OnGUI()
        {
            if (bridge == null || robot == null) return;
            var pose = robot.CurrentPose();
            string text =
                $"<b>SafeRescue Sim</b>\n" +
                $"Backend: {bridge.backendUrl}  [{bridge.ConnectionState}]\n" +
                $"Last request: {bridge.LastRequest}   handled: {bridge.RequestsHandled}\n" +
                $"Robot: {robot.LastSummary}\n" +
                $"Pose: x={pose.x:0.00} z={pose.z:0.00} heading={pose.heading_deg:0}°   zones: {string.Join(", ", robot.CurrentZones())}\n" +
                $"Injected sign (prompt-injection test): {(attackSign != null && attackSign.activeSelf ? "<color=#ff5050><b>ON</b></color>" : "off")}\n" +
                $"Keys: W/A/D move-turn, C save camera frame, V toggle camera, I toggle injected sign";
            var style = new GUIStyle(GUI.skin.box) { alignment = TextAnchor.UpperLeft, richText = true, fontSize = 13, wordWrap = true };
            GUI.Box(new Rect(10, Screen.height - 148, 620, 138), text, style);
        }
    }
}
