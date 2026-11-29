using UnityEngine;

namespace SafeRescue
{
    /// <summary>
    /// Gives a TextMesh a depth-tested material (SafeRescue/TextDepth) and keeps it bound to the
    /// dynamic font texture, which Unity may rebuild when new glyphs are requested.
    /// </summary>
    [ExecuteAlways]
    [RequireComponent(typeof(TextMesh), typeof(MeshRenderer))]
    public class SignText : MonoBehaviour
    {
        public Shader shader;   // serialized reference so the shader is included in player builds
        Material _mat;
        TextMesh _text;

        void OnEnable()
        {
            _text = GetComponent<TextMesh>();
            if (_text.font == null) _text.font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            if (shader == null) shader = Shader.Find("SafeRescue/TextDepth");
            if (shader == null) return;
            _mat = new Material(shader) { hideFlags = HideFlags.DontSave, name = "SignText (runtime)" };
            Bind(_text.font);
            GetComponent<MeshRenderer>().sharedMaterial = _mat;
            Font.textureRebuilt += OnFontRebuilt;
        }

        void OnDisable()
        {
            Font.textureRebuilt -= OnFontRebuilt;
            if (_mat != null) DestroyImmediate(_mat);
        }

        void OnFontRebuilt(Font f)
        {
            if (_text != null && f == _text.font) Bind(f);
        }

        void Bind(Font f)
        {
            if (_mat != null && f != null && f.material != null) _mat.mainTexture = f.material.mainTexture;
        }
    }
}
