using System.Diagnostics;

namespace XboxPcTweaker;

internal sealed class MainForm : Form
{
    private readonly TextBox _txtGamePath = new();
    private readonly TextBox _txtExeOverride = new();
    private readonly TextBox _txtShimDir = new();
    private readonly TextBox _txtSaveDir = new();
    private readonly TextBox _txtTempDir = new();
    private readonly TextBox _txtArgs = new();
    private readonly TextBox _txtCustomEnv = new();
    private readonly TextBox _txtOutput = new();

    private readonly ComboBox _cmbDeviceMode = new();
    private readonly ComboBox _cmbFeatureLevel = new();
    private readonly ComboBox _cmbLogLevel = new();
    private readonly CheckBox _chkD3D12Debug = new();
    private readonly CheckBox _chkAutoPcShims = new();
    private readonly CheckBox _chkStageToExeDir = new();

    private readonly Label _lblConfigSummary = new();
    private readonly Label _lblShimStatus = new();

    private readonly string _defaultShimDir;
    private readonly string _inspectorScriptPath;
    private readonly string _shimBuilderScriptPath;

    public MainForm(string? initialGamePath = null)
    {
        string compiledShimDir = Path.GetFullPath(
            Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "shims", "build", "Release")
        );
        _defaultShimDir = compiledShimDir;
        _inspectorScriptPath = Path.GetFullPath(
            Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "tools", "inspect_build.py")
        );
        _shimBuilderScriptPath = Path.GetFullPath(
            Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "tools", "build_pc_shims.py")
        );

        Text = "Xbox Series X|S -> PC Tweaker & Path Launcher";
        Size = new Size(880, 720);
        MinimumSize = new Size(780, 640);
        StartPosition = FormStartPosition.CenterScreen;

        BuildUi();

        _txtShimDir.Text = _defaultShimDir;
        if (!string.IsNullOrWhiteSpace(initialGamePath) && Directory.Exists(initialGamePath))
        {
            LoadGamePath(initialGamePath);
        }
        else
        {
            RefreshShimStatus();
        }
    }

    private void BuildUi()
    {
        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(12),
            ColumnCount = 1,
            RowCount = 4,
        };
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

        // 1. Paths group
        var grpPaths = new GroupBox
        {
            Text = "Game & Virtual Paths",
            Dock = DockStyle.Top,
            AutoSize = true,
            Padding = new Padding(10),
        };
        var pathGrid = CreateFormGrid();
        AddPathRow(pathGrid, 0, "Game Path:", _txtGamePath, () => BrowseFolder(_txtGamePath, onPicked: LoadGamePath));
        AddPathRow(pathGrid, 1, "Target .exe (optional):", _txtExeOverride, () => BrowseFile(_txtExeOverride, "Executables (*.exe)|*.exe|All Files (*.*)|*.*"));
        AddPathRow(pathGrid, 2, "Shim DLLs Dir:", _txtShimDir, () => BrowseFolder(_txtShimDir, onPicked: _ => RefreshShimStatus()));
        AddPathRow(pathGrid, 3, "Virtual Save (S:\\):", _txtSaveDir, () => BrowseFolder(_txtSaveDir));
        AddPathRow(pathGrid, 4, "Virtual Temp (T:\\):", _txtTempDir, () => BrowseFolder(_txtTempDir));

        _lblConfigSummary.AutoSize = true;
        _lblConfigSummary.ForeColor = Color.DarkSlateGray;
        _lblConfigSummary.Text = "Config: Select a Game Path to detect MicrosoftGame.config";
        pathGrid.Controls.Add(_lblConfigSummary, 1, 5);
        pathGrid.SetColumnSpan(_lblConfigSummary, 2);

        _lblShimStatus.AutoSize = true;
        pathGrid.Controls.Add(_lblShimStatus, 1, 6);
        pathGrid.SetColumnSpan(_lblShimStatus, 2);

        grpPaths.Controls.Add(pathGrid);

        // 2. Settings & Tweaks group
        var grpTweaks = new GroupBox
        {
            Text = "GPU & Runtime Tweaks",
            Dock = DockStyle.Top,
            AutoSize = true,
            Padding = new Padding(10),
        };
        var tweakGrid = CreateFormGrid();

        _cmbDeviceMode.DropDownStyle = ComboBoxStyle.DropDownList;
        _cmbDeviceMode.Items.AddRange(["XboxScarlettAnaconda", "XboxScarlettLockhart", "Pc"]);
        _cmbDeviceMode.SelectedIndex = 0;

        _cmbFeatureLevel.DropDownStyle = ComboBoxStyle.DropDownList;
        _cmbFeatureLevel.Items.AddRange(["Auto", "12_2", "12_1", "12_0"]);
        _cmbFeatureLevel.SelectedIndex = 0;

        _cmbLogLevel.DropDownStyle = ComboBoxStyle.DropDownList;
        _cmbLogLevel.Items.AddRange(["Normal", "Verbose", "Off"]);
        _cmbLogLevel.SelectedIndex = 0;

        _chkD3D12Debug.Text = "Enable D3D12 Debug Layer (if available on host)";
        _chkD3D12Debug.AutoSize = true;

        _chkAutoPcShims.Text = "Auto-build PC Forwarder/Skip DLLs before launch (sound/GPU/OS -> Windows PC)";
        _chkAutoPcShims.AutoSize = true;
        _chkAutoPcShims.Checked = true;

        _chkStageToExeDir.Text = "Copy missing forwarder DLLs next to target .exe (non-destructive)";
        _chkStageToExeDir.AutoSize = true;
        _chkStageToExeDir.Checked = true;

        AddLabeledControl(tweakGrid, 0, "Device Spoof Mode:", _cmbDeviceMode);
        AddLabeledControl(tweakGrid, 1, "D3D12 Feature Level:", _cmbFeatureLevel);
        AddLabeledControl(tweakGrid, 2, "Trace Log Level:", _cmbLogLevel);
        tweakGrid.Controls.Add(_chkD3D12Debug, 1, 3);
        tweakGrid.SetColumnSpan(_chkD3D12Debug, 2);
        tweakGrid.Controls.Add(_chkAutoPcShims, 1, 4);
        tweakGrid.SetColumnSpan(_chkAutoPcShims, 2);
        tweakGrid.Controls.Add(_chkStageToExeDir, 1, 5);
        tweakGrid.SetColumnSpan(_chkStageToExeDir, 2);

        AddLabeledControl(tweakGrid, 6, "Launch Arguments:", _txtArgs);
        _txtCustomEnv.PlaceholderText = "Optional semicolon-separated env vars, e.g. XBOX_FORCE_WARP=1;MY_FLAG=true";
        AddLabeledControl(tweakGrid, 7, "Custom Env Vars:", _txtCustomEnv);

        grpTweaks.Controls.Add(tweakGrid);

        // 3. Action buttons
        var actionBar = new FlowLayoutPanel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            Padding = new Padding(0, 6, 0, 6),
        };

        var btnInspect = new Button { Text = "Inspect Build (PE Imports)", AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
        var btnGenShims = new Button { Text = "Generate PC Forwarder DLLs", AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
        var btnSave = new Button { Text = "Save Profile", AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
        var btnOpenLog = new Button { Text = "Open Trace Log", AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
        var btnOpenFolder = new Button { Text = "Open Game Folder", AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
        var btnLaunch = new Button
        {
            Text = "Save & Launch Game",
            AutoSize = true,
            Padding = new Padding(12, 4, 12, 4),
            BackColor = Color.FromArgb(24, 119, 242),
            ForeColor = Color.White,
            FlatStyle = FlatStyle.Flat,
        };

        btnInspect.Click += (_, _) => RunInspectBuild();
        btnGenShims.Click += (_, _) => GeneratePcForwarderDlls();
        btnSave.Click += (_, _) => SaveCurrentProfile(showConfirmation: true);
        btnOpenLog.Click += (_, _) => OpenTraceLog();
        btnOpenFolder.Click += (_, _) => OpenGameFolder();
        btnLaunch.Click += (_, _) => LaunchTargetGame();

        actionBar.Controls.AddRange([btnInspect, btnGenShims, btnSave, btnOpenLog, btnOpenFolder, btnLaunch]);

        // 4. Console / Output box
        _txtOutput.Dock = DockStyle.Fill;
        _txtOutput.Multiline = true;
        _txtOutput.ReadOnly = true;
        _txtOutput.ScrollBars = ScrollBars.Both;
        _txtOutput.WordWrap = false;
        _txtOutput.Font = new Font("Consolas", 9.5f);

        root.Controls.Add(grpPaths, 0, 0);
        root.Controls.Add(grpTweaks, 0, 1);
        root.Controls.Add(actionBar, 0, 2);
        root.Controls.Add(_txtOutput, 0, 3);

        Controls.Add(root);
    }

    private static TableLayoutPanel CreateFormGrid()
    {
        var grid = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            AutoSize = true,
            ColumnCount = 3,
        };
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 165));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        return grid;
    }

    private static void AddPathRow(TableLayoutPanel grid, int row, string label, TextBox box, Action onBrowse)
    {
        var lbl = new Label { Text = label, AutoSize = true, Anchor = AnchorStyles.Left, Margin = new Padding(3, 7, 6, 3) };
        box.Dock = DockStyle.Fill;
        var btn = new Button { Text = "Browse...", AutoSize = true };
        btn.Click += (_, _) => onBrowse();
        grid.Controls.Add(lbl, 0, row);
        grid.Controls.Add(box, 1, row);
        grid.Controls.Add(btn, 2, row);
    }

    private static void AddLabeledControl(TableLayoutPanel grid, int row, string label, Control ctrl)
    {
        var lbl = new Label { Text = label, AutoSize = true, Anchor = AnchorStyles.Left, Margin = new Padding(3, 7, 6, 3) };
        ctrl.Dock = DockStyle.Fill;
        grid.Controls.Add(lbl, 0, row);
        grid.Controls.Add(ctrl, 1, row);
        grid.SetColumnSpan(ctrl, 2);
    }

    private void BrowseFolder(TextBox target, Action<string>? onPicked = null)
    {
        using var dlg = new FolderBrowserDialog();
        if (Directory.Exists(target.Text))
        {
            dlg.InitialDirectory = target.Text;
        }
        if (dlg.ShowDialog(this) == DialogResult.OK)
        {
            target.Text = dlg.SelectedPath;
            onPicked?.Invoke(dlg.SelectedPath);
        }
    }

    private void BrowseFile(TextBox target, string filter)
    {
        using var dlg = new OpenFileDialog { Filter = filter };
        if (Directory.Exists(_txtGamePath.Text))
        {
            dlg.InitialDirectory = _txtGamePath.Text;
        }
        if (dlg.ShowDialog(this) == DialogResult.OK)
        {
            target.Text = dlg.FileName;
        }
    }

    private void LoadGamePath(string gamePath)
    {
        string full = Path.GetFullPath(gamePath);
        _txtGamePath.Text = full;

        string fallbackShimDir = Directory.Exists(_defaultShimDir)
            ? _defaultShimDir
            : Path.Combine(full, ".xbox_pc_data", "pc_shims");
        LaunchProfile profile = LaunchProfile.LoadOrCreate(full, fallbackShimDir);
        _txtExeOverride.Text = profile.ExeOverride;
        _txtShimDir.Text = string.IsNullOrWhiteSpace(profile.ShimDir) ? fallbackShimDir : profile.ShimDir;
        _txtSaveDir.Text = string.IsNullOrWhiteSpace(profile.SaveDir) ? Path.Combine(full, ".xbox_pc_data", "saves") : profile.SaveDir;
        _txtTempDir.Text = string.IsNullOrWhiteSpace(profile.TempDir) ? Path.Combine(full, ".xbox_pc_data", "temp") : profile.TempDir;
        _txtArgs.Text = profile.ExtraArgs;
        _txtCustomEnv.Text = profile.CustomEnvVars;
        _chkD3D12Debug.Checked = profile.EnableD3D12Debug;
        _chkAutoPcShims.Checked = profile.AutoGeneratePcShims;
        _chkStageToExeDir.Checked = profile.StageMissingShimsNextToExe;

        SelectComboValue(_cmbDeviceMode, profile.DeviceSpoofMode);
        SelectComboValue(_cmbFeatureLevel, profile.FeatureLevel);
        SelectComboValue(_cmbLogLevel, profile.LogLevel);

        GameConfigInfo? cfg = GameConfigInfo.TryLoad(full);
        if (cfg is not null)
        {
            _lblConfigSummary.Text =
                $"Title: {cfg.DisplayName ?? "(unknown)"} | TitleId: {cfg.TitleId ?? "?"} | Target: {cfg.TargetDeviceFamily ?? "?"} | Exe: {cfg.PrimaryExecutable ?? "?"}";
        }
        else
        {
            _lblConfigSummary.Text = "MicrosoftGame.config not found (will use Target .exe override or first .exe in folder).";
        }

        RefreshShimStatus();
        AppendLog($"Loaded game path: {full}");
    }

    private static void SelectComboValue(ComboBox box, string value)
    {
        int idx = box.Items.IndexOf(value);
        box.SelectedIndex = idx >= 0 ? idx : 0;
    }

    private void RefreshShimStatus()
    {
        string shimDir = _txtShimDir.Text.Trim();
        if (!Directory.Exists(shimDir))
        {
            _lblShimStatus.Text = "Shims: Not generated yet (click 'Generate PC Forwarder DLLs' or enable Auto-build)";
            _lblShimStatus.ForeColor = Color.DarkOrange;
            return;
        }

        string[] dlls = Directory.GetFiles(shimDir, "*.dll").Select(Path.GetFileName).Where(n => n is not null).ToArray()!;
        if (dlls.Length == 0)
        {
            _lblShimStatus.Text = "Shims: Folder empty (click 'Generate PC Forwarder DLLs')";
            _lblShimStatus.ForeColor = Color.DarkOrange;
        }
        else
        {
            _lblShimStatus.Text = $"Shims READY ({dlls.Length} DLLs): {string.Join(", ", dlls)}";
            _lblShimStatus.ForeColor = Color.DarkGreen;
        }
    }

    private LaunchProfile BuildProfileFromUi() => new()
    {
        GamePath = _txtGamePath.Text.Trim(),
        ExeOverride = _txtExeOverride.Text.Trim(),
        ShimDir = _txtShimDir.Text.Trim(),
        SaveDir = _txtSaveDir.Text.Trim(),
        TempDir = _txtTempDir.Text.Trim(),
        ExtraArgs = _txtArgs.Text.Trim(),
        DeviceSpoofMode = _cmbDeviceMode.SelectedItem?.ToString() ?? "XboxScarlettAnaconda",
        FeatureLevel = _cmbFeatureLevel.SelectedItem?.ToString() ?? "Auto",
        LogLevel = _cmbLogLevel.SelectedItem?.ToString() ?? "Normal",
        EnableD3D12Debug = _chkD3D12Debug.Checked,
        AutoGeneratePcShims = _chkAutoPcShims.Checked,
        StageMissingShimsNextToExe = _chkStageToExeDir.Checked,
        CustomEnvVars = _txtCustomEnv.Text.Trim(),
    };

    private bool SaveCurrentProfile(bool showConfirmation)
    {
        if (string.IsNullOrWhiteSpace(_txtGamePath.Text) || !Directory.Exists(_txtGamePath.Text))
        {
            MessageBox.Show(this, "Please select a valid Game Path first.", "Invalid Path", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return false;
        }

        LaunchProfile profile = BuildProfileFromUi();
        profile.Save();
        AppendLog($"Saved profile: {LaunchProfile.GetProfilePath(profile.GamePath)}");
        if (showConfirmation)
        {
            MessageBox.Show(this, "Profile saved.", "XboxPcTweaker", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        return true;
    }

    private void RunInspectBuild()
    {
        string gamePath = _txtGamePath.Text.Trim();
        if (!Directory.Exists(gamePath))
        {
            MessageBox.Show(this, "Select a valid Game Path first.", "Missing Path", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (!File.Exists(_inspectorScriptPath))
        {
            AppendLog($"Inspector script not found: {_inspectorScriptPath}");
            return;
        }

        var psi = new ProcessStartInfo
        {
            FileName = "python",
            Arguments = $"\"{_inspectorScriptPath}\" --game-path \"{gamePath}\"",
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        };

        AppendLog($"Running build inspector on {gamePath}...");
        try
        {
            using var proc = Process.Start(psi);
            if (proc is null)
            {
                AppendLog("Failed to start python.");
                return;
            }
            string stdout = proc.StandardOutput.ReadToEnd();
            string stderr = proc.StandardError.ReadToEnd();
            proc.WaitForExit();

            if (!string.IsNullOrWhiteSpace(stdout)) AppendLog(stdout.TrimEnd());
            if (!string.IsNullOrWhiteSpace(stderr)) AppendLog("[stderr] " + stderr.TrimEnd());
        }
        catch (Exception ex)
        {
            AppendLog($"Error running python inspector: {ex.Message}");
        }
    }

    private bool GeneratePcForwarderDlls()
    {
        string gamePath = _txtGamePath.Text.Trim();
        if (!Directory.Exists(gamePath))
        {
            MessageBox.Show(this, "Select a valid Game Path first.", "Missing Path", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return false;
        }
        if (!File.Exists(_shimBuilderScriptPath))
        {
            AppendLog($"Shim builder script not found: {_shimBuilderScriptPath}");
            return false;
        }

        string shimOut = string.IsNullOrWhiteSpace(_txtShimDir.Text)
            ? Path.Combine(gamePath, ".xbox_pc_data", "pc_shims")
            : _txtShimDir.Text.Trim();
        _txtShimDir.Text = shimOut;

        var psi = new ProcessStartInfo
        {
            FileName = "python",
            Arguments = $"\"{_shimBuilderScriptPath}\" --game-path \"{gamePath}\" --out-dir \"{shimOut}\"",
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        };

        AppendLog($"Generating Windows PC forwarder/skip DLLs in {shimOut}...");
        try
        {
            using var proc = Process.Start(psi);
            if (proc is null)
            {
                AppendLog("Failed to start python.");
                return false;
            }
            string stdout = proc.StandardOutput.ReadToEnd();
            string stderr = proc.StandardError.ReadToEnd();
            proc.WaitForExit();

            if (!string.IsNullOrWhiteSpace(stdout)) AppendLog(stdout.TrimEnd());
            if (!string.IsNullOrWhiteSpace(stderr)) AppendLog("[stderr] " + stderr.TrimEnd());
            RefreshShimStatus();
            return proc.ExitCode == 0;
        }
        catch (Exception ex)
        {
            AppendLog($"Error generating PC shims: {ex.Message}");
            return false;
        }
    }

    private void LaunchTargetGame()
    {
        if (!SaveCurrentProfile(showConfirmation: false))
        {
            return;
        }

        LaunchProfile p = BuildProfileFromUi();
        if (p.AutoGeneratePcShims)
        {
            GeneratePcForwarderDlls();
            p = BuildProfileFromUi();
        }

        string? targetExe = ResolveTargetExe(p);
        if (targetExe is null || !File.Exists(targetExe))
        {
            MessageBox.Show(this, "Could not locate target .exe. Specify it in Target .exe.", "Missing Executable", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        string exeDir = Path.GetDirectoryName(targetExe) ?? p.GamePath;
        if (p.StageMissingShimsNextToExe && Directory.Exists(p.ShimDir))
        {
            foreach (string shimDll in Directory.GetFiles(p.ShimDir, "*.dll"))
            {
                string dest = Path.Combine(exeDir, Path.GetFileName(shimDll));
                if (!File.Exists(dest))
                {
                    File.Copy(shimDll, dest);
                    AppendLog($"Staged missing DLL next to .exe: {Path.GetFileName(shimDll)}");
                }
            }
        }

        Directory.CreateDirectory(p.SaveDir);
        Directory.CreateDirectory(p.TempDir);
        string logPath = Path.Combine(p.GamePath, ".xbox_pc_data", "xbox_pc_trace.log");

        var psi = new ProcessStartInfo
        {
            FileName = targetExe,
            Arguments = p.ExtraArgs,
            WorkingDirectory = Path.GetDirectoryName(targetExe) ?? p.GamePath,
            UseShellExecute = false,
        };

        psi.Environment["XBOX_PC_GAME_PATH"] = p.GamePath;
        psi.Environment["XBOX_PC_SAVE_PATH"] = p.SaveDir;
        psi.Environment["XBOX_PC_TEMP_PATH"] = p.TempDir;
        psi.Environment["XBOX_PC_LOG_PATH"] = logPath;
        psi.Environment["XBOX_PC_DEVICE_MODE"] = p.DeviceSpoofMode;
        psi.Environment["XBOX_PC_FEATURE_LEVEL"] = p.FeatureLevel;
        psi.Environment["XBOX_PC_LOG_LEVEL"] = p.LogLevel;
        psi.Environment["XBOX_PC_D3D12_DEBUG"] = p.EnableD3D12Debug ? "1" : "0";

        if (Directory.Exists(p.ShimDir))
        {
            string curPath = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            psi.Environment["PATH"] = $"{p.ShimDir};{curPath}";
        }

        foreach (string pair in p.CustomEnvVars.Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            int eq = pair.IndexOf('=');
            if (eq > 0)
            {
                psi.Environment[pair[..eq].Trim()] = pair[(eq + 1)..].Trim();
            }
        }

        AppendLog($"Launching: {targetExe}");
        AppendLog($"  DeviceMode={p.DeviceSpoofMode}, FeatureLevel={p.FeatureLevel}, D3D12Debug={p.EnableD3D12Debug}");
        try
        {
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            AppendLog($"Launch failed: {ex.Message}");
            MessageBox.Show(this, $"Launch failed: {ex.Message}", "Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private static string? ResolveTargetExe(LaunchProfile p)
    {
        if (!string.IsNullOrWhiteSpace(p.ExeOverride))
        {
            return Path.IsPathRooted(p.ExeOverride) ? p.ExeOverride : Path.Combine(p.GamePath, p.ExeOverride);
        }

        GameConfigInfo? cfg = GameConfigInfo.TryLoad(p.GamePath);
        if (!string.IsNullOrWhiteSpace(cfg?.PrimaryExecutable))
        {
            string cfgDir = Path.GetDirectoryName(cfg.ConfigPath) ?? p.GamePath;
            string cand = Path.Combine(cfgDir, cfg.PrimaryExecutable);
            if (File.Exists(cand)) return cand;
            string rootCand = Path.Combine(p.GamePath, cfg.PrimaryExecutable);
            if (File.Exists(rootCand)) return rootCand;
        }

        return Directory.EnumerateFiles(p.GamePath, "*.exe", SearchOption.TopDirectoryOnly).FirstOrDefault();
    }

    private void OpenTraceLog()
    {
        string logPath = Path.Combine(_txtGamePath.Text.Trim(), ".xbox_pc_data", "xbox_pc_trace.log");
        if (!File.Exists(logPath))
        {
            MessageBox.Show(this, $"Trace log does not exist yet:\n{logPath}", "No Log Yet", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        Process.Start(new ProcessStartInfo { FileName = logPath, UseShellExecute = true });
    }

    private void OpenGameFolder()
    {
        string path = _txtGamePath.Text.Trim();
        if (Directory.Exists(path))
        {
            Process.Start(new ProcessStartInfo { FileName = path, UseShellExecute = true });
        }
    }

    private void AppendLog(string message)
    {
        _txtOutput.AppendText(message + Environment.NewLine);
    }
}
