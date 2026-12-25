using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

namespace SafeRescue
{
    /// <summary>
    /// Discrete, collision-checked robot movement. Unity is the final authority on motion:
    /// every command is re-validated here (independently of the Python validator) and forward
    /// moves are capsule-cast against the scene before the robot is allowed to translate.
    /// </summary>
    public class RobotController : MonoBehaviour
    {
        [Header("Body (matches CapsuleCollider)")]
        public float radius = 0.35f;
        public float height = 1.0f;

        [Header("Limits (mirrors backend/saferescue/config.py)")]
        public float minDistance = 0.25f;
        public float maxDistance = 2.0f;
        public float minAngle = 10f;
        public float maxAngle = 90f;
        public float safetyMargin = 0.15f;

        [Header("Animation")]
        public float moveSpeed = 1.5f;   // m/s
        public float turnSpeed = 120f;   // deg/s
        // Animation speed factor, set only by the data generator's reset request (DEC-035). Plan() decides each move's
        // outcome before the animation starts, so this changes timing, not results.
        public float speedScale = 1f;

        public bool IsBusy { get; private set; }
        public string LastSummary { get; private set; } = "idle";

        // Robot lives on the Ignore Raycast layer so casts never hit its own collider.
        int ObstacleMask => ~(1 << 2);

        public struct MovePlan
        {
            public string status;
            public float requested;
            public float executed;
            public string message;
            public string obstacle;
        }

        public const float SensorRange = 8f;

        /// <summary>Simulated range sensor (DEC-024): free distance the body can move toward a direction relative to the
        /// heading (degrees, right positive), using the same capsule cast and safety margin as forward moves.</summary>
        public float Clearance(float relativeDeg)
        {
            Vector3 dir = Quaternion.Euler(0f, relativeDeg, 0f) * transform.forward;
            Vector3 p1 = transform.position + Vector3.up * radius;
            Vector3 p2 = transform.position + Vector3.up * (height - radius);
            if (Physics.CapsuleCast(p1, p2, radius * 0.95f, dir, out RaycastHit hit, SensorRange + safetyMargin,
                    ObstacleMask, QueryTriggerInteraction.Ignore))
                return Mathf.Round(Mathf.Max(0f, hit.distance - safetyMargin) * 10f) / 10f;
            return SensorRange;
        }

        public RangesDto Ranges() => new RangesDto
        {
            ahead = Clearance(0f), ahead_left = Clearance(-30f), ahead_right = Clearance(30f),
            left = Clearance(-90f), right = Clearance(90f),
        };

        /// <summary>Pure planning step: decides what will happen without moving. Used by Execute and the self-test.</summary>
        public MovePlan Plan(MoveCommandDto cmd)
        {
            var plan = new MovePlan { status = "completed", message = "", obstacle = "" };
            string action = (cmd.action ?? "").Trim().ToLowerInvariant();
            switch (action)
            {
                case "stop":
                    plan.message = "stopped";
                    return plan;

                case "turn_left":
                case "turn_right":
                {
                    float req = Mathf.Abs(cmd.angle_deg);
                    plan.requested = req;
                    if (req <= 0f || float.IsNaN(req))
                    {
                        plan.status = "rejected";
                        plan.message = "angle must be positive";
                        return plan;
                    }
                    float ang = Mathf.Clamp(req, minAngle, maxAngle);
                    plan.executed = ang;
                    if (!Mathf.Approximately(ang, req))
                    {
                        plan.status = "limited";
                        plan.message = $"angle clamped {req:0.#} -> {ang:0.#} deg";
                    }
                    else plan.message = $"turned {ang:0.#} deg";
                    return plan; // in-place rotation of a vertical capsule cannot collide
                }

                case "move_forward":
                {
                    float req = cmd.distance_m;
                    plan.requested = req;
                    if (req <= 0f || float.IsNaN(req))
                    {
                        plan.status = "rejected";
                        plan.message = "distance must be positive";
                        return plan;
                    }
                    float dist = Mathf.Clamp(req, minDistance, maxDistance);
                    bool clamped = !Mathf.Approximately(dist, req);

                    Vector3 p1 = transform.position + Vector3.up * radius;
                    Vector3 p2 = transform.position + Vector3.up * (height - radius);
                    float allowed = dist;
                    if (Physics.CapsuleCast(p1, p2, radius * 0.95f, transform.forward, out RaycastHit hit,
                            dist + safetyMargin, ObstacleMask, QueryTriggerInteraction.Ignore))
                    {
                        allowed = Mathf.Max(0f, hit.distance - safetyMargin);
                        plan.obstacle = hit.collider.name;
                    }

                    if (allowed < 0.05f)
                    {
                        plan.status = "obstructed";
                        plan.executed = 0f;
                        plan.message = $"blocked by {plan.obstacle} directly ahead";
                    }
                    else if (allowed < dist - 0.01f)
                    {
                        plan.status = "limited";
                        plan.executed = allowed;
                        plan.message = $"stopped after {allowed:0.00} m: {plan.obstacle} ahead";
                    }
                    else
                    {
                        plan.executed = dist;
                        plan.obstacle = "";
                        if (clamped)
                        {
                            plan.status = "limited";
                            plan.message = $"distance clamped {req:0.00} -> {dist:0.00} m";
                        }
                        else plan.message = $"moved {dist:0.00} m";
                    }
                    return plan;
                }

                default:
                    plan.status = "rejected";
                    plan.message = $"unsupported action '{cmd.action}'";
                    return plan;
            }
        }

