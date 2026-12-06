// Minimal Windows service: starts, idles, stops. Used as the binary behind the
// lab's custom services. Compiled on the box with the .NET Framework csc.exe.
using System.ServiceProcess;
using System.Threading;

public class LabService : ServiceBase
{
    private volatile bool running;

    public LabService()
    {
        ServiceName = "LabService";
        CanStop = true;
    }

    protected override void OnStart(string[] args)
    {
        running = true;
        var worker = new Thread(() => { while (running) { Thread.Sleep(5000); } });
        worker.IsBackground = true;
        worker.Start();
    }

    protected override void OnStop()
    {
        running = false;
    }

    public static void Main()
    {
        ServiceBase.Run(new LabService());
    }
}
