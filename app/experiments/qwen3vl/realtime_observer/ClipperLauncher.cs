using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyTitle("DMGhostPT Clipper")]
[assembly: AssemblyProduct("DMGhostPT Clipper")]
static class ClipperLauncher {
    [STAThread]
    static void Main() {
        string home = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(home, @".venv\Scripts\pythonw.exe");
        string dashboard = Path.Combine(home, "dashboard.py");
        try {
            if (!File.Exists(python) || !File.Exists(dashboard))
                throw new FileNotFoundException("Ambiente do Clipper em falta.");
            var launch = new ProcessStartInfo(python, "-B \"" + dashboard + "\"") {
                WorkingDirectory=home, UseShellExecute=false, CreateNoWindow=true
            };
            string tools = Path.GetFullPath(Path.Combine(home, @"..\..\..\..\bin"));
            launch.EnvironmentVariables["PATH"] = tools + ";" + Environment.GetEnvironmentVariable("PATH");
            Process.Start(launch);
        } catch (Exception ex) {
            MessageBox.Show(ex.Message, "DMGhostPT Clipper", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
