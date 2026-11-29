using UnityEngine;

namespace SafeRescue
{
    /// <summary>
    /// Named trigger volume (room or inspection point). The robot reports the zones it is inside,
    /// which the agent uses to verify arrival. Zones never steer the robot; the VLM does.
    /// </summary>
    [RequireComponent(typeof(BoxCollider))]
    public class Zone : MonoBehaviour
    {
        public string zoneId = "zone";
        public string displayName = "Zone";

        void Reset()
        {
            GetComponent<BoxCollider>().isTrigger = true;
        }

        void OnDrawGizmos()
        {
            var box = GetComponent<BoxCollider>();
            Gizmos.color = zoneId.StartsWith("ip_") ? new Color(1f, 0.2f, 0.2f, 0.25f) : new Color(0.2f, 0.6f, 1f, 0.08f);
            Gizmos.matrix = transform.localToWorldMatrix;
            Gizmos.DrawCube(box.center, box.size);
        }
    }
}
