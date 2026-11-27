param()
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System.Runtime.InteropServices;
public static class TahoeClipboard {
    [DllImport("user32.dll")]
    public static extern uint GetClipboardSequenceNumber();
}
"@
Add-Type -AssemblyName System.Net.Http
$client = [System.Net.Http.HttpClient]::new()
$client.Timeout = [TimeSpan]::FromSeconds(2)
$sequence = [TahoeClipboard]::GetClipboardSequenceNumber()
$received = $null
$tokenFile = Join-Path $PSScriptRoot 'clipboard-url.txt'
$mutex = [Threading.Mutex]::new($false, 'Local\ReimsTahoeClipboard')
$owns = $false
try {
    try { $owns = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $owns = $true }
    if (!$owns) { return }
    $previousBase = ''
    while ($true) {
        try {
            $token = [IO.File]::ReadAllText($tokenFile).Trim()
            if ($token -notmatch '^[A-Za-z0-9_-]{16}$') { throw 'Invalid clipboard token' }
            $base = "http://127.0.0.1:18762/$token/native/"
            $current = [TahoeClipboard]::GetClipboardSequenceNumber()
            if ($base -ne $previousBase) {
                $received = ($client.GetStringAsync($base + 'windows').GetAwaiter().GetResult() | ConvertFrom-Json).id
                $previousBase = $base
            }
            if ($current -ne $sequence) {
                if ([Windows.Forms.Clipboard]::ContainsText()) {
                    $data = @{text = [Windows.Forms.Clipboard]::GetText()} | ConvertTo-Json -Compress
                    if ([Text.Encoding]::UTF8.GetByteCount($data) -le 1MB) {
                        $content = [Net.Http.StringContent]::new($data, [Text.Encoding]::UTF8, 'application/json')
                        try {
                            $reply = $client.PostAsync($base + 'mac', $content).GetAwaiter().GetResult()
                            try { $null = $reply.EnsureSuccessStatusCode() }
                            finally { $reply.Dispose() }
                        } finally { $content.Dispose() }
                    }
                }
                $sequence = $current
            }
            $incoming = $client.GetStringAsync($base + 'windows').GetAwaiter().GetResult() | ConvertFrom-Json
            if ($incoming.id -and $incoming.id -ne $received -and [TahoeClipboard]::GetClipboardSequenceNumber() -eq $sequence) {
                if ($incoming.file) {
                    $inbox = [IO.Path]::GetFullPath((Join-Path $env:USERPROFILE 'Downloads\From Tahoe')) + '\'
                    if (!$incoming.file.StartsWith($inbox, [StringComparison]::OrdinalIgnoreCase) -or !(Test-Path -LiteralPath $incoming.file -PathType Leaf)) {
                        throw 'Received file unavailable'
                    }
                    $items = [Collections.Specialized.StringCollection]::new()
                    [void]$items.Add($incoming.file)
                    [Windows.Forms.Clipboard]::SetFileDropList($items)
                } elseif ($null -ne $incoming.text) {
                    if ($incoming.text.Length) { [Windows.Forms.Clipboard]::SetText($incoming.text) }
                    else { [Windows.Forms.Clipboard]::Clear() }
                }
                $sequence = [TahoeClipboard]::GetClipboardSequenceNumber()
                $received = $incoming.id
            }
        } catch {
            Start-Sleep -Seconds 1
        }
        Start-Sleep -Milliseconds 350
    }
} finally {
    $client.Dispose()
    if ($owns) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
