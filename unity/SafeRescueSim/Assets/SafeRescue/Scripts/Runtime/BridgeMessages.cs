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
        public string type = "none";    // none | capture | move
        public MoveCommandDto command = new MoveCommandDto();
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

    [Serializable]
    public class ObservationDto
    {
        public string image_b64 = "";
        public int width;
        public int height;
        public PoseDto pose = new PoseDto();
        public string[] zones = new string[0];
        public int frame;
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
