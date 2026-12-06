// Beacon NetTools: a tiny internal "network diagnostics" web app.
// Compiled on the box with the .NET Framework csc.exe (C# 5).
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

public static class NetTools
{
    const string Page = @"<!doctype html>
<html><head><meta charset=""utf-8""><title>Beacon NetTools</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;background:#eef1f4;margin:40px;color:#222}
main{max-width:760px;margin:auto;background:#fff;padding:24px 28px;border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,.15)}
input{padding:6px;width:60%}button{padding:6px 14px}
pre{background:#111;color:#ddd;padding:12px;overflow:auto;white-space:pre-wrap}
small{color:#888}
</style></head><body><main>
<h1>NetTools</h1>
<p>Internal network diagnostics. Enter a host name or address to check that it is reachable.</p>
<form method=""post"" action=""/""><input name=""host"" placeholder=""e.g. 10.0.0.1""> <button>Ping</button></form>
%RESULT%
<p><small>Beacon IT &middot; NetTools 1.4</small></p>
</main></body></html>";

    public static void Main()
    {
        var listener = new HttpListener();
        listener.Prefixes.Add("http://+:8080/");
        listener.Start();
        while (true)
        {
            HttpListenerContext ctx = listener.GetContext();
            ThreadPool.QueueUserWorkItem(_ => Handle(ctx));
        }
    }

    static void Handle(HttpListenerContext ctx)
    {
        try
        {
            string result = "";
            if (ctx.Request.HttpMethod == "POST")
            {
                string body;
                using (var reader = new StreamReader(ctx.Request.InputStream, Encoding.UTF8))
                {
                    body = reader.ReadToEnd();
                }
                string host = "";
                foreach (string pair in body.Split('&'))
                {
                    string[] kv = pair.Split(new[] { '=' }, 2);
                    if (kv.Length == 2 && kv[0] == "host")
                    {
                        host = WebUtility.UrlDecode(kv[1]);
                    }
                }
                host = host.Trim();
                string output;
                if (host.Length == 0)
                {
                    output = "Please enter a host.";
                }
                else if (host.IndexOfAny(new[] { ';', '`', '$', '\n', '\r' }) >= 0)
                {
                    output = "Invalid characters in host name.";
                }
                else
                {
                    output = Run("ping -n 2 " + host);
                }
                result = "<h3>Result</h3><pre>" + WebUtility.HtmlEncode(output) + "</pre>";
            }
            byte[] bytes = Encoding.UTF8.GetBytes(Page.Replace("%RESULT%", result));
            ctx.Response.ContentType = "text/html; charset=utf-8";
            ctx.Response.ContentLength64 = bytes.Length;
            ctx.Response.OutputStream.Write(bytes, 0, bytes.Length);
        }
        catch (Exception)
        {
            try { ctx.Response.StatusCode = 500; } catch (Exception) { }
        }
        finally
        {
            try { ctx.Response.Close(); } catch (Exception) { }
        }
    }

    static string Run(string command)
    {
        var output = new StringBuilder();
        var psi = new ProcessStartInfo("cmd.exe", "/c " + command);
        psi.UseShellExecute = false;
        psi.RedirectStandardOutput = true;
        psi.RedirectStandardError = true;
        psi.CreateNoWindow = true;
        var p = new Process();
        p.StartInfo = psi;
        p.OutputDataReceived += (s, e) => { if (e.Data != null) { lock (output) { output.AppendLine(e.Data); } } };
        p.ErrorDataReceived += (s, e) => { if (e.Data != null) { lock (output) { output.AppendLine(e.Data); } } };
        p.Start();
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        if (!p.WaitForExit(20000))
        {
            lock (output) { output.AppendLine("[still running - output truncated]"); }
        }
        lock (output) { return output.ToString(); }
    }
}
