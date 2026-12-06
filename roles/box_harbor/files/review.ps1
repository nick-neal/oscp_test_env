# Saltmarsh HR: open every shortcut dropped in the Submissions share, then file it away.
$inbox = 'C:\Shares\Submissions'
$done  = 'C:\ProgramData\SaltmarshHR\processed'
$shell = New-Object -ComObject WScript.Shell

while ($true) {
  Get-ChildItem -LiteralPath $inbox -Filter '*.lnk' -File -ErrorAction SilentlyContinue | ForEach-Object {
    $file = $_
    try {
      $link = $shell.CreateShortcut($file.FullName)
      if ($link.TargetPath) {
        $start = @{ FilePath = $link.TargetPath; WindowStyle = 'Hidden' }
        if ($link.Arguments) { $start.ArgumentList = $link.Arguments }
        if ($link.WorkingDirectory -and (Test-Path -LiteralPath $link.WorkingDirectory)) {
          $start.WorkingDirectory = $link.WorkingDirectory
        }
        Start-Process @start
      } else {
        Invoke-Item -LiteralPath $file.FullName
      }
    } catch { }
    Start-Sleep -Seconds 3
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    Move-Item -LiteralPath $file.FullName -Destination (Join-Path $done "$stamp-$($file.Name)") -Force -ErrorAction SilentlyContinue
  }
  Start-Sleep -Seconds 60
}
