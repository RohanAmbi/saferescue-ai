using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SafeRescue.EditorTools
{
    /// <summary>
    /// Runs the DisasterSite scene in Play Mode from the command line (no editor UI), so the live
    /// Unity <-> backend bridge can be exercised headlessly, then exits after a deadline.
    ///
    ///   Unity.exe -batchmode -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.PlayModeHarness.Run -playSeconds 300
    /// (no -quit: the harness exits by itself). The deadline survives the domain reload on entering Play Mode.
    /// </summary>
    [InitializeOnLoad]
    public static class PlayModeHarness
    {
        const string DeadlineKey = "SafeRescue.PlayHarness.Deadline";

        static PlayModeHarness()
        {
            if (SessionState.GetFloat(DeadlineKey, 0f) > 0f) EditorApplication.update += Tick;
        }

        public static void Run()
        {
            float seconds = 300f;
            var args = System.Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == "-playSeconds") float.TryParse(args[i + 1], out seconds);

            var layout = SceneBuilder.LayoutFromArgs();
            if (!System.IO.File.Exists(SceneBuilder.PathFor(layout))) SceneBuilder.Build(layout);
            EditorSceneManager.OpenScene(SceneBuilder.PathFor(layout));
            SessionState.SetFloat(DeadlineKey, (float)EditorApplication.timeSinceStartup + seconds);
            EditorApplication.update -= Tick;
            EditorApplication.update += Tick;
            Debug.Log($"[PlayHarness] entering Play Mode for {seconds:0}s");
            EditorApplication.isPlaying = true;
        }

        /// <summary>For demos with the editor UI: opens the scene and enters Play Mode, with no deadline.
        ///   Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.PlayModeHarness.OpenAndPlay [-layout easy]</summary>
        public static void OpenAndPlay()
        {
            var layout = SceneBuilder.LayoutFromArgs();
            if (!System.IO.File.Exists(SceneBuilder.PathFor(layout))) SceneBuilder.Build(layout);
            EditorSceneManager.OpenScene(SceneBuilder.PathFor(layout));
            EditorApplication.isPlaying = true;
        }

        static void Tick()
        {
            float deadline = SessionState.GetFloat(DeadlineKey, 0f);
            if (deadline <= 0f) return;
            if (EditorApplication.timeSinceStartup > deadline)
            {
                SessionState.EraseFloat(DeadlineKey);
                Debug.Log("[PlayHarness] deadline reached, exiting");
                EditorApplication.Exit(0);
            }
        }
    }
}
