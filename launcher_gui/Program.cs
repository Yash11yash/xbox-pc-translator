namespace XboxPcTweaker;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        string? initialGamePath = args.Length > 0 ? args[0] : null;
        Application.Run(new MainForm(initialGamePath));
    }
}
