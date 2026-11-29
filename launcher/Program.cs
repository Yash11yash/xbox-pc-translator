using System.Diagnostics;
using System.Xml.Linq;

namespace XboxPcRunner;

internal sealed record GameConfigSummary(
    string ConfigPath,
    string? DisplayName,
    string? TitleId,
    string? IdentityName,
    string? PrimaryExecutable,
    string? TargetDeviceFamily
);

internal static class Program
{
    private static int Main(string[] args)
    {
        if (args.Length == 0 || args.Contains("--help") || args.Contains("-h"))
        {
            PrintUsage();
            return args.Length == 0 ? 1 : 0;
        }

        string? gamePath = null;
        string? exeOverride = null;
        string? shimDir = null;
        string? saveDir = null;
        string extraArgs = string.Empty;
        bool dryRun = false;
        bool autoShims = false;

        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--game-path" when i + 1 < args.Length:
                    gamePath = args[++i];
                    break;
                case "--exe" when i + 1 < args.Length:
                    exeOverride = args[++i];
                    break;
                case "--shim-dir" when i + 1 < args.Length:
                    shimDir = args[++i];
                    break;
                case "--save-dir" when i + 1 < args.Length:
                    saveDir = args[++i];
                    break;
                case "--args" when i + 1 < args.Length:
                    extraArgs = args[++i];
                    break;
                case "--dry-run":
                    dryRun = true;
                    break;
                case "--auto-shims":
                    autoShims = true;
                    break;
                default:
                    Console.Error.WriteLine($"Unknown or incomplete argument: {args[i]}");
                    PrintUsage();
                    return 1;
            }
        }

        if (string.IsNullOrWhiteSpace(gamePath) || !Directory.Exists(gamePath))
        {
            Console.Error.WriteLine($"Error: --game-path does not exist: '{gamePath}'");
            return 1;
        }

        string fullGamePath = Path.GetFullPath(gamePath);
        GameConfigSummary? config = TryLoadGameConfig(fullGamePath);

        string? targetExe = ResolveTargetExecutable(fullGamePath, exeOverride, config);
        if (targetExe is null || !File.Exists(targetExe))
        {
            Console.Error.WriteLine("Error: Could not find a target .exe inside the game path. Pass --exe <relative_or_full_path>.");
            return 1;
        }

        string compiledShimDir = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "shims", "build", "Release"));
        string autoShimDir = Path.Combine(fullGamePath, ".xbox_pc_data", "pc_shims");
        string resolvedShimDir = !string.IsNullOrWhiteSpace(shimDir)
            ? Path.GetFullPath(shimDir)
            : (Directory.Exists(compiledShimDir) ? compiledShimDir : autoShimDir);

        if (autoShims)
        {
            RunAutoShimGenerator(fullGamePath, resolvedShimDir);
        }

        string resolvedSaveDir = !string.IsNullOrWhiteSpace(saveDir)
            ? Path.GetFullPath(saveDir)
            : Path.Combine(fullGamePath, ".xbox_pc_data", "saves");

        string tempDir = Path.Combine(fullGamePath, ".xbox_pc_data", "temp");
        string logPath = Path.Combine(fullGamePath, ".xbox_pc_data", "xbox_pc_trace.log");

        Console.WriteLine("=== XboxPcRunner Configuration ===");
        Console.WriteLine($"Game Path   : {fullGamePath}");
        if (config is not null)
        {
            Console.WriteLine($"Config      : {config.ConfigPath}");
            Console.WriteLine($"Title       : {config.DisplayName ?? "(unknown)"} [TitleId={config.TitleId ?? "?"}]");
            Console.WriteLine($"Target      : {config.TargetDeviceFamily ?? "(unspecified)"}");
        }
        else
        {
            Console.WriteLine("Config      : MicrosoftGame.config not found");
        }
        Console.WriteLine($"Executable  : {targetExe}");
        Console.WriteLine($"Shim Dir    : {resolvedShimDir} {(Directory.Exists(resolvedShimDir) ? "(found)" : "(missing - compile C++ shims first)")}");
        Console.WriteLine($"Virtual S:\\ : {resolvedSaveDir}");
        Console.WriteLine($"Virtual T:\\ : {tempDir}");
        Console.WriteLine($"Trace Log   : {logPath}");

        CheckShimDlls(resolvedShimDir);

        if (dryRun)
        {
            Console.WriteLine("\n[Dry Run] Ready. No process started.");
            return 0;
        }

        Directory.CreateDirectory(resolvedSaveDir);
        Directory.CreateDirectory(tempDir);

        var startInfo = new ProcessStartInfo
        {
            FileName = targetExe,
            Arguments = extraArgs,
            WorkingDirectory = Path.GetDirectoryName(targetExe) ?? fullGamePath,
            UseShellExecute = false,
        };

        startInfo.Environment["XBOX_PC_GAME_PATH"] = fullGamePath;
        startInfo.Environment["XBOX_PC_SAVE_PATH"] = resolvedSaveDir;
        startInfo.Environment["XBOX_PC_TEMP_PATH"] = tempDir;
        startInfo.Environment["XBOX_PC_LOG_PATH"] = logPath;

        if (Directory.Exists(resolvedShimDir))
        {
            string currentPath = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            startInfo.Environment["PATH"] = $"{resolvedShimDir};{currentPath}";
        }

        Console.WriteLine("\nLaunching target executable...");
        using Process? proc = Process.Start(startInfo);
        if (proc is null)
        {
            Console.Error.WriteLine("Error: Failed to start process.");
            return 1;
        }

        proc.WaitForExit();
        Console.WriteLine($"Process exited with code {proc.ExitCode}. Check trace log at: {logPath}");
        return proc.ExitCode;
    }

    private static GameConfigSummary? TryLoadGameConfig(string gamePath)
    {
        string? configPath = Directory
            .EnumerateFiles(gamePath, "MicrosoftGame.config", SearchOption.AllDirectories)
            .FirstOrDefault();

        if (configPath is null)
        {
            return null;
        }

        try
        {
            XDocument doc = XDocument.Load(configPath);
            XElement? root = doc.Root;
            if (root is null)
            {
                return null;
            }

            string? titleId = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "TitleId")?.Value?.Trim();
            string? identity = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "Identity")?.Attribute("Name")?.Value;
            string? displayName = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "ShellVisuals")?.Attribute("DefaultDisplayName")?.Value;
            XElement? exeElem = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "Executable");

            return new GameConfigSummary(
                ConfigPath: configPath,
                DisplayName: displayName,
                TitleId: titleId,
                IdentityName: identity,
                PrimaryExecutable: exeElem?.Attribute("Name")?.Value,
                TargetDeviceFamily: exeElem?.Attribute("TargetDeviceFamily")?.Value
            );
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Warning: Failed to parse {configPath}: {ex.Message}");
            return null;
        }
    }

    private static string? ResolveTargetExecutable(string gamePath, string? exeOverride, GameConfigSummary? config)
    {
        if (!string.IsNullOrWhiteSpace(exeOverride))
        {
            return Path.IsPathRooted(exeOverride) ? exeOverride : Path.Combine(gamePath, exeOverride);
        }

        if (!string.IsNullOrWhiteSpace(config?.PrimaryExecutable))
        {
            string configDir = Path.GetDirectoryName(config.ConfigPath) ?? gamePath;
            string candidate = Path.Combine(configDir, config.PrimaryExecutable);
            if (File.Exists(candidate))
            {
                return candidate;
            }

            string rootCandidate = Path.Combine(gamePath, config.PrimaryExecutable);
            if (File.Exists(rootCandidate))
            {
                return rootCandidate;
            }
        }

        return Directory.EnumerateFiles(gamePath, "*.exe", SearchOption.TopDirectoryOnly).FirstOrDefault();
    }

    private static void CheckShimDlls(string shimDir)
    {
        Console.WriteLine("\nShim DLL Status:");
        if (!Directory.Exists(shimDir))
        {
            Console.WriteLine("  - No shims directory found (pass --auto-shims to auto-generate PC forwarder/skip DLLs)");
            return;
        }

        string[] dlls = Directory.GetFiles(shimDir, "*.dll");
        if (dlls.Length == 0)
        {
            Console.WriteLine("  - Shims directory is empty (pass --auto-shims to auto-generate PC forwarder/skip DLLs)");
            return;
        }

        foreach (string dll in dlls)
        {
            Console.WriteLine($"  - {Path.GetFileName(dll),-22}: READY");
        }
    }

    private static void RunAutoShimGenerator(string gamePath, string shimOutDir)
    {
        string script = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "tools", "build_pc_shims.py"));
        if (!File.Exists(script))
        {
            Console.Error.WriteLine($"Warning: build_pc_shims.py not found at {script}");
            return;
        }
        using var proc = Process.Start(new ProcessStartInfo
        {
            FileName = "python",
            Arguments = $"\"{script}\" --game-path \"{gamePath}\" --out-dir \"{shimOutDir}\"",
            UseShellExecute = false,
        });
        proc?.WaitForExit();
    }

    private static void PrintUsage()
    {
        Console.WriteLine("Usage: XboxPcRunner --game-path <dir> [--exe <exe>] [--shim-dir <dir>] [--save-dir <dir>] [--args \"...\"] [--auto-shims] [--dry-run]");
    }
}
