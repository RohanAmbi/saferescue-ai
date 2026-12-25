using System;

namespace SafeRescue
{
    // JSON contract with the Python backend (backend/saferescue/schemas.py + bridge.py).
    // JsonUtility cannot express null, so every field is always present.

    [Serializable]
    public class MoveCommandDto
    {
        public string command_id = "";
        public string action = "";      // move_forward | turn_left | turn_right | stop
        public float distance_m;
        public float angle_deg;
    }

    [Serializable]
    public class BridgeRequest
    {
        public string request_id = "";
        public string type = "none";    // none | capture | move | reset
        public MoveCommandDto command = new MoveCommandDto();
        // reset only (DEC-035, Phase 7 data generation; live missions never send it): the robot's new start pose, and an
        // animation speed factor (0 keeps the current one).
        public PoseDto pose = new PoseDto();
        public float speed_scale;
    }

    [Serializable]
    public class PoseDto
    {
        public float x;
        public float z;
        public float heading_deg;
    }

    [Serializable]
    public class MoveResultDto
    {
        public string command_id = "";
        public string status = "";      // completed | limited | obstructed | rejected | error
        public float requested;
        public float executed;
        public string message = "";
        public bool duplicate;
        public PoseDto pose = new PoseDto();
        public string[] zones = new string[0];
        public string obstacle = "";
    }

    /// <summary>Simulated range sensor (DEC-024): free distance the robot's body can travel in each direction,
    /// measured with the same capsule cast and safety margin as forward moves, capped at the sensor range.</summary>
    [Serializable]
    public class RangesDto
    {
        public float ahead;
        public float ahead_left;    // 30 deg left of the heading
        public float ahead_right;   // 30 deg right of the heading
        public float left;          // 90 deg left
        public float right;         // 90 deg right
    }

    [Serializable]
    public class ObservationDto
    {
        public string image_b64 = "";
        public int width;
        public int height;
        public PoseDto pose = new PoseDto();
        public string[] zones = new string[0];
        public int frame;
        public RangesDto ranges = new RangesDto();
    }

    [Serializable]
    public class BridgeResponse
    {
        public string request_id = "";
        public string type = "";
        public string error = "";
        public ObservationDto observation = new ObservationDto();
        public MoveResultDto result = new MoveResultDto();
    }
}
