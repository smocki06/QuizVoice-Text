using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;

class QuizVoice {
    [STAThread]
    static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        bool check = args.Length == 1 && args[0] == "--check";
        try {
            string runtime = Path.Combine(root, "runtime", "python.exe");
            var start = new ProcessStartInfo(runtime, "-B main.py" + (check ? " --check" : ""));
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(root, "runtime", "tcl", "tcl8.6");
            start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(root, "runtime", "tcl", "tk8.6");
            using (Process child = Process.Start(start)) {
                child.WaitForExit();
                if (child.ExitCode == 0 || check) return child.ExitCode;
                throw new Exception("Приложение завершилось с ошибкой. Для диагностики откройте Start.cmd.");
            }
        } catch (Exception ex) {
            if (!check) MessageBox.Show("Проверьте файлы программы или повторите установку.\n\n" + ex.Message, "QuizVoice-Text");
            return 1;
        }
    }
}
