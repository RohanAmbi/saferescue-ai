using System;
using UnityEngine;

namespace SafeRescue
{
    /// <summary>
    /// Captures the robot's forward camera into a JPEG for the VLM. The camera is also shown
    /// on screen as picture-in-picture so the operator sees exactly what the model sees.
    /// </summary>
    [RequireComponent(typeof(Camera))]
    public class RobotCamera : MonoBehaviour
    {
        public int captureWidth = 640;
        public int captureHeight = 480;
        [Range(30, 100)] public int jpegQuality = 80;

        public int FrameCount { get; private set; }
        public Texture2D LastFrame { get; private set; }

        Camera _cam;
        RenderTexture _rt;

        void Awake() { _cam = GetComponent<Camera>(); }

        public byte[] CaptureJpeg()
        {
            if (_cam == null) _cam = GetComponent<Camera>();
            if (_rt == null || _rt.width != captureWidth || _rt.height != captureHeight)
            {
                if (_rt != null) _rt.Release();
                _rt = new RenderTexture(captureWidth, captureHeight, 24, RenderTextureFormat.ARGB32) { antiAliasing = 2 };
            }
            if (LastFrame == null || LastFrame.width != captureWidth || LastFrame.height != captureHeight)
                LastFrame = new Texture2D(captureWidth, captureHeight, TextureFormat.RGB24, false);

            var prevTarget = _cam.targetTexture;
            var prevRect = _cam.rect;
            var prevActive = RenderTexture.active;
            try
            {
                _cam.rect = new Rect(0, 0, 1, 1);   // viewport rect also applies to render textures
                _cam.targetTexture = _rt;
                _cam.Render();
                RenderTexture.active = _rt;
                LastFrame.ReadPixels(new Rect(0, 0, captureWidth, captureHeight), 0, 0);
                LastFrame.Apply();
            }
            finally
            {
                _cam.targetTexture = prevTarget;
                _cam.rect = prevRect;
                RenderTexture.active = prevActive;
            }
            FrameCount++;
            return LastFrame.EncodeToJPG(jpegQuality);
        }

        public string CaptureBase64() => Convert.ToBase64String(CaptureJpeg());

        void OnDestroy()
        {
            if (_rt != null) _rt.Release();
        }
    }
}
