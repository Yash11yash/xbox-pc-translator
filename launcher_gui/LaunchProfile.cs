using System.Text.Json;
using System.Xml.Linq;

namespace XboxPcTweaker;

internal sealed class LaunchProfile
{
    public string GamePath { get; set; } = string.Empty;
    public string ExeOverride { get; set; } = string.Empty;
    public string ShimDir { get; set; } = string.Empty;
    public string SaveDir { get; set; } = string.Empty;
    public string TempDir { get; set; } = string.Empty;
    public string ExtraArgs { get; set; } = string.Empty;
    public string DeviceSpoofMode { get; set; } = "XboxScarlettAnaconda";
    public string FeatureLevel { get; set; } = "Auto";
    public bool EnableD3D12Debug { get; set; }
    public string LogLevel { get; set; } = "Normal";
    public bool AutoGeneratePcShims { get; set; } = true;
    public bool StageMissingShimsNextToExe { get; set; } = true;
    public string CustomEnvVars { get; set; } = string.Empty;

    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };

    public static string GetProfilePath(string gamePath) =>
        Path.Combine(gamePath, ".xbox_pc_data", "xbox_pc_profile.json");

    public static LaunchProfile LoadOrCreate(string gamePath, string defaultShimDir)
    {
        string profilePath = GetProfilePath(gamePath);
        if (File.Exists(profilePath))
        {
            try
            {
                var loaded = JsonSerializer.Deserialize<LaunchProfile>(File.ReadAllText(profilePath));
                if (loaded is not null)
                {
                    return loaded;
                }
            }
            catch
            {
                // Fall back to fresh defaults if profile JSON is corrupted.
            }
        }

        return new LaunchProfile
        {
            GamePath = gamePath,
            ShimDir = defaultShimDir,
            SaveDir = Path.Combine(gamePath, ".xbox_pc_data", "saves"),
            TempDir = Path.Combine(gamePath, ".xbox_pc_data", "temp"),
        };
    }

    public void Save()
    {
        if (string.IsNullOrWhiteSpace(GamePath))
        {
            return;
        }
        string profilePath = GetProfilePath(GamePath);
        Directory.CreateDirectory(Path.GetDirectoryName(profilePath)!);
        File.WriteAllText(profilePath, JsonSerializer.Serialize(this, JsonOpts));
    }
}

internal sealed record GameConfigInfo(
    string ConfigPath,
    string? DisplayName,
    string? TitleId,
    string? PrimaryExecutable,
    string? TargetDeviceFamily
)
{
    public static GameConfigInfo? TryLoad(string gamePath)
    {
        if (!Directory.Exists(gamePath))
        {
            return null;
        }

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
            string? displayName = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "ShellVisuals")?.Attribute("DefaultDisplayName")?.Value;
            XElement? exeElem = root.Descendants().FirstOrDefault(e => e.Name.LocalName == "Executable");

            return new GameConfigInfo(
                configPath,
                displayName,
                titleId,
                exeElem?.Attribute("Name")?.Value,
                exeElem?.Attribute("TargetDeviceFamily")?.Value
            );
        }
        catch
        {
            return null;
        }
    }
}
