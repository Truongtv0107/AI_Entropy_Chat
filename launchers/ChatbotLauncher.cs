using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;

internal static class ChatbotLauncher
{
    private sealed class ServerWindow : Form
    {
        private Process server;
        private readonly Label status;

        internal ServerWindow()
        {
            Text = "CHATBOT_CTY Server";
            ClientSize = new Size(620, 180);
            StartPosition = FormStartPosition.CenterScreen;
            status = new Label
            {
                AutoSize = false,
                Location = new Point(24, 24),
                Size = new Size(570, 130),
                Text = "Đang khởi động chatbot..."
            };
            Controls.Add(status);
        }

        protected override void OnLoad(System.EventArgs e)
        {
            base.OnLoad(e);
            var start = new ProcessStartInfo
            {
                FileName = @"C:\Users\VIET TRUONG\AppData\Local\Programs\Python\Python312\python.exe",
                Arguments = "\"C:\\Users\\VIET TRUONG\\Documents\\Codex\\2026-11-07\\1-d\\outputs\\CHATBOT_CTY\\app.py\" serve",
                WorkingDirectory = @"C:\Users\VIET TRUONG\Documents\Codex\2026-11-07\1-d\outputs\CHATBOT_CTY",
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            start.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            server = new Process { StartInfo = start, EnableRaisingEvents = true };
            server.OutputDataReceived += (sender, args) => ShowLine(args.Data);
            server.ErrorDataReceived += (sender, args) => ShowLine(args.Data);
            server.Exited += (sender, args) => ShowLine("Máy chủ đã dừng. Mã lỗi: " + server.ExitCode);
            server.Start();
            server.BeginOutputReadLine();
            server.BeginErrorReadLine();
        }

        private void ShowLine(string line)
        {
            if (string.IsNullOrWhiteSpace(line) || IsDisposed) return;
            BeginInvoke((MethodInvoker)(() => status.Text = line + "\r\n\r\nĐóng cửa sổ này để dừng máy chủ."));
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            if (server != null && !server.HasExited)
                server.Kill();
            base.OnFormClosed(e);
        }
    }

    [System.STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new ServerWindow());
    }
}