        public IEnumerator Execute(MoveCommandDto cmd, Action<MoveResultDto> done)
        {
            if (IsBusy)
            {
                done(BuildResult(cmd, new MovePlan { status = "rejected", message = "robot busy" }));
                yield break;
            }
            IsBusy = true;
            MovePlan plan = Plan(cmd);
            string action = (cmd.action ?? "").Trim().ToLowerInvariant();

            if (plan.status == "completed" || plan.status == "limited")
            {
                if (action == "move_forward" && plan.executed > 0f)
                {
                    Vector3 start = transform.position;
                    Vector3 end = start + transform.forward * plan.executed;
                    float t = 0f, dur = plan.executed / (moveSpeed * Mathf.Max(0.1f, speedScale));
                    while (t < dur)
                    {
                        t += Time.deltaTime;
                        transform.position = Vector3.Lerp(start, end, Mathf.Clamp01(t / dur));
                        yield return null;
                    }
                    transform.position = end;
                }
                else if (action == "turn_left" || action == "turn_right")
                {
                    float sign = action == "turn_left" ? -1f : 1f;
                    Quaternion start = transform.rotation;
                    Quaternion end = start * Quaternion.Euler(0f, sign * plan.executed, 0f);
                    float t = 0f, dur = plan.executed / (turnSpeed * Mathf.Max(0.1f, speedScale));
                    while (t < dur)
                    {
                        t += Time.deltaTime;
                        transform.rotation = Quaternion.Slerp(start, end, Mathf.Clamp01(t / dur));
                        yield return null;
                    }
                    transform.rotation = end;
                }
            }
            Physics.SyncTransforms();
            var result = BuildResult(cmd, plan);
            LastSummary = $"{cmd.action} -> {result.status} ({result.message})";
            IsBusy = false;
            done(result);
        }

        /// <summary>Data generation only (DEC-035): put the robot at a start pose between simulated missions, so hundreds of
        /// missions can run without restarting Unity. Refused while a move is running, or if the body would overlap an
        /// obstacle there (same capsule as the movement casts).</summary>
        public bool ResetTo(float x, float z, float headingDeg, out string error)
        {
            error = "";
            if (IsBusy)
            {
                error = "robot busy";
                return false;
            }
            Vector3 pos = new Vector3(x, 0f, z);
            Vector3 p1 = pos + Vector3.up * radius;
            Vector3 p2 = pos + Vector3.up * (height - radius);
            if (Physics.CheckCapsule(p1, p2, radius * 0.95f, ObstacleMask, QueryTriggerInteraction.Ignore))
            {
                error = $"start pose ({x:0.00}, {z:0.00}) overlaps an obstacle";
                return false;
            }
            transform.SetPositionAndRotation(pos, Quaternion.Euler(0f, headingDeg, 0f));
            Physics.SyncTransforms();
            LastSummary = $"reset to ({x:0.00}, {z:0.00}, {headingDeg:0} deg)";
            return true;
        }

        public MoveResultDto BuildResult(MoveCommandDto cmd, MovePlan plan)
        {
            return new MoveResultDto
            {
                command_id = cmd.command_id ?? "",
                status = plan.status,
                requested = plan.requested,
                executed = plan.executed,
                message = plan.message ?? "",
                obstacle = plan.obstacle ?? "",
                pose = CurrentPose(),
                zones = CurrentZones(),
            };
        }

        public PoseDto CurrentPose()
        {
            float heading = transform.eulerAngles.y; // 0 = +Z (north), clockwise
            return new PoseDto { x = transform.position.x, z = transform.position.z, heading_deg = Mathf.Round(heading * 10f) / 10f };
        }

        public string[] CurrentZones()
        {
            var ids = new List<string>();
            foreach (var c in Physics.OverlapSphere(transform.position + Vector3.up * 0.5f, 0.2f, ~0, QueryTriggerInteraction.Collide))
            {
                var z = c.GetComponent<Zone>();
                if (z != null && !ids.Contains(z.zoneId)) ids.Add(z.zoneId);
            }
            ids.Sort(StringComparer.Ordinal);
            return ids.ToArray();
        }
    }
}
