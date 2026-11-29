using UnityEngine;

namespace SafeRescue
{
    /// <summary>On-screen status: bridge connection, last request, robot pose and zones.</summary>
    public class SimHud : MonoBehaviour
    {
        public BridgeClient bridge;
        public RobotController robot;
        public Camera overviewCamera;
        public Transform followTarget;
        bool _follow;
        Vector3 _topPos;
        Quaternion _topRot;
        bool _topOrtho;

        void Start()
        {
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
                $"Keys: W/A/D move-turn, C save camera frame, V toggle camera";
            var style = new GUIStyle(GUI.skin.box) { alignment = TextAnchor.UpperLeft, richText = true, fontSize = 13, wordWrap = true };
            GUI.Box(new Rect(10, Screen.height - 130, 620, 120), text, style);
        }
    }
}
