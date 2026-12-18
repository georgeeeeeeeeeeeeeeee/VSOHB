using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class MitNetzLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool check = args.Length == 1 && args[0] == "--check";
        try
        {
            string project = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", ".."));
            string python = Path.Combine(project, "venv", "Scripts", "python.exe");
            if (!File.Exists(python))
                throw new FileNotFoundException("Die Python-Projektumgebung wurde nicht gefunden.", python);

            string arguments = "-m apps.gpprofil.map_runner";
            if (check)
                arguments += " --no-browser --output \"" + Path.Combine(Path.GetTempPath(), "MitNetz-Check", "map.html") + "\"";
            ProcessStartInfo start = new ProcessStartInfo(python, arguments);
            start.WorkingDirectory = project;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardError = true;
            using (Process process = Process.Start(start))
            {
                string errors = process.StandardError.ReadToEnd();
                process.WaitForExit();
                if (process.ExitCode != 0)
                    throw new InvalidOperationException(string.IsNullOrWhiteSpace(errors) ? "Der Kartenprozess ist fehlgeschlagen." : errors);
            }
            return 0;
        }
        catch (Exception error)
        {
            if (check)
                Console.Error.WriteLine(error.Message);
            else
                MessageBox.Show(error.Message, "MitNetz", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}